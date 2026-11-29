"""Read-only DuckDB extraction for the sales deep dive; refuses existing output."""
from pathlib import Path
import argparse, hashlib, json, shutil
from datetime import datetime
from zoneinfo import ZoneInfo
import duckdb

R = Path(__file__).resolve().parents[1]
p = argparse.ArgumentParser()
p.add_argument('--output', required=True)
a = p.parse_args()
out = Path(a.output).resolve()
out.mkdir(parents=True, exist_ok=False)
(out/'inputs').mkdir()
db = R/'data/processed/retail.duckdb'
def sha(path):
    with path.open('rb') as f: return hashlib.file_digest(f, 'sha256').hexdigest()
before = sha(db)
c = duckdb.connect(str(db), read_only=True)
threshold = float(c.execute("SELECT threshold FROM read_csv_auto(?) LIMIT 1", [str(R/'data/exports/sensitivity.csv')]).fetchone()[0])
queries = {
 'orders': """SELECT o.*, q.units FROM order_summary o JOIN
 (SELECT order_key,sum(qty) units FROM purchase_lines GROUP BY 1) q USING(order_key)
 WHERE o.order_ts>='2009-12-01' AND o.order_ts<'2011-12-01' ORDER BY o.order_ts,o.order_key""",
 'product_month': f"""SELECT p.month,p.stock_code,min(p.Description) description,
 CASE WHEN o.amount>{threshold} THEN 'large' ELSE 'ordinary' END tier,
 sum(p.qty) units,sum(p.line_amount) amount,count(DISTINCT p.order_key) orders,
 count(DISTINCT p.customer_id) customers,count(*) lines,
 count(DISTINCT p.Description) descriptions
 FROM purchase_lines p JOIN order_summary o USING(order_key)
 WHERE p.invoice_ts>='2009-12-01' AND p.invoice_ts<'2011-12-01'
 GROUP BY 1,2,4 ORDER BY 1,2,4""",
 'november_lines': f"""SELECT p.line_id,p.order_key,p.month,p.stock_code,p.customer_id,
 p.country_name,p.qty,p.unit_price,p.line_amount,p.Description description,o.amount order_amount
 FROM purchase_lines p JOIN order_summary o USING(order_key)
 WHERE p.month IN (DATE '2010-11-01',DATE '2011-11-01') ORDER BY p.line_id""",
 'signed_month': """SELECT month,record_type,sum(line_amount) amount,count(*) lines
 FROM clean_lines WHERE in_signed_merchandise_records AND invoice_ts>='2009-12-01'
 AND invoice_ts<'2011-12-01' GROUP BY 1,2 ORDER BY 1,2""",
 'sql_product_bridge': f"""WITH x AS (
 SELECT p.stock_code,p.month,sum(p.qty)::DOUBLE q,sum(p.line_amount)::DOUBLE r
 FROM purchase_lines p JOIN order_summary o USING(order_key)
 WHERE p.month IN (DATE '2010-11-01',DATE '2011-11-01') AND o.amount<={threshold}
 GROUP BY 1,2), b AS (SELECT * FROM x WHERE month='2010-11-01'),
 n AS (SELECT * FROM x WHERE month='2011-11-01')
 SELECT sum(CASE WHEN b.q IS NOT NULL AND n.q IS NOT NULL THEN (n.r/n.q-b.r/b.q)*(n.q+b.q)/2 ELSE 0 END) price,
 sum(CASE WHEN b.q IS NOT NULL AND n.q IS NOT NULL THEN (n.q-b.q)*(n.r/n.q+b.r/b.q)/2 ELSE 0 END) quantity,
 sum(CASE WHEN b.q IS NULL THEN n.r ELSE 0 END) entry,
 -sum(CASE WHEN n.q IS NULL THEN b.r ELSE 0 END) exit,
 sum(coalesce(n.r,0)-coalesce(b.r,0)) delta
 FROM b FULL JOIN n USING(stock_code)""",
 'thresholds': """SELECT quantile_cont(amount,0.975) q975,quantile_cont(amount,0.99) q99,
 quantile_cont(amount,0.995) q995 FROM order_summary WHERE order_ts>='2009-12-01' AND order_ts<'2011-12-01'"""
}
for name,sql in queries.items():
    target=str(out/'inputs'/f'{name}.csv').replace("'","''")
    c.execute(f"COPY ({sql}) TO '{target}' (HEADER, FORMAT CSV)")
    print(name, flush=True)
c.close()
assert sha(db)==before, 'Source DB changed'
shutil.copy2(R/'data/exports/sensitivity.csv',out/'inputs/reference_sensitivity.csv')
(out/'queries.json').write_text(json.dumps(queries,ensure_ascii=False,indent=2))
manifest=dict(created_at=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),database=str(db.relative_to(R)),database_sha256=before,
    threshold=threshold,duckdb=duckdb.__version__,source_database_unchanged=True,
    scope='Existing audited clean database; no raw workbook re-extraction',
    inputs={f.name:sha(f) for f in (out/'inputs').glob('*.csv')})
(out/'source_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
print(out)
