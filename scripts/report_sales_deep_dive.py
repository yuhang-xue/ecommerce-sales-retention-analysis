"""Render the deep-dive report from calculated tables; matplotlib only for figures."""
from pathlib import Path
import argparse,csv,json,html,base64,os,hashlib,shutil
os.environ.setdefault('MPLCONFIGDIR','/private/tmp/sales-deep-dive-mpl')
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

p=argparse.ArgumentParser();p.add_argument('--run',required=True);a=p.parse_args()
O=Path(a.run).resolve();T=O/'tables';F=O/'figures';F.mkdir(exist_ok=True)
S=json.loads((O/'summary.json').read_text());b=S['decompositions'][0];allb=S['decompositions'][1]
def rows(name):
    with (T/f'{name}.csv').open() as f:return list(csv.DictReader(f))
def f(r,k):return float(r[k])
def num(x):return f'{float(x):,.2f}'
def pct(x):return f'{100*float(x):.2f}%'
def signed(x):return f'{float(x):+,.2f}'
mix_share=b['within_common_mix']/(b['within_common_mix']+b['within_common_price'])
font_path=os.environ.get('RETAIL_CJK_FONT','/System/Library/Fonts/Supplemental/Arial Unicode.ttf')
font=FontProperties(fname=font_path) if Path(font_path).exists() else FontProperties(family='DejaVu Sans')
plt.rcParams.update({'font.family':font.get_name(),'axes.unicode_minus':False,'font.size':11,'axes.spines.top':False,'axes.spines.right':False})
blue='#245b84';red='#b54b43';green='#327b68'
fig,axes=plt.subplots(2,2,figsize=(15,10),layout='constrained')
vals=[b[x]/10000 for x in ['price','quantity','entry','exit','delta']]
labels=['共同商品：单价变化','共同商品：销量变化','仅本期销售商品','仅上期销售商品','合计变化']
ax=axes[0,0];ax.barh(labels,vals,color=[red,red,green,red,blue]);ax.invert_yaxis();ax.axvline(0,color='#aaa',lw=.7)
for i,v in enumerate(vals):ax.text(v+(0.6 if v>=0 else -.6),i,f'{v:+.2f}',va='center',ha='left' if v>=0 else 'right')
ax.set_xlim(-35,44);ax.set_xlabel('正向销售变化（万英镑）');ax.set_title('1. 共同商品销量拖累，新出现商品抵消部分下降',loc='left',fontsize=12)
v=[b['within_common_price'],b['within_common_mix'],b['current_only_composition'],b['base_only_removal']]
ax=axes[0,1];ax.barh(['共同商品：同款单价','共同商品：销量结构','仅本期商品结构项','仅上期商品移除项'],v,color=[red,red,green,red]);ax.invert_yaxis();ax.axvline(0,color='#aaa',lw=.7)
for i,x in enumerate(v):ax.text(x+(.003 if x>=0 else -.003),i,f'{x:+.4f}',va='center',ha='left' if x>=0 else 'right')
ax.set_xlim(-.19,.12);ax.set_xlabel('平均件单价变化贡献（英镑/件）');ax.set_title('2. 平均件单价走低主要涉及商品销量结构',loc='left',fontsize=12)
monthly=rows('monthly_sales');ax=axes[1,0]
for scope,label,color in [('ordinary','原界限内订单',blue),('all','全量订单',green)]:
    data=[r for r in monthly if r['tier']==scope and r['yoy']]
    ax.plot(range(len(data)),[100*f(r,'yoy') for r in data],marker='o',ms=4,label=label,color=color)
ax.set_xticks(range(len(data)),[r['month'][2:] for r in data],rotation=45);ax.axhline(0,color='#aaa',lw=.7);ax.legend(frameon=False)
ax.set_ylabel('销售同比（%）');ax.set_title('3. 10、11月偏弱，但并非全年连续下降',loc='left',fontsize=12)
sens=rows('sensitivity');lookup={r['scenario']:r for r in sens};keys=['cap_q975','cap_fixed_3000','cap_original_q99','cap_fixed_5000','cap_q995']
v=[100*f(lookup[k],'growth') for k in keys];ax=axes[1,1]
ax.bar(['2,240','3,000','4,009\n原界限','5,000','5,690'],v,color=[red if x<0 else green for x in v]);ax.axhline(0,color='#aaa',lw=.7)
for i,x in enumerate(v):ax.text(i,x+(.12 if x>=0 else -.12),f'{x:+.2f}%',ha='center',va='bottom' if x>=0 else 'top')
ax.set_ylim(-5,4);ax.set_ylabel('销售同比（%）');ax.set_xlabel('保留订单的金额上限（英镑）');ax.set_title('4. 下降方向对金额界限敏感',loc='left',fontsize=12)
fig.suptitle('销售深入诊断：2011年11月对比2010年11月',fontsize=18)
fig.savefig(F/'sales_diagnosis.png',dpi=170);plt.close(fig)

