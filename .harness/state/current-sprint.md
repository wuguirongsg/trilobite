# 当前阶段目标

**阶段**：伙伴智能体剩余能力收口与自主执行闭环（2026-10-25 复基线）。
**目标**：复用已交付的消息/目标/账本/流程/调度，按当前目标会话和A浮层收口C01–C07；补真实工具链、可执行改进、产物生命周期和长跑治理。
**默认 Session 阶段**：BUILD。
**当前计划**：`docs/design/2026-10-25-companion-replanned-delivery.md`。用户已授权重新规划并迭代开发。R01→R02先收口实际执行；R03→R04停止与具体决定；R05→R06隔离自身改进/技能工具；R07/R08接续与交互；R09/R10监督预算；R11合并C07/I08原生组合及长跑。
**本次开始**：R01无项目A研究任务的Python→Rust实际工具门对齐，含正反例和跨语言测试；其他R项尚未开始编码，完成状态只见features.json。
**历史任务处理**：C01–C04保留核心能力并补验收；C02父项目固定方案、C06固定三列布局不再作为当前实现要求，分别由任务作用域和目标会话/A浮层替代；C05仍需动作前版本/停止/对账；C07与I08合入R11。旧feature原文和未满足false保留，不把新计划当作完成。
**继续复用**：I01目标阶段、I04公平调度、每目标会话与通用I05–I07第一版已实施；通用账本/流程模板不等于来源专用流水线或可执行产物晋升。自身隔离实施、受限执行和原生长跑仍须实际验收。

## 历史阶段记录（按当时口径保留；当前方向见上文）

