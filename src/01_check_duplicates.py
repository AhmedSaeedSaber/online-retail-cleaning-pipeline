"""Look at the duplicate business keys that survived the exact-duplicate rule."""
import sqlite3

con = sqlite3.connect("output/retail.db")
cur = con.cursor()
q = """
SELECT invoice_id, stock_code, date_key, quantity, unit_price, count(*) AS n
FROM fact_sales_line
GROUP BY 1,2,3,4,5
HAVING count(*) > 1
ORDER BY n DESC
LIMIT 5
"""
rows = cur.execute(q).fetchall()
print("sample duplicate keys:")
for r in rows:
    print(" ", r)

inv, stock, dk, qty, price, n = rows[0]
print()
print("detail for", inv, stock)
for r in cur.execute(
    "SELECT invoice_id, stock_code, date_key, quantity, unit_price, line_amount, country, source_sheet FROM fact_sales_line WHERE invoice_id=? AND stock_code=?",
    (inv, stock),
).fetchall():
    print(" ", r)

total_dup = cur.execute(
    "SELECT sum(n-1) FROM (SELECT count(*) AS n FROM fact_sales_line GROUP BY invoice_id, stock_code, date_key, quantity, unit_price HAVING count(*)>1)"
).fetchone()[0]
print("\nextra rows from duplicate keys:", total_dup)
con.close()