md=[];ht=[]
def title(text,level=2):md.append('#'*level+' '+text);ht.append(f'<h{level}>{html.escape(text)}</h{level}>')
def para(text):md.append(text);ht.append('<p>'+html.escape(text)+'</p>')
def table(headers,data):
    md.append('\n'.join(['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |']+['| '+' | '.join(map(str,r))+' |' for r in data]))
    ht.append('<div class="table"><table><thead><tr>'+''.join('<th>'+html.escape(x)+'</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>' for v in r)+'</tr>' for r in data)+'</tbody></table></div>')
def picture(path,alt):
    md.append(f'![{alt}]({path})');enc=base64.b64encode((O/path).read_bytes()).decode()
    ht.append(f'<img alt="{html.escape(alt)}" src="data:image/png;base64,{enc}">')

title('电商销售深入诊断：增长来自哪里，普通订单为何走弱',1)
para('分析日期：2026-11-29。数据为UCI Online Retail II历史交易，金额单位为英镑。本次在既有清洗结果上新增商品、客户和订单金额层面的诊断，未重新训练模型或改变原始清洗规则。')
title('主要结论')
para(f'应将原来的“件单价下降，优先调查价格”细化为“先检查共同商品销量和购买结构，再核查具体价格变化”。在原金额界限内，销售减少{num(-b["delta"])}英镑。共同商品的销量变化贡献{signed(b["quantity"])}英镑，成交单价变化贡献{signed(b["price"])}英镑，仅本期销售商品抵消了部分下降。')
para(f'共同商品平均件单价下降中，销量结构项占{pct(mix_share)}，同款成交单价项占{pct(1-mix_share)}。这两个比例只分摊共同商品的平均件单价变化，不是全部销售下降的贡献率。数据不支持把整体均价下降直接解释为普遍降价。')
para('下降并非由最大的一两笔普通订单造成，但对“大额订单”划分界限敏感：保留5,000英镑以下订单时，同比已转为微增。因此不能泛化为“日常零售全面下降”，更不能将金额分层直接解释为零售与批发。')
picture('figures/sales_diagnosis.png','商品、价格结构、时间与金额界限四项诊断')
title('1. 比较口径与原结果对账')
para('主比较为2011年11月与2010年11月。普通订单沿用原项目定义：正向商品订单金额不超过4,008.5903英镑，按整张订单排除，不逐行截断；界限来自24个完整月订单金额的99分位数，是历史描述性分层，不是当时已制定的业务规则。全量包含客户ID缺失交易。')
scope=rows('november_scope');lookupscope={(r['tier'],r['month']):r for r in scope}
data=[]
for key,label in [('all','全量'),('ordinary','原界限内'),('large','原界限以上')]:
    r0=lookupscope[(key,'2010-11')];r1=lookupscope[(key,'2011-11')]
    data.append([label,num(r0['amount']),num(r1['amount']),pct(f(r1,'amount')/f(r0,'amount')-1),str(int(f(r0,'orders')))+' → '+str(int(f(r1,'orders')))])
table(['订单范围','上年金额','本年金额','同比','订单数'],data)
para('来源：tables/november_scope.csv；金额与原sensitivity.csv独立回对。下文商品、客户、国家是同一变化的不同分解视角，不能跨维度相加。')
title('2. 商品分解：共同商品销量减少是更大的负向项')
table(['变化来源','金额贡献（英镑）','解释'],[
 ['共同商品成交单价',signed(b['price']),'2,107个两期均有销售的商品，按两期平均销量加权'],
 ['共同商品销量',signed(b['quantity']),'同一商品销售件数变化，按两期平均单价加权'],
 ['仅本期销售商品',signed(b['entry']),'718个商品，仅在本期普通订单范围出现'],
 ['仅上期销售商品',signed(b['exit']),'895个商品，仅在上期普通订单范围出现'],
 ['总变化',signed(b['delta']),'四项精确加总，非因果归因']])
