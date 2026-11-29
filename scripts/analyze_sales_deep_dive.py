"""Sales diagnosis on read-only extracts. Run with pandas/numpy; no database writes."""
from pathlib import Path
import argparse, json, hashlib, itertools
import pandas as pd
import numpy as np

p=argparse.ArgumentParser();p.add_argument('--run',required=True);a=p.parse_args()
O=Path(a.run).resolve();I=O/'inputs';T=O/'tables';T.mkdir(exist_ok=True)
checks=[]
def check(name,ok,detail=''):
    checks.append(dict(check=name,passed=bool(ok),detail=str(detail)))
    if not ok: raise AssertionError((name,detail))
def close(name,a,b,tol=1e-6): check(name,abs(a-b)<=tol,abs(a-b))
def save(name,df): df.to_csv(T/f'{name}.csv',index=False);return df
def read(name): return pd.read_csv(I/f'{name}.csv',dtype={'stock_code':str,'customer_id':str,'order_key':str,'line_id':str})
manifest=json.loads((O/'source_manifest.json').read_text());threshold=manifest['threshold']
for name,h in manifest['inputs'].items():
    check('input_hash_'+name,hashlib.sha256((I/name).read_bytes()).hexdigest()==h)
orders=read('orders');pm=read('product_month');lines=read('november_lines')
for d in [orders,pm,lines]: d['month']=pd.to_datetime(d.month).dt.strftime('%Y-%m')
orders['tier']=np.where(orders.amount>threshold,'large','ordinary')
B='2010-11';N='2011-11'
nov=orders[orders.month.isin([B,N])].copy()
check('order_keys_unique',orders.order_key.is_unique)
check('positive_lines',((lines.qty>0)&(lines.line_amount>0)).all())
check('line_keys_unique',lines.line_id.is_unique)
for month,g in orders.groupby('month'):
    close('product_order_amount_'+month,pm.loc[pm.month.eq(month),'amount'].sum(),g.amount.sum())
    close('product_order_units_'+month,pm.loc[pm.month.eq(month),'units'].sum(),g.units.sum())
ref=read('reference_sensitivity').set_index('scenario')
for label,s in [('primary',nov),('exclude_top1pct_orders',nov[nov.tier.eq('ordinary')])]:
    for month,col in [(B,'base_amount'),(N,'current_amount')]:close('reference_'+label+month,s.loc[s.month.eq(month),'amount'].sum(),ref.loc[label,col])

def aggregate(d,keys):
    return d.groupby(keys,dropna=False).agg(amount=('amount','sum'),units=('units','sum'),orders=('order_key','nunique')).reset_index()
monthly=aggregate(orders,['month','tier']);monthly['unit_value']=monthly.amount/monthly.units
allmonthly=aggregate(orders,['month']);allmonthly['tier']='all';allmonthly['unit_value']=allmonthly.amount/allmonthly.units
monthly=pd.concat([monthly,allmonthly],ignore_index=True).sort_values(['tier','month'])
monthly['yoy']=monthly.groupby('tier').amount.pct_change(12)
save('monthly_sales',monthly)
summary=save('november_scope',monthly[monthly.month.isin([B,N])])

