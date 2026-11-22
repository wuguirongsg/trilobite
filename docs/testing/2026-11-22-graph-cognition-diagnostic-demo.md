# E3c-D诊断与首个真实依赖实例

日期：2026-11-22。状态：**experimental / implemented研究工具**。版本0.4.117→0.4.118。两项工程验收完成，不代表E3b组合或R/E/S/V应用验收通过。

已完成一个真实输入可运行实例：读取本地实验Python的包元数据→明确版本约束规则→图计算→返回事实依据与结论→保存环境快照并离线重放。固定模型没有更新参数。与此同时，新开发图诊断把后续研究重点进一步收窄。

## 真实实例结果

用户选择软件依赖与环境兼容性。检测解释器为`/private/tmp/trilobite-graph-e1-venv/bin/python`（Python3.12.7），不是Trilobite运行侧车环境。以下仅判断直接基础依赖与Python版本声明；不认证传递依赖、extras、ABI、网络或功能运行。

| 真实软件包 | 显式规则基线 | 五个固定神经模型 | 假设撤销一条证据→补回 |
|---|---|---|---|
| Torch 2.5.1 | 满足声明约束 | 5/5一致 | 全部未知→满足 |
| Matplotlib 3.9.2 | 满足声明约束 | 5/5一致 | 全部未知→满足 |
| Streamlit 1.37.1 | 不满足声明约束 | 5/5一致 | 全部未知→不满足 |

实际发现Streamlit声明`rich>=10.14,<14`，安装版本却为15.0.0。独立`pip check`退出1并报告同一冲突。未安装、卸载或修改任何软件。

实际观察只有3个软件包，15/15是五模型重复的一致次数，不是15个独立案例。另30/30是相同图中内存证据撤销/恢复的假设分支，不是真实重装或额外现场任务。Streamlit问题在选择演示包之前已由pip check看到，因此结果是诊断演示，不是盲测准确率。

适配器使用packaging比较版本、评估环境marker，把满足/不满足/未知事实编成48节点二叉AND图（本次9/11/20事实）。神经图只组合事实状态，读取不到版本字符串和原始标签。URL/extras解析不全记未知，超过24事实明确拒绝，防止截断后给确定结论。基线直接计算AND，并与图oracle交叉核对。

**对目标的帮助**：证明真实信息可以进入现有计算核心，来源、观察/假设、结论和快照能形成可重放链路。**没有证明**神经网络学习了软件兼容规律、优于规则或LLM、适合生产。这个任务已可由规则可靠完成，所以规则是当前实用判定入口；神经输出用于旁路研究比较。

可读实测明细：[demo.md](../../experiments/graph-cognition/artifacts/diagnostic-demo-v1/dependency/demo.md)；[环境原始快照](../../experiments/graph-cognition/artifacts/diagnostic-demo-v1/dependency/environment.json)；[全部结果](../../experiments/graph-cognition/artifacts/diagnostic-demo-v1/dependency/results.json)。

## 固定权重组合诊断

沿用E3b关系隔离＋全部回放五种子阶段3/4共10个固定检查点。384个全新开发图，六结构×深度2/4×32图，原/修订规则配对共768记录，初始/撤销/恢复三查询；总11520查询、552960节点类别输出。中间oracle只作评分与诊断，没有额外训练、没有替换神经状态。

下表为三个时刻的目标类别正确率，五种子均值/最差。它不是E3b的记忆＋目标六题全对指标；这是开发诊断分布，也不能代替原确认集或原70%底线验收。不同组虽控制深度/输入规模，仍非逐世界匹配因果对照。

| 结构 | 深度 | 修订前 均值/最差 | 修订后 均值/最差 |
|---|---:|---:|---:|
| 旧→A | 2 | 96.88% / 92.71% | 99.38% / 97.92% |
| 旧→A | 4 | 94.79% / 89.58% | 95.62% / 92.71% |
| 旧→B | 2 | 95.21% / 89.58% | 95.21% / 89.58% |
| 旧→B | 4 | 79.79% / 71.88% | 79.79% / 71.88% |
| A→B | 2 | 93.96% / 81.25% | 93.54% / 91.67% |
| A→B | 4 | 86.25% / 83.33% | 84.17% / 81.25% |
| B→A | 2 | 97.29% / 92.71% | 89.38% / 73.96% |
| B→A | 4 | 94.79% / 87.50% | 90.42% / 86.46% |
| 平行分支 | 2 | 92.08% / 87.50% | 94.79% / 92.71% |
| 平行分支 | 4 | 87.92% / 82.29% | 89.79% / 83.33% |
| 同门汇合 | 2 | 94.17% / 91.67% | 96.67% / 95.83% |
| 同门汇合 | 4 | 82.50% / 79.17% | 92.71% / 90.62% |

三个有用发现：

1. 深层旧→B本身只有79.79%目标查询均值，最差71.88%；三时刻全对最差65.63%。修订A前后，此组全部节点预测严格相同，符合参数隔离预期，也说明B的既有不足不会靠修订A自动消失。
2. 974次目标错误中，637次（65.4%）其余祖先节点的类别读出全部正确。不能把全部失败解释为上游已读错；但“类别正确”并不意味着16维内部向量适合下游使用，也不能直接排除当前门/关系的局部错误。
3. 失败集中在某些状态：深层旧→B正支持类正确率57.78%（78/135模型重复查询）；深层A→B正支持类修订前65.00%、后55.00%。修订后浅层B→A的冲突类只有79.39%。须看类分布，不能只看总体平均；这些重复计数不用于独立样本置信区间。