para('“仅本期／上期销售”不等于新上架或停售，也可能是季节变化、某月无成交或订单跨过金额界限。已另存完整月度记录和首次／末次观测月份，供核查。共同商品本期销售金额占普通订单的66.96%，商品进出范围不能忽略。')
prod=rows('product_bridge_ordinary')
table(['商品编码','商品名称','上年金额','本年金额','变化','含该商品订单数'],[
 [r['stock_code'],r['description'].strip(),num(r['amount_base']),num(r['amount_current']),signed(r['delta']),f"{int(f(r,'orders_base'))} → {int(f(r,'orders_current'))}"] for r in prod[:6]])
para('例如22423（三层蛋糕架）金额减少8,158.39英镑，其中成交单价项为正、销量项为负，含该商品订单由266单降至177单。这类商品应先核查购买覆盖、供货及替代品，而不是直接建议降价。库存、曝光与促销记录当前缺失，无法确定业务原因。')
c=S['concentration']
para(f'负向变化商品共{c["declining_skus"]:,}个，毛下降额{num(c["gross_decline"])}英镑；正向商品抵消{num(c["gross_growth"])}英镑。下降最大的10个商品占毛下降额{pct(c["top10_gross_decline_share"])}，不是全部下降的集中来源。不能用Top10的下降额除以很小的净变化来声称“解释超过100%”。')
para('来源：tables/product_bridge_ordinary.csv、period_only_products_ordinary.csv、priority_product_monthly.csv。')
title('3. 件单价走低：销量结构比同款单价更重要')
para(f'普通订单平均件单价由{b["unit_value_base"]:.4f}降至{b["unit_value_current"]:.4f}英镑。共同商品内部由{b["common_unit_value_base"]:.4f}降至{b["common_unit_value_current"]:.4f}英镑；对每个商品的销量权重与成交单价作对称分解，得到以下四项。')
table(['平均件单价变化来源','贡献（英镑/件）'],[
 ['共同商品同款成交单价',f'{b["within_common_price"]:+.6f}'],['共同商品销量结构',f'{b["within_common_mix"]:+.6f}'],
 ['仅本期商品结构项',f'{b["current_only_composition"]:+.6f}'],['仅上期商品移除项',f'{b["base_only_removal"]:+.6f}'],
 ['全范围件单价变化',f'{b["unit_value_current"]-b["unit_value_base"]:+.6f}']])
para('共同商品销量向较低单价商品倾斜，是共同商品均价下降的主要数值来源。第2节单位为金额、第3节单位为英镑/件，两种分解回答不同问题，不能混用贡献比例。')
support=rows('common_product_support');well=next(r for r in support if r['well_supported']=='True');low=next(r for r in support if r['well_supported']=='False')
pair=S['matched_pairs']
para(f'支持量检查：两期各至少10张订单的{int(f(well,"skus"))}个共同商品，成交单价金额贡献为{signed(well["price_effect"])}英镑；其余低支持量商品贡献{signed(low["price_effect"])}英镑，占负向单价项的大部分。该支持量门槛用于诊断，没有据此重新定义主结果。')
para(f'进一步固定客户和商品，4,543个两期都购买的客户×商品组合中，单价项反而为正（{signed(pair["price_effect"])}英镑），销量项为{signed(pair["quantity_effect"])}英镑。但其覆盖已识别客户金额仅为上年{pct(pair["base_known_coverage"])}、本年{pct(pair["current_known_coverage"])}，不能代表总体。它提示客户构成和交易条件值得核查，并不能证明没有降价。')
para('成交单价是金额除以件数，仍会受折扣、采购数量、客户构成、商品编码含义变化影响。没有标价、促销和成本数据，不推断“主动降价”“价格弹性”或利润变化。来源：common_product_mix_ordinary.csv、common_product_support.csv、matched_pair_summary.csv。')
title('4. 客户诊断：两期都购买的客户贡献下降，不能只看总客户数')
cg=rows('customer_groups');names={'base_only':'仅上期购买','both_months':'两期均购买','current_only':'仅本期购买','unknown_id':'客户ID缺失'}
table(['客户组（普通订单范围）','人数','上年金额','本年金额','金额变化'],[
 [names[r['group']],str(int(f(r,'customers'))) if r['customers'] else '未知',num(r['base_amount']),num(r['current_amount']),signed(r['delta'])] for r in cg])
