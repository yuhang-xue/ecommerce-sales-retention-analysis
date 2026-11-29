"""Five-module extension. Read-only base DB; deterministic outputs and temporal controls."""
from pathlib import Path
import json, math, hashlib, platform
from datetime import datetime
from zoneinfo import ZoneInfo
import duckdb
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix, triu
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import average_precision_score, roc_auc_score
import sklearn
from analysis_utils import shapley

R=Path(__file__).resolve().parents[1]
E=R/'data/exports/extension'; E.mkdir(parents=True,exist_ok=True)
V=R/'validation'
C=duckdb.connect(str(R/'data/processed/retail.duckdb'),read_only=True)
END=pd.Timestamp('2011-12-01')
MIN_JOINT=30;MIN_SUPPORT=.002;MIN_LIFT=1.2;MAINT_RECENCY=90
checks=[]
def check(name, passed, detail=''):
    checks.append(dict(check=name,passed=bool(passed),detail=str(detail)))
    pd.DataFrame(checks).to_csv(V/'extension_checks.csv',index=False)
    if not passed: raise AssertionError(f'{name}: {detail}')
def save(name,df):
    df.to_csv(E/f'{name}.csv',index=False)
    return df
def query(name,sql): return save(name,C.execute(sql).fetchdf())
def announce(s): print(s,flush=True)

announce('1/5 Sales and concentration')
orders=C.execute("SELECT * FROM order_summary WHERE order_ts<'2011-12-01' ORDER BY order_ts,order_key").fetchdf()
known=orders[orders.customer_id.notna()].copy()
threshold=float(pd.read_csv(R/'data/exports/sensitivity.csv').iloc[0].threshold)
monthly=pd.read_csv(R/'data/exports/metric_month.csv')
monthly=monthly[monthly.complete_month].copy()
monthly['delta']=monthly.amount.diff()
save('monthly',monthly)
save('volatile_months',monthly.dropna(subset=['delta']).assign(abs_delta=lambda d:d.delta.abs()).sort_values('abs_delta',ascending=False))
weekly=query('weekly',"""SELECT date_trunc('week',order_ts)::DATE AS week, count(*) orders,
 sum(amount) amount,avg(amount) aov FROM order_summary WHERE order_ts<'2011-12-01' GROUP BY 1 ORDER BY 1""")
weekly['complete_week']=(weekly.week>=pd.Timestamp('2009-12-01'))&(weekly.week+pd.Timedelta(days=7)<=END)
save('weekly',weekly)
concentr=[]
for month,g in known.groupby('month'):
    a=g.groupby('customer_id').amount.sum().sort_values(ascending=False)
    concentr.append(dict(month=month,customers=len(a),known_amount=a.sum(),top1_share=a.iloc[0]/a.sum(),top10_share=a.head(10).sum()/a.sum(),top1pct_share=a.head(math.ceil(len(a)*.01)).sum()/a.sum(),hhi=((a/a.sum())**2).sum()))
save('customer_concentration',pd.DataFrame(concentr))
# One row per complete month: current-status metrics against the same 24-month history.
units=C.execute("SELECT month,sum(qty) units FROM purchase_lines WHERE invoice_ts<'2011-12-01' GROUP BY 1").fetchdf()
status=monthly[['month','amount','orders','customers','frequency','known_aov','identified_amount_coverage']].copy()
status['month']=pd.to_datetime(status.month);units['month']=pd.to_datetime(units.month)
status=status.merge(units,on='month')
status['units_per_order']=status.units/status.orders
status['realized_unit_value']=status.amount/status.units
cancel=C.execute("""SELECT month,-sum(CASE WHEN record_type='cancellation' THEN line_amount ELSE 0 END) cancellations,
 -sum(CASE WHEN record_type='negative_adjustment' THEN line_amount ELSE 0 END) adjustments,sum(line_amount) net
 FROM clean_lines WHERE in_signed_merchandise_records AND invoice_ts<'2011-12-01' GROUP BY 1""").fetchdf()
