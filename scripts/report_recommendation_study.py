"""Candidate, coverage, power and measurement design report from frozen study outputs."""
from pathlib import Path
import argparse,csv,json,html,base64,hashlib,shutil,os
os.environ.setdefault('MPLCONFIGDIR','/private/tmp/recommendation-study-mpl')
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
p=argparse.ArgumentParser();p.add_argument('--run',required=True);a=p.parse_args()
O=Path(a.run).resolve();T=O/'tables';F=O/'figures';F.mkdir(exist_ok=True)
def read(name):
 with (T/f'{name}.csv').open() as f:return list(csv.DictReader(f))
def val(r,k):return float(r[k])
def integer(x):return f'{int(float(x)):,}'
def percent(x):return f'{100*float(x):.2f}%'
S=json.loads((O/'summary.json').read_text());P=json.loads((O/'protocol.json').read_text())
C=read('selected_candidates');coverage=read('package_coverage');review=[r for r in coverage if r['period']=='review' and r['scope']=='all']
temporal=read('pair_temporal_review');lookup={(r['priority'],r['period'],r['scope']):r for r in temporal}
power=read('power_scenarios');big=next(r for r in review if r['package']=='top_20');original=review[0]
font_path=os.environ.get('RETAIL_CJK_FONT','/System/Library/Fonts/Supplemental/Arial Unicode.ttf')
font=FontProperties(fname=font_path) if Path(font_path).exists() else FontProperties(family='DejaVu Sans');plt.rcParams.update({'font.family':font.get_name(),'axes.unicode_minus':False,'font.size':11,'axes.spines.top':False,'axes.spines.right':False})
fig,axes=plt.subplots(1,2,figsize=(14,5.5),layout='constrained')
labels=['原单组','新1组','新5组','新10组','新20组'];xs=list(range(len(review)))
ax=axes[0];ax.bar([x-.18 for x in xs],[val(r,'sum_pair_anchor_buyers') for r in review],width=.36,color='#becbd5',label='各组人数直接相加（重复）')
ax.bar([x+.18 for x in xs],[val(r,'known_anchor_buyers') for r in review],width=.36,color='#245b84',label='按客户去重')
for x,r in zip(xs,review):ax.text(x+.18,val(r,'known_anchor_buyers')+60,integer(r['known_anchor_buyers']),ha='center',fontsize=10)
ax.set_xticks(xs,labels);ax.set_ylim(0,4700);ax.set_ylabel('2011年10—11月已识别入口商品买家');ax.legend(frameon=False,fontsize=9);ax.set_title('扩大覆盖后，必须扣除重复买家',loc='left')
ax=axes[1];ranks=[int(r['priority']) for r in C]
ax.plot(ranks,[100*val(lookup[(r['priority'],'selection','ordinary')],'confidence') for r in C],marker='o',ms=4,label='7—9月筛选期',color='#245b84')
ax.plot(ranks,[100*val(lookup[(r['priority'],'review','ordinary')],'confidence') for r in C],marker='o',ms=4,label='10—11月观察期',color='#b55a47')
ax.set_xticks(ranks);ax.set_xlabel('冻结候选优先级');ax.set_ylabel('自然共购率（%，剔除大额订单）');ax.set_ylim(bottom=0);ax.legend(frameon=False,fontsize=9);ax.set_title('关联延续不代表共购率保持不变',loc='left')
fig.suptitle('多商品搭配：覆盖扩大与后续表现',fontsize=17);fig.savefig(F/'recommendation_review.png',dpi=170);plt.close(fig)

