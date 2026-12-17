"""Clean UCI Online Retail II into a validated star schema in SQLite.

Raw -> rules -> four tables (fact_sales_line, fact_cancellation, dim_product, dim_customer,
dim_date) plus a rejected-rows file and a rule summary. Every rule is applied once, in order,
and every row that leaves the sales fact leaves it for exactly one named reason.

Run: python src/clean.py
"""
from __future__ import annotations

import re
import sqlite3
import zipfile
from pathlib import Path

import pandas as pd

DATA = Path("data")
OUT = Path("output")
DB = OUT / "retail.db"
XLSX = DATA / "online_retail_II.xlsx"
SHEETS = {"Year 2009-2010": "raw_2009_2010", "Year 2010-2011": "raw_2010_2011"}

# Stock codes that are not products: postage, discounts, bank charges, samples, manual entries.
NON_PRODUCT_CODES = {
    "POST", "D", "M", "DOT", "C2", "C3", "BANK CHARGES", "AMAZONFEE", "S", "PADS",
    "CRUK", "B", "GIFT", "TEST001", "TEST002", "ADJUST", "ADJUST2", "SP1002",
}
NON_PRODUCT_PATTERN = re.compile(r"^[A-Z]{1,5}$")


def load_raw() -> pd.DataFrame:
    """Read both sheets from the cached CSVs, building the cache from the workbook once."""
    if not XLSX.exists():
        zipfile.ZipFile(DATA / "online_retail_ii.zip").extract("online_retail_II.xlsx", DATA)
    frames = []
    for sheet, stem in SHEETS.items():
        cache = DATA / f"{stem}.csv.gz"
        if not cache.exists():
            df = pd.read_excel(XLSX, sheet_name=sheet, engine="openpyxl")
            df.columns = [str(c).strip().replace(" ", "") for c in df.columns]
            df.to_csv(cache, index=False)
        df = pd.read_csv(cache, dtype={"Invoice": str, "StockCode": str})
        df["source_sheet"] = sheet
        frames.append(df)
    raw = pd.concat(frames, ignore_index=True)
    raw["InvoiceDate"] = pd.to_datetime(raw["InvoiceDate"], errors="coerce")
    return raw


