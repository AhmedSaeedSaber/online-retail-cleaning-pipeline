# Online Retail II: from a messy workbook to a checked model

A personal project on public data. Nothing here comes from an employer, and no employer is named.

**The question.** A retailer hands over two years of invoice lines as one Excel workbook. What is wrong with it, what has to be thrown out before anyone reports on revenue, and how do you prove afterwards that nothing was lost on the way?

**The data.** UCI Machine Learning Repository, *Online Retail II*: every invoice line of a UK online giftware retailer, 1 December 2009 to 9 December 2011, two sheets, 1,067,371 rows. Public download: <https://archive.ics.uci.edu/dataset/502/online+retail+ii>.

**The method.** `src/clean.py` reads both sheets, applies one rule at a time, and writes four things: a SQLite star schema, a file of every rejected row with its reason, a rule summary, and a generated data-quality report. A rule is only allowed to remove a row if it names why. Rows that are not sales but are still real - cancellations, returns - are not deleted, they are moved to their own table.

| rule | what it catches |
|---|---|
| R1 | the exact same row twice |
| R1b | the same product, quantity and price on the same invoice and day, where only the free-text description differed |
| R2 | a missing invoice date |
| R3 | a price of zero or below: adjustments, damaged stock, bank charges |
| R4 | a quantity of zero |
| R5 | stock codes that are not products: postage, discounts, samples, manual entries |
| R6 | invoices starting with `C`: cancellations, kept in `fact_cancellation` |

Then ten checks run against the finished model, including a reconciliation that every raw row is accounted for exactly once.

**The result, in numbers.**

- **1,067,371 raw rows.** 1,003,411 sales lines survive (94.01%), 17,915 cancellations go to their own table, 46,045 rows are rejected with a named reason.
- The biggest single problem is not the obvious one: **22,206 rows are the same invoice line twice with a slightly different description** (2.08% of the file), against 12,133 exact duplicates. Together that is **3.2% of the workbook** that would have inflated revenue if it had been loaded as-is.
- Zero or negative prices account for **6,019 rows**, and **5,687 rows** are not products at all - postage, samples, bank charges, manual codes.
- The clean model holds **19,645,051** in revenue over **4,730 products** and **5,853 customers**, of which **22.6% of lines have no customer id at all** and sit in a guest bucket.
- All ten checks pass, including the reconciliation of 1,067,371 rows in to 1,067,371 rows out.

**What the data does not prove.** The rules are judgement calls. A zero price could be an entry error rather than an adjustment; a negative quantity without a `C` invoice could be a return keyed wrongly. The guest bucket is not a customer - it mixes one-off buyers with trade accounts that were never recorded, so any "average revenue per customer" built on this model is wrong by construction. Revenue is quantity times price with no discount logic, because the file has none. Nothing here is a claim about the retailer's profitability, and the two sheets overlap in time in December 2010, which the model keeps as separate source sheets rather than merging silently.

**How to run it.**

```bash
pip install -r requirements.txt
python src/clean.py        # writes output/retail.db, output/DATA_QUALITY.md, output/rejected_rows.csv.gz
python src/checks.py       # re-runs the checks against the built database
```

The first run converts the 45 MB workbook to cached CSVs (a couple of minutes); later runs start from the cache. `data/` and `output/retail.db` are ignored by git. `output/DATA_QUALITY.md` is committed, so the report can be read without running anything.

**Files.** `src/clean.py` the pipeline, `src/checks.py` the checks run against the database, `src/00_inspect.py` the first look at the raw workbook, `output/DATA_QUALITY.md` the generated report, `EXPLAINER.ar.md` a short Arabic walkthrough for talking about this in an interview.

**Schema.**

```
dim_date(date_key, date, year, quarter, month, day, weekday, is_weekend)
dim_product(stock_code, description, first_sale, last_sale)
dim_customer(customer_key, customer_id, country, lines, is_guest)
fact_sales_line(invoice_id, stock_code, customer_key, date_key, quantity, unit_price, line_amount, country, source_sheet)
fact_cancellation(invoice_id, stock_code, customer_key, date_key, quantity, unit_price, line_amount, country)
dq_rule_summary(reason, rows)
```

**Arabic walkthrough:** [`EXPLAINER.ar.md`](EXPLAINER.ar.md) - the same project explained in Arabic, with the three questions an interviewer asks (what was the question, what I did, what I would do differently) and my answers to each.