def bridge(data,scope):
    x=data[data.month.isin([B,N])].groupby(['stock_code','month']).agg(amount=('amount','sum'),units=('units','sum'),orders=('orders','sum')).reset_index()
    b=x[x.month.eq(B)].set_index('stock_code').drop(columns='month').add_suffix('_base')
    n=x[x.month.eq(N)].set_index('stock_code').drop(columns='month').add_suffix('_current')
    z=b.join(n,how='outer').fillna(0)
    z['group']=np.select([(z.units_base>0)&(z.units_current>0),z.units_base==0],['common','current_only'],default='base_only')
    z['price_base']=z.amount_base/z.units_base.replace(0,np.nan);z['price_current']=z.amount_current/z.units_current.replace(0,np.nan)
    z['delta']=z.amount_current-z.amount_base
    common=z.group.eq('common')
    z['price_effect']=np.where(common,(z.price_current-z.price_base)*(z.units_current+z.units_base)/2,0)
    z['quantity_effect']=np.where(common,(z.units_current-z.units_base)*(z.price_current+z.price_base)/2,0)
    z['entry_effect']=np.where(z.group.eq('current_only'),z.amount_current,0)
    z['exit_effect']=np.where(z.group.eq('base_only'),-z.amount_base,0)
    check('per_sku_bridge_'+scope,np.allclose(z[['price_effect','quantity_effect','entry_effect','exit_effect']].sum(axis=1),z.delta,rtol=0,atol=1e-7))
    desc=pm.sort_values('month').groupby('stock_code').description.last()
    z=z.join(desc);z['scope']=scope
    save('product_bridge_'+scope,z.reset_index().sort_values('delta'))
    c=z[common].copy();q0=c.units_base.sum();q1=c.units_current.sum()
    c['share_base']=c.units_base/q0;c['share_current']=c.units_current/q1
    c['unit_price_effect']=(c.price_current-c.price_base)*(c.share_base+c.share_current)/2
    c['unit_mix_effect']=(c.share_current-c.share_base)*(c.price_current+c.price_base)/2
    u0=c.amount_base.sum()/q0;u1=c.amount_current.sum()/q1
    total0=z.amount_base.sum()/z.units_base.sum();total1=z.amount_current.sum()/z.units_current.sum()
    unitparts=dict(within_common_price=c.unit_price_effect.sum(),within_common_mix=c.unit_mix_effect.sum(),
       current_only_composition=total1-u1,base_only_removal=-(total0-u0))
    close('unit_value_bridge_'+scope,sum(unitparts.values()),total1-total0,1e-10)
    save('common_product_mix_'+scope,c.reset_index().sort_values('unit_mix_effect'))
    return z,dict(scope=scope,base_amount=z.amount_base.sum(),current_amount=z.amount_current.sum(),
        delta=z.delta.sum(),price=z.price_effect.sum(),quantity=z.quantity_effect.sum(),entry=z.entry_effect.sum(),exit=z.exit_effect.sum(),
        common_skus=int(common.sum()),current_only_skus=int(z.group.eq('current_only').sum()),base_only_skus=int(z.group.eq('base_only').sum()),
        unit_value_base=total0,unit_value_current=total1,common_unit_value_base=u0,common_unit_value_current=u1,
        common_base_amount_share=c.amount_base.sum()/z.amount_base.sum(),common_current_amount_share=c.amount_current.sum()/z.amount_current.sum(),**unitparts)
zs={};bs=[]
for scope in ['ordinary','all']:
    zs[scope],b=bridge(pm if scope=='all' else pm[pm.tier.eq('ordinary')],scope);bs.append(b)
save('decomposition_summary',pd.DataFrame(bs));b=bs[0];z=zs['ordinary']
sql=read('sql_product_bridge').iloc[0]
for key in ['price','quantity','entry','exit','delta']:close('independent_sql_'+key,b[key],sql[key])
check('exact_sku_coverage',set(z.index)==set(pm.loc[pm.month.isin([B,N])&pm.tier.eq('ordinary'),'stock_code']))

# Customer contributions: ordinary order scope, with all-order status retained.
cn=nov[nov.tier.eq('ordinary')].copy();cn['customer_key']=cn.customer_id.fillna('__UNKNOWN__')
cust=cn.groupby(['customer_key','month']).agg(amount=('amount','sum'),orders=('order_key','nunique'),units=('units','sum')).reset_index()
u=cust[cust.month.eq(B)].set_index('customer_key').drop(columns='month').add_suffix('_base').join(
 cust[cust.month.eq(N)].set_index('customer_key').drop(columns='month').add_suffix('_current'),how='outer').fillna(0)