**阶段**：伙伴三方对话与三列工作台（2026-10-19 重新启动，按现代码复基线）。
**目标**：沿用 C01–C07 的产品验收，并按 2026-10-21 用户纠偏把 B 的持久自主欲望和无用户消息时的环境驱动加入当前阶段；三列聊天是沟通入口，B 自主运行是核心。
**多目标方向（2026-10-23 修订）**：用户目标优先，但固定 Trilobite 自我改进目标获得最低调度机会并持续推进；替代旧“用户目标空闲时才运行默认目标”的规划。I04 已实施 B/A 两层持久 3:1 接纳调度与等待补偿；增量阅读 I05 仍 planned。目标阶段隔离、保守 Host 行动门与持久待办已接入，后两项完整/原生验收尚未满足。既有多目标账本/限流与独立目标管理页为 experimental。
**默认 Session 阶段**：BUILD。
**通用账本与目标流程第一版（2026-10-24，implemented）**：按用户确认的 I05–I07 新方向交付 B 自主管理账本/原子检查点、工作方法生成/公开/用户对话修订、A版本冻结/核验反馈、周期持续目标唤醒及完整核验方法的共享模板。三项新通用 feature 已通过自动化验收；旧专用 I05/I06/I07、I02/I03完整边界与 I08长跑不冒充完成。伙伴 Python 全量186通过，复用现有 Markdown 消息，无本轮UI/Rust新增；原生真实模型短测待用户，见 `docs/testing/2026-10-24-companion-ledger-procedures.md`。
**通用账本/目标流程（2026-10-24，planned → BUILD）**：用户确认按通用账本、B 按目标生成/复用并告知技能式流程、执行核验与修订的方向实施，细节在测试中调整。按 I05→I06→I07 顺序逐项交付；旧专用 feature 保留历史，新能力独立登记。见 `docs/design/2026-10-24-companion-ledger-procedures-plan.md`。原生组合与长跑仍归 I08。
**每目标 B 会话（2026-10-23，implemented）**：用户确认 I05 前先实施。目标会话持久注册、Host owner/项目作用域、B 用户插话与目标阶段、工具轨迹/A 回执/旧记录投影、目标列表和管理跳转已接入；旧 home 只读、在途 grant 不改写，普通聊天保留。B 单槽与 I04 公平调度/A限流不变。Python组合155/补充39/新模块最终12、Rust22+6、UI55/补充26、TS/生产与宿主构建及虚构浏览器检查通过；真实模型原生短测待用户参与，长跑仍归 I08。见 `docs/testing/2026-10-23-companion-goal-conversations.md`。下一步 I05，尚未开始。
**I04 公平调度（2026-10-23，implemented）**：B 与 A 分别按组 3:1 分配 ready 接纳机会；用户组优先级加等待补偿、空份额借用、无证据不空跑，重启保留计数。同项目任务/受管写入互斥、待审/预算/冷却排除，资源释放自动继续；目标页展示调度依据。Python132/资源等待定向52与收据定向16、Rust8、UI54/补充25、TS/生产及宿主构建通过；原生组合长跑归 I08，不宣称精确费用比例或 OS 沙箱。下一步 I05 版本化阅读账本。见 `docs/testing/2026-10-23-companion-i04-scheduling.md`。
**日常工具纠偏（2026-10-23，implemented/experimental）**：按用户反馈移除目标级工具白名单，日志/检索/命令/分析沿用会话原有权限；未显式配置的常规文件修改默认自主。旧 pending 技术待办自动归档并让 B 重新判断，保留人工拒绝/暂缓；实质界面/自身运行代码调整仍需意见。通用 OS worker 尚未实现，此前“未适配工具一律不执行”已被本项覆盖。Python126/Rust7/UI52/TS/生产构建及开发宿主构建通过；用户本轮确认此前修复已测试，I02/I03 完整边界验收仍保持 false。见 `docs/testing/2026-10-23-companion-routine-tools.md`。
**下一轮规划（2026-10-23，planned 基线）**：I01–I08 已登记：目标阶段/自动归档、行动策略门、持久用户待办、公平调度、阅读账本、默认改进协议、技能工具晋升与组合实机验收。分批实施，先隔离/权限/待办，再阅读与持续推进，最后产物进化和长跑；规划时没有运行逻辑变更；本轮实施见下。详见 `docs/design/2026-10-23-companion-autonomy-iteration-plan.md`。
**I01–I03 增量（2026-10-23，implemented/experimental）**：每目标语义 phase 与自动归档已实施；B/A/嵌套工具的可信 scope、Host 最终动作门、规则版本、一次批准/写互斥/文件副本与持久“待你决定”已接入保守版。普通用户对话不继承其他自主目标上下文。通用 worker 尚无实际隔离证据，自身源码/启用型产物仍待 I07 变体验证适配；对应动作不执行。原生 Tauri/真实模型待办重启与批准恢复仍需用户短程验证；不宣称 I02/I03 全部验收通过。Python组合204/后续定向67和完整ReAct+决定24、Rust6、UI50/TS与虚构浏览器预览通过，见 `docs/testing/2026-10-23-companion-i01-i03.md`。
**目标循环实施（2026-10-22，experimental）**：G01–G06 基础实现与自动化验收完成：用户多目标/固定默认目标、主 Agent 增量观察、问题和子目标树、A 持久限流队列、结果核验/有界诊断/再规划、工作台目标管理。Python136/UI43/TS/Rust检查/生产构建通过；真实模型与 Tauri 长跑单列，旧 C01–C07 与总体欲望验收不改完成状态。计划见 `docs/design/2026-10-22-companion-goal-implementation.md`，证据见 `docs/testing/2026-10-22-companion-goal-loop.md`。
**B 项目切换与结果展示（2026-10-22，experimental）**：全局 B 的 switch_project 在一轮 ReAct 内按 Host 签发的作用域切换项目、文件根和项目工具，加载项目规则后继续；A 任务项目保持独立。混批切换/操作拒绝，后续工具复核项目仍可用。A 结果 JSON 包装和历史展示、伙伴 render_ui 快照渲染已修复；Python85/UI14/TS/构建通过，真机仍待验，passes 不变。见 `docs/testing/2026-10-22-companion-output-and-project-switch.md`。
**实施基线**：`docs/design/2026-10-19-companion-three-party-rebaseline.md` 与 `docs/design/2026-10-21-companion-desire-runtime.md`；八项 companion 新功能以 `features.json` 的 `passes` 为唯一状态。2026-10-21 的用户要求覆盖此前“长期欲望延期”的历史决定。旧 A/B 实验路径保留兼容，不把 run 事件或历史回复重新解释为新双流消息。
**跨项目作用域纠偏（2026-10-21，experimental）**：B 自主 home 不再要求绑定单一项目；Host 项目目录支持分页，B 可按精确 ID 只读检查已登记项目结构及 UTF-8 文件。新 A 任务由 B 显式选项目，Host 冻结项目 ID、工作区根和任务作用域版本；A ReAct 使用任务作用域而非父 home 绑定。旧版已绑定 home 也可跨项目只读调查和派新 A 任务，右栏显示每项任务的项目。Python/Rust/TS 定向测试通过；旧绑定数据迁移、B 自身跨项目写入轮次、完整 C05 版本门、真实双项目桌面验收仍未完成。见 `docs/design/2026-10-21-companion-global-project-scope.md`，`feat-companion-desire-runtime` 保持 false。
**作用域与驱动开关补丁（2026-10-21，experimental）**：修复全局 B 派 A 到无本地目录的已登记项目时误报 `project_unavailable`；Host 冻结逻辑项目作用域，A 文件工具使用任务独立草稿根，项目文件端点拒绝空/相对路径。项目目录增加工作区可用性证据，路径恢复可触发 B 自行再评估。B 自主运行启用/停止独立持久化，内部等待 A/新证据不要求用户手动继续；三列面板展示欲望目标、依据、完成信号与未满足程度。Python 46、Rust 定向、UI 11、前端构建通过；真实桌面/模型连续运行待验，`feat-companion-desire-runtime` 保持 false。
**B 自主欲望第一段（2026-10-21，experimental）**：固定 home 会话、Host 授权环境摘要、欲望持久状态/来源与暂停唤醒、B 自主 ReAct 轮次、普通 B→A 消息委托、A 完成后欲望再醒及三列状态已接入；Python/Rust/UI 定向验证通过。真实 Tauri/模型、跨重启长跑和连续目标质量待验，`feat-companion-desire-runtime` 保持 false。下一步优先真实模型与原生窗口验证，再补 C05 的用户插话版本门和 C07 收口。
**C01 阶段进展（2026-10-19，experimental）**：Host 可信用户消息入口与 sidecar SQLite 双流账本/消费游标已落地，定向 Python/Rust/TS 回归通过；新 B/A 调度尚未接入，C01 `passes=false`。下一步 C02 分离 B 控制与 A 执行 lane，再接 C03 用户→B 路由。
**C02 阶段进展（2026-10-20，experimental）**：普通 chat/B 控制/A 任务执行分槽准入，Host 伙伴 owner/项目绑定启动校验、run lane 持久化与旧账本迁移已落地；定向 Python 与完整 Rust 回归通过。B/A 调度尚未接入，C01/C02 `passes=false`；下一步 C03 将可信用户消息唤醒 B，并在后续 C04 由 B 派发 A。
**C03 阶段进展（2026-10-20，experimental）**：可信用户消息现可唤醒 B 独立运行槽；B 依据有界来源信封和任务快照做结构化决策，决策先持久化，再幂等写用户回复或 B→A 任务消息；启动时恢复待处理用户消息，旧项目绑定变更给出明确提示。A 尚未自动消费任务消息，三列 UI 尚未接入；C01–C03 的完整验收均未满足，`passes=false`。下一步按复基线先做 C06 第一段可用三列纵向切片，再做 C04 A/B 自动往返。
**C06 第一段进展（2026-10-20，experimental）**：伙伴窗口新增独立三列工作台：左侧新 B 会话列表，中栏从双流账本读取和可信提交用户↔B 消息，右栏按会话读取 A 任务和 B→A 消息。按用户后续反馈，伙伴窗口已收成单一三列视图，移除旧版对话、自驱轨迹及重复的语音设置页签；旧数据/后端实验路径未删除，语音设置保留在主设置页。Host 为新 B 会话保存元信息；已开始但未绑定的会话仍可首次绑定，已有作用域的会话不可随意改绑。前端构建、组件回归、Host/sidecar 定向回归和宽窄浏览器空态检查通过；尚无 A 自动执行与 A→B 反馈，真实 Tauri/模型待验，C06 与其依赖项的 `passes` 均保持 false。下一步 C04 接 A 自动消费、工具事件和双向消息，再接 C05 用户插话与任务修订，最后补齐 C06 工具证据/状态与 C07 实机验收。
**C04 增量（2026-10-20，experimental）**：A 已自动消费 B→A 任务消息，在独立 A lane 复用现有 ReAct 与可信父会话项目绑定，A 结果/阻塞消息回到 B 并唤醒 B 决策；B 可在同一任务继续派发，最多 6 轮，工具事件留在 run 账本并在 A 消息附有界证据摘要。任务级“停止/继续”通过 Host 门禁进入 sidecar：运行中先 `pausing`，当前轮次收尾后 `paused`；恢复按账本游标处理，重启中断标记 `interrupted`，已完成 run 先回放结果而不重执行。定向 Python/前端/Rust 构建通过；真实 Tauri/模型、A 中途进度/追问、方向修订、工具前版本门、完整工具证据 UI 及审批恢复尚未验收，C04/C05/C06 `passes=false`。下一步按 C05 补运行中插话与版本门，再做 C06/C07 收口。见 `docs/testing/2026-10-20-companion-ab-continuation.md`。
**C02/C03 纠偏增量（2026-10-20，experimental）**：用户明确 A/B 均需完整 ReAct。B 已从无工具结构化决策器改为先在独立 B lane 使用 `research_agent.run_chat` 和父会话既有工具权限调查，再根据报告结构化回复用户或向 A 发普通消息；A 原 ReAct lane 不变。A 执行中 B 可处理新用户消息。B run 按触发消息固定 turn ID；失败中断不自动重跑工具，恢复时提示核对。45 项 companion/chat 定向测试通过；真实模型、桌面授权、工具副作用版本门与长期运行仍待验，C01–C07 `passes=false`。见 `docs/design/2026-10-19-companion-three-party-rebaseline.md` 纠偏节。
**C06 运行证据增量（2026-10-20，experimental）**：Host 门禁读取 B/A 各自 run 与事件，三列工作台中栏/右栏分别重放思考和工具卡片；刷新/切换按会话、任务和 run 游标恢复。输入区复用主 Agent 的会话模型与思考深度控件，B/A 在后续轮次读取同一会话模型绑定与推理参数。伙伴相关后端 30、前端 21 项及 TypeScript、Rust 检查、生产前端构建通过；真实桌面模型/授权、长轮次负载与完整 C07 仍待验，C01–C07 `passes=false`。见 `docs/testing/2026-10-20-companion-run-trace.md`。
**C06 项目选择增量（2026-10-20，experimental）**：已开始但未绑定的 B 会话可首次绑定项目；中栏常显项目选择提示，B 遇到明确的仓库现状/代码操作请求时先请求绑定，收到 research_agent 的项目选择事件或 A 的缺项目阻塞消息后也不再派发 A。此前无项目作用域的 A 任务继续阻塞，绑定后须重发任务。Python 33、前端 7、TypeScript、Rust 定向和前端生产构建通过；真实桌面绑定/重发及 C07 仍待验，C01–C07 `passes=false`。
**C03/C06 分工与消息可见性增量（2026-10-20，experimental）**：B 的 ReAct 与派单提示改为默认让 A 落实已有任务和项目改动，B 的工具权限未收缩；A→B 回复按原始消息身份从 Host 门禁的账本跨任务读取，中栏显示为 A→B 抄送并链接右栏完整任务对话。Python 35、前端 8、TypeScript、Rust 检查及前端生产构建通过；真模型能否稳定优先委托、原生窗口重放/跨任务负载仍待验，C01–C07 `passes=false`。B 持久欲望仍延期。
**C04 中途消息增量（2026-10-20，experimental）**：A 每个 ReAct 轮次结束可发送 progress/question/result，B 在同一任务回答并唤醒 A；需要用户决定时任务进入 waiting_for_user，用户答复可经 B 回到原任务。项目作用域、六轮预算和幂等续派保持校验；等待用户时停止/恢复保留原状态。中/右栏标明 A 消息类型。Python 39、UI 8、TypeScript 与生产构建通过；真模型格式遵循率、原生窗口多轮和 C05 工具前版本门仍待验，C01–C07 的相应 `passes=false`。见 `docs/testing/2026-10-20-companion-ab-continuation.md`。
**上一 Sprint 交接（可见协作浏览器，未收口）**：H1–H5 及相关浏览器功能的现有 `passes=false` 保持不变，原生/真模型/Windows/站点验收继续独立跟进；以下浏览器记录为历史交接，不代表本期伙伴三方能力已实现。

