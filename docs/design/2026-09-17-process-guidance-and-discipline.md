# 项目开发过程指导与纪律（详细设计）

- **状态**：Proposed
- **日期**：2026-09-17
- **定位**：落地过程模型（`docs/design/2026-09-15-project-development-process-model.md`）的 **A/B/C/D 四层**——过程指导提示词、过程手册技能、运行纪律、完成/阶段门控
- **配套**：`docs/design/2026-09-15-project-process-implementation.md`（实体与过程实现）
- **前置**：SE runtime KISS（执行基质）已交付：规则发现/注入、repo 探测、`content_hash`/`expected_hash`、search 升级、`shell_exec` 进程组硬化、验证提示词

---

## 0. 现状与本文档范围（2026-09-17 核对）

本设计的 **C/D 两层及原增量 2/3 已实现并通过**（当前 Sprint `feat-proc-*` 8 项全 `passes=true`）：

- **C 运行纪律**：`sidecar/tlb_agent/core/run_discipline.py` —— run-start brief（当前阶段 `project.stage` + 未完成合约 + 最近日志）+ 异常运行兜底 `run_summary`（`feat-proc-run-discipline`、`feat-opt-devlog-run-summary-noise`）。
- **D 完成门控**：`feat-proc-completion-fields`、`feat-proc-verifier-gate`（执行者不可置 `verified`；programmatic 档校验真实退出码 + 证据晚于最后一次修改）。
- **开发日志**：`feat-proc-dev-log-store` / `-api` / `-tools` / `-ui`。

**实际缺口 = A 过程指导提示词 + B 项目过程手册技能**：Agent 拿到了日志工具，却**没有"何时新增需求 / 拆任务 / 写文档 / 写日志 / 请验收"的步骤指导**，也没有过程手册。本文档据此收敛：**§4 / §5 / §11 是待做部分**；§6 / §7 保留以实现对齐（已在代码中，不重复实现）。

---

## 1. 问题与判断

**现象**：SE runtime 给了 Agent"能干活的手"，但没给"什么时候该干什么"的过程指导——不知道哪一步新增需求、哪一步拆任务、哪一步写文档、哪一步写日志、哪一步请验收；也没有"开工对齐 / 收工落摘要"的运行纪律。**强制规范**同样缺失（全靠模型自觉）。

**判断**：

1. harness-kit 的 `SESSION_START.md` / `SESSION_END.md` 靠 **Hook 拦截 CLI Agent** 生效。Trilobite 的 sidecar **不是 CLI session**，Hook 抓不到，只能**原生等价实现**（同 tuicode 的"Host 机械等价实现协议意图"）。
2. 仓库内已有的 `.harness/SESSION_*.md` 是 **Trilobite 自身研发流程**用的，与"产品管理用户项目"是两件事，不能混用。
3. **软/硬必须分离**（不变量 I1）：
   - **软（可进化）**：过程指导提示词、阶段技能——只写"怎么想、怎么做、产出什么"，模型可能不遵守；
   - **硬（不可进化）**：完成门控、阶段闸门、自动运行摘要——运行时强制，不依赖模型记得。

绝不把"提示词里写了"当成"已经规范"。

---

## 2. 四层架构

```text
项目绑定对话 / 后台调查
  └─ run 开始
       ├─ C1 run brief：当前阶段 + 未完成合约 + 最近开发日志 + 规则/repo  → 注入 + SSE
       ├─ A  过程指导：阶段步骤规则 + 当前阶段详细规则                    → 注入 system prompt
       ├─ B  阶段技能：按当前阶段加载 SKILL.md                            → 注入（可进化）
       └─ 执行（SE runtime）
  └─ run 终态
       └─ C2 run_summary：运行时自动兜底写 project_dev_log + Agent 可补充
  └─ 验收点
       └─ D  完成门控：证据分层验证、执行者不可置 verified
```

| 层 | 内容 | 性质 | 载体 |
|---|---|---|---|
| **A 过程指导提示词** | 七阶段步骤规则（何时新增需求/拆任务/写文档/写日志/请验收） | 软 · 可进化 | system prompt（`research_agent`） |
| **B 过程手册技能** | 一份项目过程手册 `SKILL.md`（七阶段方法/模板/正反例） | 软 · 可进化 | `sidecar/skills/project-process/` + vault 覆盖 |
| **C 运行纪律** | 开工 brief、收工 run_summary | 半硬（brief 注入 + 摘要运行时兜底） | 注入通道 + `project_dev_log` |
| **D 完成/阶段门控** | 完成合约、阶段推进闸门 | **硬 · 不可进化** | Host API + delegation/审批 |