both=next(r for r in cg if r['group']=='both_months');tot=rows('common_customer_totals')[0]
para(f'685位两期均购买客户的金额减少{num(-f(both,"delta"))}英镑，订单由{int(f(tot,"orders_base"))}降至{int(f(tot,"orders_current"))}单。逐客户分别拆解“订单数×客单价”后加总，订单次数项为{signed(both["frequency_effect"])}英镑，客户自身客单价项为{signed(both["aov_effect"])}英镑。该拆解保留客户差异，不等同于将全组平均客单价直接代入两因素公式。')
para('“仅本期购买”不等于新增获客，“仅上期购买”不等于永久流失。本次核查发现1位仅本期普通订单客户上年有大额订单，说明金额范围迁移也会改变分组。客户ID缺失单独列出，不能解释为未登录游客。')
follow=S['customer_followup']
para(f'回看完整订单历史，917位上年11月有普通订单、本年11月没有普通订单的客户中，{follow["base_only_bought_2011"]}位在2011年仍有购买，其中{follow["base_only_bought_sep_oct"]}位在2011年9—10月有购买。这更支持先核查采购时点和间隔，而非将他们全部列为流失客户。来源：customer_history_followup.csv。')
customers=[r for r in rows('customer_changes') if r['customer_key']!='__UNKNOWN__']
table(['匿名客户ID','上年金额','本年金额','金额变化','订单数'],[
 [r['customer_key'],num(r['amount_base']),num(r['amount_current']),signed(r['delta']),f"{int(f(r,'orders_base'))} → {int(f(r,'orders_current'))}"] for r in customers[:5]])
para('优先核查13093、15523、13777等客户的历史购买间隔、订货商品和订单变化。这里只形成历史核查名单，不具备真实联系方式，也未实施触达。国家维度中英国减少47,105.48英镑；它是另一种切片，不与客户和商品贡献相加。来源：customer_changes.csv、customer_groups.csv、country_changes.csv。')
title('5. 稳健性：少数大单不是全部解释，金额分层却会改变方向')
table(['保留订单上限（英镑）','销售同比'],[[x,pct(lookup[k]['growth'])] for x,k in [('2,239.59（97.5分位）','cap_q975'),('3,000','cap_fixed_3000'),('4,008.59（原99分位）','cap_original_q99'),('5,000','cap_fixed_5000'),('5,689.58（99.5分位）','cap_q995')]])
para('4,008.59—5,689.58英镑区间订单由16单增至31单，销售增加71,878.33英镑，是放宽界限后方向反转的重要来源。因此原3.40%的下降是特定金额分层下的结果，不是与界限无关的全体普通业务结论。')
para('在原界限内，两期分别去掉最大的10张订单后仍下降3.64%；去掉两期合计金额最大的10位已识别客户后仍下降4.93%。但若事后专门剔除下降最多的10位客户，结果会转正；这只是贡献集中度诊断，不能用结果导向的删样本方式证明稳健。')
para('时间上，原界限内10月、11月分别同比下降2.86%、3.40%，9月则增长13.75%。可以说最近两个月偏弱，不能说全年持续恶化。全量有符号净额11月同比增长2.30%，取消金额减少也有贡献；取消单无法可靠关联原单，不将其硬分配到普通订单范围。')
para('来源：sensitivity.csv、order_amount_bands.csv、monthly_sales.csv、signed_month.csv。')
title('6. 现在可以提出的具体行动')
actions=[
 ['优先1：共同商品购买减少','22423、85123A等商品订单覆盖下降','核查商品可售状态、库存、曝光、替代商品与采购订单；先解释购买减少','库存、曝光、商品上下架与替代关系记录'],
 ['优先2：两期共同客户订单减少','685位客户金额下降，逐客户订单次数项为负','按贡献名单查看购买间隔、商品变化，区分临时错月与持续减少','客户关系、采购周期及后续月份数据'],
 ['优先3：检查单价变化的条件','同款单价负向贡献集中在低支持量商品','核对折扣、订单数量、客户交易条件与商品编码；不直接建议全场降价','标价、折扣与价格生效记录'],
 ['持续监控：金额分层','4,009至5,690英镑订单增长明显','同时跟踪全量及固定金额区间的订单、金额和客户，避免只报一个总增速','真实业务客户类型；若有毛利目标，还需成本数据']]