events=[
 ['cart_candidate_evaluated','每次购物车变更后评估候选','event_id,event_time,received_time,user_id,cart_id,rule_version,anchor_sku,target_sku,anchor_present,target_absent,stock_ok,priority,eligible','两组同规则计算；保留不合格原因；不根据支付结果回填资格'],
 ['experiment_enrolled','用户首次合格并进入实验抽样时','experiment_id,user_id,assigned_at,arm,hash_version,traffic_share,trigger_event_id,cart_id,pair_id,rule_version','experiment_id+user_id唯一；分组与入口组合冻结；未曝光者仍留在分母'],
 ['recommendation_exposed','推荐卡实际展示','event_id,user_id,cart_id,pair_id,assigned_arm,render_success,event_time','仅实验组展示推荐卡；漏展示单独监控，不移出实验组'],
 ['recommendation_clicked','点击或加购操作','event_id,user_id,cart_id,pair_id,action,event_time','过程指标；点击不得成为主指标分母'],
 ['order_paid','支付成功','order_id,user_id,cart_id,paid_at,currency,gross_merchandise_amount,sku_quantities','通过原触发购物车归因；24小时窗口；两款实际在支付明细中均存在'],
 ['refund_or_cancel','取消或退款状态变化','event_id,original_order_id,status,event_time,refund_amount','以原订单关联；部分与全额退款都计订单事件，按订单去重；随访满14天'],
 ['assignment_quality','每日质量汇总','date,arm,eligible_users,enrolled_users,duplicate_users,missing_trigger_links,missing_order_links,late_events','检查1:1分组比例、串组、漏报、迟到与时间顺序；不可把质量异常当业务效果']]
with (T/'event_dictionary.csv').open('w') as f:
 w=csv.writer(f);w.writerow(['event','when','required_fields','validation']);w.writerows(events)
decision=[
 ['候选性质','20组为统计候选，均待商品互补性、库存、价格和展示场景审核；不能直接上线'],
 ['当前建议','先进行影子资格埋点和A/A链路检查，测量真实入组流量与主指标基线'],
 ['正式实验','统一推荐策略作为一个实验；用户级固定分流；不对20组分别要求显著'],
 ['启动效果检验条件','候选清单及优先级冻结，分流/订单/退款归因通过质量检查，实测每日新增合格用户能满足预设样本与周期'],
 ['不足时','保留链路验证交付，不反复调大MDE或改商品清单追求短周期；新方案重新版本化']]
with (T/'pilot_decision.csv').open('w') as f:
 w=csv.writer(f);w.writerow(['item','decision']);w.writerows(decision)

md=[];ht=[]
def title(x,n=2):md.append('#'*n+' '+x);ht.append(f'<h{n}>{html.escape(x)}</h{n}>')
def para(x):md.append(x);ht.append('<p>'+html.escape(x)+'</p>')
def table(headers,data):
 md.append('\n'.join(['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |']+['| '+' | '.join(map(str,r))+' |' for r in data]))
 ht.append('<div class="table"><table><thead><tr>'+''.join('<th>'+html.escape(x)+'</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>' for v in r)+'</tr>' for r in data)+'</tbody></table></div>')
title('商品推荐候选与实验可行性评估',1)
para('2026-11-29。基于UCI Online Retail II公开历史数据，沿用现有正向商品订单口径。研究完成到候选筛选、覆盖测算及实验设计；没有推荐曝光、购物车序列、库存和线上实验结果。')
title('结论：可以扩大历史覆盖，尚不能承诺短期实验可行')
para(f'从早期数据发现61,004组无向共购组合，按固定门槛审查122,008个推荐方向，43,183个方向通过筛选期条件。按新增去重机会买家贪心排序，冻结20组候选。10—11月入口商品的已识别买家由原单组139人增加至1,726人，约{val(big,"known_anchor_buyers")/val(original,"known_anchor_buyers"):.2f}倍，但这不是实验曝光人数，也不是因果增长。')
para('逐组相加会得到4,029人，实际去重仅1,726人，多算2,303次成员归属。20组中19组在后期剔除大额订单后仍同时达到至少10次共购、lift≥1.2；第1组仅9次共购，已保留负结果，没有用后期数据重新筛选。10次门槛只是支持量描述，不是统计显著性。')
para('当前优先交付是：让商品负责人审核候选是否适合搭配，建立真实购物车资格日志并做分流、归因检查。覆盖扩大并未补上真实资格流量与实验基线，不能把“组合更多”直接写成“28天内能完成实验”。')
img=F/'recommendation_review.png';md.append('![去重覆盖与跨月表现](figures/recommendation_review.png)');ht.append('<img alt="去重覆盖与跨月表现" src="data:image/png;base64,'+base64.b64encode(img.read_bytes()).decode()+'">')
title('1. 固定筛选流程与使用边界')
table(['阶段','时间','用途'],[['发现','2009-12至2011-06','共同订单≥50、覆盖至少6个月；方向入口订单≥100、lift≥1.2'],['筛选','2011-07至09','共同订单≥10、三个自然月都有共购、入口订单≥30、lift≥1.2；剔除大单后共同订单≥10且lift≥1.2'],['后期观察','2011-10至11','只报告冻结候选的表现，不删除弱候选或重排优先级']])
para('每单每SKU只计一次。自然共购率=同时含A和B的订单/含A订单；lift=自然共购率/全部订单中含B的比例。大额订单沿用历史全期99分位界限4,008.5903英镑，整单排除。因此本研究是历史稳健性检查，不声称严格还原当时可得信息。全部历史此前已被查看，不称首次独立验证。')
para('通过门槛不等于推荐有效，也不保证商品互补。候选很多且未做推荐效果的多重假设检验。选择目标是扩大去重历史机会覆盖，不是最大化未知线上收益。')
title('2. 冻结候选：数据筛选之后，还需要商品场景审核')
para('排序只使用7—9月数据：每一步选择增加最多不同“买过A、但至少一张订单未同买B”的客户的方向；并列按新增入口买家、普通订单共购量、全量共购量及商品编码排序。一个入口只保留一个推荐，不重复选反向商品对。20组是预设展示上限，不是最优组数。')
table(['序号','入口商品A','推荐商品B','筛选期共购率','后期普通订单共购数','后期lift'],[
 [r['priority'],r['a']+' '+r['anchor_description'].strip(),r['b']+' '+r['target_description'].strip(),percent(r['selection_confidence']),integer(lookup[(r['priority'],'review','ordinary')]['joint_orders']),f"{val(lookup[(r['priority'],'review','ordinary')],'lift'):.2f}"] for r in C])
