"""Frozen multi-pair selection, deduplicated historical coverage and sample planning."""
from pathlib import Path
import argparse,json,hashlib,math
from statistics import NormalDist
from functools import lru_cache
import pandas as pd
import numpy as np

p=argparse.ArgumentParser();p.add_argument('--run',required=True);a=p.parse_args()
O=Path(a.run).resolve();I=O/'inputs';T=O/'tables';T.mkdir(exist_ok=True)
P=json.loads((O/'protocol.json').read_text());manifest=json.loads((O/'source_manifest.json').read_text());checks=[]
def check(name,ok,detail=''):
 checks.append(dict(check=name,passed=bool(ok),detail=str(detail)))
 if not ok:raise AssertionError((name,detail))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
check('protocol_hash',sha(O/'protocol.json')==manifest['protocol_sha256'])
for name,h in manifest['inputs'].items():check('input_'+name,sha(I/name)==h)
def save(name,df):df.to_csv(T/f'{name}.csv',index=False);return df
orders=pd.read_csv(I/'orders.csv',dtype={'order_key':str,'customer_id':str}).fillna({'customer_id':''})
orders=orders.sort_values(['order_ts','order_key']).reset_index(drop=True)
orders['month']=orders.order_ts.str[:7]
check('order_unique',orders.order_key.is_unique)
keymap=dict(zip(orders.order_key,orders.index));cust=orders.customer_id.to_numpy();months=orders.month.to_numpy()
dates=orders.order_ts.str[:10].to_numpy();amount=orders.amount.to_numpy()
baskets=pd.read_csv(I/'baskets.csv.gz',dtype=str)
check('basket_unique',not baskets.duplicated().any())
baskets['ix']=baskets.order_key.map(keymap)
check('basket_orders_mapped',baskets.ix.notna().all())
sets={str(k):set(g.ix) for k,g in baskets.groupby('stock_code',sort=False)}
descriptions=pd.read_csv(I/'products.csv',dtype=str).set_index('stock_code').description.to_dict()
del baskets
periods={name:set(np.flatnonzero((dates>=start)&(dates<end))) for name,(start,end) in P['periods'].items()}
periods['full']=set(range(len(orders)))
ordinary=set(np.flatnonzero(amount<=P['ordinary_cap']))
check('periods_disjoint',not(periods['discovery']&periods['selection'] or periods['selection']&periods['review'] or periods['discovery']&periods['review']))
check('periods_cover_all',set.union(*(periods[k] for k in P['periods']))==periods['full'])
@lru_cache(None)
def sku(code,period,trim=False):return sets.get(code,set())&periods[period]&(ordinary if trim else periods['full'])
def metrics(a,b,period,trim=False):
 aa=sku(a,period,trim);bb=sku(b,period,trim);joint=aa&bb;n=len(periods[period]&ordinary) if trim else len(periods[period])
 return dict(anchor_orders=len(aa),target_orders=len(bb),joint_orders=len(joint),baskets=n,
   confidence=len(joint)/len(aa) if aa else np.nan,lift=len(joint)*n/(len(aa)*len(bb)) if aa and bb else np.nan,
   active_months=len(set(months[list(joint)])) if joint else 0)