table(['行动','当前证据','建议做什么','仍缺少什么'],actions)
with (T/'action_priorities.csv').open('w') as fp:
    w=csv.writer(fp);w.writerow(['priority','evidence','action','missing_data']);w.writerows(actions)
title('7. 方法、验证与复现')
para('商品金额分解：对两期共同商品，以p=金额/件数、q=件数计算。单价项=(p1−p0)×(q1+q0)/2；销量项=(q1−q0)×(p1+p0)/2。仅本期商品计入本期全部金额，仅上期商品计入负的上期金额。两项对称分摊交互部分，合计精确等于销售变化。')
para('平均件单价分解：共同商品内部w为销量占比。价格项=Σ[(p1−p0)×(w1+w0)/2]，结构项=Σ[(w1−w0)×(p1+p0)/2]；再加入本期全集均价与共同商品均价的差，减去上期对应的差，得到全部普通订单均价变化。')
para(f'已执行{S["checks"]}项检查，包括原结果回对、逐商品加总、客户与国家对账、输入文件哈希、金额分解与SQL独立复算。数据库使用只读连接，提取前后SHA-256一致。复算从既有清洗数据库开始，本次未重新解压原始工作簿，不将其描述为全流程原始数据重跑。')
para('主分析使用捆绑Python的pandas/numpy；数据提取和图表使用现有项目Python中的DuckDB/Matplotlib，因为捆绑环境未提供这两个库。脚本不安装或修改依赖。')
commands='python3 scripts/extract_sales_deep_dive.py --output outputs/sales_deep_dive/新运行名\npython3 scripts/analyze_sales_deep_dive.py --run outputs/sales_deep_dive/新运行名\npython3 scripts/report_sales_deep_dive.py --run outputs/sales_deep_dive/新运行名'
md.append('```sh\n'+commands+'\n```');ht.append('<pre>'+html.escape(commands)+'</pre>')
para('提取入口要求新输出目录，保留旧运行。tables/保存明细和汇总，inputs/保存只读提取，queries.json保存SQL，source_manifest.json保存来源哈希，implementation/保存本次代码。当前解释属于事后描述性诊断，不识别价格或运营措施的因果效果。')
title('8. 可用于面试的准确表达')
para(f'在原金额分层口径下，进一步将销售下降拆为共同商品价格、销量与商品进出贡献；发现共同商品平均件单价下降约{pct(mix_share)}来自销量结构变化，并定位重点商品及共同客户购买减少。同时检查金额界限敏感性，发现下降并非所有界限下都成立，形成商品、客户与价格核查优先级。')
name='销售深入诊断报告'
(O/(name+'.md')).write_text('\n\n'.join(md)+'\n')
style='body{font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;color:#243342;line-height:1.75;margin:0;background:#f4f6f8}main{max-width:1080px;margin:32px auto;background:white;padding:44px 52px}h1{font-size:28px;line-height:1.4}h2{font-size:21px;color:#245b84;margin-top:36px}p{font-size:16px}table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:10px 12px;text-align:left;border-bottom:1px solid #dce3e9;vertical-align:top}th{background:#edf3f7}img{width:100%;height:auto}.table{overflow:auto}pre{white-space:pre-wrap;background:#f4f6f8;padding:16px;font-size:13px}@media(max-width:700px){main{padding:22px;margin:0}h1{font-size:23px}}'
(O/(name+'.html')).write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+name+'</title><style>'+style+'</style><main>'+''.join(ht)+'</main></html>')
impl=O/'implementation';impl.mkdir(exist_ok=True)
for name in ['extract_sales_deep_dive.py','analyze_sales_deep_dive.py','report_sales_deep_dive.py']:
    shutil.copy2(Path(__file__).parent/name,impl/name)
files=[q for q in O.rglob('*') if q.is_file() and not q.name.startswith('._') and q.name!='delivery_manifest.json']
(O/'delivery_manifest.json').write_text(json.dumps({str(q.relative_to(O)):hashlib.sha256(q.read_bytes()).hexdigest() for q in files},ensure_ascii=False,indent=2))
print(O/'销售深入诊断报告.html')
