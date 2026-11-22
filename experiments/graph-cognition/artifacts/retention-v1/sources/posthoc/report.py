import json,gzip
from pathlib import Path
run=Path('/private/tmp/trilobite-graph-e3b-confirm')
s=json.loads((run/'summary.json').read_text());g=json.loads((run/'gates.json').read_text());v=json.loads((run/'verification.json').read_text())
with gzip.open(run/'results.json.gz','rt') as f:rows=json.load(f)
name={'full_all':'全核心/全部回放','full_past':'全核心/旧任务均衡','relation_all':'关系隔离/全部回放','relation_past':'关系隔离/旧任务均衡'}
def pct(x):return f'{x*100:.2f}%'
def table(header,lines):return '| '+' | '.join(header)+' |\n|'+ '|'.join('---' for _ in header)+'|\n'+'\n'.join('| '+' | '.join(a)+' |' for a in lines)+'\n'
passed=[name[k] for k,x in g.items() if x['passes']]
text='# E3b：学习状态边界与旧任务回放（experimental）\n\n日期：2026-11-22。版本：0.4.116→0.4.117。正式20轨迹及复核完成。整体冻结门槛通过方式：'+('、'.join(passed) if passed else '**无，四方式均失败**')+'。仅本轮同规则族固定阶段顺序先导，不代替完整E3或应用准入。\n\n'
text+='## 方案与冻结\n\n冻结提交：`8a9bd2ec3eb48eede1c31a144a194450a37ba352`。[协议](../design/2026-11-22-graph-cognition-retention-e3b.md)与[机器协议](../../experiments/graph-cognition/protocol-retention.json)先提交，再执行开发与正式。旧E3a源码、归档和失败保持。\n\n'
text+='同五个J7 softmax基础权重，比较全核心3950参数/当前关系258参数与全部反馈回放/排除当前任务并均衡旧任务回放的2×2条件。每阶段192世界576反馈，四阶段2304；每批24先预测后揭示、6优化步，每步24当前+24回放。base/A/B/C各保留16，总≤64反馈且≤1MiB序列化内容；当前工作批、参数/Adam及RNG元数据另计。无中间节点标签、真值表或测试反馈进入训练。\n\n'
text+='规则语义与A/B/C/A2顺序仍与E3a同一套；全部图、顺序、锚点/记忆种子更换。正式新图22组1824记录、1536唯一世界，含576个独立新隐藏世界，A2和修订组合为同事实重标。开发只有train/dev及旧J7开发回归，seed0重复不算新证据。新生成分布改变，主要结论来自本轮匹配四组，不直接把E3a分数与本轮相减。\n\n'
text+='## 冻结门槛\n\n'
keys=[('acquired_iid_and_long','刚学取得含长图'),('new_sensitive_gain','新规则敏感增益'),('final_valid_tasks','最终有效任务'),('retention_per_seed','有效旧任务保持'),('correction','同事实纠正'),('unseen_rule_cooccurrence','未共同训练关系组合'),('j7_regression','最终完整J7回归'),('passes','整体评分')]
text+=table(['检查']+[name[k] for k in name],[[label]+['通过' if g[k][key] else '失败' for k in name] for key,label in keys])
text+='\n沿用E3a：目标宏F1均值≥80%、六题≥70%、敏感≥80%，各项种子底线70%；有效旧任务六题退步≤5个百分点；纠正及组合另有变化题/共同敏感门槛和完整J7基础/成对门槛。模型评分与证据核验分别成立才可更新本轮feature；旧E3a不因新轮结果改变。\n\n'
text+='## 新规则取得与最终保持\n\n下表是各任务刚学完时的敏感查询准确率，普通/长图均给五种子均值与最差。节点ID和实例未见，不代表规则族或任务顺序未见。\n\n'
lines=[]
for mode in name:
 cp=s['models'][mode]['checkpoints']
 for i,t in enumerate(('A','B','C','A2'),1):
  a=cp[str(i)]['new']['test/'+t]['sensitive_accuracy'];b=cp[str(i)]['new']['long/'+t]['sensitive_accuracy']
  lines.append([name[mode],t,pct(a['mean'])+' / '+pct(a['min']),pct(b['mean'])+' / '+pct(b['min'])])
