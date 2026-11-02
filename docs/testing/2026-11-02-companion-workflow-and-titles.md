# 伙伴执行修复与内容标题验证

2026-11-02 BUILD/FIX。用户授权修复三项执行缺口，并新增用户B、自驱B和B→A任务标题。运行实现 implemented；真实模型/原生整条流程仍 experimental。新增 `feat-companion-content-titles` 已登记，因原生验收未做保持 false；其他 features 不变。

## 最终行为

- `review_source_not_found`、格式错误及工作条目不存在成为可恢复的读取回执。模型可以精确复制目录引用重新读取；失败来源不加入有效证据集合，伪造最终事实仍拒绝。停止、阶段、权限错误继续阻断，不当普通缺页吞掉。
- 独立复审可 complete 当前节点并持久记录验收，或 replan 明确生成替代节点；随后调度器选择下一节点。节点ID错配先反馈，连续错配保存调查正常等待，不以自然语言“已验收”替代机器状态。
- `companion_task_dispatch` 可显式核对 node_id；不能用该参数选择其他节点。A 的上下文明确以任务目标/完成标准为契约，消息换成其他工作时须报告矛盾。没有通过语义字符串匹配臆测正文对应哪个节点。
- A completed 待验收不能隐式重派。通过则 complete；不通过时，必须有当前真实业务工具核验、恢复确认和明确 retry_reason，程序原子记录 acceptance_rejected 后建立有关联的修复尝试。blocked/interrupted 的替代执行同样须诊断/对账；查询或账本管理回执不能冒充实际对账。
- 跨轮任务身份由目标/阶段/工作轮/节点/流程及父尝试派生。Host签发后在同一个SQLite写事务中复核目标开关/控制版本、权限、节点、项目、流程和旧任务版本，再同时保存任务、尝试关系、节点指针和派单消息。失败全部回滚；等待A提问的同任务对话沿用原身份。旧尝试保留并计入序号。
- 显式回读、但已不在短目录内的A回执，可按真实存储恢复工具证明元数据；归属、阶段、工作轮、流程和运行指令修订须有效。过期版本拒绝用于验收；审计/摘要本身仍不是业务完成证明。不会把旧B历史回执一律提升成当前成功证据。

## 标题

- 用户B对话和每目标自驱B会话复用主Agent `generate_chat_title()`，通过 `get_llm()`、无业务工具的请求生成短标题。工作台目录异步补齐，不要求逐一打开会话；自驱会话可直接以目标及本阶段已有B对话命名，不需要先有用户发言。
- Host单独保存自动命名来源种子。目标目录刷新保留已生成标题；目标原文变化可使旧自动标题失效并重新生成。人工改名保留；生成请求带 expectedTitle，由Host锁内比较，防止跨窗口/迟到结果覆盖改名。主Agent保存历史时也保留该来源元数据。
- 旧B记录没有完整命名来源，只识别与首条用户原文前30字符、或目标原文前120个Unicode字符完全一致的已知旧回落标题。其他已命名记录保留；历史首页继续作为“历史自主记录”分类入口，不把其多目标混合历史伪装成某个当前目标。
- A任务标题独立保存在 `companion_task_titles`，不修改 objective/success_signal、真实派单正文或历史节点关联。基于当前指令修订的实际派单内容命名，因此旧的同名“只读对账”记录也可分别呈现多行输入/data-root等真实内容。
- 标题生成排队、去重、持久缓存；修订后校验来源hash，丢弃迟到旧标题，再生成新标题。普通“继续”与单纯控制版本变化不抹掉原任务主题。失败保留实际内容回落标题并退避重试，不失败业务任务。输入查询使用消息索引和单次连接，避免每次轮询逐任务开连接。
- 列表/浮层使用短标题，详情仍显示完整任务目标和验收标准。新重试展示第N次尝试及诊断原因，帮助区分任务与执行尝试。标题不进入权限或完成判定。

## 验证

- 最终后端组合（显式启用真实Python→Rust桥）：**401 passed**，47.70s。
  `PYTHONPATH=sidecar TLB_TEST_COMPANION_RUST_BRIDGE=1 sidecar/.venv/bin/python -m pytest -q sidecar/tests/test_companion*.py sidecar/tests/test_chat_run_supervisor.py sidecar/tests/test_chat_observer_discipline.py sidecar/tests/test_tools_catalog.py`
  含错误来源纠正/不提升伪造证据、有效/旧指令版本的历史回读、持久验收后选下一节点、错误节点纠正、completed待验收拒绝隐式重派、核验失败显式退回、失败重试父关系/旧记录序号、指令写失败原子回滚、Host签发期间节点变更拒绝、标题缓存/修订竞态/失败重试。
- 真实Python→Rust桥单独 **8 passed**，34.98s；已包含在上述401组合中，不重复相加。
- 前端 **54 passed / 4 files**：工作台、内容标题装配、原会话存储及自动标题迟到/并发/失败回落。涵盖用户/自驱B、旧fallback、阶段过滤、人工改名、A短标题/完整目标及重试信息。
  `npm --prefix ui test -- src/components/companion/companionTitles.test.ts src/components/companion/CompanionWorkspace.test.tsx src/components/agent/convStorage.test.ts src/components/agent/convTitleGeneration.test.ts`
- Host `cargo test -p tlb-tauri commands::conv_history::tests --lib`：**25 passed**，含自动标题持久/刷新/目标变化及人工改名竞态。
- UI TypeScript `tsc --noEmit` 与 `npm --prefix ui run build` 通过；保留既有构建尺寸/Browserslist/Starlette/Rust警告，不进行无关清理。最后标题回落识别的补充断言单独复查。

测试使用真实临时SQLite、Host桥与模型替身。未借测试触发真实A执行，未直接更改现有任务关系、对话正文或目标控制状态，未自动启用停止目标。其他会话正在进行的TUI、版本和工具卡改动保留。

## 加载与剩余验证

需要完整加载新版Host、sidecar和UI，单刷新UI不能替换宿主逻辑。随后在伙伴工作台观察标题异步补齐，并对单目标验证“复审纠错→明确节点→派发→A回执→B持久验收→下一节点”。另外核对真实模型标题质量、费用/延迟与错误后接续。程序保留历史关联，不能按标题或正文猜测并静默改绑旧任务；需要处理旧状态时由B读取有效证据再验收或重排。本轮未实施统一token/费用预算、后台常驻或原生全目标长跑验收。
