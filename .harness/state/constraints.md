# 工作中新增约束

- [2026-12-16] 用户明确要求语音发起观察即启动采集及条件判断，不再要求应用内第二次点击确认。系统首次设备权限和具体窗口选择仍是技术依赖。0.4.157 使用独立预览窗口，收起工作台可继续观察，关闭预览立即停止。旧的“隐藏工作台必停观察”仅适用于旧内嵌界面。

- [2026-12-16] 摄像头变化不能复用桌面小字门限。0.4.156 使用亮度漂移校正及 2% 像素变化门限，超小物体和极短动作仍可能漏检。Jev 为外部图片判断服务，确认界面展示实际模型，不将其描述成本地识别。换引擎导致原目标授权失效，不能静默转发。实机业务验收仍待执行。

- [2026-12-15] 语音单次识屏、持续观察和定时检查各有独立回执。当前工作台的观察功能没有语音启动工具，macOS 原生单窗口选择还会排除同应用主窗口。核对定时承诺应读实际规则及下次触发时间，daily 加 count=2 表示跨两天各一次。

- [2026-12-14] 语音会话关闭会停止前台对话和采音，并清理其工具作业。独立观察不能挂靠同一语音回合。退出实时协作仅保留仍有效的独立授权，不能重新开启用户已关闭的设备或恢复过期动作。见 `docs/design/2026-12-14-observation-and-voice-plan.md`（提案）。

- [2026-12-14] 实时音视频 ReAct 需分开核验帧是否送达当前推理轮、工具是否完成、工具执行时能否继续对话。千问 WebSocket 图像随音频提交，豆包超出 2 FPS 可直接丢帧。凡依赖界面结果的后续动作需同源新观察，服务端取消回复不能撤销本地已提交动作。官方文档核对，未实测，见 `.harness/registry/decisions/2026-12-14.md`。

- [2026-12-07] Windows语音安全文件读取、Office/PDF读取与部分索引核验仍受POSIX句柄实现限制；不得因主Agent文件工具已通过而扩大验收结论。CEF Windows宿主、网页文件选择和打包应分别验收；恢复能力须补平台安全实现，不能取消边界。原生探针及环境阻塞记录见 docs/testing/2026-12-07-windows-adaptation-audit.md。

- [2026-12-03] 0.4.143：语音近音项目名先查真实候选，有歧义才用是非/编号选择；短答只接最近助手未答闭合问题，不等同危险操作授权。预检查not_submitted与提交unknown必须分开，前者纠正后可首次提交，后者禁止盲目重发。原生ASR与模型效果仍待验证。

- [2026-12-03] 0.4.142：执行前短回复复用现有播放确认，失败/插话不启动工具；不额外请求授权。工具上限40仍按需加载，跨发言恢复不重放任务；文件正文过期/范围变化仍需核对。能力、证据与最近已播进度分开保留，不能把工具未加载说成不存在。605语音/31前端回归通过，原生组合与持久checkpoint仍待验证。

- [2026-12-03] VERIFY：语音ReAct不得覆盖上游已装配附件上下文；能力存在、已装载、授权和当前可执行状态须分开。跨轮证据索引不能等同于最后6个任务或最近20条口播文本，文档打开/页号/播放进度须关联实际项目与Host回执。当前缺口已复现但未修复，见 docs/testing/2026-12-03-voice-react-integration-audit.md。

- [2026-12-03] 语音工具异步终态应更新原任务，正文在预算内跨规划批次保留；折叠索引保留分页参数、正文长度和EOF，不能把折叠误作空文件。作用域变化必须清除失效项目正文。相对翻页在确认后是新动作，同调用重放保持幂等，未知结果先核对回执。见 docs/testing/2026-12-03-voice-file-context.md。

- [2026-11-24] 资料推理的验收须分开记原文抽取、案例事实解析和图计算。发现案例事实不足时保留未知，用户确认的条件可作为可追查计算输入。当前 Ollama 兼容接口的实验请求已实测用显式 `max_tokens` 控制长度，客户端自动改名的字段在本轮未生效。

- [2026-11-24] 留出顶层包族时也要审计关键传递依赖的档位复用。已见下游边足以解释全部结果时，顶层包跨族得分不能证明新的关系归纳收益。显式规则变更实验的结果适用于已知变更后的适应。

- [2026-11-24] 对比逐条与短批在线学习要固定更新次数和顺序，分别测反馈到达前预测、到达后更新与新规则迁移。批次边界已追平的权重一致不能衡量逐条更新的时效；同图查例成功不算未见组合泛化。

- [2026-11-23] 变化路径的中间节点监督对照需匹配标签数、每张图的深度和输入预算，并报告抽样重叠。撤销子集的微小收益不能抵销整体组合或恢复下降，也不能证明消息能够正确组合。

- [2026-11-23] 额外历史一致性损失的增益须与共享等效双视图和相同标签的查询对照比较。练其它组合可提升总体但伤害撤销子组，必须按方向和变化查询拆评，并保留最差种子。

- [2026-11-23] 仅在最后源赋值生效的证据语义中，冷重算可与完整历史进行等价真值对照。兼顾撤销修复、原正确破坏和恢复；冷重放本身不验驻留运行状态恢复。直接父节点类别正确不等于隐藏消息正确。

- [2026-11-23] R预算对照需配对反馈顺序、公共回放样本与可训练参数边界。初始和修订的诊断覆盖须分别相对身份映射采样，再核对同事实修订变化分母。并发OpenMP启动失败发生在训练前时可使用同冻结源和数据在本机重启。

- [2026-11-23] 更换图消息会同时改变内容与注意力key。区分两者应保留原key再替换value；oracle参考能救单例不能推出同样的中间监督能改善训练。确认时保留同起点同更新预算的查询反馈对照，并报告旧知识回归。

- [2026-11-23] 依赖反馈先导需保存预测先于探针标签的回执。人工选旧/新版本可令不同包的输入档位完全重合，留出包族仍可能只是同特征复用。顺序分数、冻结留组和已见回归分开报告，概率更极端不能作为校准或结构必要性证据。

- [2026-11-23] 图表示干预在范数接近时用双精度弦长构造随机对照。真值匹配替换只能用作机制诊断，覆盖子群的净收益需与未修复子群一起报告。依赖元数据满足与运行标签分别保存，临时环境构建失败或超时不能等同运行不兼容。

- [2026-11-22] 真实依赖元数据先由packaging比较成四态，再由神经图组合，不是学习版本规律；五模型重复/内存撤销恢复不增加独立现场样本。中间读出正确不证明内部表示可组合，首差与注意力统计不能单独认定根因；配对输入审计排除随标签变化的redundant分析标志。— E3c-D与依赖实例。

- [2026-11-21] J7拒绝采样在combined/24耗尽20000次上限，正式预测前仅扩大尝试上限并重新冻结，保留种子/任务/门槛及失败日志，旧J6源码不改；AST和旧/新开发数据/权重一致。softmax成对变化门槛约束五种子均值，个别种子最高2.34%仍须披露；等分数推断干预不替代重训均匀注意力对照。