## 浏览器阶段交接记录

**Tbrowser 启动恢复（2026-10-16，experimental）**：新增独立首页与设置，默认恢复未关闭标签顺序及激活位置，可改为每次新标签页；本机 Profile 原子会话文件，明确区分退出整窗与关闭单标签。56 Rust、8 JS、五轮重启/异常退出/末标签/设置反馈及自动收起原生回归通过，已重打包。恢复只重载 URL；Windows 及跨站真实业务验收不由本增量替代，features 不变。见 `docs/testing/2026-10-16-tbrowser-session.md`。

**CEF 控制呈现（2026-10-16，experimental）**：页面全宽；浏览器内对话右栏改为地址栏右侧状态按钮和系统原生菜单，任务经主 Agent 发起。原 Overlay 会造成整窗点击失效，已移除；用户确认菜单/点击/拖窗正常，见 `docs/testing/2026-10-16-cef-native-menu-input.md`。激活标签新增外展大圆弧与白色导航栏融合；六标签首/中/末激活、宽窄窗口、保页/关闭回归通过。features 不变。

**CDP 增量（2026-10-15，experimental）**：macOS 可见浏览器已默认改为 Trilobite 启动独立系统 Chrome + 专用持久 Profile + 后附着 CDP；研究 Agent 的 `visible_browser` 契约、人工接管与 H4 门禁不变。旧 Playwright 直接启动路径可通过环境变量回退；Windows 暂沿用旧路径。两后端虚构站点有头回归 8 passed，相关定向回归 47 passed / 3 skipped；Ozon 账号后台、实机主应用与 Windows 尚未验收，H1–H5 `passes` 不变。见 `docs/testing/2026-10-15-visible-browser-cdp.md`。

