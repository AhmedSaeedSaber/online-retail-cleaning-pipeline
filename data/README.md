# data/

The raw workbook is not committed (45 MB). `python src/clean.py` downloads it from the UCI Machine
Learning Repository and caches both sheets as gzipped CSVs on the first run:

- `online_retail_ii.zip` -> `online_retail_II.xlsx` (two sheets)
- `raw_2009_2010.csv.gz`, `raw_2010_2011.csv.gz` - the cached sheets

Source: <https://archive.ics.uci.edu/dataset/502/online+retail+ii>