u['group']=np.select([(u.orders_base>0)&(u.orders_current>0),u.orders_base==0],['both_months','current_only'],default='base_only')
u.loc['__UNKNOWN__','group']='unknown_id'
u['delta']=u.amount_current-u.amount_base
u['frequency_effect']=0.;u['aov_effect']=0.
m=u.group.eq('both_months');a0=u.loc[m,'amount_base']/u.loc[m,'orders_base'];a1=u.loc[m,'amount_current']/u.loc[m,'orders_current']
u.loc[m,'frequency_effect']=(u.loc[m,'orders_current']-u.loc[m,'orders_base'])*(a0+a1)/2
u.loc[m,'aov_effect']=(a1-a0)*(u.loc[m,'orders_current']+u.loc[m,'orders_base'])/2
for month,suffix in [(B,'base'),(N,'current')]:
    anyorder=nov[nov.month.eq(month)].groupby('customer_id').amount.sum()
    u['all_amount_'+suffix]=u.index.to_series().map(anyorder).fillna(0)
u['current_large_only']=u.group.eq('base_only')&(u.all_amount_current>0)
u['base_large_only']=u.group.eq('current_only')&(u.all_amount_base>0)
save('customer_changes',u.reset_index().sort_values('delta'))
cs=u.groupby('group').agg(customers=('delta','size'),base_amount=('amount_base','sum'),current_amount=('amount_current','sum'),delta=('delta','sum'),frequency_effect=('frequency_effect','sum'),aov_effect=('aov_effect','sum')).reset_index()
cs.loc[cs.group.eq('unknown_id'),'customers']=np.nan
save('customer_groups',cs)
close('customer_total',u.delta.sum(),b['delta'])
close('common_customer_factors',u.loc[m,['frequency_effect','aov_effect']].sum().sum(),u.loc[m,'delta'].sum())

# Independent identity and country views, not additive with product/customer dimensions.
cc=cn.assign(identity=np.where(cn.customer_id.notna(),'known','unknown')).groupby(['month','identity']).amount.sum().unstack('month').fillna(0)
cc['delta']=cc[N]-cc[B];save('identity_changes',cc.reset_index())
countries=cn.groupby(['country','month'],dropna=False).amount.sum().unstack('month').fillna(0);countries['delta']=countries[N]-countries[B]
save('country_changes',countries.reset_index().sort_values('delta'))
close('country_total',countries.delta.sum(),b['delta'])

# Same customer x SKU controls within ordinary orders (identified customers only).
ln=lines[lines.order_amount<=threshold].copy()
pair=ln[ln.customer_id.notna()].groupby(['customer_id','stock_code','month']).agg(amount=('line_amount','sum'),units=('qty','sum'),orders=('order_key','nunique')).reset_index()
pa=pair[pair.month.eq(B)].set_index(['customer_id','stock_code']).drop(columns='month').add_suffix('_base').join(
 pair[pair.month.eq(N)].set_index(['customer_id','stock_code']).drop(columns='month').add_suffix('_current'),how='inner')
pa['price_base']=pa.amount_base/pa.units_base;pa['price_current']=pa.amount_current/pa.units_current
pa['price_effect']=(pa.price_current-pa.price_base)*(pa.units_current+pa.units_base)/2
pa['quantity_effect']=(pa.units_current-pa.units_base)*(pa.price_current+pa.price_base)/2
save('matched_customer_product',pa.reset_index().sort_values('price_effect'))
pairinfo=dict(pairs=len(pa),base_amount=pa.amount_base.sum(),current_amount=pa.amount_current.sum(),
    price_effect=pa.price_effect.sum(),quantity_effect=pa.quantity_effect.sum(),
    base_known_coverage=pa.amount_base.sum()/cc.loc['known',B],current_known_coverage=pa.amount_current.sum()/cc.loc['known',N])