---

## 3. 步骤规则（A 层权威内容）

全局纪律（每阶段生效）：

- 完成由证据定义，**执行者不得自评完成**；无法验证时如实给出原因与未验证范围。
- 越范围、不可逆、高风险的写操作**先确认**再执行。
- 每次运行结束写**运行摘要**（做了什么 / 未完成 / 下一步）。
- 需求、任务、文档、日志是同一过程的不同产出口，不得只改代码不留痕。

| 阶段 | 触发 | 必做 | 禁止 | 产出落点 |
|---|---|---|---|---|
| **discover** | 用户提出目标/问题，或从证据发现未决问题 | 澄清范围与成功标准；写入 `requirements`（每条含验收标准）；不确定先问 | 臆测需求直接开工 | requirements |
| **design** | 存在方案取舍/架构影响 | 写设计文档；把"决定了什么/为什么/替代方案"记入开发日志 | 只有口头方案、不落决策 | 资料(materials) + 开发日志 |
| **plan** | 需求已明确、待落地 | 拆 `tasks`，绑定 `req_id` 与验收标准；标依赖 | 跳过验收标准直接建任务 | tasks |
| **build** | 有已计划任务 | 执行；源码改动带 `expected_hash`；保持范围 | 越范围改动、动无关文件 | 工作区文件 |
| **verify** | build 声称完成 | 用证据验证（程序化/独立/人工）；提交"请验收" | 自评完成、无证据宣称通过 | 资料：验证报告 + 合约状态 |
| **release** | 验收通过 | 打包/交付说明；固定版本 | 未经验收就发布 | 资料：发布说明 + 打包物 |
| **retro** | 一次迭代收尾 | 写开发日志（决策/约束/已否决/下一步） | 只留结果不留经验 | 开发日志 |

阶段**可选、可迭代**（`verify → build` 回环），不强制流水线。

**按规模分流（由 Agent 判断，不一律走正式流程）**：

- **快修路径**：单点 bug 修复、文案/样式/字符调整、意图明确且无行为/接口/数据变更 → 直接执行，不登记需求、不建任务。
- **正式路径**：新增功能、跨文件、改接口/数据模型、范围有歧义、多步骤、高风险 → 走 discover→…→retro。
- **拿不准规模**：先问一句。

对应 harness-kit 的 `:fix` 快修子模式；是否走正式流程由 Agent 按复杂程度自判，不写死。

---

## 4. A：过程指导提示词

- **注入点**：`sidecar/tlb_agent/agents/research_agent.py::run_chat`，与 `project_instructions` / `repo_probe` 同批（`tier != "tiny"`）。
- **触发**：对话绑定了项目（`req.project_id` 或 `context_scope.workspace_path`）。
- **内容**（控制在 ~1–2KB）：
  1. 一行阶段索引（七段）；
  2. **仅当前阶段**的详细规则（来自 §3 表 + 全局纪律）；
  3. 指向可加载的阶段技能名。
- **SSE**：`process_guidance_loaded`，携带 `phase`、`profile`、当前阶段规则摘要（供 UI 展示）。
- **Token 纪律**：不全量注入七段；阶段未知时只注入全局纪律 + 索引。
- **实现落点**：新增 `sidecar/tlb_agent/context/process_guidance.py`，导出 `build_process_section(phase, profile)` 与 `process_event(...)`。

---

## 5. B：项目过程手册技能

- **决策：只做**一个**技能**，不按阶段拆 7 份。
  - 理由：七阶段是一条约 1–2KB 的短流水线，拆成 7 份会造成"只见本阶段、不见上下游"和跨文件漂移；一份手册反而给 Agent 全局过程意识，且维护成本最低。
  - 若未来某阶段（如 verify/release）方法显著变厚，再拆出阶段子技能，属按需演进。
- **位置**：内置 `sidecar/skills/project-process/SKILL.md`（现有内置技能目录同址，如 `sidecar/skills/data-analysis/`）。
- **内容**：七阶段各阶段的方法、检查清单、产出模板、正/反例；**domain-general**，具体证据要求由 profile 提供（技能写"怎么做"，profile 写"要什么证据"）。
- **与 A 层分工**：A 层注入**紧凑步骤规则 + 当前阶段强调**（always-on、动态）；B 层是**完整手册**（加载即得全局，含模板与细节）。
- **加载**：项目运行优先加载（与 `smart_load_skills` 并列；现有实现见 `skills_loader.py:376`）。
- **可进化**：技能可被评测/替换；vault 同名技能可覆盖内置（现有机制已支持 `source=vault`）。
- **红线**：技能只写行为指导，**不得授予权限**（权限在 D）。