- [2026-11-20] LLM写图的结构/版本校验不证明陈述为真；来源陈述、临时假设、演绎和神经预测须区分，生成结果不能自举为独立反馈。修订须失效相关派生结论；局部空查询不能解释为全图事实不存在。— LLM图工具设计。

- [2026-11-20] softmax注意力共同归一化不保证重复/零值/语义中性输入不变；注意力权重不是可信度或证明。关系注意力仍须测合取前提覆盖、撤销、旧有效知识保持，以及参数更新后的隐藏状态/KV缓存版本一致性。— Transformer图认知候选设计，尚无新实验结果。

- [2026-11-20] 多证据维护须区分无支持、反支持和冲突；撤销事件不能当静默。入边缓存增加状态容量，丢弃撤销为故意信息损失控制，不能据此宣称架构普遍学不会。unknown误报含0→1/2/3，任务unknown不等于已校准拒答。辅助全节点监督的保留组合须全图剔除。见`docs/testing/2026-11-20-graph-cognition-evidence.md`。

- [2026-11-19] 归档hash负向测试应先断言被篡改的数据集键实际存在；J3旧train键使首次归档探针失效，复核副本仅改train_short并完整重放通过。冻结源码须保留，辅助校验器修正应独立留hash/提交，不据此修改训练或成绩。见`docs/testing/2026-11-19-graph-cognition-holding.md`。

- [2026-11-19] J3事件触发保持、支撑位和稀疏消息为人工结构约束，连续状态及关系值由学习获得；仅无环查询链，不能保证任意循环终止或撤销一致性。静默变化须区分正确→错误与错误→正确。归档负向探针必须引用当前实际数据键；复核修正保留冻结原始源码，结果回放不改训练。见`docs/testing/2026-11-19-graph-cognition-holding.md`。

- [2026-11-19] J2支撑位是人工规定的有无可达观察状态，含隐状态屏蔽与读出约束；unknown误报归零不能作为学会不确定性。首次写入成功不能替代长延迟保留/派生重算，5种子最差结果必须保留。见`docs/testing/2026-11-19-graph-cognition-revision.md`。

- [2026-11-19] J1的同一网络联合记忆/推理仅在受控固定规则族中验证，长延迟修订和unknown传播未过门槛；不得宣称统一通用思考。无任务梯度参数仍可因Adam正则显著改变，不能用权重差单独证明关系学习。见`docs/testing/2026-11-19-graph-cognition-joint.md`。

- [2026-11-18] 语音 MCP 只使用已确认的配置与工具定义。选中工具引用属于本轮语音请求，项目服务以语音已选项目为准。审批只对应当前参数和服务，用户插话或网络丢回执后不自动重发副作用操作。见 `docs/testing/2026-11-18-voice-mcp.md`。

- [2026-11-18] 语音工具装载在下一次模型调用生效，审批与范围继续独立核对。折叠工具历史应移除已配对的原调用与结果，摘要保留已知引用及状态。原始资料的暂存引用仅属当前语音请求。静态字符减幅仅用于输入量比较。见 `docs/testing/2026-11-17-voice-context-budget-review.md`。

- [2026-11-17] 语音多语言不能以english布尔值、字母系统检测或音色名称等同完整支持；固定UI文案/运行播报、会话语言、ASR与TTS能力须分开。当前法语探针误走en，短日俄回应回退中文主音色；需继承可信会话语言。— 用户要求后续覆盖日/俄/法，本轮仅核查与设计，见`.harness/registry/decisions/2026-11-17-voice-internationalization.md`。

- [2026-11-17] 语音等待必须在提问实际播放完成后计时，用户回答接回原轮；同批等待后的预生成动作须跳过重规划。检测到讲话但识别超出有界宽限时暂停，不把它当静默继续。TTS重试限于尚未输出PCM，合成失败不能伪造播放确认；网络超时计时不得包含生成器yield期间的下游排队。— 0.4.89实施，真实供应商/麦克风待验，见`docs/testing/2026-11-17-voice-user-response-wait.md`。

- [2026-11-13] 当前file-viewer 3.1.2通用handle存在getViewState/applyViewState/subscribe，但无具名放映/工作表公开控制契约；不得把extra或渲染选项视为已支持命令。应用动作兼容须版本协商，按需包须硬排除自动预加载并与档位装配一致，不能只靠文档声明。— 自操作方案源码复审，未运行时验证，见`docs/testing/2026-11-13-app-self-operation-design-review.md`。


- [2026-11-12] video输入、视频音轨理解、工具调用与原生Realtime是不同provider能力，stream输出不等于连续输入；按具体端点验证，不由同模型另一托管/自部署能力推导当前接入支持。— 视频Agent选型文档核对，未实测。

- [2026-11-12] 语音展示结果须绑定可持久的语音段/稳定轮次与固定内容版本；当前ThreadTurn无结果引用且_scan过滤空text，不能依赖完整播完后才归档，也不能以临时URL或当前项目路径替代内容。历史重开仅查看，不恢复旧执行或授权。— 用户需求与当前源码核查，proposed，未实施；见docs/design/2026-11-12-voice-result-presentations.md。

- [2026-11-11] 通用MCP修复不得因WPS专项影响其他服务：协议层不含应用逻辑，桌面/视觉/语音按已登记能力适配，保留独立查询并行及服务故障隔离；权限迁移仅影响确认误分档工具。交付须过跨服务兼容矩阵，WPS仅专项验收。— 用户明确要求，见docs/design/2026-11-11-mcp-desktop-repair-plan.md。

- [2026-11-09] 语音switch_project只在既有QuerySession保存项目选择，Host按登记项目核验根且不借B身份；目录变化须重新选择。Shell审批前后固定同一范围，旧批准不能执行到新项目。Python不随选择改变进程cwd，文件操作用绝对路径或项目Shell。— 语音项目选择0.4.66，真实语音待验。

- [2026-11-09] 视频流API须区分连续接收、分析触发与长期事件记忆；无人语音场景须实测主动分析。现desktop单图工具会逐次隐藏/恢复窗口，不能直接高频轮询充当原生屏幕流。全画面变化关注须保留周期语义观察，运动门控不能覆盖缓慢/静止语义事件。— 连续视频理解技术调研，proposed，未采集。

- [2026-11-06] WebKit原生HTTP长连语音不得将reader.read绑在PCM播放背压上；独立静音复现显示末尾音频/结束事件可能停滞，使服务端等ack。持续有界预读、顺序播放和实际播完回执分离，取消需同时清理底层reader与缓存；内存ReadableStream/模拟播放器测试不替代真实HTTP+WebKit组合。— 0.4.43半句停播修复。

- [2026-11-06] 机器人工具讲解的sentence_end只表示合成结束，必须等PCM实际播放marker及原window/session/request/turn回执才能派生下一步；等待播放器也使用原轮剩余90秒，否则前端阻塞读流时无法及时消费后端超时。稳定段落只播一次，中断/关闭清理等待而不取消已提交B任务或伪造导航完成。— speak_text精简试接，0.4.42。

- [2026-11-04] B自主目标共用主ReAct；next_task仅为B内部工作交接，复用检查点与调度，需和唤醒同事务保存。用户/目标/阶段/权限/方法/启停变化使旧说明失效，不能恢复用户暂停或新增授权。A原始过程只读当前目标阶段的公开事件，读取不等于验收；B管理工具不能授予A。— 共用引擎代码交付，0.4.20。