def users(indices):return {cust[i] for i in indices if cust[i]}
raw=pd.read_csv(I/'discovery_pairs.csv',dtype={'a':str,'b':str})
candidate_rows=[];eligible=[];opp={};anchors={}
d=P['discovery'];s=P['selection']
for i,r in enumerate(raw.itertuples(index=False)):
 for ac,bc in [(r.a,r.b),(r.b,r.a)]:
  dm=metrics(ac,bc,'discovery')
  reasons=[]
  if dm['anchor_orders']<d['anchor_orders_min']:reasons.append('discovery_anchor_support')
  if not dm['lift']>=d['lift_min']:reasons.append('discovery_lift')
  if reasons:
   candidate_rows.append(dict(a=ac,b=bc,eligible=False,reasons=';'.join(reasons),discovery_joint=dm['joint_orders'],discovery_lift=dm['lift']));continue
  sm=metrics(ac,bc,'selection');om=metrics(ac,bc,'selection',True)
  if sm['anchor_orders']<s['anchor_orders_min']:reasons.append('selection_anchor_support')
  if sm['joint_orders']<s['joint_min']:reasons.append('selection_joint_support')
  if sm['active_months']<s['active_joint_months_min']:reasons.append('selection_month_stability')
  if not sm['lift']>=s['lift_min']:reasons.append('selection_lift')
  if om['joint_orders']<s['ordinary_joint_min']:reasons.append('ordinary_joint_support')
  if not om['lift']>=s['ordinary_lift_min']:reasons.append('ordinary_lift')
  row=dict(a=ac,b=bc,eligible=not reasons,reasons=';'.join(reasons),
    discovery_joint=dm['joint_orders'],discovery_lift=dm['lift'],discovery_active_months=dm['active_months'],
    selection_joint=sm['joint_orders'],selection_lift=sm['lift'],selection_confidence=sm['confidence'],
    selection_anchor_orders=sm['anchor_orders'],selection_active_months=sm['active_months'],
    ordinary_joint=om['joint_orders'],ordinary_lift=om['lift'])
  candidate_rows.append(row)
  if not reasons:
   pair=(ac,bc);opp[pair]=users(sku(ac,'selection')-sku(bc,'selection'));anchors[pair]=users(sku(ac,'selection'))
   row['selection_opportunity_buyers']=len(opp[pair]);row['selection_anchor_buyers']=len(anchors[pair]);eligible.append(row)
 if (i+1)%10000==0:print('candidate pairs checked',i+1,flush=True)
save('candidate_audit',pd.DataFrame(candidate_rows))
save('eligible_candidates',pd.DataFrame(eligible))
selected=[];used_a=set();used_unordered=set();seen_opp=set();seen_anchor=set()
remaining=eligible.copy()
for rank in range(1,P['constraints']['max_pairs']+1):
 choices=[r for r in remaining if r['a'] not in used_a and tuple(sorted((r['a'],r['b']))) not in used_unordered]
 if not choices:break
 choices.sort(key=lambda r:(-len(opp[(r['a'],r['b'])]-seen_opp),-len(anchors[(r['a'],r['b'])]-seen_anchor),-r['ordinary_joint'],-r['selection_joint'],r['a'],r['b']))
 win=choices[0];pair=(win['a'],win['b']);gain=len(opp[pair]-seen_opp)
 if gain==0:break
 win=dict(win,priority=rank,incremental_opportunity_buyers=gain,incremental_anchor_buyers=len(anchors[pair]-seen_anchor),
   anchor_description=descriptions.get(pair[0],''),target_description=descriptions.get(pair[1],''),semantic_review='Pending product/stock/complementarity review')
 selected.append(win);seen_opp|=opp[pair];seen_anchor|=anchors[pair];used_a.add(pair[0]);used_unordered.add(tuple(sorted(pair)))
 # Candidate membership and priorities below are fixed before any review-period metrics.
frozen=dict(selection_source='2011-07 through 2011-09 only',protocol_sha256=sha(O/'protocol.json'),selected=selected)
(O/'frozen_candidates.json').write_text(json.dumps(frozen,ensure_ascii=False,indent=2))
save('selected_candidates',pd.DataFrame(selected))
check('no_reused_anchor',len(selected)==len(used_a));check('no_reverse_duplicate',len(selected)==len(used_unordered))
check('priority_gains_reconcile',sum(r['incremental_opportunity_buyers'] for r in selected)==len(seen_opp))
print('eligible directed',len(eligible),'selected',len(selected),flush=True)

# Review outcomes never change candidate eligibility or order.
pair_eval=[];monthly=[]
for r in selected:
 for period in ['discovery','selection','review']:
  for trim in [False,True]:pair_eval.append(dict(priority=r['priority'],a=r['a'],b=r['b'],period=period,scope='ordinary' if trim else 'all',**metrics(r['a'],r['b'],period,trim)))
 for mo in sorted(set(months)):
  ix={i for i in sets[r['a']] if months[i]==mo};jx={i for i in sets[r['b']] if months[i]==mo};n=int((months==mo).sum())
  monthly.append(dict(priority=r['priority'],a=r['a'],b=r['b'],month=mo,anchor_orders=len(ix),joint_orders=len(ix&jx),
      confidence=len(ix&jx)/len(ix) if ix else np.nan,lift=len(ix&jx)*n/(len(ix)*len(jx)) if ix and jx else np.nan))
