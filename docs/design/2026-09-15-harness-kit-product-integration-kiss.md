# harness-kit 产品侧整合（KISS 版）

> **状态**：**Superseded / 作废（2026-09-15）**
> **作废原因**：用户澄清只是**借鉴 harness-kit 对项目流程的管理方法与思想**，并未要求搬运 `.harness/` 协议文件、vendor pack、ensure/投影等产物。本文档把"借鉴思想"过度实现成"搬运产物"，前提不成立。
> **取代者**：`docs/design/2026-09-15-project-development-process-model.md`。本文档保留仅作审计。

- **原状态**：Proposed（已作废）
- **日期**：2026-09-15
- **主题**：把 harness 协议作为**产品能力**，让 Trilobite 管理用户软件项目的开发过程；与现有产品 PM（projects/requirements/tasks）分层共存
- **参照**：`/Users/wuguirong/sourceCode/tuicode`（产品侧整合先例）、`harness-kit-v2`（协议发行源）
- **关联**：
  - `docs/design/2026-09-15-software-engineering-agent-runtime-kiss.md`（执行内核）
  - `.harness/registry/decisions/2026-09-15-se-runtime-kiss-review.md`
- **前置事实**：本仓 `.harness/` 与 `harness-kit-v2/template/.harness/` **逐字节相同（0.5.4）**，仓库研发流程无需再整合。本设计只谈**产品侧**。

---

## 1. 决策与定位

| 问题 | 决策 |
|---|---|
| 整合目标 | **产品侧**：Trilobite 能为用户软件项目铺设并驱动 harness 协议 |
| 完成状态权威源 | **按执行者分层，不做双向同步** |
| 是否照搬 tuicode | **否**，只取模式，不取机器（见 §2） |
| 过程状态存储 | **复用现有** `plans` / `chat_runs` / `change_proposals` / `delegation_grants`，不新建 supervisor/autopilot |
| 执行内核 | 复用 `2026-09-15-software-engineering-agent-runtime-kiss.md` |

harness 在本设计中是一个**可移植的执行合约与互操作格式**，不是新的 PM 数据库，也不是仓库自身 dev tooling。

---

## 2. 为什么不是照搬 tuicode

tuicode 的产品侧整合是对的，但它的 `supervisor/` + `autopilot/` 约 **50 个模块、30+ 设计文档**，是把"最终形态当第一版"——正是我们在 SE runtime KISS 评审里否决的模式。

本设计只保留 tuicode 已验证有效的四条**模式**：

1. **内置钉扎 protocol pack（离线）**，网络安装/升级为可选；
2. **Host/Sidecar 机械等价实现协议意图**（Supervisor/Sidecar 不是 CLI Session，Hook 抓不到，必须自己实现 brief/完成闸门/record/ensure）；
3. **同意模型**：ensure 晚于开工授权，commit-msg/CLI 配置仅显式 opt-in；
4. **完成不可自评**、预算只做硬顶。

明确**不取**：独立 SupervisorAgent ReAct 内核、Autopilot 多循环、CandidateEpic、50 模块运行时。

---

## 3. 核心：按执行者分层的单权威模型

同一软件项目在同一时刻只有一个"完成状态权威"。权威由**谁在执行**决定：

| 模式 | 权威 | `.harness/` 角色 | 产品 DB 角色 |
|---|---|---|---|
| **trilobite-executed**（默认） | 产品 DB | **只读投影**（生成物，不手改） | 规划 + 完成状态的唯一真相 |
| **external-agent-executed** | `.harness/` | 唯一真相（Claude/Codex/OpenCode 直接读写） | **只读导入/观察** |

规则：
- **绝不双向同步**。每个项目绑定一个 `executor_mode`，决定投影方向。
- 模式可显式切换，但切换是一次**迁移动作**（记录决策 + 明确冲突处理），不是持续同步。
- 投影文件带生成标记（如 `.harness/.generated-by-trilobite`），提示"勿手改"；trilobite 模式下不把外部对投影文件的手改当作真相。

这直接消掉了"两套完成状态必漂移"的风险。

---

## 4. 架构与组件