**浏览器发行版试用（2026-10-15，experimental）**：用户暂缓独立安装，先用 Playwright 驱动系统现有 Chrome。macOS 默认 Chrome Stable + 独立 `chrome-profiles/`，本地有头协作/H4 回归 12 passed；Windows 暂沿用原运行时。Ozon 真实站点仍待用户重启后验证，H5 保持 false。见 `docs/testing/2026-10-15-visible-browser-system-chrome.md`。

**最新增量（2026-10-15，BUILD / experimental）**：用户实测 H1–H3 无大问题，要求浏览器工具卡片显示意图并推进 H4。意图字段/按动作备用摘要已实现；H4 SQLite 检查点、修订版本、未知外部动作登记与核对、重启/交还后重新观察门、待核对期间 Agent 点击/填写/脚本拒绝已实现。虚构有头夹具模拟一次提交后回执丢失与重启，提交计数未增加；真实 Tauri/模型与交易授权/幂等仍未验收，`feat-headed-browser-*` 均保持 false。见 `docs/testing/2026-10-15-headed-browser-h4.md`。

**新路线（2026-10-14，BUILD / experimental）**：用户确认拆分并开始“research_agent + 可见 Playwright Chromium”路线。H1–H3 见 `docs/design/2026-10-14-headed-browser-implementation-plan.md`，正在实施 sidecar 会话、Agent 工具与主聊天人工交接。H4 checkpoint / H5 真实电商站点另行验收。允许首轮页面 JavaScript；它尚不能可靠技术性阻止敏感读取或交易脚本，真实账户/交易前须补授权与专项验证。CEF 原型保留。`feat-headed-browser-*` 均保持 `passes=false` 直至各自标准满足。