close('matched_pair_bridge',pa.price_effect.sum()+pa.quantity_effect.sum(),pa.amount_current.sum()-pa.amount_base.sum())
save('matched_pair_summary',pd.DataFrame([pairinfo]))

# Sensitivities fixed in code: thresholds; pooled top customers; top orders each month;
# largest negative contributors are a descriptive concentration diagnostic, not a clean robustness sample.
sens=[]
def scenario(name,frame,definition):
    v=frame.groupby('month').amount.sum();r0=float(v.get(B,0));r1=float(v.get(N,0))
    sens.append(dict(scenario=name,base_amount=r0,current_amount=r1,delta=r1-r0,growth=r1/r0-1 if r0 else np.nan,definition=definition))
scenario('all_orders',nov,'All positive merchandise orders')
for key,val in [('q975',float(read('thresholds').iloc[0].q975)),('original_q99',threshold),('q995',float(read('thresholds').iloc[0].q995)),('fixed_3000',3000),('fixed_5000',5000)]:
    scenario('cap_'+key,nov[nov.amount<=val],f'Exclude whole orders above GBP {val}; same cap in both periods')
rank=cn[cn.customer_id.notna()].groupby('customer_id').amount.sum().sort_values(ascending=False,kind='stable')
for k in [1,5,10]:
    scenario(f'ordinary_without_pooled_top{k}_customers',cn[~cn.customer_id.isin(rank.head(k).index)],'Remove same known customers ranked by combined two-month ordinary amount; unknown retained')
    trimmed=cn.sort_values(['month','amount','order_key'],ascending=[True,False,True]).groupby('month').cumcount()>=k
    sortedcn=cn.sort_values(['month','amount','order_key'],ascending=[True,False,True])
    scenario(f'ordinary_without_top{k}_orders_each_month',sortedcn[trimmed],'Remove largest ordinary orders separately in each month')
for k in [1,5,10]:
    ids=u.drop(index='__UNKNOWN__').sort_values('delta').head(k).index
    scenario(f'diagnostic_without_largest{k}_customer_declines',cn[~cn.customer_id.isin(ids)],'Outcome-selected diagnostic only; not a robustness claim')
save('sensitivity',pd.DataFrame(sens))
bands=nov.copy()
bands['amount_band']=pd.cut(bands.amount,[0,2239.58675,threshold,5689.583099,np.inf],
    labels=['0–2239.59','2239.59–4008.59','4008.59–5689.58','5689.58+'],right=True)
bandtable=bands.groupby(['amount_band','month'],observed=True).agg(amount=('amount','sum'),orders=('order_key','nunique')).reset_index()
save('order_amount_bands',bandtable)
close('order_bands_delta',bandtable.loc[bandtable.month.eq(N),'amount'].sum()-bandtable.loc[bandtable.month.eq(B),'amount'].sum(),bs[1]['delta'])
save('common_customer_totals',pd.DataFrame([dict(customers=int(m.sum()),orders_base=u.loc[m,'orders_base'].sum(),
    orders_current=u.loc[m,'orders_current'].sum(),amount_base=u.loc[m,'amount_base'].sum(),amount_current=u.loc[m,'amount_current'].sum())]))
for scope,prod in zs.items():
    comp=prod[prod.group.eq('common')]
    for item in ['amount_base','amount_current','units_base','units_current']:
        check('common_positive_'+scope+item,(comp[item]>0).all())
    hist=pm.groupby('stock_code').month.agg(first_observed='min',last_observed='max')
    save('period_only_products_'+scope,prod[~prod.group.eq('common')].join(hist).reset_index())