```text
用户软件项目（target project）
  ├─ .harness/           ← 由 ensure 铺设；trilobite 模式下是产品 DB 的只读投影
  ├─ AGENTS.md / docs/   ← ensure 铺设；同时是 SE runtime 的指令来源
  └─ 源码

Trilobite
  ├─ 产品 PM（trilobite.db）  requirements/tasks/materials/whiteboards
  ├─ plans / chat_runs / change_proposals / delegation_grants   ← 复用
  ├─ SE runtime（KISS）        repo 发现 / patch / 命令边界 / 验证提示词
  └─ harness 适配层（新，sidecar/tlb_agent/harness/）
        protocol.py    路径常量、版本探测
        ensure.py      非破坏式铺设 protocol pack（同意门控）
        tools.py       harness.status/brief/features/record/ensure
        projection.py  产品 DB ⇄ .harness/ 的单向投影
        vendor/harness-kit/  钉扎 template + VERSION + LICENSE + NOTICE
```

要点：
- **vendor pack 打进 sidecar 包**（`sidecar/tlb_agent/harness/vendor/`），离线可用，用 `importlib.resources` 或 `Path(__file__)` 定位；上游 Apache-2.0 要求随包带 LICENSE/NOTICE。
- **不引入 supervisor/autopilot**。
- **不把 `.harness/` 当产品数据库**。

---

## 5. 状态映射（产品 ↔ harness）

| harness 概念 | trilobite 产品对应 | 处理 |
|---|---|---|
| `backlog.md` | requirements 池 + task 的 `backlog` 列 | 投影为只读摘要，不反向导入 |
| `features.json` | tasks（含 `checklist`/`acceptance_criteria`） | **产品 DB 权威**；投影生成；完成来自任务状态迁移 |
| `current-sprint.md` | `milestones`（现有表） | 投影生成；v1 不为"sprint"新建实体 |
| `registry/`（decisions/sessions） | 会话历史 + `change_proposals` + `plan_events` | v1 只支持 `harness.record` 追加运行摘要 |
| DISCOVER→…→RETRO | `plans` 阶段 / SE runtime 状态 | 语义映射，不新建状态机 |
| hooks（SessionStart/Stop…） | sidecar/host 机械等价 | 不依赖 hook 约束自身循环；hook 只服务外部 CLI |

外部模式（external-agent-executed）下上表**反向**：只读导入 `features.json` / `current-sprint.md` 用于展示，不写回产品 DB，除非用户显式发起一次迁移。

---

## 6. 安全与同意模型（复用产品既有能力，不照搬 tuicode）

- 所有对目标项目的写入（含 ensure 铺树）走**现有授权链**：`change_proposals`（pending→approved）/ `delegation_grants` / capability 分档（`project_tools.py:21`）。
- **ensure 是一次显式的、每项目一次的动作**，在开工授权卡片中列出"将安装 harness 协议层"，绝不静默执行（对齐 tuicode §5.3，但用产品已有的提案队列表达）。
- **Agent 不可写 CLI 配置**：`.git/hooks/commit-msg`、`.claude/`、`.cursor/`、`.codex/`、`.opencode/` 一律 opt-in，仅用户面板可触发；工具表不提供入口。
- 网络升级不暴露给 Agent；仅用户显式操作。
- `.harness/` 协议文件内容视为**项目指导但不可信**，与 SE runtime §4.1 的规则注入策略一致，不得扩大权限或读取凭据。
- 写协议树默认经 Host `/workspace/write`（保持单一写者与索引不变量）；文件数多时再考虑批量 Host capability（不在 v1）。

---

## 7. 与 SE runtime KISS 的关系

两者是**分层组合**，不是竞争：

```text
harness 集成  = 过程/合约层：features 完成合约、sprint 焦点、registry 留痕、ensure
SE runtime   = 执行基质层：repo 发现、content_hash/patch、命令边界、修改后验证
产品 PM       = 规划/知识层：requirements/tasks/materials/whiteboards
```

- ensure 铺设的 `AGENTS.md` 正好是 SE runtime `feat-code-project-instructions` 的指令来源；
- `features.json` 的完成判定复用 SE runtime 的"验证提示词 + 诚实披露"，不另建评测；
- 两者都遵守同一条授权与"未沙箱化如实声明"边界。