cancel['month']=pd.to_datetime(cancel.month);status=status.merge(cancel,on='month')
status['offset_ratio']=(status.cancellations+status.adjustments)/status.amount
large=C.execute("""SELECT month,sum(amount) FILTER(WHERE amount>?) large_amount,
 count(*) FILTER(WHERE amount>?) large_orders FROM order_summary WHERE order_ts<'2011-12-01' GROUP BY 1""",[threshold,threshold]).fetchdf()
large['month']=pd.to_datetime(large.month);status=status.merge(large,on='month')
status['large_order_share']=status.large_amount/status.amount
cc=pd.DataFrame(concentr);cc['month']=pd.to_datetime(cc.month)
status=status.merge(cc[['month','top10_share','top1pct_share','hhi']],on='month')
status=save('operating_status',status.sort_values('month'))
check('operating_status_months',len(status)==len(monthly))
check('operating_status_amount_closure',np.isclose(status.amount.sum(),monthly.amount.sum()))
check('operating_status_rate_bounds',((status.offset_ratio.between(0,1))&(status.large_order_share.between(0,1))&(status.top10_share.between(0,1))&(status.identified_amount_coverage.between(0,1))).all())
customer_change=known[known.month.isin(pd.to_datetime(['2010-11-01','2011-11-01']))].pivot_table(index='customer_id',columns='month',values='amount',aggfunc='sum',fill_value=0)
customer_change.columns=['base_amount','current_amount'];customer_change['contribution']=customer_change.current_amount-customer_change.base_amount
save('customer_contribution',customer_change.reset_index().sort_values('contribution'))
check('customer_contribution_closes',np.isclose(customer_change.contribution.sum(),-19708.64,atol=1e-6))
groups=pd.read_csv(R/'data/exports/group_contributions.csv')
for dimension,g in groups.groupby('dimension'): check('contribution_'+dimension,np.isclose(g.contribution.sum(),22065.41,atol=1e-6))

announce('2/5 Fixed windows and RFM')
days=known.assign(day=known.order_ts.dt.normalize())[['customer_id','day']].drop_duplicates().sort_values(['customer_id','day'])
first_two=days.groupby('customer_id').day.agg(list)
customer_windows=pd.DataFrame([dict(customer_id=k,first_day=v[0],second_day=v[1] if len(v)>1 else pd.NaT) for k,v in first_two.items()])
customer_windows['cohort']=customer_windows.first_day.dt.strftime('%Y-%m')
window_rows=[]
for horizon in [30,60,90]:
    eligible=customer_windows.first_day+pd.to_timedelta(horizon,unit='D')<END
    returned=customer_windows.second_day.notna()&(customer_windows.second_day<=customer_windows.first_day+pd.to_timedelta(horizon,unit='D'))
    customer_windows[f'eligible_{horizon}']=eligible
    customer_windows[f'returned_{horizon}']=returned.where(eligible)
    for cohort,g in customer_windows[eligible].groupby('cohort'):
        n=len(g); k=int(g[f'returned_{horizon}'].sum());p=k/n;z=1.96
        center=(p+z*z/(2*n))/(1+z*z/n);half=z*np.sqrt(p*(1-p)/n+z*z/(4*n*n))/(1+z*z/n)
        window_rows.append(dict(cohort=cohort,horizon=horizon,eligible=n,returning=k,rate=p,ci_low=center-half,ci_high=center+half))
    check(f'window_{horizon}_mature',(customer_windows.loc[eligible,'first_day']+pd.to_timedelta(horizon,unit='D')<END).all())
    check(f'window_{horizon}_missing',customer_windows.loc[~eligible,f'returned_{horizon}'].isna().all())