**本轮实现（2026-10-14 13:26，experimental）**：浏览器最小操作闭环（REQ-92）——宿主自有有界循环（感知元素 → 单步模型 → click/type/scroll → 读结果，≤8 步）+「我来操作 / 交还给 Agent」+「立即停止」。三层门禁：sidecar `browser_operate` 无工具操作员模式、宿主 `act|final` 严格解析、CEF renderer 动作与元素清单权威校验（`parse_page_action` / `validate_inventory`）。证据：CEF 19+2、node 7、宿主 browser_chat 11、sidecar 1152 passed（2 项既有无关失败）；真机与真实模型闭环待用户验收，`feat-browser-agent-adapter` / `feat-browser-control-privacy` 仍 `passes=false`。见 `docs/design/2026-10-14-browser-operate-loop.md`、`docs/testing/2026-10-14-browser-operate-loop.md`。

**本轮实现（2026-10-14，experimental）**：CEF 右侧真实对话、私有管道、现有 chat run/SSE/cancel、逐条附带当前页与隐私/导航失效门已实现；62 项自动测试与隔离原生真实模型/停止/表单拒绝/最小窗口有证据，最新关闭 exit 0。正式入口完整重启后的新 `browser_readonly` 模式和退出压力仍待验，`feat-browser-chat-readonly` false；自动操作未开放。见 `docs/testing/2026-10-14-browser-chat-readonly.md`。

**最新授权（2026-10-14）**：用户确认手动浏览与样式无大问题，小问题延后；开始真实右侧对话 + 按需当前页感知。BUILD范围见 `docs/design/2026-10-14-browser-chat-readonly.md`：私有父子管道、现有chat run/停止、一次性附页、宿主隐私/导航失效门；不开放自动点击/输入或通用JS。旧C0/隐藏复用/Windows门槛保持独立，不据用户浏览反馈宣称全部验收。

**最新增量（2026-10-13，优先于下方历史限制）**：用户批准直接实施仅手动浏览版视觉改造，右侧“对话优先，过程折叠”，未来功能只静态预留。CEF 工具栏/360px 右栏及固定输入区已实现 experimental；10 项测试、原生普通/最小尺寸与导航回归通过。Agent/发送/接管/导出未接通，C0 其他门槛及 features passes 不变。见 `docs/testing/2026-10-13-browser-manual-visual.md`。

**当前增量（2026-10-12）**：用户确认开始 C0 独立 CEF 可行性实验；只验证内核与原生交互，不替换现有 WK 入口、不接 Agent。当前 BUILD → VERIFY：macOS 原生实验宿主、显示/粘贴/点击/缩放、虚构 Cookie 重启与退出清理已有证据；另已实机验证左侧网页/右侧固定本地状态视图，右侧独立 no-Cookie context、固定 URL 且无 bridge。6 项测试/构建/Clippy 通过；中文 IME、有效 sandbox、分离边界越权反例/未来 IPC 与 Windows 最小启动待验，`feat-browser-cef-feasibility` 仍 false。C1–C3 尚未授权实施。方案见 `docs/design/2026-10-12-chromium-browser-migration.md`，证据见 `docs/testing/2026-10-12-cef-c0-feasibility.md`。

## 上一浏览器阶段交接（保留历史）

**阶段**：可见协作浏览器 · 手动独立窗口原型（2026-10-10 用户明确开始开发，并收窄首轮范围）
**目标**：在 Trilobite 内置独立窗口中正常手动浏览真实网页；首轮不接入 Agent，不做自动接管或选品。
**完成标准**：`feat-browser-manual-prototype` 验收通过；状态只以 `features.json` 为准，编译/单测不能替代原生窗口证据。
**默认 Session 阶段**：BUILD
**本期范围与顺序**：按 `docs/design/2026-10-10-browser-prototype-tasks.md` 的 B01 实施；B02–B05 只作后续依赖计划，本轮不开放。macOS 优先，Windows 随后另做适配和验收。
**上一阶段交接**：A2UI 未收口项保留 passes=false；本次按用户请求优先开发浏览器原型，不宣称 A2UI 或更早 Sprint 完成。下方为原 A2UI 阶段的历史元数据与交接，不覆盖本段当前目标。

## 上一阶段交接（A2UI，历史元数据）

> 由 HARNESS_SETUP 初始化时填写。阶段切换时人工更新。