text+=table(['方式','刚学任务','普通 均值/最差','长图 均值/最差'],lines)
text+='\n最终仍有效B的结果（A2修订之后），以及A/B/C有效旧规则的冻结保持比较中的最大单种子退步：\n\n'
f=json.loads((run/'failure_analysis.json').read_text())
lines=[]
for mode in name:
 cp=s['models'][mode]['checkpoints'];a=cp['4']['new']['test/B']['sensitive_accuracy'];b=cp['4']['new']['long/B']['sensitive_accuracy']
 lines.append([name[mode],pct(a['mean'])+' / '+pct(a['min']),pct(b['mean'])+' / '+pct(b['min']),f"{f['models'][mode]['largest_valid_old_drop']*100:.2f}个百分点"])
text+=table(['方式','最终B普通 均值/最差','最终B长图 均值/最差','最大A/B/C保持六题退步'],lines)
text+='\n“past”同时改变当前任务排除与旧桶均衡，不能分解各自独立作用。关系隔离的保持由冻结旧核心/槽保证；纯旧任务不含当前新关系，旧样例损失可能对活动槽无梯度。因此其旧知识保持不能归功于回放本身。全部失败明细和逐种子保持比较见`failure_analysis.json`，不能用均值掩盖底线失败。\n\n'
text+='## 纠正与共同使用\n\n'
lines=[]
for mode in name:
 d=s['models'][mode]['correction'];cp=s['models'][mode]['checkpoints']['4']['new']
 lines.append([name[mode]]+[pct(d[p]['before']['mean'])+'→'+pct(d[p]['after']['mean']) for p in ('test','long')]+[pct(cp['corrected_cross/'+k]['joint_sensitive_accuracy']['mean']) for k in ('AB','BC','CA')])
text+=table(['方式','普通纠正前→后','长图纠正前→后','修订AB共同敏感','修订BC共同敏感','修订CA共同敏感'],lines)
d=s['models']['full_all']['correction']
text+=f"\n纠正仅统计同事实真值变化的查询：普通{d['test']['changed_worlds']}世界{d['test']['changed_queries']}条，长图{d['long']['changed_worlds']}世界{d['long']['changed_queries']}条。修订由明确版本事件触发，不是自动发现漂移。组合表仅显示最终共同敏感均值，完整验收还检查修订前及F1/六题/各种子底线。\n\n"
text+='## 原J7的阶段变化（补充描述，不改冻结门槛）\n\n'
lines=[]
for mode in name:
 cp=s['models'][mode]['checkpoints']
 lines.append([name[mode]]+[pct(cp[str(i)]['old']['combined']['six_correct']['mean']) for i in range(5)])
