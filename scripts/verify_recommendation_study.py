"""Independent SQL checks of frozen package coverage against the clean source DB."""
from pathlib import Path
import argparse,csv,json,hashlib
import duckdb
p=argparse.ArgumentParser();p.add_argument('--run',required=True);a=p.parse_args()
O=Path(a.run).resolve();S=json.loads((O/'source_manifest.json').read_text());P=json.loads((O/'protocol.json').read_text())
with (O/'tables/package_coverage.csv').open() as f: expected=list(csv.DictReader(f))
db=Path(S['database']); db=db if db.is_absolute() else Path(__file__).resolve().parents[1]/db
c=duckdb.connect(str(db),read_only=True)
c.execute("CREATE TEMP TABLE pairs AS SELECT priority::INT priority,a::VARCHAR a,b::VARCHAR b FROM read_csv_auto(?)",[str(O/'tables/selected_candidates.csv')])
c.execute("CREATE TEMP TABLE review_baskets AS SELECT DISTINCT p.order_key,p.stock_code,o.customer_id,o.order_ts,o.amount FROM purchase_lines p JOIN order_summary o USING(order_key) WHERE o.order_ts>='2011-10-01' AND o.order_ts<'2011-12-01'")
checks=[]
for k in [1,5,10,20]:
 for scope in ['all','ordinary']:
  predicate=f'x.amount<={P["ordinary_cap"]}' if scope=='ordinary' else 'TRUE'
  sql=f"""WITH hits AS (
  SELECT p.priority,p.a,p.b,x.order_key,x.order_ts,x.customer_id,
   EXISTS(SELECT 1 FROM review_baskets z WHERE z.order_key=x.order_key AND z.stock_code=p.b) has_b
  FROM pairs p JOIN review_baskets x ON x.stock_code=p.a WHERE p.priority<={k} AND {predicate}),
  known AS(SELECT * FROM hits WHERE customer_id IS NOT NULL),
  first AS(SELECT *,row_number() OVER(PARTITION BY customer_id ORDER BY order_ts,order_key,priority) rn FROM known)
  SELECT (SELECT count(DISTINCT order_key) FROM hits) anchor_orders,
  count(DISTINCT customer_id) known_anchor_buyers,count(DISTINCT customer_id) FILTER(WHERE NOT has_b) opportunity_buyers,
  count(DISTINCT (customer_id,priority)) sum_pair_anchor_buyers,
  count_if(rn=1 AND has_b) first_anchor_both FROM first"""
  values=c.execute(sql).fetchone();cols=[d[0] for d in c.description]
  ref=next(r for r in expected if r['package']==f'top_{k}' and r['period']=='review' and r['scope']==scope)
  for col,value in zip(cols,values):
   ok=int(ref[col])==value;checks.append(dict(check=f'top_{k}_{scope}_{col}',passed=ok,actual=value,expected=int(ref[col])))
   assert ok,checks[-1]
c.close()
with (O/'tables/independent_sql_checks.csv').open('w') as f:
 w=csv.DictWriter(f,fieldnames=list(checks[0]));w.writeheader();w.writerows(checks)
(O/'independent_verification.json').write_text(json.dumps(dict(status='passed',checks=len(checks),source='clean database read-only SQL',coverage='All 1/5/10/20-pair review packages, full and ordinary scopes'),indent=2))
print(len(checks),'independent SQL checks passed')