common=customer_windows[customer_windows.eligible_90].copy()
save('fixed_window_common90',pd.DataFrame([dict(horizon=h,eligible=len(common),returning=int(common[f'returned_{h}'].sum()),rate=float(common[f'returned_{h}'].mean())) for h in [30,60,90]]))
save('customer_windows',customer_windows);windows=save('fixed_window_cohorts',pd.DataFrame(window_rows))
overall=save('fixed_window_overall',windows.groupby('horizon')[['eligible','returning']].sum().assign(rate=lambda d:d.returning/d.eligible).reset_index())
check('window_bounds',(windows.returning<=windows.eligible).all())
# Final historical maintenance snapshot: trailing 365 days, active customers only.
def snapshot(date,with_label=True,with_cancellation=False):
    t=pd.Timestamp(date); start=t-pd.Timedelta(days=365)
    h=known[(known.order_ts>=start)&(known.order_ts<t)].copy()
    f=h.groupby('customer_id').agg(orders=('order_key','size'),amount=('amount','sum'),aov=('amount','mean'),last=('order_ts','max'),first=('order_ts','min'),active_days=('order_ts',lambda x:x.dt.normalize().nunique()))
    f['recency']=(t-f['last']).dt.total_seconds()/86400
    f['tenure']=(t-f['first']).dt.total_seconds()/86400
    f['orders_30']=h[h.order_ts>=t-pd.Timedelta(days=30)].groupby('customer_id').size()
    f['orders_90']=h[h.order_ts>=t-pd.Timedelta(days=90)].groupby('customer_id').size()
    f['amount_90']=h[h.order_ts>=t-pd.Timedelta(days=90)].groupby('customer_id').amount.sum()
    products=C.execute("SELECT customer_id,count(DISTINCT stock_code) products FROM purchase_lines WHERE customer_id IS NOT NULL AND invoice_ts>=? AND invoice_ts<? GROUP BY 1",[start,t]).fetchdf().set_index('customer_id')
    f=f.join(products).fillna(0)
    if with_cancellation:
        # Positive absolute offset recorded in the same trailing window; attribution is by
        # cancellation date, not by the original purchase date.
        canc=C.execute("""SELECT customer_id,sum(-line_amount) AS cancelled_amount
         FROM clean_lines WHERE record_type IN ('cancellation','negative_adjustment')
         AND customer_id IS NOT NULL AND invoice_ts>=? AND invoice_ts<? GROUP BY 1""",[start,t]).fetchdf().set_index('customer_id')
        f=f.join(canc).fillna({'cancelled_amount':0})
        f['amount_net']=f['amount']-f['cancelled_amount']
    f['mean_gap']=f['tenure'].sub(f.recency).div((f.active_days-1).replace(0,np.nan)).fillna(365)
    f['snapshot']=t
    if with_label:
        label_end=t+pd.Timedelta(days=60)
        check('label_mature_'+date,label_end<=END)
        future=set(known.loc[(known.order_ts>=t)&(known.order_ts<label_end),'customer_id'])
        f['label']=f.index.isin(future).astype(int)
    check('features_before_'+date,(f['last']<t).all() and (f['first']>=start).all())
    return f.reset_index()
rfm=snapshot('2011-12-01',False,with_cancellation=True)
for source,target,asc in [('recency','R',False),('orders','F',True),('amount','M',True)]:
    rfm[target]=np.ceil(rfm[source].rank(method='average',pct=True,ascending=asc)*5).clip(1,5).astype(int)
rfm['rfm_score']=rfm[['R','F','M']].sum(axis=1)
amount_cut=rfm.amount.quantile(.75)
rfm['maintenance_candidate']=(rfm.amount>=amount_cut)&(rfm.recency>MAINT_RECENCY)
net_cut=rfm.amount_net.quantile(.75)
rfm['maintenance_candidate_net']=(rfm.amount_net>=net_cut)&(rfm.recency>MAINT_RECENCY)
rfm['frequency_group']=np.where(rfm.orders>=rfm.orders.median(),'high_frequency','low_frequency')
rfm['aov_group']=np.where(rfm.aov>=rfm.aov.median(),'high_aov','low_aov')
check('maintenance_net_identity',np.allclose(rfm.amount_net,rfm.amount-rfm.cancelled_amount))
check('maintenance_cancelled_nonnegative',(rfm.cancelled_amount>=0).all())
save('rfm_customers',rfm)
save('maintenance_candidates',rfm[rfm.maintenance_candidate].sort_values(['amount','recency'],ascending=False))
net_candidates=save('maintenance_candidates_net',rfm[rfm.maintenance_candidate_net].sort_values(['amount_net','recency'],ascending=False))
save('frequency_aov_segments',rfm.groupby(['frequency_group','aov_group']).agg(customers=('customer_id','size'),amount=('amount','sum'),orders=('orders','sum'),median_recency=('recency','median')).reset_index())

