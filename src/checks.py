"""Run the reconciliation and integrity checks against the built database.

Independent of src/clean.py: it only reads output/retail.db, so it can be run any time
afterwards to prove the model still holds.
"""
import sqlite3
import sys
from pathlib import Path

DB = Path("output/retail.db")


def main() -> int:
    if not DB.exists():
        print("output/retail.db is missing - run python src/clean.py first")
        return 2
    con = sqlite3.connect(DB)
    cur = con.cursor()
    one = lambda sql, args=(): cur.execute(sql, args).fetchone()[0]

    raw = one("SELECT raw_rows FROM dq_run")
    kept = one("SELECT rows FROM dq_rule_summary WHERE reason = 'kept for sales'")
    canc = one("SELECT rows FROM dq_rule_summary WHERE reason = 'R6 cancellations kept separate'")
    returns = one("SELECT rows FROM dq_rule_summary WHERE reason = 'returns kept separate'")
    rejected = one("SELECT sum(rows) FROM dq_rule_summary WHERE reason LIKE 'R1%' OR reason LIKE 'R2%' OR reason LIKE 'R3%' OR reason LIKE 'R4%' OR reason LIKE 'R5%'")

    checks = []
    checks.append(("every raw row is accounted for exactly once",
                   kept + canc + returns + rejected == raw,
                   f"{kept + canc + returns + rejected:,} of {raw:,} raw rows"))
    checks.append(("fact_sales_line holds exactly the kept rows",
                   one("SELECT count(*) FROM fact_sales_line") == kept,
                   f"{one('SELECT count(*) FROM fact_sales_line'):,} rows"))
    checks.append(("no sales line has a non-positive amount",
                   one("SELECT count(*) FROM fact_sales_line WHERE line_amount <= 0") == 0,
                   f"min line_amount = {one('SELECT min(line_amount) FROM fact_sales_line')}"))
    checks.append(("no sales line has a non-positive quantity",
                   one("SELECT count(*) FROM fact_sales_line WHERE quantity <= 0") == 0,
                   f"min quantity = {one('SELECT min(quantity) FROM fact_sales_line')}"))
    checks.append(("no sales line has a non-positive price",
                   one("SELECT count(*) FROM fact_sales_line WHERE unit_price <= 0") == 0,
                   f"min price = {one('SELECT min(unit_price) FROM fact_sales_line')}"))
    checks.append(("every sales line has a date in dim_date",
                   one("SELECT count(*) FROM fact_sales_line f LEFT JOIN dim_date d ON f.date_key = d.date_key WHERE d.date_key IS NULL") == 0,
                   "date_key coverage 100%"))
    checks.append(("every sales line has a product in dim_product",
                   one("SELECT count(*) FROM fact_sales_line f LEFT JOIN dim_product p ON f.stock_code = p.stock_code WHERE p.stock_code IS NULL") == 0,
                   "stock_code coverage 100%"))
    checks.append(("every sales line has a customer in dim_customer",
                   one("SELECT count(*) FROM fact_sales_line f LEFT JOIN dim_customer c ON f.customer_key = c.customer_key WHERE c.customer_key IS NULL") == 0,
                   "customer coverage 100%"))
    dup = one("SELECT coalesce(sum(n - 1), 0) FROM (SELECT count(*) AS n FROM fact_sales_line GROUP BY invoice_id, stock_code, date_key, quantity, unit_price HAVING count(*) > 1)")
    checks.append(("no duplicated sales lines on the business key", dup == 0, f"{dup:,} duplicates"))
    checks.append(("no cancellation row has a positive amount",
                   one("SELECT count(*) FROM fact_cancellation WHERE line_amount > 0") == 0,
                   f"max cancellation amount = {one('SELECT max(line_amount) FROM fact_cancellation')}"))

    width = max(len(name) for name, _, _ in checks)
    failed = 0
    for name, ok, detail in checks:
        if not ok:
            failed += 1
        print(f"{'PASS' if ok else 'FAIL'}  {name.ljust(width)}  {detail}")
    print()
    print(f"{len(checks) - failed} of {len(checks)} checks pass")
    con.close()
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
