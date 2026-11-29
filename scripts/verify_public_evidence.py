"""Verify public evidence with Python standard library; no source data needed."""
from pathlib import Path
import csv,json,hashlib,math
R=Path(__file__).resolve().parents[1]
def rows(p):
 with (R/p).open() as f:return list(csv.DictReader(f))
def close(a,b):assert math.isclose(float(a),float(b),abs_tol=1e-6,rel_tol=1e-10),(a,b)
m=json.loads((R/'publication_manifest.json').read_text())
for path,digest in m.items():assert hashlib.sha256((R/path).read_bytes()).hexdigest()==digest,path
s='outputs/sales_deep_dive/20261129/tables/'
d=next(r for r in rows(s+'decomposition_summary.csv') if r['scope']=='ordinary')
close(sum(float(d[k]) for k in ['price','quantity','entry','exit']),d['delta'])
close(float(d['current_amount'])-float(d['base_amount']),d['delta'])
close(sum(float(r['delta']) for r in rows(s+'customer_groups.csv')),d['delta'])
g=next(r for r in rows(s+'customer_groups.csv') if r['group']=='both_months')
assert int(float(g['customers']))==685;close(g['delta'],-71854.781)
close(float(g['frequency_effect'])+float(g['aov_effect']),g['delta'])
p='outputs/recommendation_feasibility/20261129/tables/'
r=next(r for r in rows(p+'package_coverage.csv') if r['package']=='top_20' and r['period']=='review' and r['scope']=='all')
assert int(r['known_anchor_buyers'])==1726
assert int(r['sum_pair_anchor_buyers'])-int(r['known_anchor_buyers'])==int(r['repeated_pair_memberships'])
assert len(rows(p+'selected_candidates.csv'))==20
assert len(rows(p+'power_scenarios.csv'))==54
for folder,name,count in [(s,'verification',98),(p,'verification',56),(p,'independent_sql_checks',40)]:
 c=rows(folder+name+'.csv');assert len(c)==count and all(x['passed']=='True' for x in c)
interval=rows('data/exports/extension/model_paired_bootstrap.csv')[0]
assert float(interval['ci_low'])<0<float(interval['ci_high'])
print(f'PASS: {len(m)} file hashes, sales/customer reconciliation, candidate coverage, sample scenarios and published verification records. Not a raw-data rerun.')
