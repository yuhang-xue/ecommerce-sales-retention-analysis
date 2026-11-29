"""Independent SQL spot/full recomputations of consequential extension outputs."""
from pathlib import Path
import duckdb,numpy as np,pandas as pd
R=Path(__file__).resolve().parents[1];E=R/'data/exports/extension'
c=duckdb.connect(str(R/'data/processed/retail.duckdb'),read_only=True)
checks=[]
def check(name,value):
 checks.append({'check':name,'passed':bool(value)})
 pd.DataFrame(checks).to_csv(R/'validation/extension_independent_checks.csv',index=False)
 assert value,name
# Independent SQL fixed-window numerator/denominator; distinct next purchase date.
sql=c.execute("""WITH d AS (SELECT DISTINCT customer_id,order_ts::DATE AS day FROM order_summary
 WHERE customer_id IS NOT NULL AND order_ts<'2011-12-01'),
 f AS (SELECT customer_id,min(day) first_day FROM d GROUP BY 1),
 s AS (SELECT f.customer_id,f.first_day,min(d.day) next_day FROM f LEFT JOIN d ON f.customer_id=d.customer_id AND d.day>f.first_day GROUP BY 1,2)
 SELECT h.horizon,count(*) eligible,count(*) FILTER(WHERE next_day<=first_day+h.horizon::INTEGER) AS returning
 FROM s CROSS JOIN (VALUES (30),(60),(90)) h(horizon)
 WHERE first_day+h.horizon::INTEGER<DATE '2011-12-01' GROUP BY 1 ORDER BY 1""").fetchdf()
p=pd.read_csv(E/'fixed_window_overall.csv')
check('fixed_windows_sql_counts',np.array_equal(sql[['horizon','eligible','returning']].values,p[['horizon','eligible','returning']].values))
# Verify each exported prediction label by a separate SQL EXISTS; feature boundaries too.
for split in ['train','validation','test']:
 frame=pd.read_csv(E/f'snapshot_{split}.csv',dtype={'customer_id':str},parse_dates=['snapshot'])
 c.register('snapshot_export',frame)
 bad=c.execute("""SELECT count(*) FROM snapshot_export s WHERE s.label !=
 CASE WHEN EXISTS (SELECT 1 FROM purchase_lines p WHERE p.customer_id=s.customer_id
 AND p.invoice_ts>=s.snapshot AND p.invoice_ts<s.snapshot+INTERVAL '60 days') THEN 1 ELSE 0 END""").fetchone()[0]
 check('independent_labels_'+split,bad==0)
 recomputed=c.execute("""SELECT s.customer_id,count(DISTINCT p.order_key) orders,sum(p.line_amount) amount,
 count(DISTINCT p.stock_code) products FROM snapshot_export s JOIN purchase_lines p
 ON s.customer_id=p.customer_id AND p.invoice_ts>=s.snapshot-INTERVAL '365 days' AND p.invoice_ts<s.snapshot GROUP BY 1""").fetchdf()
 merged=frame.merge(recomputed,on='customer_id',suffixes=('_export','_sql'))
 check('independent_features_'+split,len(merged)==len(frame) and all(np.allclose(merged[k+'_export'],merged[k+'_sql']) for k in ['orders','amount','products']))
# Reconstruct net amounts directly from canonical signed quantities/prices.
net=c.execute("""SELECT month,sum(qty*unit_price) net FROM clean_lines
 WHERE NOT cross_sheet_duplicate AND NOT non_merchandise AND unit_price>0
 AND qty!=0 AND NOT(is_cancelled AND qty>=0) AND invoice_ts<'2011-12-01'
 GROUP BY 1 ORDER BY 1""").fetchdf()
b=pd.read_csv(E/'cancellation_monthly.csv')
check('independent_signed_amount',np.allclose(net.net,b.net))
# Re-evaluate Top10% with stable tie ordering, independent of metrics helper.
pred=pd.read_csv(E/'test_predictions.csv',dtype={'customer_id':str});metrics=pd.read_csv(E/'model_evaluation.csv')
for _,m in metrics[(metrics.split=='test')&(metrics.fraction==.1)].iterrows():
 top=pred.sort_values([m.model,'customer_id'],ascending=[False,True]).head(int(m.k))
 check('topk_'+m.model,top.label.sum()==m.hits and np.isclose(top.label.mean(),m.precision))
# Recompute the trailing-window cancellation offset and net amount independently.
rfm_exp=pd.read_csv(E/'rfm_customers.csv',dtype={'customer_id':str})
c.register('rfm_export',rfm_exp[['customer_id','amount','amount_net']])
bad_net=c.execute("""SELECT count(*) FROM rfm_export r
 WHERE abs(r.amount_net-(r.amount-coalesce((SELECT sum(-c.line_amount) FROM clean_lines c
 WHERE c.customer_id=r.customer_id AND c.record_type IN ('cancellation','negative_adjustment')
 AND c.invoice_ts>=DATE '2010-12-01' AND c.invoice_ts<DATE '2011-12-01'),0)))>0.005""").fetchone()[0]
check('independent_net_amount',bad_net==0)
net_exp=pd.read_csv(E/'maintenance_candidates_net.csv',dtype={'customer_id':str})
cut=rfm_exp.amount_net.quantile(.75)
expected=set(rfm_exp[(rfm_exp.amount_net>=cut)&(rfm_exp.recency>90)].customer_id)
check('independent_net_list',set(net_exp.customer_id)==expected)
print(f'{len(checks)} independent extension checks passed.')