---

## 6. C：运行纪律

### 6.1 开工 brief（C1，已实现）

- **触发**：run 开始且绑定项目。
- **内容**（注入 + SSE `run_brief`）：
  - 当前阶段 / profile；
  - **未完成合约清单**：未验收的 requirements / tasks（cap N，附 id 与验收摘要）；
  - **最近开发日志**（cap M 条）；
  - 规则来源与 repo 状态（**已实现**，复用现有注入）。
- **数据来源**：project snapshot（`GET /projects/:id/snapshot`）、requirements/tasks、`project_dev_log`。
- **目标**：新运行"不失忆"——不必用户复述上次进度。

### 6.2 收工 run_summary（C2）

- **触发**：run 进入终态（`chat_run_supervisor._run` 的 completed / failed / cancelled / interrupted 出口）。
- **自动兜底（硬，已实现）**：运行时**确定性**生成 `run_summary`（由 `chat_run_events` 推导：工具调用、错误、终态），写入 `project_dev_log`。**不依赖模型记得**。降噪后**仅异常运行**（`status != completed` / 有 `error` / error 事件）才写，见 `run_discipline.should_fallback_run_summary`。
- **Agent 补充（软）**：Agent 可调用 `append_dev_log` 追加意图/下一步，`author=agent`，与兜底条目关联。
- **幂等**：以 `run_id` 为唯一键；重启后不重复写。
- **落点**：新增 `sidecar/tlb_agent/context/run_discipline.py`（摘要生成），在 supervisor 终态调用。

---

## 7. D：完成与阶段门控（硬，已实现 v1）

> 现状：v1 已完成 programmatic 机械档 + 执行者不可自评（`feat-proc-verifier-gate`）；**语义档（独立验证运行）推到增量 2**。本节描述目标形态，供 A/B 指导层引用。

### 7.1 完成合约

- 工作单元（需求/任务）字段：`acceptance`、`evidence_kind(programmatic|semantic|manual)`、`completion(open→submitted→verified)`、`evidence_refs`。
- **执行者不可置 `verified`**：扩展现有 delegation——Agent 只能 `submit`（现有 `update_assigned_task_status` 已禁止 agent 置 `done`，对齐此约束）。
- **分层验证**（过程模型 §3.3）：
  - `programmatic` → 运行时机械门控：真实命令退出码/输出/diff，且**证据晚于最后一次修改**；
  - `semantic` → 独立验证运行（新上下文、须证伪、不看执行者自述）；
  - `manual` → 人工验收（复用 `accept_project_task_review` / `change_proposals`）。
- **完成标记只前进**。

### 7.2 阶段推进门控

- `phase` 归属**需求级**（`requirements.phase`，实现设计 §4/§13 已定）；任务经 `req_id` 关联。
- 进入 `build`/`release`、越范围写、高风险动作：需授权（复用 `change_proposals` / capability 分档）。
- 出口条件未满足不得推进（如 verify 未覆盖验收即不得 release）。

---

## 8. 数据与接口

**数据（Host `trilobite.db`，`src-tauri/src/commands/projects.rs`）**

| 变更 | 内容 |
|---|---|
| `requirements` 扩展 | `phase TEXT`（默认 `discover`） |
| `tasks`/`requirements` 扩展 | `evidence_kind TEXT`、`completion TEXT DEFAULT 'open'`、`evidence_refs TEXT(JSON)` |
| 新表 `project_dev_log` | `id, project_id, ts, type(decision\|constraint\|run_summary\|rejected\|milestone), title, body, refs(JSON), author(user\|agent\|system), run_id`；append-only，`(project_id, ts)` 索引 |

**Host API（`host_projects.rs`）**

- `POST /projects/:id/dev-log`（Agent 写日志，经授权链）
- `GET /projects/:id/dev-log?type=&limit=&cursor=`（brief 与 UI 读取）
- `POST /projects/:id/items/:kind/:item_id/verification`（submit / 人工裁定；Agent 不得直接 verified）

**Agent 工具（`project_tools.py`）**

- `append_dev_log` / `search_dev_log`
- `submit_verification` / `request_review`（扩展 delegation）
- `get_project_snapshot` 增补 `phase` / 未完成合约 / 最近日志

**SSE 事件**：`process_guidance_loaded`、`run_brief`。

---

## 9. UI