para('候选包括家居饰品、购物袋等跨品类组合；例如烛台到挂式收纳袋的共购不自动意味着适合推荐。它可能反映采购型客户或共同偏好，需要审核商品用途、替代关系、可售状态和展示位置。第1组后期支持量不足也表明，按覆盖排序不等于稳定性最优。审核后的上线清单需另行冻结，不能套用本清单的覆盖数字。')
para('完整证据：selected_candidates.csv、candidate_audit.csv、eligible_candidates.csv、pair_temporal_review.csv、pair_monthly.csv；所有剔除理由均留存。')
title('3. 覆盖：去重增加明显，但不等于可参与实验的人数')
table(['方案','组合数','直接累加买家','去重入口买家','历史机会买家','此前未观察到入口购买者'],[
 ['原单组' if r['package']=='original_pair' else '冻结前'+r['pairs']+'组',r['pairs'],integer(r['sum_pair_anchor_buyers']),integer(r['known_anchor_buyers']),integer(r['opportunity_buyers']),integer(r['buyers_not_observed_with_anchor_before_period'])] for r in review])
para('上表均为2011年10—11月61天。“入口买家”指买过任一入口商品的已识别客户；“历史机会买家”指期间至少有一张订单含某A而不含其B。两项均按客户去重，但后者可以包含早前自然共购过的客户，不能解释为从未买过B或新增需求。未识别客户没有被伪造为新用户。')
para('扩大到20组后，1,726位入口买家中只有340位在此前历史里未观察到购买任一这些入口商品。每个时间段重新计算的首次购买人数，不是可无限持续补充的新入组人数。长期实验每人只入组一次，覆盖存在耗尽风险。')
ordinary=[r for r in coverage if r['period']=='review' and r['scope']=='ordinary']
table(['方案','剔除大额订单后的入口买家','剔除大额订单后的历史机会买家'],[[r['package'],integer(r['known_anchor_buyers']),integer(r['opportunity_buyers'])] for r in ordinary])
para('不能将后期买家数除以61天所得的日均值，当成真实资格事件到达率。历史只有已成交订单，缺少弃购、加购先后和可售状态；它既不是真实资格人数的上界，也不是下界。来源：package_coverage.csv。')
title('4. 为什么多组方案不能继续套用原单组52.33%的基线')
para('原单组在完整两年内首张入口订单的自然共购率为314/600=52.33%，SQL已独立复算；在后两个月变为89/139=64.03%。时间和范围改变，代理基线也会改变，更不能直接沿用到新的20组方案。')
para(f'20组方案中，{integer(big["ambiguous_first_anchor_users"])}位买家的首张入口订单同时含多个入口商品。若机械使用固定优先级从最终购物篮选择一组，首单共购仅{integer(big["first_anchor_both"])}人；若在该订单所有可能入口里选择，含推荐商品人数可从{integer(big["first_anchor_min_possible_both"])}到{integer(big["first_anchor_max_possible_both"])}人不等。这是最终购物篮下的规则归属歧义范围，不是真实转化率置信区间。')
para('部分方向的推荐目标同时是优先级更高的入口：例如红色购物袋→白色心形烛台，而烛台本身又是更高优先级入口。用最终订单反推首次触发会系统性改变归属，甚至在10组方案中得到零共购代理。零值不证明真实转化率为零，不能据此用正态公式给出有效样本量。')
para('因此正式规划使用下一节明确标注的真实触发基线假设，等待无推荐的影子日志替换。proxy_scale_comparison.csv仅保留机械代理测算和无效状态作审计，不作为排期或上线依据。真实首次触发必须由事件时间记录；同一时刻多个合格方向才按冻结优先级裁决。')
title('5. 样本需求：先反算每天至少需要多少新增合格用户')
para('双侧两独立比例检验的正态近似，显著性水平5%、功效80%、两组1:1。主规划沿用相对提升5%；10%、20%仅为敏感性情景，不能为了缩短周期将它们当作预期效果。假设真实对照转化率5%、10%、20%，均非历史数据估计。')
grid=[r for r in power if r['relative_mde']=='0.05' and r['recruitment_days']=='28' and r['traffic_share'] in ['0.1','1.0']]
table(['假设对照率','相对提升','每组人数','两组合计参与比例','28天招满所需每日新增合格用户'],[[percent(r['p0']),percent(r['relative_mde']),integer(r['n_per_arm']),percent(r['traffic_share']),integer(r['required_daily_new_eligible'])] for r in grid])
para('参与比例指从所有合格用户中抽取进入两组的合计比例；例如10%参与意味着每组约5%。100%参与仍是半数对照、半数实验，不是全部用户收到推荐。')
chosen=[r for r in power if r['p0']=='0.2' and r['recruitment_days']=='28' and r['traffic_share']=='1.0']
table(['假设对照率20%，100%参与','绝对提升（百分点）','每组人数','28天所需每日新增合格用户'],[[f"相对提升{percent(r['relative_mde'])}",f"{100*val(r,'absolute_mde'):.1f}",integer(r['n_per_arm']),integer(r['required_daily_new_eligible'])] for r in chosen])
para('即使假设相对提升20%、对照率20%、100%参与，也需要每天至少121位新增合格用户才能28天招满。作为量级参考，20组在后期每天约28.30位期内去重入口买家，全站同期也仅2,405位不同已识别买家；两者都不能替代真实资格流量。现有记录不支持承诺几周内完成有效性检验。')
para('完整表覆盖3种假设基线×3种提升幅度×3种参与比例×28/56天，共54种情景。人数是独立用户，重复触发不增加样本。招募完成后最多再等待24小时主指标转化及14天退款观察，不将招募期当成完整实验结束时间。来源：power_scenarios.csv。')
title('6. 统一推荐策略的实验方案')
table(['要素','设计'],[
 ['资格','已识别用户将A加入购物车；当前购物车不含对应B，A/B均可售。两组用同一规则检查。'],
 ['首次归属','按最早真实合格事件确定入口；同一事件同时命中多个方向按冻结优先级选择。用户入组后不换商品对，不二次入组。'],
 ['分流','按实验ID和稳定用户ID固定哈希分组，1:1。参与抽样与组别分配分别固定；跨会话和跨商品对保持组别。'],
 ['对照与实验','对照保持原购物车，实验展示一次冻结商品对的推荐入口；两组价格、优惠与其他推荐条件一致。'],
 ['唯一主指标','首次触发后24小时内，触发购物车支付且同时包含冻结A/B的用户数÷全部入组用户。未曝光、未点击、未支付仍留在分母。'],
 ['经营辅助','每入组用户成交额、支付订单客单价；同时观察，避免因低金额订单流失造成客单价虚增。'],
 ['护栏','24小时购物车支付率；随访满14天的归因支付订单取消/退款率。业务容忍线需上线前确定，当前不虚构阈值。'],
 ['分析','整体策略进行一次主检验；分商品对结果只作探索性描述，不对20个小组分别承诺显著。按原分组报告差值和95%区间。'],
 ['停止与扩展','预先冻结样本、时长和质量规则，不按每日显著性提前停；候选或优先级变更需新版本，不能混入原实验结果。']])