- [2026-11-03] 用户要求B定时自我分析使用主智能体工具调用卡片，心跳合并更新、来源请求/返回按引用和offset配对；审计卡片只是只读展示，模型请求数与工具/来源读取数不得混算，也不能生成业务工具回执或回灌执行上下文。— 截图反馈及共享ToolCallBlock修复，0.4.17。

- [2026-11-03] 每目标A并发默认6是用户容量设置，不改变共享provider池；已准入等待模型的任务及尚未退出的pausing worker都保留名额。受限只读并行按持久access_mode强制禁止通用执行/设备/写入/未知工具；Python与Host共用同一声明。并行下B失败按companion_goal_runs.node_id定位自身节点，独立A工具水位不反复使其他节点复审失效。设置/六会话重叠测试不替代真实模型/原生、整机资源和长跑验收。— R04代码交付，0.4.16。

- [2026-11-03] 复审模型请求的原文优先于历史目录，最近六页窗口不能在送入输入前被预算压缩移走；记录实际送入请求的来源/offset/hash，不将取回/送入/核验混为一谈。重复检测必须对照上一条实际输入。新A健康启动可沿原派发等待，派发等待基线与指令原子保存，并冻结Host签发await前的上下文，不能吞掉期间到达的新要求；异常、版本/权限/流程变化和到期仍触发核对。— 调研效率修复。

- [2026-11-02] B复审预算只精简历史与证据目录，不丢当前主目标/节点验收/权限/真实用户要求；超目标如实标注。移出输入的目录/原文须持久引用并校验目标/阶段/权限/流程/任务等版本；系统已取回但未装入模型输入的页不得冒充模型核验。流诊断只存数量和时间，不存隐藏思考正文；用户取消不是超时重试。— 全复审上下文与超时修复。

- [2026-11-02] 伙伴展示标题不得改写任务目标/验收标准或被用作派单身份、授权或完成证据。跨轮以结构化节点/契约及执行尝试关联；A自述完成须B持久验收，核验未过的修复尝试须明确退回及真实工具依据。任务/节点关联/指令原子保存，不能仅换正文套旧节点；旧任务不按自然语言标题自动改绑。自动标题保存应比较原名并保留人工改名，源指令修订使迟到生成失效。— 伙伴流程与标题授权增量。

- [2026-11-01] 用户确认B复审不应以固定两轮读取/第三轮硬失败约束调查方法。新增资料可继续，重复无新增先反馈再保存调查正常等待；接续须核对目标/阶段/版本/节点/权限/流程/任务与原文哈希，不能恢复旧执行授权或绕过用户停止。来源页新增检测不等于语义进展评估，读取窗口不等于统一token/费用预算。— 真实复审预算失败修复。

- [2026-11-01] 事件记忆M01删除以整个原始来源为单位：清空该来源所有事件修订并写永久抑制墓碑，防止换提取key/版本重导入；原始对话/文件不删除，后续设置UI必须显示该范围。来源原文被修改/删除/改绑则返回失效，不用新原文替旧证据；缺项目元信息不全局回退。基础API不等于自动采集/概览已接线。— M01验收边界。

- [2026-11-01] 用户确认事件记忆方向，要求概览注入/明细查询明确标注“历史记忆，仅供参考”，仅对当前任务有用时参考，细节按需工具查询。历史数据不能成为新指令/授权，不能增加无关操作、恢复旧任务或覆盖当前有效要求和权威控制状态；实现需固定规则/历史正文分隔，并以相关/无关/冲突/历史命令及多入口行为对照验收，不能凭标识宣称有效。— 记忆上下文使用边界；当前仅设计确认。

- [2026-11-01] 独立复审是上下文隔离，不是新增授权/常驻监督器。审计读取不能作为业务完成证据，真实回执仍须校验任务/流程版本；用户新要求与控制变化使旧简报失效，已完成节点不因复审过期重开。companion_runs返回新到旧，最近证据应取前几轮再倒序装入有界窗口。— B复审交接增量。

- [2026-11-01] 运行事件/工具账本不是LLM请求抓包。当前没有逐次保存完整messages/tools/请求参数和provider原始响应，历史动态上下文不能用当前状态精确补造；历史Git提交也不证明运行进程已加载该版本。B结构化复审可无ReAct工具事件，run数、cycle数和API次数须区分。导出真实工具结果时须去除其中可能出现的认证值。— 截图TUI目标原始记录取证。

- [2026-10-30] 语音B委托不能发到只读companion:b:home或冒充B/A；需Host登记独立会话、冻结明确项目并使用可信用户入口。提交回执未知先对账，不因插话/关麦重派或撤销。语音首版仅管理独立委托，已建立A任务才沿原控制核对revision；既有自驱目标和整个B调查轮的停止不在该控制范围。

- [2026-10-30] 用户明确语音历史默认全项目/未绑定，不等于任意文件授权；历史按语音会话命中所有权/TTL/源锚点校验而非当前项目。正常对话窗口speaker=mixed也只含可见角色，不能误过滤；大记录读取失败必须说明partial，不能假报没有历史。

- [2026-10-29] AppAction accepted不等于执行完成；停止语音/取消查询不能撤回已提交导航，响应丢失应查稳定幂等ID。旧app/config与activeProject是全局Vault，不能充当UI实际工作区授权；文件导航用workspaceProjectId固定并在UI/fileStore等待前后校验，其他本地查询同源范围仍待统一。

- [2026-10-27] “模型已决定delegate_a时可派发”的桩测试，不能证明真实目标会先委派。当前目标runner在完整ReAct后才决定派发，B可能先完成实现；需改调度时序与消息入口，保留B执行工具，避免靠权限剥离解决职责分配。— TUI目标真实记录只读核查，修正尚未实施。

- [2026-10-26] 语音插话不能仅用RMS门限判定；静音底噪须有下限。ASR文字确认能降低杂音误取消，但引入首字识别等待，不能同时承诺纯本地150ms打断或用户声纹识别；真实延迟需分段和原生声学验证。

- [2026-10-24] 周期/持续目标的任务去重必须包含工作轮次，不能把上一轮完成的同名节点当作本轮完成。流程版本与目标阶段分别维护，A保留派发时方法，版本改变后结果先核对；技能流程文本不等于新增权限或真实定时器，唤醒时间必须持久登记。— 通用账本与目标流程第一版。

- [2026-10-23] 每目标 B 会话与语义阶段分别建模；用户交互轮只绑定消息阶段，不冒充自主 goal execution 授权，后台停止期间仍可沟通，工具/保存决策前复核阶段。旧 A 的物理父会话和 Host grant 不重写，历史仅按既有目标链接投影；不根据正文猜归属。SQLite WAL 并发初始化须结束读取游标再写缺失映射，避免读锁升级失败。— 每目标独立会话实施。

- [2026-10-23] 自主 goal scope 必须由内部 runner 绑定并在普通用户 worker 清空；未知/通用执行缺少 OS 隔离时不运行，不能用模型审批代替用户决定。审批保存到 SQLite 后结束轮次；文件最终写入由 Host 再核对停止、策略、基础 hash 和单次批准，并在项目外保存原文件副本。自身源码/启用型产物尚须隔离变体与验证适配，不能直接写活跃自身运行版本。— I01–I03 保守基础实施，I02/I03 完整/原生验收未通过。