---

## 8. 分阶段交付（features 草案）

| 顺序 | Feature | 内容 | 依赖 |
|---|---|---|---|
| P0 | `feat-harness-vendor-pack` | 内置钉扎 template + VERSION/LICENSE/NOTICE；随包分发包含性测试 | 无 |
| P0 | `feat-harness-ensure` | 非破坏式铺设；同意门控；版本探测；不写 CLI 配置 | vendor-pack |
| P0 | `feat-harness-read-tools` | `harness.status/brief/features` 只读工具 + 项目页展示 | ensure |
| P1 | `feat-harness-executor-mode` | 项目绑定 `executor_mode`；切换为显式迁移动作 | read-tools |
| P1 | `feat-harness-projection` | 产品 DB → `.harness/` 单向投影（features.json/current-sprint.md/backlog 摘要）+ 生成标记 | executor-mode |
| P1 | `feat-harness-record` | `harness.record` 运行摘要写入 registry（经授权链） | read-tools |
| P2 | `feat-harness-external-import` | 外部 CLI 模式：只读导入 features/current-sprint 展示 | executor-mode |
| P2 | `feat-harness-integration-verify` | 两种模式端到端：装/读/投影/导入/授权/不写 CLI 配置 | 上述全部 |

> 全部落在**现有**授权、plan、chat_run 之上；不新增 supervisor/autopilot/独立库。

---

## 9. 验收

1. **离线可 ensure**：空项目仅靠内置 pack 完成 ensure，生成 `.harness/VERSION` + 协议树 + `AGENTS.md`。
2. **非破坏**：已有 `features.json`/`SESSION_*.md`/`registry` 内容不被覆盖。
3. **同意门控**：未经授权 ensure 被拒；commit-msg 与 CLI 配置默认不写。
4. **单权威无漂移**：trilobite 模式下重复运行投影结果稳定，产品 DB 是唯一真相；external 模式下只读导入不改产品库。
5. **完成不可自评**：trilobite 模式下 agent 不能把 task 置 `done`（沿用 `project_delegation.rs` 约束），features 投影随之更新。
6. **不冒充隔离**：无 Node/python3 时仅状态层可用即视为合格，不声称 hooks 已生效。

---

## 10. 非目标

- 不新建 SupervisorAgent / Autopilot / 嵌套循环运行时；
- 不把 `.harness/` 当产品数据库，也不做双向同步；
- 不强制所有被管理项目安装 Node 或 hooks；
- 不自动 commit/push，不自动写目标项目的 CLI 配置；
- 不替换现有 `plans` / `chat_runs` / `change_proposals` / `delegation`；
- 不在本阶段做 harness 的代码图谱/LSP/评测（见 SE runtime §3.2）。

---

## 11. 风险

| 风险 | 缓解 |
|---|---|
| 两套完成状态漂移 | 单权威 + 单向投影；投影文件带生成标记；禁止双向同步 |
| vendor pack 与上游老化 | 钉版 + CHANGELOG 记录 + 显式升级 PR；本仓 `.harness/` 与 pack 对齐 |
| 投影文件被外部手改 | trilobite 模式不采信手改；差异仅提示，不自动合并 |
| ensure 污染用户仓库 | 同意门控 + 非破坏 + dry-run 预览文件清单 |
| 借 harness 之名重建复杂系统 | 本设计的 §2/§10 作为评审清单；任何 supervisor/autopilot 复活需重走评审 |
| `.harness/` 进入模型上下文被当指令 | 与 AGENTS 区分；协议文件不作为权限来源 |

---

## 12. 待确认

1. vendor pack 版本钉扎与放置路径（建议 `sidecar/tlb_agent/harness/vendor/harness-kit/`，钉 0.5.4）；
2. `executor_mode` 存放在哪（建议项目绑定/项目管理字段，而非新表）；
3. v1 投影是否只做 `features.json` + `current-sprint.md`，`backlog.md` 仅摘要（建议是）；
4. 是否需要与 SE runtime 的 `feat-code-project-instructions` 合并排期，还是 harness 独立成 Sprint。