announce('3/5 Product structure and basket rules')
products=query('product_profile',"""SELECT stock_code,arg_max(Description,invoice_ts) description,sum(line_amount) amount,
 sum(qty) units,count(DISTINCT order_key) orders,count(DISTINCT month) active_months,
 min(invoice_ts)::DATE first_seen,max(invoice_ts)::DATE last_seen
 FROM purchase_lines WHERE invoice_ts<'2011-12-01' GROUP BY 1 ORDER BY amount DESC""")
products['amount_share']=products.amount/products.amount.sum();products['units_per_order']=products.units/products.orders
save('product_profile',products)
pm=query('product_month',"""SELECT month,stock_code,sum(line_amount) amount,sum(qty) units,count(DISTINCT order_key) orders
 FROM purchase_lines WHERE invoice_ts<'2011-12-01' GROUP BY 1,2 ORDER BY 1,2""")
base=pm[pm.month==pd.Timestamp('2010-11-01')].set_index('stock_code')
cur=pm[pm.month==pd.Timestamp('2011-11-01')].set_index('stock_code')
structure=[]
for code in sorted(set(base.index)|set(cur.index)):
    b=base.loc[code] if code in base.index else None;n=cur.loc[code] if code in cur.index else None
    if b is not None and n is not None:
        parts=shapley([b.orders,b.units/b.orders],[n.orders,n.units/n.orders])
        structure.append(dict(stock_code=code,status='both_periods',base_units=b.units,current_units=n.units,base_orders=b.orders,current_orders=n.orders,order_effect=parts[0],units_per_order_effect=parts[1],entry_exit_effect=0))
    else:
        bv=0 if b is None else b.units;nv=0 if n is None else n.units
        structure.append(dict(stock_code=code,status='current_only' if b is None else 'base_only',base_units=bv,current_units=nv,base_orders=0 if b is None else b.orders,current_orders=0 if n is None else n.orders,order_effect=0,units_per_order_effect=0,entry_exit_effect=nv-bv))
structure=save('product_units_decomposition',pd.DataFrame(structure))
check('product_units_decomposition',np.allclose(structure[['order_effect','units_per_order_effect','entry_exit_effect']].sum(axis=1),structure.current_units-structure.base_units,atol=1e-7))
# Unit-price vs quantity/assortment accounting for common SKUs, with entry/exit explicit.
price_mix=[]
for code in sorted(set(base.index)|set(cur.index)):
    b=base.loc[code] if code in base.index else None;n=cur.loc[code] if code in cur.index else None
    if b is not None and n is not None:
        parts=shapley([b.units,b.amount/b.units],[n.units,n.amount/n.units])
        price_mix.append(dict(stock_code=code,quantity_effect=parts[0],unit_value_effect=parts[1],entry_exit_effect=0,delta=n.amount-b.amount))
    else:
        delta=(0 if n is None else n.amount)-(0 if b is None else b.amount)
        price_mix.append(dict(stock_code=code,quantity_effect=0,unit_value_effect=0,entry_exit_effect=delta,delta=delta))