- **项目页**：阶段指示器（七段、当前段、闸门）；开发日志区（按类型/时间/关键词）；需求/任务卡的验收状态（open/submitted/verified、未覆盖项）。
- **对话时间线**：当前阶段徽标；过程规则折叠块（与"项目规则""代码仓库"块并列）；`run_brief` 摘要（未完成合约 + 最近日志）。
- 不新增独立 IDE；复用现有 Workspace 与时间线。

---

## 10. 分层与边界

| 问题 | 归属 |
|---|---|
| "什么时候该做什么" | A 提示词 + B 技能（软） |
| "进度不丢" | C brief + run_summary（半硬/硬） |
| "不许自称完成" | D 完成合约（硬） |
| "权限" | D 授权链 + capability（硬），**技能/提示词永不授权** |
| "怎么改代码" | SE runtime（执行基质） |

---

## 11. 交付切片（features）

**已完成（无需重做，引用既有条目）**

| 原切片 | 落地 Feature | 状态 |
|---|---|---|
| C 运行纪律 | `feat-proc-run-discipline`、`feat-opt-devlog-run-summary-noise` | ✅ |
| C 开发日志 | `feat-proc-dev-log-store` / `-api` / `-tools` / `-ui` | ✅ |
| D 完成合约 | `feat-proc-completion-fields`、`feat-proc-verifier-gate` | ✅（v1） |
| 收口 | `feat-proc-completion-verify` | ✅ |

**待做（本文档范围 = A/B 指导层，纯提示词 + 技能，无 DB 变更）**

| Feature | 内容 | 依赖 |
|---|---|---|
| `feat-process-guidance-prompt` | 七阶段步骤规则表 + 当前阶段强调注入（`context/process_guidance.py`）+ `process_guidance_loaded` | SE runtime |
| `feat-process-skill` | 1 份内置 `project-process` 手册技能（七阶段方法/模板/正反例）+ 项目运行优先加载 | guidance-prompt |
| `feat-process-guidance-verify` | A/B 行为验收（见 §12） | 上述两项 |

> A/B 不新增表、不改 Host，仅 sidecar 提示词与 `sidecar/skills/`，风险最低。可并入当前 Sprint 或单开小 Sprint。

---

## 12. 验收

> C/D 相关（下列 2、3）已由 `feat-proc-completion-verify` 验收；A/B 指导层只需验收 1、4、5。

1. **指导有效（软）**：discover 场景 Agent 会写入带验收标准的需求；plan 场景会拆任务；retro 场景会写日志（行为评测，允许模型不完美）。
2. **纪律可靠（硬）**：任何项目运行到终态，**即使 Agent 未写**，也有 `run_summary`；新运行 brief 能列出未完成合约与最近日志。
3. **门控有效（硬）**：Agent 无法置 `verified`；程序化档能拒"陈旧/失败"证据；语义档产出独立验证记录；未验收不得 release。
4. **边界诚实**：提示词/技能不声称"已强制"；UI 清楚区分"指导"与"门控"。
5. **不越界**：不新增 supervisor；技能不含权限；不强制七段流水线。

---

## 13. 非目标

- 不照搬 Hook / 不把 sidecar 伪装成 CLI session；
- 不新建 supervisor/autopilot；
- 不把阶段技能当权限；
- 不要求所有项目走完七段；
- 不改动 SE runtime 的执行语义。

---

## 14. 风险

| 风险 | 缓解 |
|---|---|
| 提示词过长挤压预算 | 只注入当前阶段 + 索引；详细内容放技能 |
| 模型不遵守软指导 | 硬门控（C/D）兜底；不把提示词当规范 |
| 技能与 profile 职责重叠 | 技能=方法，profile=证据要求（实现设计 §3） |
| 自动 run_summary 形式化、无价值 | 兜底保证"不丢"；Agent 补充提供"为什么/下一步" |
| 门控过重拖慢轻任务 | 强度按 `evidence_kind`/风险缩放 |
| 与 SE runtime 边界模糊 | 本文件管过程；SE runtime 管执行 |

---

## 15. 已确认决策

1. **B 层技能**：**只做 1 个** `project-process` 手册技能（不按阶段拆 7 份）；需要深度时再拆阶段子技能。
2. **`run_summary` 粒度**：自动兜底为**工具概览级**（工具/文件/证据/终态），归纳与"为什么/下一步"交给 Agent 补充。
3. **写入时机**：兜底 `run_summary` **仅异常运行**写入（实现比"有实质变更"更严格，见 `should_fallback_run_summary`）；正常运行靠 brief + Agent 主动记录。
4. **brief 上限**：未完成合约 **5** 条、最近开发日志 **5** 条。