# Monthly status for the selected customer and SKU contributors (selection uses November).
topsku=z.sort_values('delta').head(10).index
topcust=u.drop(index='__UNKNOWN__').sort_values('delta').head(10).index
save('priority_product_monthly',pm[(pm.stock_code.isin(topsku))&(pm.tier.eq('ordinary'))])
save('priority_customer_monthly',orders[orders.customer_id.isin(topcust)].groupby(['customer_id','month','tier']).agg(amount=('amount','sum'),orders=('order_key','nunique')).reset_index())
history=orders[orders.customer_id.notna()].groupby('customer_id').agg(last_observed=('order_ts','max'))
recent=orders[orders.month.between('2011-09','2011-10')].groupby('customer_id').order_key.nunique()
year=orders[orders.month.between('2011-01','2011-11')].groupby('customer_id').order_key.nunique()
history['orders_sep_oct_2011']=recent;history['orders_2011']=year
history[['orders_sep_oct_2011','orders_2011']]=history[['orders_sep_oct_2011','orders_2011']].fillna(0)
follow=u.drop(index='__UNKNOWN__').join(history)
save('customer_history_followup',follow.reset_index().sort_values('delta'))
followup=dict(base_only_customers=int(follow.group.eq('base_only').sum()),
 base_only_bought_sep_oct=int((follow.group.eq('base_only')&(follow.orders_sep_oct_2011>0)).sum()),
 base_only_bought_2011=int((follow.group.eq('base_only')&(follow.orders_2011>0)).sum()))

# Additional support checks for item prices and description changes.
common=z[z.group.eq('common')].copy()
common['well_supported']=(common.orders_base>=10)&(common.orders_current>=10)
support=common.groupby('well_supported').agg(skus=('delta','size'),base_amount=('amount_base','sum'),current_amount=('amount_current','sum'),price_effect=('price_effect','sum'),quantity_effect=('quantity_effect','sum')).reset_index()
save('common_product_support',support)
descs=ln.groupby('stock_code').agg(description_count=('description','nunique'),base_or_current_lines=('line_id','size')).reset_index()
save('description_changes',descs[descs.description_count>1])
signed=read('signed_month');signed['month']=pd.to_datetime(signed.month).dt.strftime('%Y-%m')
signed=signed.pivot(index='month',columns='record_type',values='amount').fillna(0)
signed['net']=signed.sum(axis=1);signed['offset']=-(signed.get('cancellation',0)+signed.get('negative_adjustment',0))
save('signed_month',signed.reset_index())
for mo in [B,N]:close('signed_positive_'+mo,signed.loc[mo,'positive_purchase'],nov.loc[nov.month.eq(mo),'amount'].sum())

# Pure algebra edge cases: entry, exit, unchanged SKU, price-only and quantity-only.
for p0,q0,p1,q1 in [(2,10,2,10),(2,10,3,10),(2,10,2,20),(3,12,2,17)]:
    close('synthetic_two_factor_'+str((p0,q0,p1,q1)),(p1-p0)*(q1+q0)/2+(q1-q0)*(p1+p0)/2,p1*q1-p0*q0)
negative=z[z.delta<0];positive=z[z.delta>0]
concentration=dict(declining_skus=len(negative),growing_skus=len(positive),gross_decline=-negative.delta.sum(),gross_growth=positive.delta.sum(),
 top10_decline=-negative.nsmallest(10,'delta').delta.sum(),top10_gross_decline_share=negative.nsmallest(10,'delta').delta.sum()/negative.delta.sum(),
 common_customer_count=int(m.sum()),current_large_only_customers=int(u.current_large_only.sum()),base_large_only_customers=int(u.base_large_only.sum()))
result=dict(threshold=threshold,decompositions=bs,matched_pairs=pairinfo,concentration=concentration,customer_followup=followup,checks=len(checks),
    limitations=['descriptive decomposition, not causal','unit value within SKU may reflect discounts, customer/quantity mix or changed SKU meaning',
    'period-only SKU/customer is not proven new/discontinued/churned','ordinary is amount-defined, not verified retail',
    'only full-population signed net is interpretable; cancellations cannot reliably inherit original-order size',
    'post-hoc diagnosis; no independent experiment or business outcome'])
(O/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
save('verification',pd.DataFrame(checks))
print(json.dumps(result,ensure_ascii=False,indent=2))