price_mix=save('product_price_quantity',pd.DataFrame(price_mix))
check('price_quantity_closes',np.allclose(price_mix.iloc[:,1:4].sum(axis=1),price_mix.delta))
baskets=C.execute("SELECT DISTINCT p.order_key,p.stock_code FROM purchase_lines p WHERE invoice_ts<'2011-12-01'").fetchdf()
def association(frame,label):
    n=frame.order_key.nunique();counts=frame.stock_code.value_counts(); codes=sorted(counts[counts>=MIN_JOINT].index)
    order_ids=pd.Index(sorted(frame.order_key.unique())); selected=frame[frame.stock_code.isin(codes)]
    mat=csr_matrix((np.ones(len(selected),dtype=np.int64),(order_ids.get_indexer(selected.order_key),pd.Index(codes).get_indexer(selected.stock_code))),shape=(n,len(codes)))
    co=triu(mat.T@mat,k=1).tocoo(); keep=(co.data>=MIN_JOINT)&(co.data/n>=MIN_SUPPORT)
    a=np.array(codes)[co.row[keep]];b=np.array(codes)[co.col[keep]];joint=co.data[keep]
    ca=counts.loc[a].to_numpy();cb=counts.loc[b].to_numpy()
    out=pd.DataFrame(dict(a=a,b=b,joint_orders=joint,a_orders=ca,b_orders=cb,baskets=n,support=joint/n,confidence_a_b=joint/ca,confidence_b_a=joint/cb,lift=joint*n/(ca*cb)))
    out=out[out.lift>=MIN_LIFT].sort_values(['lift','joint_orders','a','b'],ascending=[False,False,True,True])
    check('association_bounds_'+label,((out.joint_orders<=out.a_orders)&(out.joint_orders<=out.b_orders)&(out.support<=1)).all())
    return save('association_'+label,out)
allrules=association(baskets,'all')
ordinary_keys=set(orders.loc[orders.amount<=threshold,'order_key'])
ordinaryrules=association(baskets[baskets.order_key.isin(ordinary_keys)],'ordinary')
sensitivity=allrules.head(30).merge(ordinaryrules[['a','b','joint_orders','lift']],on=['a','b'],how='left',suffixes=('_all','_ordinary'))
sensitivity['passes_ordinary_threshold']=sensitivity.lift_ordinary.notna()
save('association_sensitivity',sensitivity)
# Independent direct set count for published candidate.
if len(allrules):
    top=allrules.iloc[0];aa=set(baskets.loc[baskets.stock_code==top.a,'order_key']);bb=set(baskets.loc[baskets.stock_code==top.b,'order_key'])
    check('top_pair_direct_count',len(aa&bb)==top.joint_orders)
rank=C.execute("""SELECT p.stock_code,sum(p.line_amount) ordinary_amount FROM purchase_lines p JOIN order_summary o USING(order_key)
 WHERE p.invoice_ts<'2011-12-01' AND o.amount<=? GROUP BY 1""",[threshold]).fetchdf()
rank=products[['stock_code','amount']].merge(rank,on='stock_code',how='left').fillna(0)
rank['rank_all']=rank.amount.rank(method='min',ascending=False);rank['rank_ordinary']=rank.ordinary_amount.rank(method='min',ascending=False)
save('product_rank_sensitivity',rank.sort_values('rank_all'))

announce('4/5 Cancellation accounting')
bridge=query('cancellation_monthly',"""SELECT month,
 sum(CASE WHEN record_type='positive_purchase' THEN line_amount ELSE 0 END) positive,
 -sum(CASE WHEN record_type='cancellation' THEN line_amount ELSE 0 END) cancellations,
 -sum(CASE WHEN record_type='negative_adjustment' THEN line_amount ELSE 0 END) adjustments,
 sum(line_amount) net FROM clean_lines WHERE in_signed_merchandise_records AND invoice_ts<'2011-12-01' GROUP BY 1 ORDER BY 1""")
bridge['offset_ratio']=(bridge.cancellations+bridge.adjustments)/bridge.positive
bridge['net_change']=bridge.net.diff();bridge['positive_change']=bridge.positive.diff();bridge['offset_change']=(bridge.cancellations+bridge.adjustments).diff()
save('cancellation_monthly',bridge)
check('signed_bridge',np.allclose(bridge.positive-bridge.cancellations-bridge.adjustments,bridge.net))
check('monthly_positive_reconciles',np.allclose(bridge.positive,monthly.amount))
for dim in ['stock_code','customer_id','country_name']:
    q=f"""SELECT coalesce({dim},'Unknown') dimension_value,
 sum(CASE WHEN record_type='positive_purchase' THEN line_amount ELSE 0 END) positive,
 -sum(CASE WHEN record_type IN ('cancellation','negative_adjustment') THEN line_amount ELSE 0 END) offsets,
 count(*) FILTER(WHERE record_type IN ('cancellation','negative_adjustment')) offset_lines
 FROM clean_lines WHERE in_signed_merchandise_records AND invoice_ts<'2011-12-01' GROUP BY 1 ORDER BY offsets DESC"""
    d=query('cancellation_'+dim,q); d['offset_ratio']=d.offsets/d.positive.replace(0,np.nan);d['offset_share']=d.offsets/d.offsets.sum();save('cancellation_'+dim,d)
    check('offset_dimension_'+dim,np.isclose(d.offsets.sum(),(bridge.cancellations+bridge.adjustments).sum()))