**阶段**：Agent 实时生成界面（A2UI 协议 + Material 3 设计语言）（2026-09-30，用户确认设计三处关键决策，并选择**立即归档上一 Sprint 切换**）
**目标**：让智能体在判断"界面比文字更合适"时自动生成 UI——用 A2UI v0.9.1 的 JSON 协议构建界面，前端自建 React 渲染器 + 自研 M3 catalog（不引入 `@material/web`），设计语言基于 M3 并以 surface 级主题包实现"内容主题 ↔ 视觉风格"自适应；交互先做 L0 展示 / L1 本地 / L2 提交型，L3 持续协作型本轮不做。
**完成标准**：按 `docs/design/2026-09-30-agent-generated-ui-a2ui-m3.md` 的 I1–I7 及 `docs/design/2026-10-01-a2ui-visual-quality-plan.md` 的视觉质量增量验收（I6 = L3 已 `deferred`）；`features.json` 中所有非 deferred 的 `feat-a2ui-*` 均 `passes=true` 才算完成，完成状态**只以 `features.json` 为准**；非法 JSON 不得进入 UI、UI 失败不得阻塞文本回答、真机闭环须有真实窗口证据（不以 mock 代替实机验收）。
**默认 Session 阶段**：BUILD
**本期范围**：契约基座（catalog schema + 双校验 + `render_ui` 工具 + `ui_surface` 事件 + 能力开关）→ 前端渲染最小闭环（10 个核心组件 + L0/L1）→ L2 提交型交互（可见操作记录 + revision 门控 + 幂等）→ 主题包与内容自适应（10 个语义主题包，构建期 HCT 派生 + 对比度校验）→ 表达性令牌与富组件 → 收口验收。**明确不做**：L3 持续协作型（`feat-a2ui-l3-continuous` 为 deferred）、`@material/web`、Agent 自由写 CSS/HTML、界面自带授权。沿用人工工具审批，UI 不是授权旁路。
**实施顺序与依赖**：`feat-a2ui-contract` → `feat-a2ui-renderer-core` →（`feat-a2ui-action-l2` ｜ `feat-a2ui-theme-packs` → `feat-a2ui-expressive-tokens`）→ `feat-a2ui-verify`。2026-10-01 用户确认的视觉质量补充：先固定真机基线，再做 `feat-a2ui-composition-quality`（构图）和 `feat-a2ui-surface-hierarchy`（标题/排版）；用户复测后增加 `feat-a2ui-news-rich-items`（逐条摘要/来源/时间/原文/配图及栏目分区），三项均须真实模型与窗口验收。最新优先级：按 `docs/design/2026-10-01-a2ui-visual-quality-plan.md` 第 8 节，先完成同内容主题对照与字体、文字色、背景、形状/间距、品牌色的成套视觉配方，再推进其余主题回归与 V5 总验收；新闻双列细节暂列回归项。受控自适应布局 V3 需前述对照证据证明必要后再排入。L2 仍按独立功能项推进，既有依赖关系不变。
**视觉阶段最新验收反馈（2026-10-01）**：用户确认 V0、V1、V2、V4 人工测试无明显问题，V3 现有布局此前已测；不再将这些人工观感项列为待用户重复测试。`feat-a2ui-visual-baseline`、`feat-a2ui-surface-hierarchy`、`feat-a2ui-theme-packs` 已满足各自验收并置 `passes=true`。V1 的三场景各 3 次留档、新闻原文/配图真实性、L2 与 V5 全链路仍按独立功能项核对；状态以 `features.json` 为准。
**上一 Sprint 交接（伙伴三方对话与三列工作台，未收口·用户决定暂停）**：用户 2026-09-30 选择"先切换 Sprint 做 Agent 生成界面，后续再切回来"。切换时该 Sprint 的 12 项 `feat-companion-*` 中 4 项 `passes=true`、8 项 `passes=false`（含 P0 的执行 lane、B 路由、A/B 往返、插话控制、三列界面与收口验收，具体以 `features.json` 为准）；**未收口原因是排期切换，不是验收失败**，不得因本次切换宣称通过。切回时从 `features.json` 中 `feat-companion-*` 的 `passes=false` 项与 `docs/design/2026-09-30-companion-three-party-implementation-plan.md` 的 C01–C07 继续；B 的长期自主驱动欲望及无用户输入时的新目标生成仍延后设计与排期。**切回触发**：本 Sprint 的 `feat-a2ui-*` 全部通过，或用户明确要求切换。
**上一 Sprint 交接（Windows，未收口）**：原 Windows 工具适配完成与未完成状态均保留在 `features.json`；W08 真实相机/主伙伴避让/DPI、W14 macOS/真实 Tauri/干净机器证据及 W09/W10/W13 延期项独立跟进，不能因 Sprint 切换宣称通过。原计划及证据见 `docs/design/2026-09-29-windows-tools-adaptation-plan.md`、`docs/testing/2026-09-29-windows-tools-p1.md`。
**Windows 阶段范围调整（2026-09-29）**：TikZ/LaTeX 导出 W09、视频生成/预览 W10 延期；共享 Hook W13 保持原样，其未提交改动已全部撤回；三项保留 passes=false，综合验收移除 W10/W13 依赖。其余设备/macOS/应用/干净机器证据独立补齐。
**Windows 阶段交接**：W01–W07、W11/W12 已满足单项验收（状态只以 features.json 为准）；路径/可信根、脚本/编码/ignore、下载、真实环境/UA 与文件链接的原生 Windows 组合 385/前端 27 通过、TypeScript 通过。W08 仅设备名称/诊断/取消恢复增量，真实相机/主伙伴避让/DPI 待验；W14 CI 配置已准备，macOS/真实 Tauri/干净机器证据待补；W09/W10/W13 延期，共享 Hook/调用配置已核对无差异。证据见 `docs/testing/2026-09-29-windows-tools-p1.md`，首批见 `docs/testing/2026-09-29-windows-tools-adaptation.md`。后续独立补设备/应用/macOS 实机证据，不触碰共享 Hook；新代码需重新加载，原语音实机状态保留。
**W01 后续修复**：用户截图暴露固定 30 秒不适合构建和超时卡片误报成功；已改为默认 120 秒、`timeout_seconds` 1–600 秒，直接前台受管执行，超时保留日志并发送失败状态。补充原生 217/前端 15 回归通过，含实际 31 秒命令和截图同类后台管道复现；待重启 sidecar，未宣告真实 Cargo/桌面验收。见 `docs/testing/2026-09-29-shell-timeout-fix.md`。
**Windows 阶段授权与排期**：用户曾要求按审计建议拆任务、排优先级并开始适配；计划见 `docs/design/2026-09-29-windows-tools-adaptation-plan.md`，原审计见 `docs/testing/2026-09-29-windows-agent-tools-audit.md`。
**Windows 阶段有效决策**：每命令私有 Job + 启动门；POSIX 保留 session/process group；默认 cmd.exe 与显式 PowerShell；授权复杂语法保守要求确认，内部 worker 固定 UTF-8，文件编辑不整体改换行。详见适配计划。

