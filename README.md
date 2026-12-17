# Two years of invoice lines, and what had to go

Personal project on public data. Nothing from an employer, no employer named.

A retailer hands over one Excel workbook and asks what revenue was. Before you can answer that, you have to decide what in the workbook is not revenue. That decision is the project. I wanted a cleaning step where every row that disappears can say why it went, and where I can prove afterwards that nothing slipped out quietly.

The data is UCI's Online Retail II (<https://archive.ics.uci.edu/dataset/502/online+retail+ii>): every invoice line of a UK online giftware retailer from 1 December 2009 to 9 December 2011, two sheets, 1,067,371 rows.

## How it went, in order

First I looked at the workbook without touching it. `src/00_inspect.py` reads both sheets, counts what is there, and prints the values that made me nervous: negative quantities, zero prices, stock codes that look like postage rather than products. That pass is the reason the rules below exist in the shape they do.

Then `src/clean.py` applies one rule at a time. A rule is only allowed to drop a row if it can name the reason. Rows that are real but are not sales, cancellations and returns, are not deleted. They move to their own table so they can still be counted.

| rule | what it catches |
|---|---|
| R1 | the exact same row twice |
| R1b | the same product, quantity and price on the same invoice and day, where only the free-text description differed |
| R2 | a missing invoice date |
| R3 | a price of zero or below: adjustments, damaged stock, bank charges |
| R4 | a quantity of zero |
| R5 | stock codes that are not products: postage, discounts, samples, manual entries |
| R6 | invoices starting with `C`: cancellations, kept in `fact_cancellation` |

Ten checks then run against the finished model, including a reconciliation that every raw row is accounted for exactly once.

## The rule I got wrong first

I started with a plain duplicate rule and it removed 12,133 rows. That felt low for a file this size, so I went looking at what was still in there. 22,206 rows were the same invoice line twice with a slightly different free-text description, which no exact-match rule will ever catch. That became R1b. Together the two account for 3.2% of the workbook, which is the size of the revenue error someone would have carried into a report by loading it as-is.

## Numbers

- 1,067,371 raw rows. 1,003,411 sales lines survive (94.01%), 17,915 cancellations go to their own table, 46,045 rows are rejected with a named reason.
- 6,019 rows have a zero or negative price. 5,687 rows are not products at all.
- The clean model holds 19,645,051 in revenue across 4,730 products and 5,853 customers. 22.6% of lines have no customer id and sit in a guest bucket.
- All ten checks pass, including 1,067,371 rows in against 1,067,371 rows out.

## Where I could be wrong

The rules are judgement calls. A zero price might be a keying error rather than an adjustment, and a negative quantity on an invoice with no `C` might be a return someone typed the wrong way. The guest bucket is not a customer: it mixes one-off buyers with trade accounts nobody recorded, so any average revenue per customer built on this model is wrong by construction. Revenue is quantity times price with no discount logic, because the file has none. The two sheets overlap in December 2010 and I kept them as separate source sheets rather than merging them silently. And nothing here is a claim about the retailer's profitability.

## Running it

```bash
pip install -r requirements.txt
python src/clean.py        # writes output/retail.db, output/DATA_QUALITY.md, output/rejected_rows.csv.gz
python src/checks.py       # re-runs the checks against the built database
```

The first run converts the 45 MB workbook to cached CSVs and takes a couple of minutes. Later runs start from that cache. `data/` and `output/retail.db` are gitignored, and `output/DATA_QUALITY.md` is committed so the report can be read without running anything.

```
dim_date(date_key, date, year, quarter, month, day, weekday, is_weekend)
dim_product(stock_code, description, first_sale, last_sale)
dim_customer(customer_key, customer_id, country, lines, is_guest)
fact_sales_line(invoice_id, stock_code, customer_key, date_key, quantity, unit_price, line_amount, country, source_sheet)
fact_cancellation(invoice_id, stock_code, customer_key, date_key, quantity, unit_price, line_amount, country)
dq_rule_summary(reason, rows)
```

## Still to do

The guest bucket should be split by country, because a guest in Germany and a guest in the UK are two different problems and I am currently treating them as one. And I have no rule yet for the negative prices on the 2011 sheet that are not cancellations, so they sit in the model as they arrived.

`src/clean.py` the pipeline, `src/checks.py` the checks, `src/00_inspect.py` the first look, `output/DATA_QUALITY.md` the generated report.
