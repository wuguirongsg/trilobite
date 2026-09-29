# 项目开发过程实现设计（七阶段 · 领域通用）

- **状态**：Proposed
- **日期**：2026-09-15
- **定位**：`docs/design/2026-09-15-project-development-process-model.md` 的**实现设计**（含实体、工具、门控、技能、UI 与交付切片）
- **适用范围**：**领域通用**——软件工程、数据分析、金融/财务分析、写作等；具体证据类型与禁忌按项目类型配置
- **关联**：`docs/design/2026-09-15-software-engineering-agent-runtime-kiss.md`（软件域执行基质）

---

## 1. 目标与非目标

**目标**
1. 七阶段 `discover → design → plan → build → verify → release → retro` 成为项目级过程骨架，且**域无关**；
2. 每阶段的产出有明确落点：需求→requirements、设计/验证/发布/回顾→文档(资料)、执行拆解→tasks；
3. 完成由**证据**定义：执行者不可置完成标记，运行时按分层验证裁定；
4. 跨会话不失忆：项目级**开发日志**；
5. 过程指导以**技能**（可进化）表达，硬边界以**运行时门控**（不可进化）表达。

**非目标**
- 不搬运 harness-kit 产物；不建 supervisor/autopilot；不替换现有 requirements/tasks/materials/plans/chat_runs；
- 不强制所有项目走完七段（阶段**可选、可迭代**）；
- 不在本文件详述软件域执行细节（见 SE runtime 设计）。

---

## 2. 七阶段语义（域无关）

每段给出：目的 / 输入 / 活动 / 产出落点 / 出口条件 / 证据类型（跨域示例）。

| 阶段 | 目的 | 产出落点 | 出口条件 | 证据类型（示例） |
|---|---|---|---|---|
| **discover** 需求/分析 | 明确问题、目标、范围、成功标准、不做 | requirements（现有） | 需求可判定验收；范围歧义大→人工确认 | 需求来源与引用 |
| **design** 设计 | 形成满足需求的方案、决策与约束 | 文档(资料) + 开发日志(决策) | 方案覆盖需求；关键决策已记录；风险已识别 | 设计文档、决策记录 |
| **plan** 计划 | 拆解为可执行、可验收的任务 | tasks（现有） | 任务覆盖需求；依赖清晰；每个任务可验收 | 任务↔需求映射完整性 |
| **build** 执行/构建 | 产出交付物（代码/分析/报告/模型…） | 工作区文件变更 | 声称完成前必须已有验证证据 | diff、生成物、命令记录 |
| **verify** 验证 | **用证据确认满足验收标准**（≠只测单测） | 文档(资料)：验证报告/测试代码 | 每项验收被证据覆盖；未覆盖项如实标注 | 软件：测试/lint/构建；数据：校验/复算；金融：口径核对/敏感性；写作：审阅/事实核查 |
| **release** 交付/集成 | 整合、打包、交付 | 文档(资料)：发布说明/交付清单 + 打包物 | 版本固定、可复现 | 打包产物、发布说明 |
| **retro** 回顾 | 沉淀经验、约束、决策、下一步 | 开发日志 + 文档(资料) | 有可复用的经验/约束条目 | 开发日志条目 |

**阶段性质**
- **归属**：七阶段是**需求的生命周期**（需求从 discover 流到 retro）；任务在 plan 阶段被拆出、在 build/verify 执行；项目的"当前阶段"是**派生视图**（活跃需求阶段聚合 + 用户声明的焦点），**不单独存字段**。
- **可选**：项目按类型启用子集（如一次性分析可无 release）。
- **可迭代**：`verify → build` 允许回环；回环受修复预算约束。
- **闸门**：进入 build/release 与高风险动作需人工授权（复用现有 `change_proposals`/授权）。
- **与运行区分**：阶段属于工作项（主要是需求）；一次运行只推进阶段内的一步。

---

## 3. 领域适配：过程 Profile

阶段语义通用，**证据要求与禁忌按项目类型配置**（"指导技能"的集合）：

| 项目类型 | verify 主证据 | release 主产物 | 典型禁忌 |
|---|---|---|---|
| 软件工程 | 测试/类型检查/构建/回归 | 构建产物、变更说明 | 未验证即声称完成、越范围改动 |
| 数据分析 | 数据校验、复算、交叉验证 | 报告 + 数据/图表集 | 编造数据、无口径说明 |
| 金融/财务分析 | 口径核对、可复现计算、敏感性 | 分析报告 | 把推断当事实、无时间/来源 |
| 写作 | 审阅、事实核查、一致性检查 | 定稿文档 | 事实无来源、范围漂移 |