- [2026-10-23] 默认系统改进须在用户优先下获得可执行机会，不能依赖用户目标全部空闲；两侧调度均需防饥饿。行动按实际影响和受保护资源分类；自动技能/工具不等于任意脚本或核心运行时自动获批，UI/运行时代码默认修改前询问，待办须可跨重启。— 用户本轮需求与 I01–I08 规划。

- [2026-10-22] B 主目标只能来自用户确认或固定默认目标；普通聊天不升级目标。主 Agent 观察排除伙伴循环与认证工具原始内容，新观察按有界批次增量消费；A result 先进入 B 核验。目标内容变更不复用旧验收，中断/不完整派发先对账而非重放。— G01–G06 基础实现，真实模型与长跑验收独立。

- [2026-10-22] B 项目访问意图须取当前触发消息，不能扫描含历史任务与全局欲望的整个信封；UI 绑定提示须关联最新用户轮次，避免旧项目请求污染后续日常对话。— 本次 B 普通产品比较误要求绑定项目修复。

- [2026-10-21] 已登记项目可以没有本地文件夹：伙伴 A 的任务作用域可冻结项目资料作用域，但文件工具只能落在该任务独立草稿根；项目文件读取必须在 Host 拒绝空路径和相对路径，不能把进程当前目录当项目仓。B 自主运行的用户启用/停止状态必须与内部等待 A、等待新证据分开持久化。— 本次项目作用域 404 与自主开关修复。

- [2026-10-21] B 自主 home 是全局身份，不能靠改绑父会话在项目之间切换；当前 A lane 校验任务项目与父绑定一致。跨项目源码调查与 A 执行必须引入 Host 校验的单轮/任务项目作用域，并在写工具实际启动前复核，不能仅由模型提供 project_id。— `docs/design/2026-10-21-companion-global-project-scope.md`。

- [2026-10-20] 伙伴 C02 lane 只用于并发准入，不能取代父会话的 `session_id`；A/B 每次启动须由 Host 验证伙伴 owner 与当前项目绑定，A 任务快照版本必须匹配。模型池容量仍全局共享。旧 `runs.db` 的 `chat_runs` 无 lane 列，升级须补列并将既有行回填为普通 chat lane。— `docs/testing/2026-10-20-companion-execution-lanes.md`。

- [2026-10-19] 伙伴三方复基线：`ChatRequest.origin` 仍是可由请求体填写的字段，sidecar CORS 仍为 `*`；浏览器路由的 `Origin` 检查不等于用户/A/B 发送者证明。`session_id` 仍同时影响 Host 项目绑定和 ChatRun 单活动槽，可见浏览器 Profile/checkpoint 也依赖父会话 ID；内部执行 lane 必须另有服务端身份，不得靠伪造 `:a/:b` session 取得授权。通用 ReAct 的非授权工具可并发执行，版本失效门须覆盖工具实际启动和审批返回后的执行点。— 见 `docs/design/2026-10-19-companion-three-party-rebaseline.md`。

- [2026-10-19] 预训练感知权重、公共识别数据与个人注意力价值标签应分开验证；代码公开不等于checkpoint即用，ANN2SNN不等于参数压缩/CPU节能，外部大SNN权重不能直接装进当前64单元Rust策略。— `docs/research/2026-10-19-snn-pretraining-options.md`。

- [2026-10-19] SNN感知注意力设计须区分变化/新奇与用户价值，以及保存/认知唤醒/通知；兴趣不能凭网络结构自动产生。旧autonomy/Organism已退役不作现存能力，工具路由权重不可直接复作多模态模型；本轮方向讨论不授权采集。— `docs/requirements/2026-10-19-continuous-perception-attention.md`。

- [2026-10-19] SNN中途采集片段不得清空前置证据后伪装启动示范；仅给教师started_mid_task标签不改变SNN输入。现有32动作/34含控制候选上限可先于256库上限阻塞；既有训练回放不能临时改称未见留出集。— `.harness/registry/decisions/2026-10-19-snn-improvement-review.md`。

- [2026-10-19] SNN相关性筛选不能直接当奖励；执行后复盘必须有实际结果引用，超时/取消/不确定不处罚。负面反馈暂缓标记独立于权重回退，同场景旧在线标签可失效但冻结种子基线不可改；奖惩候选仍须验证真实权重及概率方向和回放。— `docs/testing/2026-10-19-snn-outcome-feedback.md`。

- [2026-10-19] SNN总开关必须独立于学习偏好，关闭再开启不能恢复旧在途请求；“剔除无效上下文”须实际不构造对应工具消息对，不能只靠提示词宣称已删除。判断请求本身仍消耗一次模型调用，审计不删除，筛选理由不直接当纠正训练。— `docs/testing/2026-10-19-snn-switch-evidence.md`。

- [2026-10-19] SNN只读权限和离线回放通过不等于当前任务适用；未有同项目/同任务晋升前缀的预测不得执行，宿主限步/上下文摘录不能冒充SNN学会停止或执行后纠错。SNN审计正文与模型上下文必须隔离，历史保留来源但不重放正文。— `docs/testing/2026-10-19-snn-execution-guard.md`。

- [2026-10-19] SNN示范审查通过只代表模型教师判断，不代表用户满意或语义绝对正确；局部取证片段必须以defer交回大模型，禁止删除中间不支持动作后伪装完整ready轨迹。新增候选需随版本晋升/回退并额外验证旧选择不受干扰。— `docs/testing/2026-10-19-snn-teacher-review.md`。

- [2026-10-18] 小型SNN的稠密词法输入不能无限累积长中文正文特征，重复计数会造成发放饱和和停止决策漂移；适配器需限制特征数量，并按编码版本+模型哈希加载。原始正文独立传给分析模型，不能用特征摘要冒充完整证据。— `docs/testing/2026-10-18-snn-real-tool-integration.md`。

- [2026-10-16] 会话导航不能用 load_conv 的旧磁盘快照替换已有内存消息；并行后台流的 target messageId 一旦被删，后续 patchTarget 会静默无匹配，终态还可能保存不完整历史。即使 run 已结束也要保护内存，因旧读取可能晚于完成返回。selectConversation 仅对空且未运行桶进行初始化。— `docs/testing/2026-10-16-chat-switch-message-loss.md`。

- [2026-10-16] 多会话阻塞修复采用窄范围 to_thread；只能在线程内查询、在原 Task 内应用工作区/模型 ContextVar。取消读取后不得回写活请求；授权登记/审计写入须等待在途工作完成再传播取消，不能假装线程已停止。首个增量仍保留 3/1 整轮限额与 loopback 保守分类。— `docs/testing/2026-10-16-chat-concurrency-fix.md`。

- [2026-10-16] 多会话共享 asyncio 事件循环，启动链同步 Host requests/Git 探测可跨会话阻塞；准入目前只看全局模型，不能假定会话模型覆盖已独立分池。两个模拟 250ms Host 请求让 20ms 探针延至 529.9ms；这是隔离机制复现，非生产 Host 延迟。后续优化须保留权威项目校验、工作区 ContextVar 隔离和账本先落盘后广播。— `docs/testing/2026-10-16-chat-concurrency-investigation.md`。

