"""Reproducible read-only supplementary analysis for the LaTeX report."""
from pathlib import Path
import json
import duckdb
import pandas as pd
from analysis_utils import shapley
R = Path(__file__).resolve().parents[1]
E = R / 'data/exports'
c = duckdb.connect(str(R / 'data/processed/retail.duckdb'), read_only=True)
threshold = float(pd.read_csv(E / 'sensitivity.csv').iloc[0].threshold)
orders = c.execute('''WITH quantities AS (
 SELECT order_key, sum(qty) units FROM purchase_lines GROUP BY order_key)
 SELECT o.*, q.units FROM order_summary o JOIN quantities q USING(order_key)
 WHERE month IN (DATE '2010-11-01', DATE '2011-11-01')''').fetchdf()
orders['tier'] = orders.amount.gt(threshold).map({True: 'large', False: 'ordinary'})
orders['identity'] = orders.customer_id.notna().map({True: 'known', False: 'unknown'})
rows = []
for (month, tier), group in orders.groupby(['month', 'tier']):
 for identity in ['all', 'known', 'unknown']:
  s = group if identity == 'all' else group[group.identity == identity]
  amount, n, units = float(s.amount.sum()), len(s), int(s.units.sum())
  rows.append(dict(month=str(month.date()), tier=tier, identity=identity, orders=n,
   amount=amount, aov=amount/n, units=units, units_per_order=units/n,
   realized_unit_value=amount/units))
stats = pd.DataFrame(rows)
stats.to_csv(E / 'report_order_segments.csv', index=False)
base = stats[(stats.month=='2010-11-01') & (stats.tier=='ordinary') & (stats.identity=='all')].iloc[0]
current = stats[(stats.month=='2011-11-01') & (stats.tier=='ordinary') & (stats.identity=='all')].iloc[0]
contrib = shapley([base.orders, base.aov], [current.orders, current.aov])
# Full-history first-observed cohorts; no claim of true acquisition.
monthly = c.execute('''SELECT year(first_month) cohort_year, month(first_month) cohort_month,
 cohort_size, returning_customers, repurchase_rate FROM cohort_cells
 WHERE month_age=1 AND complete_observation AND month(first_month) BETWEEN 1 AND 10
 AND year(first_month) IN (2010,2011) ORDER BY cohort_year,cohort_month''').fetchdf()
monthly.to_csv(E / 'report_cohort_monthly.csv', index=False)
tables=R/'reports/latex/tables'
tables.mkdir(parents=True,exist_ok=True)
table_rows=[]
for month in range(1,11):
 a=monthly[(monthly.cohort_year==2010)&(monthly.cohort_month==month)].iloc[0]
 b=monthly[(monthly.cohort_year==2011)&(monthly.cohort_month==month)].iloc[0]
 table_rows.append(f'{month}月 & {int(a.cohort_size):,} & {a.repurchase_rate*100:.2f}'+r'\%' + f' & {int(b.cohort_size):,} & {b.repurchase_rate*100:.2f}'+r'\%\\')
table_header=r'''\par\noindent\begin{tabularx}{\linewidth}{@{}Xrrrr@{}}\toprule
首次观测月 & \multicolumn{2}{c}{2010年} & \multicolumn{2}{c}{2011年}\\
\cmidrule(lr){2-3}\cmidrule(l){4-5}
 & 队列人数 & 次月复购率 & 队列人数 & 次月复购率\\\midrule
'''
(tables/'cohort_monthly.tex').write_text(table_header+'\n'.join(table_rows)+'\n'+r'\bottomrule\end{tabularx}\par'+'\n')
p = monthly.pivot(index='cohort_month', columns='cohort_year', values='repurchase_rate')
weights = monthly.groupby('cohort_month').cohort_size.sum()
weights = weights / weights.sum()
standardized = {str(y): float((p[y] * weights).sum()) for y in [2010,2011]}
# Same three-calendar-month history for both years: not first purchase,
# but active this month with no purchase in the preceding three months.
lookback = c.execute('''WITH eligible AS (
 SELECT a.customer_id,a.month FROM customer_month a
 WHERE year(a.month) IN (2010,2011) AND month(a.month) BETWEEN 3 AND 10
 AND NOT EXISTS (SELECT 1 FROM customer_month h WHERE h.customer_id=a.customer_id
 AND h.month>=a.month-INTERVAL '3 months' AND h.month<a.month))
 SELECT year(e.month) cohort_year,month(e.month) cohort_month,count(*) eligible_customer_months,
 count(r.customer_id) returning_customer_months,
 count(r.customer_id)::DOUBLE/count(*) repurchase_rate
 FROM eligible e LEFT JOIN customer_month r ON e.customer_id=r.customer_id
 AND r.month=e.month+INTERVAL '1 month' GROUP BY ALL ORDER BY 1,2''').fetchdf()
lookback.to_csv(E / 'report_cohort_lookback.csv', index=False)
checks = []
def check(name, condition):
 assert condition, name
 checks.append({'check':name,'passed':bool(condition)})
for month in ['2010-11-01','2011-11-01']:
 original = c.execute('SELECT amount,orders FROM metric_month WHERE month=?',[month]).fetchone()
 allrows = stats[(stats.month==month)&(stats.identity=='all')]
 check('amount_reconciles_'+month, abs(allrows.amount.sum()-float(original[0]))<1e-6)
 check('orders_reconcile_'+month, allrows.orders.sum()==original[1])
 for tier in ['ordinary','large']:
  g=stats[(stats.month==month)&(stats.tier==tier)]
  check('identity_reconciles_'+month+tier, abs(g[g.identity!='all'].amount.sum()-g[g.identity=='all'].amount.sum())<1e-6)
check('decomposition_reconciles', abs(sum(contrib)-(current.amount-base.amount))<1e-6)
orig = pd.read_csv(E/'cohort_comparison.csv').set_index('cohort_year')
for y in [2010,2011]:
 g=monthly[monthly.cohort_year==y]
 check('cohort_counts_reconcile_'+str(y), int(g.cohort_size.sum())==orig.loc[y,'cohort_customers'] and int(g.returning_customers.sum())==orig.loc[y,'returning_customers'])
check('matched_months', len(monthly)==20 and not p.isna().any().any())
check('lookback_windows_complete', len(lookback)==16 and (lookback.returning_customer_months<=lookback.eligible_customer_months).all())
summary = {'threshold':threshold, 'ordinary_order_contributions':dict(zip(['orders','aov'],contrib)),
 'ordinary_orders_growth':float(current.orders/base.orders-1), 'ordinary_aov_growth':float(current.aov/base.aov-1),
 'ordinary_units_per_order_growth':float(current.units_per_order/base.units_per_order-1),
 'ordinary_realized_unit_value_growth':float(current.realized_unit_value/base.realized_unit_value-1),
 'monthly_cohorts_higher':int((p[2011]>p[2010]).sum()), 'pooled_month_weights_rates':standardized,
 'pooled_month_weights_difference_pp':100*(standardized['2011']-standardized['2010'])}
(E/'report_supplement.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
pd.DataFrame(checks).to_csv(R/'validation/report_supplement_checks.csv',index=False)
print(stats.to_string(index=False)); print(json.dumps(summary,indent=2)); print(lookback.groupby('cohort_year')[['eligible_customer_months','returning_customer_months']].sum())
print(f'{len(checks)} supplementary checks passed.')
