"""Read-only source extraction and frozen protocol for multi-pair recommendation study."""
from pathlib import Path
import argparse,json,hashlib
from datetime import datetime
from zoneinfo import ZoneInfo
import duckdb

R=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--output',required=True);a=p.parse_args()
O=Path(a.output).resolve();O.mkdir(parents=True,exist_ok=False);I=O/'inputs';I.mkdir()
db=R/'data/processed/retail.duckdb'
def sha(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
h=sha(db);c=duckdb.connect(str(db),read_only=True)
cap=float(c.execute('SELECT threshold FROM read_csv_auto(?) LIMIT 1',[str(R/'data/exports/sensitivity.csv')]).fetchone()[0])
protocol=dict(created_at=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
 research_type='Retrospective time stability and experiment planning; all history previously inspected',
 periods={'discovery':['2009-12-01','2011-07-01'],'selection':['2011-07-01','2011-10-01'],'review':['2011-10-01','2011-12-01']},
 ordinary_cap=cap,cap_note='Inherited full-history amount threshold; descriptive sensitivity, not historical decision-time proof',
 discovery={'joint_min':50,'active_joint_months_min':6,'anchor_orders_min':100,'lift_min':1.2},
 selection={'joint_min':10,'active_joint_months_min':3,'anchor_orders_min':30,'lift_min':1.2,
 'ordinary_joint_min':10,'ordinary_lift_min':1.2},
 review_usage='Describe frozen candidate results only; do not prune/rerank from review results',
 selection_rank='Greedy maximum incremental distinct identified buyers with at least one final A-without-B basket in selection period; ties: marginal anchor buyers, ordinary joint orders, joint orders, codes',
 constraints={'max_pairs':20,'one_recommendation_per_anchor':True,'no_reverse_pair_duplicate':True,'stop_when_no_incremental_opportunity_buyers':True},
 coverage_sizes=[1,5,10,20],original_pair=['22386','85099B'],
 baseline_proxy='B in earliest completed order containing any selected A, per identified user, per period; ties timestamp then order key then frozen pair priority',
 opportunity_proxy='Distinct identified buyers with any completed order containing A without B; not cart eligibility, not verified incremental demand',
 statistical_plan={'alpha':.05,'power':.8,'relative_mde':[.05,.10,.20],'traffic_share':[.1,.5,1.],
 'assumed_control_rates':[.05,.10,.20],'recruitment_days':[28,56],
 'horizon_note':'Recruitment only; add up to 24h conversion followup and 14d refund followup'},
 limits=['No cart exposure/abandonment/inventory data','No online uplift measured','Final-basket counts are not eligibility counts','Coverage windows reset per period; not indefinitely renewable new users'])
(O/'protocol.json').write_text(json.dumps(protocol,ensure_ascii=False,indent=2))
queries={
 'orders.csv':"SELECT * FROM order_summary WHERE order_ts>='2009-12-01' AND order_ts<'2011-12-01' ORDER BY order_ts,order_key",
 'baskets.csv.gz':"SELECT DISTINCT order_key,stock_code FROM purchase_lines WHERE invoice_ts>='2009-12-01' AND invoice_ts<'2011-12-01' ORDER BY order_key,stock_code",
 'products.csv':"SELECT stock_code,min(Description) description FROM purchase_lines WHERE invoice_ts<'2011-12-01' GROUP BY 1 ORDER BY 1",
 'discovery_pairs.csv':"""WITH b AS (SELECT DISTINCT p.order_key,p.stock_code,o.month FROM purchase_lines p JOIN order_summary o USING(order_key)
 WHERE o.order_ts>='2009-12-01' AND o.order_ts<'2011-07-01')
 SELECT x.stock_code a,y.stock_code b,count(*) joint,count(DISTINCT x.month) active_months
 FROM b x JOIN b y ON x.order_key=y.order_key AND x.stock_code<y.stock_code
 GROUP BY 1,2 HAVING count(*)>=50 AND count(DISTINCT x.month)>=6 ORDER BY 1,2""",
 'sql_original_pair.csv':"""WITH x AS (
 SELECT o.order_key,o.order_ts,o.customer_id,bool_or(p.stock_code='85099B') has_b
 FROM order_summary o JOIN purchase_lines p USING(order_key)
 WHERE o.order_ts>='2009-12-01' AND o.order_ts<'2011-12-01'
 GROUP BY 1,2,3 HAVING bool_or(p.stock_code='22386')),
 ranked AS(SELECT *,row_number() OVER(PARTITION BY customer_id ORDER BY order_ts,order_key) rn FROM x)
 SELECT count(*) anchor_orders,count_if(has_b) joint_orders,
 count_if(customer_id IS NOT NULL AND rn=1) users,
 count_if(customer_id IS NOT NULL AND rn=1 AND has_b) first_both FROM ranked"""
}
for name,sql in queries.items():
 target=str(I/name).replace("'","''")
 c.execute(f"COPY ({sql}) TO '{target}' (HEADER,FORMAT CSV"+(",COMPRESSION GZIP" if name.endswith('.gz') else '')+")")
 print(name,flush=True)
c.close();assert sha(db)==h
(O/'queries.json').write_text(json.dumps(queries,ensure_ascii=False,indent=2))
(O/'source_manifest.json').write_text(json.dumps(dict(database=str(db.relative_to(R)),sha256=h,unchanged=True,duckdb=duckdb.__version__,
 protocol_sha256=sha(O/'protocol.json'),inputs={p.name:sha(p) for p in I.iterdir() if not p.name.startswith('._')}),ensure_ascii=False,indent=2))
print(O)