## 上一阶段交接（语音，保留）

基础闭环见 `docs/testing/2026-09-28-voice-cloud-mvp.md`，执行旁白见 `docs/testing/2026-09-29-agent-live-commentary.md`；真实云端/主伙伴窗口、done 前出声、模型公开旁白生效率、延迟与打断恢复仍须按原验收标准收口。
**当前版本**：v0.1.0（Runtime Foundation + Note 域退场，见 `docs/releases/v0.1.0.md`）
**语音阶段有效决策**：docs/design/2026-09-28-voice-cloud-mvp-and-local.md、docs/design/2026-09-29-agent-live-commentary.md 与 docs/design/2026-09-29-spoken-expression-layer.md。增量为工具轮模型旁白/异步播放，不先新增说话工具。第二阶段 SenseVoice/Kokoro，本期不做。
**本次授权增量**：docs/design/2026-09-29-expressive-agent-commentary.md；实测确认可选标签全部被省略后，加强说旁白时选白名单语气的要求、直接交流正反例、合成演绎指令；增加临时同正文语气试听。代码/回归与人工听感分开验收，不增加逐句 LLM。
**最新授权（优先于上条历史限制）**：用户确认实施 docs/design/2026-09-29-spoken-expression-layer.md；保留语气解析/合成/试听/播放基线，将口语创作转入独立无工具 LLM 上下文，经现有旁白请求异步生成，每条选中的进展增加一次调用。字幕与声音同稿，任务模型只提供公开进展；本次新增 feat-voice-spoken-expression*。
**增量交接**：独立表达代码与后端 184/前端 248 回归、TypeScript/生产 UI/最新 debug 测试包通过；完全退出后打开本仓新包并应用/重启 sidecar，使用 `docs/testing/2026-09-29-spoken-expression-layer.md` 新多步任务，比较口语措辞、同稿字幕、音色响应、额外延迟与主/伙伴打断。feat-voice-spoken-expression 已完成；新表达及既有三项实机验收保持 false。
**实现顺序**：已交付云端代码基线 → 工具轮 commentary 与来源校验 → 有界播放与字幕 → 隔离口语表达 → 当前 DeepSeek/豆包实机验收；新增完成标准见 feat-voice-live-commentary-*。
**现有代码基线**：Tauri/React、Python sidecar、现有 ChatRun 账本与 get_llm()。
**本阶段明确不做**：本地模型、唤醒词、自动发送、声音复刻、全双工；不重写 ReAct 或 Keychain。
**保留约束**：凭据、授权、审计、不可逆外部副作用、监督器和回退边界继续遵守项目不可变安全规则，但不预设新的伙伴内部架构。
**回退记录**：当前 `main` 已直接回到普通对话基线 `f670af78d58f30ffa708d565fa65ed884a3e1bea`；其后的委派实现不再保留在当前分支。
**分支**：`main`（2026-09-29 本次代码交付所在分支）
**上一阶段未收口（暂不阻塞）**：伙伴核心重新定位仍为 Proposed；`feat-companion-chat-mvp-verify`、`feat-opt-context-verify`、`feat-chat-context-usage-meter`、`feat-process-guidance-verify`、`feat-runtime-node-windows` 仍为 passes=false，本阶段不处理。

---