- [2026-10-16] CEF 控制 Overlay 可导致整个窗口无法接收 OS 点击，即使 can_activate=false；CDP Input 绕过原生命中，不能替代实机鼠标验收。已移除浮层并改系统原生菜单，用户确认点击/菜单/拖动正常；此前 Overlay 生命周期记录仅为历史。— `docs/testing/2026-10-16-cef-native-menu-input.md`。

- [2026-10-16] CEF 原生 Overlay 自带独立视图生命周期，隐藏不等于 Browser 已退出；需协调销毁 Overlay 并在 shell 视图结束后再次完成主窗口关闭。Escape 不触发 Chromium activation，只有固定本地菜单的纯 UI dismiss 允许无 activation，真实接管/隐私/停止仍要求用户手势。— `docs/testing/2026-10-16-cef-control-panel.md`。

- [2026-10-16] CEF 宿主标签登记成功不代表工具栏同步脚本可执行；必须解析真实 Rust 生成的 JavaScript，并测试实际可见标签/切回保页。Alloy 多 BrowserView 中关闭单标签需在 DoClose 拦截顶层窗口关闭并延后移除单视图，窗口 delegate 不能额外保留初始 BrowserView。— 见 `docs/testing/2026-10-16-cef-tabs-ui.md` 原生点击回归。

- [2026-10-15] CEF BrowserView 必须先挂入视图树，底层 Browser 才会创建；不能等待 view.browser() 后才挂载。焦点交接延后到挂载/创建完成后的 UI task，不能在窗口构造末尾对未挂载视图 request_focus。— 匹配 SDK 头文件与 DevTools 开/关两次原生启动回归，见 `docs/testing/2026-10-15-cef-startup-crash.md`。

- [2026-10-15] H4 检查点和待核对门只能防止**已登记为结果未知**的浏览器动作被盲目重试；任意页面 JavaScript 仍开放，真实网站的业务提交并非由统一执行/幂等网关托管。模型可误判动作、副作用可能发生在超时前，已核对后也可能用新标识重复触发。虚构夹具“提交计数保持 1”不可称为真实交易恰好一次；采购、付款、消息、删除在更强授权与对账门验收前继续由用户手动完成。— `docs/testing/2026-10-15-headed-browser-h4.md`。

- [2026-10-13] **用 CSS 覆盖 Tailwind 工具类做「平台专属字号」的三个前提**（Windows AGENT 对话区 +1 档实践）：① **权重**——选择器写成 `:root[data-platform="windows"] .agent-conversation .text-xs` 即可压过工具类（且 App.css 整体排在 `@tailwind utilities` 之后），不需要 `!important`；转义类名同样适用（`.text-\[10px\]`、`.sm\:text-\[13px\]`）。② **行高必须同步**，但只能兜底、不能硬压——具名 token（`text-2xs/xs/sm`）自带 rem 行高（14/14/17.5px），字号放大后比例会塌；对话区 30 处 `leading-*` 里绝大多数是 `leading-relaxed`（无单位 1.625），它会随字号自然放大，所以补行高的规则必须加 `:not([class*="leading-"])`，否则等于改掉作者意图。③ **任意值字号类（`text-[Npx]`）本身不设行高**、沿用继承，不要给它补行高。实测（构建产物 DOM）：Windows 下 9→10、10→11、10.5→12、11→12、12→13、12.25→13、13→14，`text-xs leading-relaxed` 的 lh 由 17.06 → 19.5（=1.625×12，未被覆盖）；容器外同名 `text-xs` 仍 10.5px；MacIntel 分支全部保持原值。— 本轮 `getComputedStyle` 对照实测。

- [2026-10-13] **改 UI 样式后不能用「当前正在跑的 dev server」判断效果**：`ui/vite.config.ts` 在 `--mode no-watch` 下把 `server.watch` 置 `null` 且关掉 HMR，而本机 :31420 上的 dev server 正是这个模式——由中间件逐请求读取的文件（`index.html` 等）会立刻更新，但 CSS/TS 走**转换缓存且不再失效**，`curl http://localhost:31420/src/App.css` 仍旧返回旧内容。**判别特征：HTML 改动生效、同类 CSS 改动不生效**。规避：验证改走构建产物（`ui/dist` + 临时静态服务器 + Playwright/CDP），或重启 dev server；**不要把"页面里没变化"当成改动失败**。— 本轮实测：`data-platform` 已是 `windows` 但 `getComputedStyle(html).fontFamily` 仍是旧栈，且 curl `/src/App.css` 无新变量。

- [2026-10-13] **想在加载前掐掉一张样式表，不能靠"先写脚本、后写 link"**：脚本写在 `<link>` 之前时该元素尚未进入 DOM，`querySelectorAll` 必然取空，删除动作静默无效。可靠做法是**让脚本决定是否插入**——本轮 `index.html` / `quick-capture.html` 改为非 Windows 才 `createElement('link')`。实测：Windows 分支 fonts.googleapis 请求 0 次、macOS 分支仍为 1 次且 html 计算字体为改动前原字符串。— 本轮 CDP 对照实测。

- [2026-10-13] **Windows 下应用外壳文字"发虚"的主因是字体选型，不是系统设置**：`ui/src/App.css` 的 `:root` 与 `ui/tailwind.config.cjs` 的 `fontFamily.sans` 都以 `Space Grotesk` / `Inter` 打头，这两者在本机（及一般 Windows）**未安装**，`PingFang SC` / `Hiragino Sans` 又是 macOS 专有——栈前段整体空转；真正的字形来自 `ui/index.html` 里 fonts.googleapis.com 的**运行期 CDN 请求**（`ui/dist/index.html` 同款，本机实测 200 / 1.52s），中文落到 `Noto Sans SC`、拉丁落到 `Inter` / `Space Grotesk`。**量化：同一串中文 12px 下微软雅黑实心笔画 44.0 px/字 vs Noto Sans SC 31.1 px/字（少 29%），13px 少 35%**（PIL/FreeType 灰度渲染对比）——这是"笔画细、糊"的直接来源；再叠加 Tailwind `text-2xs`=10px 与侧栏/状态栏大量 11–12px 中文。已排除系统侧原因：缩放 100%（AppliedDPI=96，2560×1440）、ClearType 已开（FontSmoothing=2 / FontSmoothingType=2）。**未结论**：截图文字为灰度抗锯齿、无次像素彩边，可能来自 WebView2 合成层（`tauri.conf.json` 未设不透明 `backgroundColor`）或截图/远程管线（本机装有 ToDesk Virtual Display Adapter），改动后须以像素复核，不得直接断言。另一后果：断网/被墙时 CDN 失败会**静默降级**，观感不可控。— 本轮实测：源码核对 + `System.Drawing.InstalledFontCollection` 枚举 + curl 可达性 + PIL 笔画像素统计；背景见 `docs/testing/2026-10-07-a2ui-design-fonts.md` §5.3、backlog 2026-10-07 条。