para('选择多组推荐作为一个策略，能减少流量被拆散，但不能消除不同商品对的效果差异。资格规则与归属在两组一致，并在推荐展示前确定；需要监控不同商品对的入组构成，必要时预先规定分层分析。')
title('7. 埋点与启动检查清单')
table(['事件','触发时点','必需字段','核验重点'],events)
para('上线前先让两组都保持原体验，连续记录覆盖至少完整周的资格和订单链路；观察每日首次合格用户数、真实主指标基线、跨用户与跨商品对重复、分组比例及归因漏报。按真实流量与业务可接受效果重算样本。A/A用于检查链路和分流，不要求“p值不显著”作为正确性的唯一证据。护栏若精度不足，不默认其安全。')
table(['决策项','当前结论'],decision)
title('8. 验证与复现')
para(f'本次完成{S["checks"]}项流程检查，以及40项从原清洗数据库独立SQL复算的覆盖检查，覆盖1/5/10/20组、全量/普通订单范围的入口订单、去重买家、机会买家、重复归属与首单共购。另回对原单组1,412次共购、600位买家及314位首单共购，复算原每组5,701人的样本量。')
para('源数据库只读提取，前后哈希一致。原始清洗、旧报告和销售深入诊断保留；本次未重提取原始Excel。协议、候选清单在后期统计前保存，冻结哈希与源码快照一并交付。所有分析都是已查看历史上的回顾性扩展，没有线上收益结论。')
commands='python3 scripts/extract_recommendation_study.py --output outputs/recommendation_feasibility/新运行名\npython3 scripts/analyze_recommendation_study.py --run outputs/recommendation_feasibility/新运行名\npython3 scripts/verify_recommendation_study.py --run outputs/recommendation_feasibility/新运行名\npython3 scripts/report_recommendation_study.py --run outputs/recommendation_feasibility/新运行名'
md.append('```sh\n'+commands+'\n```');ht.append('<pre>'+html.escape(commands)+'</pre>')
para('本次分析使用捆绑Python的pandas/numpy，提取、独立SQL及绘图使用已有项目Python的DuckDB/Matplotlib；未安装或修改依赖。提取入口拒绝覆盖已有目录。完整结果位于tables/，来源位于inputs/，实现快照位于implementation/。')
title('9. 项目可准确表达的新增价值')
para('把单商品对推荐扩展为20组冻结候选，按客户去重发现后期历史入口覆盖从139人扩大至1,726人，避免将各组4,029次买家归属重复计数；检查跨月关联、大额订单敏感性及首次触发歧义，并反算实验流量要求，形成候选审核、埋点和统一策略实验方案。未宣称实际推荐增量或实验已经可上线。')
name='商品推荐候选与实验可行性报告'
(O/(name+'.md')).write_text('\n\n'.join(md)+'\n')
style='body{font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;color:#243342;line-height:1.75;margin:0;background:#f4f6f8}main{max-width:1120px;margin:32px auto;background:white;padding:40px 48px}h1{font-size:28px;line-height:1.4}h2{font-size:21px;color:#245b84;margin-top:34px}p{font-size:16px}table{border-collapse:collapse;width:100%;font-size:13px}th,td{padding:9px 10px;text-align:left;border-bottom:1px solid #dce3e9;vertical-align:top;overflow-wrap:anywhere}th{background:#edf3f7}img{width:100%;height:auto}.table{overflow:auto}pre{white-space:pre-wrap;background:#f4f6f8;padding:16px;font-size:13px}@media(max-width:700px){main{padding:20px;margin:0}h1{font-size:23px}}'
(O/(name+'.html')).write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+name+'</title><style>'+style+'</style><main>'+''.join(ht)+'</main></html>')
impl=O/'implementation';impl.mkdir(exist_ok=True)
for script in ['extract_recommendation_study.py','analyze_recommendation_study.py','verify_recommendation_study.py','report_recommendation_study.py']:shutil.copy2(Path(__file__).parent/script,impl/script)
files=[p for p in O.rglob('*') if p.is_file() and not p.name.startswith('._') and p.name!='delivery_manifest.json']
(O/'delivery_manifest.json').write_text(json.dumps({str(p.relative_to(O)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},ensure_ascii=False,indent=2))
print(O/(name+'.html'))