large=query('cancellation_invoices',"""SELECT invoice_no,min(invoice_ts) invoice_ts,min(customer_id) customer_id,min(country_name) country,
 -sum(line_amount) offsets FROM clean_lines WHERE record_type IN ('cancellation','negative_adjustment') AND invoice_ts<'2011-12-01'
 GROUP BY 1 ORDER BY offsets DESC""")
match=query('cancellation_match_summary',"""SELECT CASE WHEN customer_id IS NULL THEN 'unknown_customer'
 WHEN candidate_lines=0 THEN 'no_candidate' WHEN candidate_lines=1 THEN 'one_candidate_line' ELSE 'multiple_candidate_lines' END category,
 count(*) lines,-sum(line_amount) offsets FROM cancellation_candidates WHERE invoice_ts<'2011-12-01' GROUP BY 1""")
check('matching_covers_cancel',np.isclose(match.offsets.sum(),bridge.cancellations.sum()))
query('record_types',"SELECT record_type,count(*) lines,sum(line_amount) signed_amount FROM clean_lines WHERE invoice_ts<'2011-12-01' GROUP BY 1")

announce('5/5 Temporal prediction')
features=['orders','amount','aov','active_days','recency','tenure','orders_30','orders_90','amount_90','products','mean_gap']
train=snapshot('2010-12-01'); valid=snapshot('2011-04-01'); test=snapshot('2011-08-01')
check('train_labels_before_validation',pd.Timestamp('2010-12-01')+pd.Timedelta(days=60)<=pd.Timestamp('2011-04-01'))
check('validation_labels_before_test',pd.Timestamp('2011-04-01')+pd.Timedelta(days=60)<=pd.Timestamp('2011-08-01'))
# Historical segments use only validation snapshot features; outcomes occur later.
segment=valid.copy()
segment['recency_band']=pd.cut(segment.recency,[0,30,90,180,366],right=False,labels=['0-29','30-89','90-179','180-365'])
segment['value_band']=np.where(segment.amount>=segment.amount.quantile(.75),'top_quartile','other')
save('segment_future_repurchase',segment.groupby(['recency_band','value_band'],observed=True).agg(customers=('customer_id','size'),returning=('label','sum'),rate=('label','mean')).reset_index())
for name,frame in [('train',train),('validation',valid),('test',test)]: save('snapshot_'+name,frame)
def baseline(frame,name):
    if name=='recency':return -frame.recency.to_numpy()
    return (frame.recency.rank(pct=True,ascending=False)+frame.orders.rank(pct=True)+frame.amount.rank(pct=True)).to_numpy()
def metrics(frame,score,model,split):
    y=frame.label.to_numpy();ranking=np.lexsort((frame.customer_id.astype(str).to_numpy(),-np.asarray(score)));n=len(y);prev=y.mean()
    rows=[]
    for frac in [.05,.10,.20]:
        k=math.ceil(n*frac);hits=int(y[ranking[:k]].sum())
        rows.append(dict(split=split,model=model,n=n,positives=int(y.sum()),prevalence=prev,average_precision=average_precision_score(y,score),roc_auc=roc_auc_score(y,score),fraction=frac,k=k,hits=hits,precision=hits/k,recall=hits/y.sum(),lift=(hits/k)/prev))
    return rows