**模块退役（2026-10-08）**：Generation-0 自主层（世界观察）与 OrganismCore（SNN 自驱探索）已整体退役——后端 `sidecar/tlb_agent/autonomy/`、`consult_world`/`open_autonomy_panel` 工具、`/autonomy/*` API 路由、前端自主面板/探索页/观察详情页、宿主 `autonomy.open_panel` action、`torch`+`snntorch` 依赖与 `<数据根>/trilobite-autonomy/` 数据全部移除。伙伴欲望循环不受影响（唯一硬断点 `chat_observer` 的 autonomy import 已先摘除）。详见 `.harness/registry/decisions/2026-10-08-retire-autonomy-and-organism.md`。**注意**：`features.json` 中相关条目因协议禁止删除而保留为 `passes=true`，与现实不一致（见 `constraints.md`）。

---

## 阶段历史

| 阶段 | 完成时间 | 主要产出 |
|------|----------|----------|
| Generation 0 · 工作区文件化 | 2026-09-05 | Vault 全文件浏览、Monaco 编辑、Agent 文件工具与 Rust host 写入 |
| Generation 0 → 1 · 最小自主探索闭环 | 2026-09-08 | 议程/调度/测试传感器/有界观察/Outcome、情境图、网络世界、对话接地、对话式 Plan |
| Runtime Foundation · Phase 0 | 2026-09-10 | 隔离 source runtime：Rust-only Host、随机 UI 端口、源码 sidecar、独立数据目录 |
| Runtime Foundation · Phase 1 | 2026-09-10 | RuntimeInstanceManager、子进程自绑定端口、candidate 副作用隔离、receipt 进程树清理 |
| Runtime Foundation · Phase 2 | 2026-09-10 | 自定义协议加载外部 UI dist、generation 指针、UI-only build 原子切换/回退、移除 broad loopback IPC 授权 |
| Runtime Foundation · Phase 3（首批） | 2026-09-10 | 删除采集/手写/退役图谱/note_operations 遗留链；新建 trilobite-protocol crate（instance/generation schema） |
| Runtime Foundation · Phase 3b | 2026-09-10 | trilobite-runtime/capability/legacy 三个 crate；配置入 runtime；Note 模型+FsStorage 入 legacy；删除 inknote-core/inknote-storage |
| Note 域退场（Workspace 文件语义收口） | 2026-09-11 | 前端迁移到工作区文件语义（quick capture/plan/chat 引用/项目引用/app 路由/回收站）；删除 Note 后端命令、noteStore、types.ts Note 类型、sidecar note 工具与 trilobite-legacy |
| Phase 4 · 发布运行时（Release Runtime） | — | 部分完成：受管 Node/工具链、baseline generation、catalog 已就绪；`feat-release-bundle-verify`、`feat-runtime-node-windows` 阻塞于外部环境，暂停（本阶段不处理） |
| Phase 5 · 自主事件存储与观察详情（Autonomy Event Store） | 2026-09-11 | 事件迁入 SQLite（`events.db`）、保留策略、游标分页 API、全屏观察详情页、`consult_world` 时间范围查询（5 项全部通过） |
| OrganismCore V1 · 可见的 SNN 自驱探索（MVP） | — | **历史方案已归档**：曾完成 Slice A+C；不再作为伙伴智能体的待恢复路线，新设计可独立评估现有代码是否保留或退役 |
| Chat 并行运行 · 跨 conversation 并行与可重连后台运行（Slice A+B） | 2026-09-15 | **完成**：11 项全部通过（stable id / per-conversation store + 应用级 chatRunClient / 授权队列 / sidecar 准入 / Host 历史原子写 / ChatRunSupervisor + SQLite 账本 / 可重放 events API / 断线重连与 interrupted UI）；Slice C 记入 backlog 待评估 |
| 可观测性与统一日志（Observability & Unified Logging） | 2026-09-15 | **完成**：8 项全部通过（JSONL 契约/脱敏/轮转、Host+Sidecar+UI 三层落盘、跨层 run_id 关联、read_logs API 与 Agent 工具、error 日志传感器） |
| 软件工程运行时（Software Engineering Runtime · KISS） | 2026-09-15 | **完成**：9 项全部通过（文档真相源、AGENTS/CLAUDE 分层发现注入、repo 只读探测+建议命令、`read_file` content_hash、`edit_file` expected_hash/stale_revision、`search_files` ignore+regex+glob、`shell_exec` 进程组终止/取消/输出上限、验证提示词、bootstrap 验收） |
| Reasoning / Thinking 流兼容性修复 | 2026-09-28 | **完成**：4 项全部通过（OpenCode DeepSeek 专用适配、canonical reasoning 归一化、provider/protocol adapter registry、raw 流契约 fixtures + GUI 实机冒烟）；OpenCode `deepseek-v4.1-flash` + high 真实 reasoning 持续输出，thought/text/tool 不串流不重复 |


## SNN 用户授权增量（2026-10-18）

默认 BUILD；用户要求运行时持续学习及设置内独立状态面板，优先在既有取证旁路上实现监督式学习与可追踪晋升/回退。代码实现为 experimental，真实场景由用户测试；验收状态见 feat-snn-continuous-learning-verify / feat-snn-learning-panel-verify。神经元扩容 feat-snn-topology-evolution 仅 planned，本轮保持 64；不改变现有浏览器未收口项和监督器边界。方案见 docs/design/2026-10-18-snn-continuous-learning.md。