首个读出差异、潜状态类中心/离散度、目标注意力熵和消息范数均已存档。全体正确/错误查询的平均目标注意力熵分别约0.435/0.378，但结构、入度和类别混杂，不能据此认定注意力竞争是根因。部分目标正确时也有上游读出差异，因此首差深度统计不是“导致目标错误”的直接统计。

**机制结论仍为inconclusive**：开发观察支持检查“关系输出的内部表示与下游计算接口”，没有唯一地区分潜状态不匹配、局部门组合错误与注意力竞争；没有证据宣布已定位全部根因。源码/事件oracle一致与复现不等于排除所有模型实现错误。

## 证据与复现

源代码先冻结为`52804bc3`。完整运行后仅修复Git元信息依赖启动目录的问题，再冻结为`5e274484`；模型、种子、任务、指标和门槛不变，从`/private/tmp`完整运行及重跑。早期运行保存在`initial/`，修复前后预测和摘要一致。

- 117项研究回归通过，含六项新结构、双真值、无标签输入泄漏、观察hook逐值不变、元数据/marker/未知与图适配边界检查。
- 正式归档两次独立诊断运行，全部输入、552960节点类别预测、汇总及潜状态统计一致；观察hook与普通模型输出严格一致，10个检查点及推理前后参数不变。
- 环境快照离线重放的事实、计算图、规则和神经输出全部一致；四次主运行共92文件的清单完整并通过SHA检查，原E3b档案577文件保持原哈希。
- 768记录结构逐项核对，384独立输入配对一致，与原E3b已保存图无完全相同输入；此检查不声称图同构独立或语义分布独立。
- 副本中修改实际存在的`diagnostic/summary.json`，审计明确拒绝；原档案未被修改。

完整源/输入/模型/输出：[归档](../../experiments/graph-cognition/artifacts/diagnostic-demo-v1/manifest.json)，[审计摘要](../../experiments/graph-cognition/artifacts/diagnostic-demo-v1/audit.json)，[验证回执](../../experiments/graph-cognition/artifacts/diagnostic-demo-v1/validation.json)。

用当前实验环境执行，输出必须是尚不存在的绝对路径；可从任意目录启动：

```bash
/private/tmp/trilobite-graph-e1-venv/bin/python /Users/wuguirong/sourceCode/trilobite/experiments/graph-cognition/dependency_demo.py --output /private/tmp/my-dependency-demo
```

不再读取环境、仅重放已保存案例：

```bash
/private/tmp/trilobite-graph-e1-venv/bin/python /Users/wuguirong/sourceCode/trilobite/experiments/graph-cognition/dependency_demo.py --snapshot /Users/wuguirong/sourceCode/trilobite/experiments/graph-cognition/artifacts/diagnostic-demo-v1/dependency/environment.json --output /private/tmp/my-dependency-replay
python3 /Users/wuguirong/sourceCode/trilobite/experiments/graph-cognition/diagnostic_audit.py --archive /Users/wuguirong/sourceCode/trilobite/experiments/graph-cognition/artifacts/diagnostic-demo-v1
```

完整诊断重跑用同目录`diagnostic_run.py --output /ABS/NEW_DIR`；代码/协议/父档案须符合冻结哈希，归档含源码副本，未来修改实验代码后需使用对应冻结版本。上述解释器是本机现存环境，并非已发布可跨机器安装的产品包。

## 下一步：针对性诊断与真正学习任务

不据本开发结果启动更多盲目训练。先做一个小型匹配潜状态干预：保持图、事实与目标真值，比较同类别但来自旧关系/新B的上游表示；将待测表示替换为匹配参考，并设同范数随机替换/错误类别替换对照。若能稳定修复下游错误且不破坏原正确题，才支持表示接口假说，再冻结单项修复及新确认集。使用oracle选择诊断参考必须明确标注特权干预，不能当正常模型成绩。当前未执行该干预。

真实任务线下一步应从“检查已声明版本范围”转向“预测未声明的集成兼容结果”：输入当时可见版本/配置/依赖及历史实际测试反馈，先预测未见组合，实际测试完成后才能反馈学习，时间/项目隔离。标签须来自真实独立运行，不能由LLM或同一规则生成。对照至少有显式规则、历史案例检索、简单非图增量学习器；若要主张辅助LLM价值，再加相同资料/反馈预算的冻结LLM。未获得此类标签前不声称领域持续学习或优势。

R：J7窄受控通过，新关系组合未整体过；E：驻留隐藏状态/边缓存任意切点恢复未验；S/V：真实规模可靠性及相对强基线的价值未验。两个新feature仅标诊断工程与演示链路完成，E3b仍false。没有LLM调用、没有产品接入、没有改变原验收门槛。

方法文档：[packaging specifiers](https://packaging.pypa.io/en/stable/specifiers.html)、[pip check](https://pip.pypa.io/en/stable/cli/pip_check/)。执行协议见[运行卡](../design/2026-11-22-graph-cognition-diagnostic-demo.md)。