def apply_rules(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Split the raw rows into sales, cancellations, returns and rejects, with one reason per reject."""
    df = raw.copy()
    df["stock_code"] = df["StockCode"].astype(str).str.strip().str.upper()
    df["invoice"] = df["Invoice"].astype(str).str.strip().str.upper()
    df["is_cancellation"] = df["invoice"].str.startswith("C")

    rejects = []
    keep = pd.Series(True, index=df.index)

    def reject(mask: pd.Series, reason: str) -> None:
        nonlocal keep
        take = mask & keep
        if take.any():
            part = df.loc[take, ["source_sheet", "Invoice", "StockCode", "Quantity", "Price", "InvoiceDate", "CustomerID"]].copy()
            part["reason"] = reason
            rejects.append(part)
        keep &= ~take

    # R1 - exact duplicate rows
    reject(df.duplicated(keep="first"), "R1 exact duplicate row")
    # R1b - the same invoice line again, where only the free-text description or the timestamp differed
    df["invoice_day"] = df["InvoiceDate"].dt.normalize()
    business_key = ["invoice", "stock_code", "invoice_day", "Quantity", "Price"]
    reject(df.duplicated(subset=business_key, keep="first"), "R1b duplicate invoice line (same product, quantity and price)")
    # R2 - unusable invoice date
    reject(df["InvoiceDate"].isna(), "R2 missing invoice date")
    # R3 - price of zero or below: adjustments, damaged stock, bank charges, not a sale
    reject(df["Price"] <= 0, "R3 price of zero or below")
    # R4 - quantity of zero carries no money and no meaning
    reject(df["Quantity"] == 0, "R4 quantity of zero")
    # R5 - stock codes that are not products
    non_product = df["stock_code"].isin(NON_PRODUCT_CODES) | df["stock_code"].str.match(NON_PRODUCT_PATTERN)
    reject(non_product, "R5 stock code is not a product")

    clean = df.loc[keep].copy()
    sales = clean[~clean["is_cancellation"] & (clean["Quantity"] > 0)].copy()
    cancellations = clean[clean["is_cancellation"]].copy()
    returns = clean[~clean["is_cancellation"] & (clean["Quantity"] < 0)].copy()

    rejected = pd.concat(rejects, ignore_index=True) if rejects else pd.DataFrame()
    return sales, cancellations, returns, rejected, clean


def build_star(sales: pd.DataFrame, cancellations: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Turn the clean sales lines into a small star schema."""
    sales = sales.copy()
    sales["line_amount"] = (sales["Quantity"] * sales["Price"]).round(2)
    sales["date_key"] = sales["InvoiceDate"].dt.strftime("%Y%m%d").astype(int)

    # dim_date over every calendar day the data touches
    start = sales["InvoiceDate"].min().normalize()
    end = sales["InvoiceDate"].max().normalize()
    dates = pd.date_range(start, end, freq="D")
    dim_date = pd.DataFrame({"date_key": dates.strftime("%Y%m%d").astype(int), "date": dates.date})
    dim_date["year"] = dates.year
    dim_date["quarter"] = dates.quarter
    dim_date["month"] = dates.month
    dim_date["day"] = dates.day
    dim_date["weekday"] = dates.day_name()
    dim_date["is_weekend"] = dates.weekday >= 5

    # dim_product: one row per stock code, the most common description wins, with its span
    desc = (
        sales.dropna(subset=["Description"])
        .assign(Description=lambda d: d["Description"].astype(str).str.strip().str.upper())
        .groupby(["stock_code", "Description"]).size().reset_index(name="n")
        .sort_values("n", ascending=False)
        .drop_duplicates("stock_code")
        .rename(columns={"Description": "description"})[["stock_code", "description"]]
    )
    span = sales.groupby("stock_code")["InvoiceDate"].agg(["min", "max"]).reset_index()
    span.columns = ["stock_code", "first_sale", "last_sale"]
    dim_product = desc.merge(span, on="stock_code", how="outer")

    # dim_customer: 0 is the guest bucket, every missing customer id lands there
    cust = sales[["CustomerID", "Country"]].copy()
    cust["customer_key"] = cust["CustomerID"].fillna(0).astype("int64")
    dim_customer = (
        cust.groupby("customer_key")
        .agg(country=("Country", lambda s: s.mode().iat[0] if not s.mode().empty else None),
             lines=("Country", "size"))
        .reset_index()
    )
    dim_customer["customer_id"] = dim_customer["customer_key"].where(dim_customer["customer_key"] > 0)
    dim_customer["is_guest"] = dim_customer["customer_key"] == 0

    fact_sales = sales.assign(
        customer_key=sales["CustomerID"].fillna(0).astype("int64"),
        country=sales["Country"],
    )[["invoice", "stock_code", "customer_key", "date_key", "Quantity", "Price", "line_amount", "country", "source_sheet"]]
    fact_sales = fact_sales.rename(columns={"invoice": "invoice_id", "Quantity": "quantity", "Price": "unit_price"})

    fact_cancel = cancellations.copy()
    fact_cancel["line_amount"] = (fact_cancel["Quantity"] * fact_cancel["Price"]).round(2)
    fact_cancel = fact_cancel.assign(
        customer_key=fact_cancel["CustomerID"].fillna(0).astype("int64"),
        date_key=fact_cancel["InvoiceDate"].dt.strftime("%Y%m%d").astype(int),
        stock_code=fact_cancel["stock_code"],
    )[["invoice", "stock_code", "customer_key", "date_key", "Quantity", "Price", "line_amount", "Country"]]
    fact_cancel.columns = ["invoice_id", "stock_code", "customer_key", "date_key", "quantity", "unit_price", "line_amount", "country"]

    return {
        "fact_sales_line": fact_sales,
        "fact_cancellation": fact_cancel,
        "dim_product": dim_product,
        "dim_customer": dim_customer[["customer_key", "customer_id", "country", "lines", "is_guest"]],
        "dim_date": dim_date,
    }


def write_db(tables: dict[str, pd.DataFrame], rule_summary: pd.DataFrame, raw_rows: int) -> None:
    OUT.mkdir(exist_ok=True)
    if DB.exists():
        DB.unlink()
    con = sqlite3.connect(DB)
    for name, df in tables.items():
        df.to_sql(name, con, index=False)
    rule_summary.to_sql("dq_rule_summary", con, index=False)
    pd.DataFrame({"raw_rows": [raw_rows]}).to_sql("dq_run", con, index=False)
    con.execute("CREATE INDEX idx_fact_date ON fact_sales_line(date_key)")
    con.execute("CREATE INDEX idx_fact_customer ON fact_sales_line(customer_key)")
    con.execute("CREATE INDEX idx_fact_product ON fact_sales_line(stock_code)")
    con.commit()
    con.close()


def run_checks(tables: dict[str, pd.DataFrame], rule_summary: pd.DataFrame, raw_rows: int) -> list[tuple[str, bool, str]]:
    """Reconciliation and integrity checks. Each one is pass/fail with the number behind it."""
    sales = tables["fact_sales_line"]
    canc = tables["fact_cancellation"]
    checks: list[tuple[str, bool, str]] = []

    # reject rules are R1 to R5; R6 and the returns group are kept in their own tables
    rejected = int(rule_summary.loc[rule_summary["reason"].str.match(r"^R[1-5]"), "rows"].sum())
    returns_rows = int(rule_summary.loc[rule_summary["reason"] == "returns kept separate", "rows"].sum())
    total = len(sales) + len(canc) + rejected + returns_rows
    checks.append(("every raw row is accounted for exactly once", total == raw_rows, f"{total:,} of {raw_rows:,} raw rows"))

    checks.append(("no sales line has a non-positive amount", bool((sales["line_amount"] > 0).all()), f"min line_amount = {sales['line_amount'].min():.2f}"))
    checks.append(("no sales line has a non-positive quantity", bool((sales["quantity"] > 0).all()), f"min quantity = {int(sales['quantity'].min())}"))
    checks.append(("no sales line has a non-positive price", bool((sales["unit_price"] > 0).all()), f"min price = {sales['unit_price'].min():.2f}"))
    checks.append(("every sales line has a date in dim_date", bool(sales["date_key"].isin(tables["dim_date"]["date_key"]).all()), "date_key coverage 100%"))
    checks.append(("every sales line has a product in dim_product", bool(sales["stock_code"].isin(tables["dim_product"]["stock_code"]).all()), "stock_code coverage 100%"))
    checks.append(("every sales line has a customer in dim_customer", bool(sales["customer_key"].isin(tables["dim_customer"]["customer_key"]).all()), "customer coverage 100%"))
    dup = int(sales.duplicated(subset=["invoice_id", "stock_code", "quantity", "unit_price", "date_key"]).sum())
    checks.append(("no duplicated sales lines on the business key", dup == 0, f"{dup:,} duplicates"))
    checks.append(("no cancellation row has a positive amount", bool((canc["line_amount"] <= 0).all()), f"max cancellation amount = {canc['line_amount'].max():.2f}"))
    return checks


def main() -> None:
    raw = load_raw()
    raw_rows = len(raw)
    sales, cancellations, returns, rejected, clean = apply_rules(raw)

    rule_rows = rejected["reason"].value_counts().rename_axis("reason").reset_index(name="rows") if not rejected.empty else pd.DataFrame(columns=["reason", "rows"])
    all_rules = [
        "R1 exact duplicate row",
        "R1b duplicate invoice line (same product, quantity and price)",
        "R2 missing invoice date",
        "R3 price of zero or below",
        "R4 quantity of zero",
        "R5 stock code is not a product",
    ]
    rule_rows = (
        pd.DataFrame({"reason": all_rules})
        .merge(rule_rows, on="reason", how="left")
        .fillna({"rows": 0})
    )
    rule_rows["rows"] = rule_rows["rows"].astype(int)
    extra = pd.DataFrame(
        [
            {"reason": "R6 cancellations kept separate", "rows": len(cancellations)},
            {"reason": "returns kept separate", "rows": len(returns)},
            {"reason": "kept for sales", "rows": len(sales)},
        ]
    )
    rule_summary = pd.concat([rule_rows, extra], ignore_index=True)

    tables = build_star(sales, cancellations)
    OUT.mkdir(exist_ok=True)
    if not rejected.empty:
        rejected.to_csv(OUT / "rejected_rows.csv.gz", index=False)
    tables["dim_product"].to_csv(OUT / "dim_product.csv", index=False)

    write_db(tables, rule_summary, raw_rows)
    checks = run_checks(tables, rule_summary, raw_rows)

    lines = []
    lines.append("# Data quality report - UCI Online Retail II\n")
    lines.append("Generated by `python src/clean.py`. Every number below comes from that run.\n")
    lines.append(f"**Raw rows read:** {raw_rows:,} (two sheets: 2009-2010 and 2010-2011)\n")
    lines.append("## What left the sales fact, and why\n")
    lines.append("| rule | what it means | rows | share of raw |")
    lines.append("|---|---|---:|---:|")
    meaning = {
        "R1 exact duplicate row": "the same invoice line appears twice",
        "R1b duplicate invoice line (same product, quantity and price)": "same product, quantity and price on one invoice, only the description text differed",
        "R2 missing invoice date": "no usable timestamp, cannot be placed in time",
        "R3 price of zero or below": "adjustments, damaged stock, bank charges - no sale happened",
        "R4 quantity of zero": "carries no money and no meaning",
        "R5 stock code is not a product": "postage, discounts, samples, manual entries",
        "R6 cancellations kept separate": "invoices starting with C, kept in their own table",
        "returns kept separate": "negative quantity without a C invoice, kept out of sales",
        "kept for sales": "the clean sales lines",
    }
    for _, row in rule_summary.iterrows():
        lines.append(f"| {row['reason']} | {meaning.get(row['reason'], '')} | {int(row['rows']):,} | {100.0*row['rows']/raw_rows:.2f}% |")
    lines.append("")
    lines.append("## Checks\n")
    lines.append("| check | result | detail |")
    lines.append("|---|---|---|")
    for name, ok, detail in checks:
        lines.append(f"| {name} | {'PASS' if ok else 'FAIL'} | {detail} |")
    lines.append("")
    total_sales = tables["fact_sales_line"]["line_amount"].sum()
    guest_share = 100.0 * tables["fact_sales_line"]["customer_key"].eq(0).mean()
    lines.append("## What the clean model contains\n")
    lines.append(f"- sales lines: **{len(tables['fact_sales_line']):,}**, revenue **{total_sales:,.0f}** (data currency, GBP)")
    lines.append(f"- cancellation lines: **{len(tables['fact_cancellation']):,}**")
    lines.append(f"- products: **{len(tables['dim_product']):,}**, customers: **{len(tables['dim_customer']):,}**")
    lines.append(f"- lines with no customer id (guest bucket): **{guest_share:.1f}%**")
    lines.append(f"- date span: **{tables['dim_date']['date'].min()} to {tables['dim_date']['date'].max()}**")
    lines.append("")
    lines.append("## What this report does not claim\n")
    lines.append("The rules are judgement calls, not facts. A zero price might be a data entry error rather than an")
    lines.append("adjustment, and a negative quantity without a C invoice might be a genuine return entered wrongly.")
    lines.append("The guest bucket is not a customer: it mixes one-off buyers with trade customers who were never")
    lines.append("recorded. Revenue is quantity times price, before any discount logic that is not in the file.\n")
    (OUT / "DATA_QUALITY.md").write_text("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