save('pair_temporal_review',pd.DataFrame(pair_eval));save('pair_monthly',pd.DataFrame(monthly))

packages={'original_pair':[tuple(P['original_pair'])]}
for k in P['coverage_sizes']:
 if k<=len(selected):packages[f'top_{k}']=[(r['a'],r['b']) for r in selected[:k]]
coverage=[];assignments=[]
def coverage_calc(name,pairs,period,trim):
 domain=periods[period]&(ordinary if trim else periods['full']);anchor_union=set();opportunity=set();pairbuyer_sum=0;opps_sum=0
 for ac,bc in pairs:
  aa=sets[ac]&domain;bb=sets[bc]&domain;anchor_union|=aa
  ab=users(aa);ob=users(aa-bb);pairbuyer_sum+=len(ab);opps_sum+=len(ob);opportunity|=ob
 assigned={}
 for ix in sorted(anchor_union):
  u=cust[ix]
  if not u or u in assigned:continue
  possible=[int(ix in sets[bc]) for ac,bc in pairs if ix in sets[ac]]
  for rank,(ac,bc) in enumerate(pairs,1):
   if ix in sets[ac]:
    assigned[u]=dict(package=name,period=period,scope='ordinary' if trim else 'all',customer_id=u,
     order_key=orders.iloc[ix].order_key,order_ts=orders.iloc[ix].order_ts,priority=rank,a=ac,b=bc,has_b=int(ix in sets[bc]),
     possible_anchor_count=len(possible),any_possible_pair_both=max(possible),all_possible_pairs_both=min(possible));break
 userset=set(assigned);prior=set()
 if period!='full':
  start=P['periods'][period][0]
  for ac,_ in pairs:prior|=users({ix for ix in sets[ac] if dates[ix]<start})
 n=len(assigned);both=sum(v['has_b'] for v in assigned.values())
 start,end=P['periods'][period] if period!='full' else ['2009-12-01','2011-12-01']
 days=(pd.Timestamp(end)-pd.Timestamp(start)).days
 check('coverage_'+name+period+str(trim),len(opportunity)<=n<=pairbuyer_sum and both<=n)
 row=dict(package=name,pairs=len(pairs),period=period,scope='ordinary' if trim else 'all',days=days,
  anchor_orders=len(anchor_union),known_anchor_buyers=n,sum_pair_anchor_buyers=pairbuyer_sum,
  repeated_pair_memberships=pairbuyer_sum-n,opportunity_buyers=len(opportunity),sum_pair_opportunity_buyers=opps_sum,
  first_anchor_both=both,first_anchor_copurchase_proxy=both/n if n else np.nan,
  ambiguous_first_anchor_users=sum(v['possible_anchor_count']>1 for v in assigned.values()),
  first_anchor_min_possible_both=sum(v['all_possible_pairs_both'] for v in assigned.values()),
  first_anchor_max_possible_both=sum(v['any_possible_pair_both'] for v in assigned.values()),
  first_anchor_without_b=n-both,historical_anchor_buyers_per_day=n/days,
  buyers_not_observed_with_anchor_before_period=len(userset-prior) if period!='full' else n,
  unknown_anchor_orders=sum(not cust[ix] for ix in anchor_union),all_site_known_buyers=len(users(domain)))
 return row,list(assigned.values())
for name,pairs in packages.items():
 for period in ['selection','review','full']:
  for trim in [False,True]:
   row,ass=coverage_calc(name,pairs,period,trim);coverage.append(row);assignments.extend(ass)