text+=table(['方式','初始','学A后','学B后','学C后','修订A后'],lines)
text+='\n这里是最难组合六题全对的五种子均值。原冻结门槛要求最终完整J7回归通过；中途成绩也列出，避免最终恢复掩盖阶段性退步。它不是新增验收门槛，应用中持续可靠性仍应单独验证。全核心/全部回放最终J7失败仅来自未见组合加入两条中性前提时的目标变化率1.15%超过1%底线，不能解释为所有旧逻辑能力失效；全核心/旧任务均衡还在多输入组未知误判约5.31%–5.80%超过5%，并有多项成对稳定性失败。完整展开见`j7_failure_analysis.json`。\n\n'
text+='## 数据与学习状态核验\n\n'
coverage=json.loads((run/'coverage.json').read_text())
text+='双oracle、数据重新生成、冻结Git对象及三种篡改负控制通过。训练/开发/隐藏输入查询键两两无交集，与旧E3a全部图输入也无交集；配对重标的重复输入在各自评测时段内有意保留，未算独立世界。\n\n'
text+='修复A2诊断分母：半数分层世界不变，诊断半组分为修订变化/修订后相对恒等敏感两类。A2普通/长图独立初始敏感世界为'+str(coverage['test/A2']['joint_sensitive_initial_worlds'])+'/'+str(coverage['long/A2']['joint_sensitive_initial_worlds'])+'（下限24/12）；修订后的AB/BC/CA为'+ '/'.join(str(coverage['corrected_cross/'+k]['joint_sensitive_initial_worlds']) for k in ('AB','BC','CA'))+'（每组下限12）。各组分母见coverage/data_audit；重复恢复时刻不是独立世界。\n\n'
text+='新训练脚本在阶段配置和优化步边界清空全部梯度，只裁剪活动参数；检查点显式要求cleared边界，恢复Adam深拷贝避免改动已加载状态。它支持完整步边界，不支持半次反传，也不是修复旧E3a检查点。\n\n'
text+=f"111项实现检查通过；100阶段检查点及最终完整J7基础/成对预测，{v['scalar_node_outputs']:,}节点标量输出完全回放一致。四阶段开始/中段各一个位置，共{len(v['exact_learning_continuations'])}个正式下一批更新及训练receipt精确复现；开发seed0四方式20阶段状态/trace/曲线一致，另32开发切点精确。非任意切点、异设备或驻留h/dirty/边缓存恢复。\n\n"
peak=max(t['memory_bytes'] for r in rows for d in r['models'].values() for stage in d['stages'] for t in stage['trace'])
text+=f"反馈桶峰值序列化内容{peak}字节；阶段末峰值{v['max_feedback_memory_bytes']}字节，均非进程RSS。正式/开发状态、原预测、学习曲线、回放桶计数、来源hash和环境见归档。111实现检查不替代全轨迹回放。\n\n"
text+='一次正式启动在导入OpenMP时因沙箱共享内存错误退出，当时尚未生成正式数据/模型；同一冻结源码改在允许访问本机共享内存的环境重启。失败日志保留；未修改训练方案、种子、步数或门槛，不联网、不接LLM/产品。运行耗时包括阶段训练/开发曲线/评估/符号参考，排除初始评估和最终完整旧J7评估，不是线上延迟基准。\n\n'
text+='## 解释与后续\n\n本轮最接近完整要求的是**关系隔离＋全部反馈回放**：新规则取得、有效旧知识保持、纠正、最终有效任务及J7回归均通过，只在AB关系共同使用的最差种子失败。修订前AB共同敏感均值77.14%、最差63.49%（seed4）；修订后均值81.33%、最差64.44%（seed2），平均达到75%却未过每种子70%的底线。这说明“分别会用A/B”还不能保证“把A/B稳定组合起来用”。新数据增强修订后诊断覆盖，不能用它与E3a直接相减归因。\n\n在新学A/B/C的保持比较中，全核心/全部回放最大退步20.83个百分点（seed3，学C后B普通六题95.83%→75.00%）；全核心/旧任务均衡为27.08个百分点（seed1，修订A后B长图91.67%→64.58%）。旧任务均衡政策在本轮没有改善整体结果，不能声称多回放旧任务就解决了遗忘。两种全核心方式最终完整J7回归也失败；关系隔离两组保持原J7不变，但这由外部冻结保证。\n\n对研究目标的推进：完整学习边界恢复得到修正并单独核验；在固定小规则族里，取得/保持/纠正可以同时达到预设子标准。主要下一步应转向**未共同训练关系的组合泛化**，而不是继续增加旧样例比例。候选解释包括单关系误差累积，以及新关系产生的潜状态未与后续关系的输入表示对齐；本轮没有证明哪种机制主导。先在新的开发诊断上定位首个错误节点/潜状态，再比较语义表示约束或组合一致性方法，重新冻结新确认集。维持旧知识与J7回归、反馈/记忆预算以及修订测试，不能在本确认集上调参或放宽种子底线。\n\n'
text+='符号参考仍提前知道六种候选变换及准确旧算子，属于强先验可辨识性参照，不计作神经通过或神经实现必要性的证明。图节点和事件调度不是生物神经元机制；本轮仍无SNN脉冲优势、开放任意规则学习或真实应用证据。\n\n'
text+='![E3b对照图](../../experiments/graph-cognition/artifacts/retention-v1/results.png)\n\n图为五种子均值，需与最差种子及失败项一同看。\n\n[归档清单](../../experiments/graph-cognition/artifacts/retention-v1/manifest.json) · [冻结评分](../../experiments/graph-cognition/artifacts/retention-v1/gates.json) · [汇总](../../experiments/graph-cognition/artifacts/retention-v1/summary.json) · [复核](../../experiments/graph-cognition/artifacts/retention-v1/verification.json)。复现用`retention_run.py --phase development`、`--phase confirm`、`retention_review.py`、`retention_analyze.py`；独立实验venv与J7归档是依赖，输出用全新绝对路径。\n'
Path('/Users/wuguirong/sourceCode/trilobite/docs/testing/2026-11-22-graph-cognition-retention.md').write_text(text)
print('report generated')
