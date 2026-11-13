# Trilobite — Agent 工作规范

## Harness Session 协议（每次必须遵守）

- 开始任何实质工作前，完整读取并执行 `.harness/SESSION_START.md`。
- 按协议读取 backlog、最近决策、当前 Sprint 和 features 状态，明确本次 Session 阶段。
- 结束当前工作前，完整读取并执行 `.harness/SESSION_END.md`，更新对应状态与决策索引。
- 如果生命周期 Hook 没有注入上下文，本节仍然生效，不得以 Hook 未运行作为跳过协议的理由。
- `features.json` 是功能完成状态的唯一权威；只有满足验收标准后才能将 `passes` 从 `false` 改为 `true`。

## 产品北极星

Trilobite 是一个持续感知、主动探索、可版本化自我改进的通用智能体，不是笔记产品的改名版本。所有新增工作都应回答：它是否提高了内生目标形成、真实环境感知、跨时间持续性或反馈适应能力？

## 当前迁移阶段

Generation 0 暂时保留从 InkNote 导入的 UI 和产品域，以确保现有 Agent 主流程可运行。

- 不进行全量 UI 重写。
- 不为“代码看起来干净”一次性删除旧模块。
- 删除笔记、项目、采集或知识库功能前，先画清依赖、提供替代入口并验证 Agent 主流程。
- 新的自主性能力优先以旁路模块接入，不阻塞现有 `/chat`。
- 旧命名可以在迁移期存在；重命名必须按包、环境变量、IPC 和数据迁移边界分阶段完成。

## 架构方向

- 桌面层：Tauri + React，负责生命周期、凭据、用户可见状态和系统边界。
- 智能层：Python sidecar，LLM 统一经 LangChain `get_llm()`。
- 自主层：事件总线 → 反射/驱动 → 探索候选 → 认知执行 → 结果评估。
- 进化层：在隔离 Git 工作树中修改可进化区域，经过基线评测后晋升或回退。
- SNN 不是 MVP 依赖；Generation 0 使用规则型时序反射引擎。

## 自我修改边界

默认不要求每次代码变更都人工批准，但必须保留一个最小不可变监督层。被进化的智能体不得修改：

- 凭据和 Keychain 读取边界
- Git 代际指针与回退实现
- 评测基线和晋升规则
- 监督器自身
- 外部不可逆副作用的授权边界

提示词、技能、工具、工具路由、记忆策略和 Agent 编排属于可进化区域。

## 工程规则

- 用户未明确要求时，不修改 `/Users/wuguirong/sourceCode/inknode`。
- 先做最小增量并保持现有流程可运行。
- 文档必须区分 implemented、experimental、planned。
- 路径与状态持久化不得依赖当前工作目录。
- 任何自动进化变体都必须有 generation id、父版本、假设、变更集、评测结果和回退点。
- 保留高权限工具的审计记录；Git 只能回退代码，不能撤销邮件、交易、删除等外部副作用。

## 版本号管理

- 真源是根目录 `version.json`（`架构.产品.迭代`），其余清单与 `ui/src/generated/version.ts` 由 `scripts/version.mjs` 派生，**禁止手改派生位置**。
- 架构版本由用户决定；产品版本 +1 需用户确认；迭代版本由智能体在每次代码类交付后执行 `pnpm version:bump` 自行递增（纯文档改动不递增）。
- 提交前 `pnpm version:check` 必须通过；版本文件与代码改动一起提交，并在开发日志里写明旧版本 → 新版本。
- 界面版本显示只读编译期常量，不再硬编码或依赖运行时 `getVersion()`。详见 `docs/architecture/versioning.md`。

## 智能体身份与提交署名

- 智能体的身份邮箱是 `trilobite@xentropyai.xyz`（自有域名 xentropyai.xyz，腾讯企业邮箱）。需要对外注册服务、收发邮件或填写联系方式时，优先使用该地址。
- 智能体提交时在提交信息末尾追加共同作者尾注：`Co-authored-by: Trilobite <trilobite@xentropyai.xyz>`。
- 尾注放在正文（含验证说明）之后的末尾，与「一句话说清改了什么 + 引用 req 编号」的标题规范不冲突。
- 该邮箱当前**未关联任何 GitHub 账号**：2026-11 注册的账号被 suspend，support 通道要求手机短信验证且不支持中国大陆号码，已决定不再申诉。因此尾注只作为提交信息的一部分存在，不显示在 Contributors 列表。

## 文档真相源

- `AGENTS.md`：项目规则**主权威**（本文件）。
- `CLAUDE.md`：仅 `@AGENTS.md` 单向兼容导入 + Claude 专属差异，不重复本文件内容。
- `README.md`：产品与开发入口，**不复制生命周期状态**。
- `.harness/state/features.json`：功能完成状态的**唯一权威**；阶段目标见 `.harness/state/current-sprint.md`。
- 文档必须区分 implemented / experimental / planned，不得展示虚假自主状态。

## 核心文档

- `README.md`
- `docs/architecture/core-goals.md`
- `docs/architecture/autonomy-engine.md`
- `docs/architecture/evolution-system.md`
- `docs/architecture/migration-roadmap.md`
- `docs/research/snn-decision.md`