models={'logistic':make_pipeline(StandardScaler(),LogisticRegression(max_iter=2000,C=1,random_state=42)),
        'hist_gradient_boosting':HistGradientBoostingClassifier(max_iter=150,max_leaf_nodes=15,l2_regularization=5,learning_rate=.06,random_state=42)}
results=[]
for name in ['recency','rfm']:
    results+=metrics(valid,baseline(valid,name),name,'validation')
for name,model in models.items():
    model.fit(train[features],train.label)
    results+=metrics(valid,model.predict_proba(valid[features])[:,1],name,'validation')
vm=pd.DataFrame(results); winner=vm[vm.fraction==.1].sort_values(['average_precision','model'],ascending=[False,True]).iloc[0].model
# Freeze choice before reading held-out outcome metrics; refit learned models on train+validation.
fit=pd.concat([train,valid],ignore_index=True)
test_scores={}
for name in ['recency','rfm']:
    test_scores[name]=baseline(test,name)
for name,model in models.items():
    model.fit(fit[features],fit.label);test_scores[name]=model.predict_proba(test[features])[:,1]
for name,score in test_scores.items(): results+=metrics(test,score,name,'test')
evaluation=save('model_evaluation',pd.DataFrame(results))
check('model_metrics_finite',np.isfinite(evaluation[['average_precision','roc_auc','precision','recall','lift']]).all().all())
pred=test[['customer_id','snapshot','label']].copy()
for name,score in test_scores.items(): pred[name]=score
save('test_predictions',pred)
# Paired customer bootstrap quantifies uncertainty for the preselected model vs RFM.
rng=np.random.default_rng(42);boot=[];y=test.label.to_numpy()
for _ in range(300):
    ix=rng.integers(0,len(test),len(test))
    boot.append(average_precision_score(y[ix],test_scores[winner][ix])-average_precision_score(y[ix],test_scores['rfm'][ix]))
save('model_paired_bootstrap',pd.DataFrame([dict(comparison=winner+' minus rfm',metric='average_precision',replicates=300,delta=average_precision_score(y,test_scores[winner])-average_precision_score(y,test_scores['rfm']),ci_low=np.quantile(boot,.025),ci_high=np.quantile(boot,.975))]))
# Final historical candidate scores use all matured labels; test evaluation above remains untouched.
if winner in models:
    finalfit=pd.concat([train,valid,test],ignore_index=True);model=models[winner];model.fit(finalfit[features],finalfit.label)
    final_score=model.predict_proba(rfm[features])[:,1]
else:final_score=baseline(rfm,winner)
ranked=rfm[['customer_id','snapshot','recency','orders','amount']].copy();ranked['score']=final_score
ranked=ranked.sort_values(['score','customer_id'],ascending=[False,True]);ranked['rank']=np.arange(1,len(ranked)+1)
ranked['top10pct']=ranked['rank']<=math.ceil(len(ranked)*.1)
save('future_repurchase_candidates',ranked)
summary=dict(generated_at=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),analysis_end_exclusive=str(END.date()),
 threshold=threshold,maintenance_amount_q75=float(amount_cut),maintenance_amount_net_q75=float(net_cut),
 maintenance_candidates_net=int(len(net_candidates)),maintenance_recency_days=MAINT_RECENCY,association_min_joint=MIN_JOINT,association_min_support=MIN_SUPPORT,association_min_lift=MIN_LIFT,
 frequency_median=float(rfm.orders.median()),aov_median=float(rfm.aov.median()),
 selected_model=winner,selection_metric='validation average precision; final test not used for selection',
 feature_columns=features,feature_window_days=365,label_days=60,
 split_dates={'train':'2010-12-01','validation':'2011-04-01','test':'2011-08-01','historical_scoring':'2011-12-01'},
 customers_can_repeat_across_time=True,models_parameters={k:str(m) for k,m in models.items()},
 checks_passed=len(checks),python=platform.python_version(),sklearn=sklearn.__version__)
(E/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
check('historical_scoring_labels_mature',pd.Timestamp('2011-08-01')+pd.Timedelta(days=60)<=END)
summary['checks_passed']=len(checks);(E/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)