Profile 内容 = 阶段启用集合 + 每阶段证据要求 + 禁忌 + 推荐技能。

**开放可扩展**：Profile 是**配置数据**，不是固定枚举；随包提供上述 4 个预设，允许自定义（含由 Agent 提议、经授权后落盘）。**红线：Profile 只描述"怎么做"，不得授予权限**——权限始终由运行时门控与授权链决定。

---

## 4. 实体与落点映射

| 关注点 | 载体 | 状态 |
|---|---|---|
| 需求（discover） | `requirements`（现有表） | 复用 |
| 任务（plan/build） | `tasks`（现有表，含 status/checklist/reqId） | 复用 |
| **各阶段产物**（design/verify/release/retro 文档） | **扩展 `materials`**：新增 `origin(imported\|authored)`、`phase`、`kind`、`status`、`content_hash`；正文存工作区文件，DB 存索引/元数据 | 扩展 |
| **完成合约** | `tasks`/`requirements` 上扩展：`evidence_kind`、`completion`（只前进）、验证状态 | 扩展 |
| **开发日志** | 新表 `project_dev_log`（append-only） | 新增 |
| **阶段** | `requirements.phase`（生命周期 owner）；任务经已有 `req_id` 关联、处于 build/verify；项目"当前阶段"为派生视图 | 扩展 |
| **过程 Profile** | `projects.process_profile`（引用开放可扩展的 profile 配置） | 扩展 |
| 项目方向/不做 | 复用 `projects` 元数据 + 需求池分区视图 | 扩展视图 |

> 原则：**正文一律落工作区文件**，DB 只存索引与元数据（对齐"1 Space = 1 Project"与路径不依赖 CWD）。

---

## 5. 完成合约与分层验证

### 5.1 合约字段（扩展到工作单元）
- `acceptance`：验收标准（可判定）；
- `evidence_kind`：`programmatic | semantic | manual`；
- `completion`：`open → submitted → verified`（**只前进**，执行者不能置 `verified`）；
- `evidence_refs`：证据引用（命令结果/文档 id/日志 id/diff）。

### 5.2 判定流程
```text
执行者 build 完成 → 提交"请验收"(submitted, 附 evidence_refs)
  → 运行时按 evidence_kind 选择验证者：
      programmatic → 机械门控：真实命令退出码/输出 + 证据晚于最后一次修改
      semantic     → 独立验证运行（新上下文，看不到执行者自述，须尝试证伪）
      manual       → 人工验收（复用 accept_project_task_review / change_proposals）
  → verified（通过）或退回 build 并记开发日志
```

### 5.3 硬约束
1. 执行者**永不**能置 `verified`；
2. 独立验证只看目标+验收+工件，不看执行者结论；
3. 证据必须**晚于最后一次修改**（防陈旧证据）；
4. 未覆盖的验收项必须显式标注（"未验证"是合法输出，"假装通过"不是）。

---

## 6. 开发日志（新独立记录）

- 表 `project_dev_log`：`id, project_id, ts, type, title, body, refs(json), author(user|agent), run_id`。
- `type`：`decision | constraint | run_summary | rejected | milestone`。
- append-only；可按 `type/时间/关键词` 检索；Agent 开工按需回读（不全量注入）。
- **运行纪律**：运行开始 → `brief`（当前阶段 + 未完成合约 + 最近日志）；运行结束 → 追加 `run_summary`。
- **`run_summary` 写入方式（已定）**：**运行时自动写为兜底 + Agent 可补充**。
  - 兜底：运行到终态时，运行时**确定性**生成一条 `run_summary`（由 `chat_run` 事件 + 证据推导：跑了什么、改了哪些文件、验证证据、终态），**不依赖模型记得**（符合 I1）。
  - 补充：Agent 可另追加一条更丰富的意图/下一步条目（`author=agent`），与兜底条目链接或合并。
- 与 `change_proposals` 分工：提案=审批动作；日志=记录与知识。

---

## 7. 指导技能与运行时约束

**可进化（技能）**
- 每阶段一组过程指导技能（如何做 discover/design/verify…），按 `process_profile` + 当前阶段加载；
- 复用现有 `skills_loader` / `enabled_skills`；技能只写"怎么想、怎么做、要产出什么"。