- [2026-10-13] CEF 多 BrowserView 工作区关闭不能只询问左侧主网页，亦不能在窗口/Browser销毁两条件未同时满足时调用 quit_message_loop；否则可触发 teardown watchdog。三个视图协调 try_close_browser，最后视图关闭后下一UI task关闭Window，确认Window销毁且Browser集合为空再退出。当前三视图版本实机exit 0，保留生命周期日志。— `docs/testing/2026-10-13-browser-css-toolbar.md`。

- [2026-10-12] **在受限 agent 会话（DSH/Codex）的 workspace 内构建，产物会继承该 workspace 的可继承 Low 完整性标签**；Windows 启动带 Low 标签的 EXE 会把进程降为 Low，于是它写不了正常用户对象（数据根 `~/.trilobite-dev`），表现为 SQLite `attempt to write a readonly database`，其派生进程写工作区外路径则是 ACL 层的 PermissionError。**判别特征：「改动前好、重新编译后坏」**——旧产物早于标签存在或来自工作区外，新产物落在标签树内。**不是代码缺陷，也不是 DACL 缺陷**：目录/文件 ACL 与 DOS 属性全部正常、启动终端为 High 且自身可写数据根，只有进程完整性级别降了。规避：把构建输出放到 workspace 之外（`CARGO_TARGET_DIR`，与自身源码构建已有的隔离思路一致）；或给产物重新标 Medium（代价是受限子进程此后写不进该目录，且每次构建都要重做）。DSH 自身文档把这一条列为已知限制，内置 `diagnose-windows-sandbox-acl` skill 明确写「无法修复影响工作区外程序的 Low 标签可执行文件」。— 用户 2026-10-12 探针（父终端 High、子进程 Low）+ `icacls`/`attrib` 全正常 + DSH 沙箱文档。

- [2026-10-12] **能力层有实现 ≠ sidecar 能调到**：`/workspace/write-scoped` 在 Python 侧有客户端与路由（`host_client.write_workspace_file_scoped`、`files.py:_write_scoped` 第 3 条），Rust 侧也有完整实现——但只以 Tauri 命令 `write_workspace_file_scoped` 暴露，**没挂 HTTP 路由**；而 sidecar 只走 Host HTTP，于是"往可写可信根写文件"必然 404（`_post` 对 >=400 直接抛 RuntimeError，无回退）。`write_text_in_roots` / `resolve_in_roots` 此前整仓零测试，所以一直没被发现。已补 HTTP 路由（复用 `write_text_in_roots`，不新造授权逻辑）与三条契约测试。**遗留**：Host 仍信任调用方传入的可信根列表（与该 Tauri 命令一致）；更严格的形态是 Host 自己读 `trusted-roots.json` 判定，属独立课题。— 用户 2026-10-12 实机截图（HTTP 404）+ 源码核对 `src-tauri/src/host_api.rs`、`src-tauri/src/commands/workspace_fs.rs`、`crates/trilobite-capability/src/workspace.rs`。

- [2026-10-12] 未绑定项目的对话曾经**没有任何命令行工具**：`_UNBOUND_WORKSPACE_TOOL_NAMES` 把 `shell_exec` 与 `shell_exec_global` 和"隐式以项目工作区为根"的工具一起摘掉，模型只能退到 `python_repl`。而 `python_repl` 既不在该裁剪名单、也不在 `AUTH_REQUIRED_TOOLS`，且 `build_python_builtins` 的 `__import__` 未做白名单，于是能无视可信根读写任意路径——**「授权目录」边界被绕过，且执行被从有策略/有审计的通道挤到了没有的那条**。已把两个 shell 工具移出裁剪名单（它们的 cwd 不隐式依赖项目绑定），并让 `unbound_scratch_root()` 委托 `paths.scratch_dir()`，保证未绑定对话的 shell cwd 真实存在。仍待决策：`python_repl` 的隔离边界不是沙箱（进程内 exec 可逃逸），文档已不再声称隔离；要真正强制"非授权目录需手动授权"，须独立设计受限 worker 或与 `run_shell` 同级的托管子进程，**不能靠 `__import__` 白名单冒充**。— 用户 2026-10-12 实机截图（未绑定对话，Agent 用 python_repl 读 C:\ 并自述 shell 工具未绑定）+ `sidecar/tlb_agent/tools/project_tools.py`、`sandbox_common.py`、`advanced.py`。

- [2026-10-12] CEF 图标的 2× PNG 必须同时缩放画布与实际图形：只把画布从 18px 扩到 36px、SF Symbol 仍按 14pt 绘制，会让 Retina 下图形缩到约一半。已修复现有生成脚本为 18pt × scale、22px × scale，复用同一套 assets/icons；macOS 实机显示和导航已验。

- [2026-10-12] CEF 独立宿主已取得 macOS 可见页面与手动交互证据，但 wrapper 默认原生窗口回调返回 0，需显式按钮/resize 与 macOS 原生 Edit menu 才能获得完整手动操作。中文粘贴不证明 IME，helper seatbelt 参数不证明有效沙箱；可信 UI 分离与 Windows 最小启动仍未实施/验证。默认 Chromium 后台服务/组件下载存在，无 Agent 不等于离线，接入前须审查隐私及安全更新策略，不禁用 sandbox/安全更新作为捷径。— 见 `docs/testing/2026-10-12-cef-c0-feasibility.md`，C0 feature 保持 false。

- [2026-10-10] 真实原生网页的人工输入可绕过 Agent 队列，接管必须验证宿主/原生输入屏障，不能只靠 React 遮罩或取消 LLM。当前锁定 Tauri 2.10.3 子视图 API 受 unstable feature 约束，没有 latest 的 eval_with_callback；WK data_store_identifier 要求 macOS 14+。不同平台需专属自动化与 profile 适配，不能直接沿用 Chromium Playwright。— 依据锁定上游源码，见 `registry/decisions/2026-10-10-visible-shared-browser.md`；尚未原型验证，不自动提高最低系统版本。

- [2026-10-10] 协作浏览器设计不能把 ChatRun 的事件重连当执行恢复：当前 Supervisor 重启把活动 run 标 interrupted，start 按 turn 去重，ReAct 非授权工具可并行；auth_gate 仅 120 秒内存等待。持久人工接管需 runs.db 同库 checkpoint/HumanTask、明确 suspend/resume 与浏览器资源串行屏障。原生视图需宿主生命周期管理；采用独立浏览器子进程时，才需扩展当前仅登记 sidecar/local_ai 的 RuntimeInstanceManager children/receipt。— 源码核对，详见 `docs/design/2026-10-10-shared-browser-implementation-plan.md`，尚未实施。

- [2026-10-08] `features.json` 的 `_readme` 规定只允许把 `passes` 由 false 改为 true、**禁止删除条目或改 description**；因此已退役的功能无法在 features.json 中表达。世界观察 + OrganismCore 共 36 条相关条目仍为 `passes=true`，与代码现实不一致。若要消除该不一致，需用户先放宽该协议约束；在此之前，ADR（`registry/decisions/2026-10-08-retire-autonomy-and-organism.md`）、`current-sprint.md`、README 与本文件是退役事实的权威记录。

