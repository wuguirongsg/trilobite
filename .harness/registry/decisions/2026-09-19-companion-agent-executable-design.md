# ADR：伙伴智能体采用“管理控制面 + Research 执行面”的持续推进架构

- 日期：2026-09-19
- 状态：Accepted as design baseline / 未实施、未排期
- 详细设计：`../../../docs/design/2026-09-19-companion-agent-executable-design.md`

## 背景

既有伙伴上下文、INVESTIGATE 边界、主动研究闭环和 RSI 建议分散在四份文档中。当前实现会在取证前生成问题与追问，取证后缺少综合；同名问题的新证据被直接忽略；UI 因此稳定表现为“发现问题卡片”，没有形成由伙伴持续推进的工作流。

## 决策

1. Companion Agent 是跨时间的管理控制面：理解用户、维护 Concern/Workstream、感知事件、排优先级、委派、验收并决定继续/转向/等待/询问。
2. Research Agent 是执行面：通过结构化 `DelegationTask` 接收目标、上下文、权限与停止条件，返回带证据和回执的 `ResearchOutcome`。
3. 从现有 `run_chat` 抽取共享 `AgentLoopKernel`；后台不伪装成 ChatRequest，也不直接复用前台 SSE 外壳。
4. discovery 的权威对象从 question 改为有目标、状态、证据、成果、下一步与唤醒条件的 Workstream；取证后必须重新综合，同名问题的新证据更新 revision。
5. 在 A0/A1 和已有授权的低风险范围内，伙伴无需用户输入“继续”；价值判断、权限扩大、不可逆外部动作与监督层边界交还用户。
6. 用户可以只给模糊 Direction。伙伴必须通过 Orientation Loop 自主建立暂定目标树、选择当前 horizon、执行低风险最小探索并修订 framing；事实/方法/一般优先级不清不能默认变成用户澄清阻塞。
7. Workstream 达成只是阶段里程碑。运行时强制 AchievementReview，检查残余缺口、副作用、新机会和父 Direction，再创建 successor、进入 maintaining 或带条件等待；旧成功标准冻结，禁止移动目标线。
8. SNN/OrganismCore 是可选的候选注意与选择器，不是伙伴本身；无 SNN 时规则基线仍须完成管理闭环。
9. 首个 MVP 以“模糊方向自主操作化 → 两代真实推进 → 达成后反思/后继”的完整链路验收。

## 结果

- 后续进入 PLAN 时按 contracts → context/store → orientation → AgentLoopKernel → ResearchExecutor → manager/outcome/achievement loop → workbench → optional SNN 拆分。
- 四份来源文档保留为历史输入并标记已合并；本文与详细设计是当前基线。
- 本次不修改 `features.json`，不宣称伙伴闭环已经实现。