**不可进化（运行时硬门控）**
- 完成合约门控、证据新鲜度、执行者不可置 verified；
- 阶段闸门与高风险授权；
- 文档/日志写入边界（正文入工作区、DB 只索引）。

> 分层原则（I1）：**能机械强制的绝不写进技能提示词**；技能只承载无法机械判定的部分。

---

## 8. Agent 工具面（复用 + 新增）

| 阶段 | 工具 | 状态 |
|---|---|---|
| discover | `add_project_requirements` / 读需求 | 复用 |
| design | `write_project_document`（新建 authored 文档到工作区并登记资料） | 新增 |
| plan | `create_project_tasks`（绑定 reqId 与验收） | 复用 + 增验收字段 |
| build | 工作区文件工具 + SE runtime（软件域） | 复用 |
| verify | `submit_verification` / `request_review` | 新增（扩展 delegation） |
| release | `write_project_document` + 打包能力（按域） | 新增/复用 |
| retro | `append_dev_log` / `search_dev_log` | 新增 |
| 全域 | `get_project_snapshot`（含 phase/合约/开放项） | 复用 + 扩展 |

所有写操作沿用 capability 分档 + `change_proposals`/`delegation` 授权。

---

## 9. UI

- 项目页新增：**阶段指示器**（七段、可选/可迭代、当前段与闸门）；
- **资料/文档区**扩展：按 `phase/kind` 筛选（设计文档、验证报告、发布说明、回顾）；
- **开发日志区**：按类型/时间/关键词浏览；
- 任务卡显示**验收与完成状态**（submitted/verified、未覆盖项）；
- 阶段切换与验收动作走现有授权/确认 UI。

---

## 10. 交付切片

| 增量 | 内容 | 说明 |
|---|---|---|
| **1（已确认）** | **开发日志 + 完成合约门控** | 域无关；对应"不失忆 + 不自我欺骗"；不含阶段切换 |
| 2 | 项目级阶段 + 方向区 + **资料扩展**（承载各阶段产物） | 阶段指示与可选子集 |
| 3 | 阶段**指导技能** + 过程 Profile（软件/数据/金融/写作） | 可进化区 |
| 4 | release/retro 产物与打包（按域） | 最后 |

每增量进入实现前再出细粒度设计；本文件锁定骨架与边界。

---

## 11. 验收

1. **域无关**：至少软件与数据分析两个 Profile 走通七段骨架；
2. **完成不可自评**：执行者无法置 verified；程序化档能拒陈旧/失败证据；语义档有独立运行记录；
3. **产出有落点**：design/verify/release/retro 产物均登记为资料并关联工作区文件；
4. **不失忆**：中断后新运行能通过 `brief` + 开发日志恢复上下文；
5. **阶段可选**：未启用 release 的项目不被迫经过该段；
6. **边界不破**：未增加 supervisor/autopilot；未搬运 harness-kit 产物；DB 不存正文。

---

## 12. 风险

| 风险 | 缓解 |
|---|---|
| 门控过重拖慢轻任务 | 门控强度按 evidence_kind/风险缩放；轻任务用 programmatic 档 |
| 语义验证流于形式（互相背书） | 独立运行新上下文、须证伪、不看执行者结论 |
| 文档/资料与工作区文件双写 | 正文只在工作区；DB 只索引；hash 校验 |
| Profile 爆炸 / 领域写死 | Profile **开放可扩展**（配置数据，非枚举）；随包 4 预设，可自定义 |
| 与 SE runtime 职责重叠 | 本文件管过程/合约；SE runtime 管软件域执行基质 |

---

## 13. 已确认决策

1. **各阶段产物落点**：**扩展现有 `materials`**（"参考材料"栏），新增 `origin(imported|authored)` + `phase/kind/status/content_hash`；正文存工作区文件、DB 只索引。不新建 `project_documents`。
2. **`run_summary` 写入**：**运行时自动写为兜底 + Agent 可补充**（§6）。
3. **`phase` 归属**：**需求级**（`requirements.phase` 为生命周期 owner）；任务经 `req_id` 关联、处于 build/verify；项目"当前阶段"为**派生视图**，不单独存字段。
4. **过程 Profile**：**开放可扩展**（配置数据，非固定枚举）；随包 4 个预设，允许自定义/Agent 提议；**不得授予权限**。

**仍待确认**
5. Profile 预设的**具体字段结构**（阶段启用集合、证据要求、禁忌、推荐技能）——留待增量 3 细设计。