- [2026-10-06] A2UI 里两类写法会**静默失效**，改组件样式前必须先确认产物：(1) `preflight: false` 且 App.css 只为表单控件补了 `border-style`，于是 Tailwind 的 `border-*` / `divide-*` 在 div/section/table/th/td/button 上**整条不渲染**（实测合成 `div.border.border-outline-variant` 计算值 `border-style: none`、渲染厚度 0）；(2) 颜色用 `var(--ink-*)` 时 Tailwind 无法套 alpha，含 `/NN` 的类（`bg-primary/90`、`ring-primary/30`、`border-outline-variant/50`、`divide-outline-variant/50`、`hover:bg-on-surface/5` …）**整个不生成 CSS**，等于没写。修描边要在 A2UI 作用域用 `:where()` 补 `border-width: 0; border-style: solid`（两条必须同时写，只写 style 会激活 `border-width: medium` 的 3px 初始值），且特异性必须为 0，否则会压过 Tailwind 工具类。— R3-3/R3-4 实测，见 `docs/testing/2026-10-06-a2ui-r3-3-4-form-and-choice.md`。

- [2026-09-30] 新伙伴 B 收件箱不能把 `/chat` 请求体里的 `role`、`origin` 或客户端自填 `sender` 当成可信消息来源：现有前端直接 POST 完整历史到 sidecar，`server.py` 对 sidecar API 使用 `allow_origins=["*"]`；当前 `ChatRunSupervisor` 还以 `session_id` 同时作为会话作用域和单活动运行槽。需由可信 Host 入口签发用户身份，并分离执行 lane 与 Host 项目绑定作用域，才能实现 A 工作时用户插话。— 源码核对 `ui/src/components/agent/chatRunClient.ts`、`sidecar/tlb_agent/server.py`、`sidecar/tlb_agent/core/chat_run_supervisor.py` 与 `chat_admission.py`。

- [2026-09-30] “帮我审批”会话模式即使存于 Host 权威索引，若任意脚本与 Host 同 OS 用户权限执行，仍可能直接改持久状态或访问 Host API；可信会话字段不能替代进程/文件权限隔离。任意 shell/Python/安装脚本/构建测试的自动批准须等待受限 worker 与稳定 Host/broker 边界验收；短期预览只开放有真实执行约束的操作。— 见 `docs/design/2026-09-30-agent-approval-reviewer-plan.md`。

- [2026-09-29] 用户明确共享 Hook 不可随 Windows 适配改写：`.harness/hooks/`、`.codex/hooks.json` 与 `.claude/settings.json` 保持原样，W13 本轮撤回并延期。其他系统拉取必须保持兼容；后续平台入口方案须另行论证并验证 macOS。

- [2026-09-29] Windows 开发自我改进不得用全局 `taskkill /F /IM cargo.exe /T` 清构建锁：cargo run 的后代包含当前宿主，该命令会杀死自身智能体。已补共享 shell 显式误操作拦截与自身源码 Cargo 输出隔离，原生 178 项通过；私有 Job 仍只管回收，任意脚本/可进化代码的 OS 权限边界待实现，需重启 sidecar 生效。— 见 `docs/testing/2026-09-29-self-host-process-protection.md` 与原退出诊断。

- [2026-09-29] 审计后的四项 Windows P0 已实施：按命令 Job/启动门、逐段授权、worker UTF-8、CRLF/BOM 编辑，原生组合回归 303 passed、1 deselected。外部 shell 任意编码不能保证自动识别；UTF-8/常见 UTF-16/Windows ANSI 为当前支持范围。真实 Tauri/macOS/设备/分发仍待验；下面两条为改造前审计历史，不应再视为未修复 P0。— 见 `docs/testing/2026-09-29-windows-tools-adaptation.md`。

- [2026-09-29] Codex Windows 沙箱可能在 pytest 创建临时目录后触发 ACL 拒绝，asyncio 子进程也可能 WinError 5；相关原生隔离测试可通过。不能把这些宿主沙箱限制当作产品缺陷。运行本仓 native pytest 使用新的 workspace 临时目录且禁用 cache/bytecode；不删除或重用未验证目录。— 本次回归证据。

- [2026-09-29] Windows 工具审计已复现：shell_exec 的进程组清理使用仅 Unix 可用的 os.getpgid/os.killpg；原生 Windows 普通 echo 可执行，不能误报为所有命令均无法启动。文件编辑对 CRLF/LF 精确匹配失败，路径字符串前缀对大小写敏感，搜索文本扩展缺少 ps1/bat/cmd/psm1/psd1。— 当前源码与本机无副作用探针；待适配，未改功能状态。

- [2026-09-29] Windows cp936 环境下，shell_exec 固定 UTF-8 解码会损坏 GBK 输出，shell_exec_global 的默认 text=True 解码可丢失 UTF-8 输出；异步 worker 的 UTF-8 JSON 输入与默认系统 stdin 编码不一致，中文 Python 任务可失败。shell 全局只读判定还会错误放行 echo 后接 & del/Remove-Item 的复合字符串；只运行了分类函数，没有执行删除。— 当前源码与本机探针，需统一内部 UTF-8 协议和按真实 shell 保守判定授权。

- [2026-09-29] 用户将目标明确为接话/承接与语气词的口语稿，而不仅是音调变化。11:42 新 sidecar 任务两条旁白仍为书面流程说明，没有语气标签或“收到/好的/我看看/咦/哦/哈哈”；语音服务直接合成原文，筛选器不删除这些词。建议隔离口语表达责任，尚未实施；真实声音能力仍须独立音频验证。 — 运行 `f5c61936-0621-4038-b8fa-bf5399349d00` 的公开事件、11:35:55 sidecar 启动时间和源码目录证据。

- [2026-09-29] 真实 DeepSeek 任务 `0aa4ad64-d86d-4ea3-9f24-b9bbf293cb04` 的三条旁白均降级自然，公开 content 没有任何语气标签；11:08 启动的 sidecar 已使用本仓源码，不能归因于旧服务。上一版可选提示/参数测试未验证真实模型遵循。需加强输出约定并用同文本独立试听分开验证文本和声音，不能把更多“惊喜”参数测试当作听感通过。 — 只读运行账本/进程目录证据。

- [2026-09-29] 改造前豆包 TTS 固定使用“自然、平静”，本次已改为五种白名单语气的动态 context_texts；2.0 指令仍须匹配支持的音色，不能直接套其他版本的 emotion/emotion_scale。文本口语化和动态语气效果需分别实测，字幕截图不能证明音频自然度。来源：`sidecar/tlb_agent/voice/providers.py` 和 `docs/design/2026-09-29-expressive-agent-commentary.md`；参数回归通过，尚未执行真实音频 A/B。

- [2026-10-25] 伙伴R05的独立评测器首版为macOS sandbox-exec + Host受管进程/临时数据，其他平台不降级为无隔离执行。已有单文件源码应用与运行时发布/重启分离，开发热更新可能加载源码，实际状态须核对；真实模型决定链仍待验收。自主恢复失败不得阻断普通Host/聊天启动。

- [2026-10-26] Three.js RoundedBoxGeometry 的圆角半径被最短边/2钳制；伙伴薄前框/玻璃使用二维圆角轮廓挤出，不能改回仅调大薄盒radius。