save('package_coverage',pd.DataFrame(coverage));save('first_anchor_assignments',pd.DataFrame(assignments))
orig=next(r for r in coverage if r['package']=='original_pair' and r['period']=='full' and r['scope']=='all')
ind=pd.read_csv(I/'sql_original_pair.csv').iloc[0]
for field,sqlfield in [('anchor_orders','anchor_orders'),('known_anchor_buyers','users'),('first_anchor_both','first_both')]:check('original_SQL_'+field,orig[field]==ind[sqlfield])
check('original_joint_SQL',len(sets['22386']&sets['85099B'])==ind.joint_orders)
for period in ['selection','review','full']:
 for scope in ['all','ordinary']:
  v=[r for r in coverage if r['package'].startswith('top_') and r['period']==period and r['scope']==scope]
  check('nested_coverage_'+period+scope,all(v[i]['known_anchor_buyers']<=v[i+1]['known_anchor_buyers'] and v[i]['opportunity_buyers']<=v[i+1]['opportunity_buyers'] for i in range(len(v)-1)))

def sample_size(p0,mde):
 p1=p0*(1+mde)
 if not 0<p0<p1<1:raise ValueError('Invalid probability range')
 pooled=(p0+p1)/2;za=NormalDist().inv_cdf(.975);zp=NormalDist().inv_cdf(.8)
 return math.ceil((za*math.sqrt(2*pooled*(1-pooled))+zp*math.sqrt(p0*(1-p0)+p1*(1-p1)))**2/(p1-p0)**2)
check('power_original_5701',sample_size(314/600,.05)==5701)
check('larger_effect_smaller_n',sample_size(.2,.05)>sample_size(.2,.1)>sample_size(.2,.2))
power=[]
for baseline in P['statistical_plan']['assumed_control_rates']:
 for mde in P['statistical_plan']['relative_mde']:
  n=sample_size(baseline,mde)
  for traffic in P['statistical_plan']['traffic_share']:
   for days in P['statistical_plan']['recruitment_days']:
    power.append(dict(baseline_type='assumed_true_cart_trigger_control_rate',p0=baseline,relative_mde=mde,
      absolute_mde=baseline*mde,n_per_arm=n,total_users=2*n,traffic_share=traffic,recruitment_days=days,
      required_daily_new_eligible=math.ceil(2*n/(traffic*days))))
save('power_scenarios',pd.DataFrame(power))
proxy=[]
for r in coverage:
 if r['period']!='review' or r['scope']!='all':continue
 for mde in P['statistical_plan']['relative_mde']:
  valid=0<r['first_anchor_copurchase_proxy']<r['first_anchor_copurchase_proxy']*(1+mde)<1
  n=sample_size(r['first_anchor_copurchase_proxy'],mde) if valid else None
  for traffic in P['statistical_plan']['traffic_share']:
   proxy.append(dict(package=r['package'],p0_proxy=r['first_anchor_copurchase_proxy'],relative_mde=mde,n_per_arm=n,
    traffic_share=traffic,historical_anchor_buyers_per_day=r['historical_anchor_buyers_per_day'],
    conditional_extrapolated_days=math.ceil(2*n/(r['historical_anchor_buyers_per_day']*traffic)) if n else None,
    required_daily_new_eligible_28days=math.ceil(2*n/(28*traffic)) if n else None,
    status='descriptive_proxy_only' if valid else 'unavailable_zero_rate_or_target_out_of_bounds',
    note='Final-basket baseline and period-first buyers are NOT cart baseline or arrivals; not a forecast/schedule'))
save('proxy_scale_comparison',pd.DataFrame(proxy))
reviewrows=[r for r in pair_eval if r['period']=='review' and r['scope']=='ordinary']
summary=dict(discovery_unordered_pairs=len(raw),directed_audited=len(candidate_rows),eligible_directed=len(eligible),selected=len(selected),
    review_ordinary_joint_ge10=sum(r['joint_orders']>=10 for r in reviewrows),review_ordinary_lift_ge12=sum(r['lift']>=1.2 for r in reviewrows),
    review_ordinary_both=sum(r['joint_orders']>=10 and r['lift']>=1.2 for r in reviewrows),
    available_packages=list(packages),checks=len(checks),protocol_sha256=sha(O/'protocol.json'),frozen_sha256=sha(O/'frozen_candidates.json'))
(O/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
save('verification',pd.DataFrame(checks))
print(json.dumps(summary,ensure_ascii=False,indent=2));print(pd.DataFrame(coverage).query("period=='review' and scope=='all'").to_string(index=False))
