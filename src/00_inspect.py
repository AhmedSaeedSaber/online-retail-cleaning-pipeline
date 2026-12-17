"""Convert the two workbook sheets to parquet once, then profile the raw data.

Reading the 45 MB xlsx with openpyxl takes a couple of minutes, so the conversion is cached:
the parquet files are written on first run and reused afterwards.
"""
import zipfile
from pathlib import Path

import pandas as pd

DATA = Path("data")
XLSX = DATA / "online_retail_II.xlsx"
SHEETS = {"Year 2009-2010": "raw_2009_2010", "Year 2010-2011": "raw_2010_2011"}

if not XLSX.exists():
    zipfile.ZipFile(DATA / "online_retail_ii.zip").extract("online_retail_II.xlsx", DATA)

for sheet, stem in SHEETS.items():
    target = DATA / f"{stem}.csv.gz"
    if target.exists():
        print(f"have {target}")
        continue
    df = pd.read_excel(XLSX, sheet_name=sheet, engine="openpyxl")
    df.columns = [str(c).strip().replace(" ", "") for c in df.columns]
    df.to_csv(target, index=False)
    print(f"wrote {target} {df.shape}")

for sheet, stem in SHEETS.items():
    df = pd.read_csv(DATA / f"{stem}.csv.gz")
    print()
    print(sheet, df.shape, list(df.columns))
    print(df.head(2).to_string())
    print("nulls:", {k: int(v) for k, v in df.isna().sum().items()})
    print(
        "neg qty:", int((df["Quantity"] < 0).sum()),
        "| zero price:", int((df["Price"] == 0).sum()),
        "| neg price:", int((df["Price"] < 0).sum()),
        "| C invoices:", int(df["Invoice"].astype(str).str.startswith("C").sum()),
        "| dup rows:", int(df.duplicated().sum()),
    )
    print("dates:", df["InvoiceDate"].min(), "->", df["InvoiceDate"].max())
    print("distinct stock codes:", df["StockCode"].nunique(), "| distinct customers:", df["Customer ID"].nunique())