- [2026-11-02] 工作区 xlsx 预览的复制桥必须与 `@file-viewer/renderer-spreadsheet` 使用同一份 `e-virt-table` 构造器：渲染器内部是深路径 `import('e-virt-table/dist/index.es.js')`（取源码文件），dev 下本包若被预打包成 `deps/e-virt-table.js` 就成了两份构造器，原型补丁打不到真实表格（表现为「复制选区」永远报 no_table，⌘C 同样失效）。已在 `ui/vite.config.ts` 用 `optimizeDeps.exclude: ["e-virt-table"]` 固定两侧同源；生产构建本身会去重成同一个 chunk，不受影响。证据：in-process vite `transformRequest` 对比复制桥与渲染器重写后的模块 URL（修复前 `/node_modules/.vite/deps/e-virt-table.js` vs `/@fs/…/dist/index.es.js`，修复后两侧完全一致）。

- [2026-11-03] 用户要求伙伴主流程改造使用项目内TAOUP判据，以理解成本/变更局部化衡量简单，交付前做减法审查；优先复用权威表、消息与Host边界，不新增重复状态真源/框架。技能直接读取即可，未安装个人副本。目标一致快照不代表全动态输入同事务；当前节点原子提交不代表全目标/周期收口等所有入口迁完。

- [2026-11-03] B最终结果的引用拼写错误应拒绝该决定并反馈纠正，不能直接升级成整轮执行失败，也不能猜测ID或丢弃无依据事实后继续执行。复审记录确认同轮已读取的UUID中48a6被模型改写为4257；真实目标的暂停/取消仍优先。A/B自然语言正文与原始工具证据分开保留，简洁表达不替代任务契约和验收。见 `docs/testing/2026-11-03-companion-reference-recovery-and-dialogue.md`。

- [2026-11-03] 用户明确A/B采用少门禁模式：只将去重/在途一致性、用户控制、作用域权限、真实证据及资源边界作为刚性检查，分工/方法/往返轮数/等待由模型按提示词判断。不再因管理分类、B执行理由、恢复复选框或可选复用/等待表达而终止流程；recovery_verified保留兼容但不作为准入证明。已交付结果重做仍须明确验收不通过，旧消息重放不得覆盖新暂停。见 `docs/testing/2026-11-03-companion-dialogue-guidance.md`。

- [2026-11-06] 前台语音模型重试属于传输状态，不能经普通进展的短口语/新鲜度规则后静默丢弃；已接受工具的生命周期与模型流等待期限分离。输入token估算、上游容量拒绝和实际执行轮数须分别核对，不以替身模型测试证明真实语音时延。见 `docs/testing/2026-11-06-voice-model-wait.md`。

- [2026-11-07] 语音播放完成需按本段实际音频节点ended确认，不能靠AudioContext时钟一次比较；传输心跳不是播放完成回执。受控6ms差异原生旧版漏回调，修复后14段通过，真实供应商仍待验。见docs/testing/2026-11-07-voice-playback-ack-fix.md。

## 2026-11-16 动态展示扩展（planned边界）

- 新领域库不加入产品依赖/安装包，不以库名分支内置适配；运行时库和Agent生成adapter只在展示包/数据目录。
- 现有项目文件HTML预览、dev esbuild、受限Python exec或Chromium探针均不能直接充当可信展示包服务、生产构建器或原生沙箱证明。
- 动态展示验收必须核对实际图形、交互和新实例恢复；本轮曾出现函数值正确但SVG路径为空，不能仅凭ready/DOM/函数断言。

- [2026-11-16] 展示运行时v1采用Blob+父CSP和资源lease；CSP/SDK非CPU硬沙箱。无在线服务/SharedArrayBuffer；WASM仅显式启用。受管Node独立固定SHA下载，不依赖UI node_modules/用户npmrc。隔离Mac探针不替代完整App/Windows/模型/麦克风验收，工程JSXGraph adapter不算Agent自主生成。见 `docs/testing/2026-11-16-presentation-runtime.md`。

- [2026-11-17] 传输heartbeat不是用户进度。长语音工具进度应来自当前执行阶段并经同一播放回执；插话/取消不留旧事件，未知播放不叠加重试。SVG文字断言不能用HTMLElement.innerText，渲染ready也不证明几何约束正确。真实会话中截图可能截到自己的讲解页，不能将其当原题证据。见 `docs/testing/2026-11-17-voice-presentation-progress.md`。

- [2026-11-20] J5固定权重成对图证明中性/重复前提可引起神经答案变化；消息缩放显著缓解但未达不变性门槛。精确边去重是工程正控制，不能计作神经学习成功；推理干预结果不能替代重训对照。 — 全图真值、非目标节点预测及base各探针输出均保持一致。

- [2026-11-20] 图认知J6：max重复不变为人工结构先验，不代表中性或同义语义；前缀重放/检查点一致不等于途中状态恢复，事件写入保持不等于稀疏执行/节能。合成图数不能替代真实任务准入样本；已知逻辑的规则精确参考须作为实际价值对照。

- [2026-11-20] 图认知后续训练的语义不变增强也计入训练覆盖：若保留四/五输入，增强后入度不得超过已允许的三；manifest早期files_sha256和后期files格式不同，不能统一猜键。见docs/research/graph-cognition-lab-handbook.md。

- [2026-11-22] E3b实验环境在沙箱导入OpenMP时可能报SHM错误（启动前退出，无正式数据/模型）；保留失败日志后，同一冻结源码在允许本机共享内存的环境运行。不得借环境恢复修改正式种子、诊断分布、预算或门槛。当前学习状态只支持梯度清空的完整步边界，非任意半次反传恢复。

- [2026-11-26] Tauri 平台配置按 RFC 7396 merge patch 合并，`app.windows` 是数组、整体替换而非按 label 合并：`tauri.macos.conf.json` 里的 `main` 条目必须重复 `width/height/minWidth/minHeight`，否则主窗口退回默认 800×600 且没有最小尺寸（曾可无限缩小）。改主窗口几何要在 `tauri.conf.json` 与各平台配置两处同时改。


- [2026-12-02] 用户明确：语音选择已登记项目、列目录、读取文件不另设授权口令或切换动词门槛；危险命令和代码沿用现有统一智能体审核。项目/路径有效性及作用域校验保留，不能混作额外审批。见 docs/testing/2026-12-02-voice-project-scope.md。

- [2026-12-07] Windows 本机检出常态为 CRLF（`git ls-files --eol` 出现 `i/lf w/crlf`）：判断工作区脏文件前必须先 `git diff` 看内容，行尾差异会让 `git status` 显示已修改但 diff 为空。本轮 `sidecar/uv.lock`、`src-tauri/Cargo.toml`、两份 `gen/schemas` 经 diff 确认为纯行尾差异，提交时不得当作真实改动夹带。同理 `pnpm version:check` 的漂移告警需先排除换行因素再判真伪。修复计划见 docs/design/2026-12-07-windows-adaptation-remediation.md。

- [2026-12-10] 用户已要求回滚本轮上下文压缩方案；当前使用0.4.147时期机制，不自动恢复本轮新增128K预算、分块摘要或持久检查点。旧审查文档仅为历史记录。
