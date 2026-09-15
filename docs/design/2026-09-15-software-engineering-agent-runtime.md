# 软件工程智能体运行时设计

- **状态**：Proposed
- **日期**：2026-09-15
- **主题**：项目指令发现、仓库建模、安全代码工具、验证闭环与工程任务评测
- **适用阶段**：Generation 0 增量能力；不替换现有 `/chat`，不改变 OrganismCore 当前 Sprint 状态
- **关联设计**：
  - `docs/design/2026-09-08-workspace-retrieval-scope.md`
  - `.harness/registry/decisions/2026-09-07-workspace-profile-and-multi-domain-tools.md`
  - `.harness/registry/decisions/2026-09-10-dynamic-agent-workflow-runtime.md`
  - `docs/architecture/evolution-system.md`

## 1. 背景与问题判断

Trilobite 已具备通用 Agent 的主要基础设施：多模型 ReAct、工作区文件读写、Shell、技能、计划、记忆、工具授权、持久化 Chat Run、日志和自主事件。但当它承担软件开发任务时，仍主要依靠通用提示词临时组合这些能力，缺少一个稳定的软件工程执行协议。

现有代码工程路径大致为：

`识别 workspace_type=code → 提示模型调用 search_files/read_file → edit_file/write_file → 建议注意测试`

该路径存在以下结构性缺口：

1. 不会在运行开始时发现并加载项目内的 `AGENTS.md`、`AGENTS.override.md` 或 `CLAUDE.md`；
2. 工作区 Profile 只读取顶层目录和少量 manifest，用于形态分类，不是仓库架构模型；
3. `search_files` 是普通字符串遍历，没有标准 ignore、regex、符号、引用和调用链；
4. 编辑工具没有基于内容 hash 的并发冲突检查，也没有一等 patch/diff 协议；
5. `shell_exec` 只是固定 cwd、超时和字符串黑名单，不构成真正的文件系统或进程权限沙箱；
6. Chat Agent 没有结构化 Git 工具、持续命令会话、修改后验证和最终 diff review 硬闸；
7. 缺少面向真实仓库任务的端到端编码评测，无法证明一次工具或 Prompt 变化提升了工程能力；
8. `research_agent.py` 同时承载提示词、上下文、工具装配、模型分档、ReAct 循环和事件输出，继续向其中堆叠编码规则会扩大耦合。

因此，本设计不把“自动读 README”作为独立功能，而是建立完整的 `SoftwareEngineeringRuntime`：先加载规则和仓库状态，再进行代码定位、受控修改、验证与审查，并把每一步固化为可恢复、可审计、可评测的运行记录。

## 2. 当前基线

### 2.1 已实现并应复用

- Rust Host 管理工作区路径、写入边界、凭据和高权限授权；
- Sidecar 统一通过 `get_llm()` 调用模型；
- `ChatRunSupervisor` 提供 run id、事件账本、断线重连、取消和重启 interrupted 语义；
- 文件写入经 Host，工作区路径已有基础 containment；
- 项目绑定和 `context_scope` 能把 conversation 固定到具体项目；
- Plan、技能、工具包、运行经验和用户记忆可继续作为上层能力；
- 工作区全文索引覆盖源码，文档语义索引明确不混入源码；
- 统一日志和 `read_logs` 已可用于失败诊断；
- Evolution Runtime 已具备 generation、baseline、previous-good 和 UI 代际回退基础。

### 2.2 当前文档权威性问题

启用自动加载前，必须先修正文档真相源：

- `README.md` 仍把持续调度和自动探索写成未实现，与当前功能状态不符；
- `CLAUDE.md` 引用已不存在的架构文档，并保留 Note、BlockNote、tantivy 等退场约束；
- `AGENTS.md`、`CLAUDE.md` 和 Harness 状态存在重复描述，容易再次漂移；
- 当前 Sprint 已完成但仍作为默认 BUILD 阶段保留，自动上下文会产生阶段歧义。

设计决定：项目规则以 `AGENTS.md` 为主权威；`CLAUDE.md` 只保留兼容导入和 Claude 专属差异；README 负责产品与开发入口，不复制生命周期状态；实时功能状态只认 `features.json`。

## 3. 目标与非目标

### 3.1 目标

1. 每个编码 Run 都能说明加载了哪些项目规则、基于哪个 Git 状态工作；
2. 能在大型仓库中快速找到相关文件、符号、引用和调用路径；
3. 修改具有 before hash、结构化 patch、最终 diff 和冲突检测；
4. 命令可流式运行、取消、超时、恢复诊断，并受 Host 权限策略约束；
5. 编码 Run 遵循“发现 → 计划 → 修改 → 验证 → 审查 → 交付”状态机；
6. 保留用户已有未提交改动，不默认 commit、push、reset、clean 或覆盖文件；
7. 以仓库级任务评测衡量正确率、回归率、权限合规和资源消耗；
8. 同一运行时可被交互对话、后台调查和隔离 Evolution candidate 复用。

### 3.2 非目标

- 不把 Trilobite 改造成只服务软件开发的产品；
- 不在首版实现云端容器平台或完整 Dev Container 编排；
- 不在首版默认开启多 Agent、自动提交、自动推送或自动创建 PR；
- 不把 README、全部 docs 或整个代码仓库无差别塞入模型上下文；
- 不用通用文本 embedding 对源码按字符切块；
- 不允许项目规则扩大工具权限、读取凭据或修改不可变监督层；
- 不在本设计中恢复已退场的 Note/Gallery/知识图谱产品入口。

## 4. 核心设计原则

### 4.1 必要上下文启动加载，其他内容按需加载

启动时只加载：规则链、RepoSnapshot、用户任务和相关运行状态。README 只提取标题大纲、开发命令候选和显式链接；正文在任务需要时再读取。

### 4.2 规则是带来源的数据，不是无来源的大段 Prompt

每段规则必须带 `source_path`、`scope_path`、`content_hash`、`precedence`、`trust` 和是否截断。UI 和运行轨迹均可查看实际生效来源。

### 4.3 权限由不可变监督器决定

项目文件可以描述“应该怎么做”，不能声明“允许做什么”。命令、网络、工作区外路径、Git 写操作和不可逆动作的最终权限由 Rust Host 的 Capability Broker 决定。

### 4.4 变更以 revision 和 patch 为中心

读取返回内容 hash；编辑提交 `expected_hash + patch`。Host 在原子写入前重新核对 hash，冲突时拒绝并要求重新读取，避免覆盖用户或另一个 Run 的并发修改。

### 4.5 完成必须有验证证据

“工具返回成功”不等于“任务完成”。完成至少需要最终 diff 审查；代码修改通常还需要与影响范围匹配的 typecheck、lint、unit 或集成测试证据。无法运行时必须给出具体原因和未验证范围。

### 4.6 先单 Agent 闭环，再引入并行

多 Agent 和 worktree 只在单 Run 的规则发现、冲突检测、命令隔离、验证和评测稳定后进入后续阶段，避免用并行掩盖基础执行不可靠。

## 5. 目标架构

```mermaid
flowchart LR
    U["用户任务 / 自主调查 / Evolution 变体"] --> R["SoftwareEngineeringRuntime"]
    R --> I["ProjectInstructionResolver"]
    R --> S["RepoSnapshot Builder"]
    R --> C["Code Intelligence"]
    R --> O["Coding Run Orchestrator"]
    O --> P["Patch Service"]
    O --> X["Command Supervisor"]
    O --> G["Git Inspector"]
    P --> H["Rust Capability Broker"]
    X --> H
    G --> H
    H --> W["授权工作区 / 隔离 Worktree"]
    O --> E["Run Event & Evidence Ledger"]
    E --> UI["对话时间线 / Diff / 验证报告"]
    E --> V["Coding Eval & Evolution Gate"]
```

### 5.1 分层职责

| 层 | 职责 | 是否可进化 |
|---|---|---:|
| Rust Capability Broker | 路径边界、命令权限、进程生命周期、原子 patch、Git 写操作授权、审计 | 否 |
| Project Context Runtime | 指令发现、RepoSnapshot、上下文预算与来源 | 解析器否；选择策略可评测进化 |
| Code Intelligence | 文本搜索、符号、引用、调用关系、影响分析 | 可替换投影与路由 |
| Coding Run Orchestrator | 状态机、计划、工具选择、验证策略、停止条件 | Prompt/策略可进化 |
| Evidence Ledger | 事件、命令结果、diff、测试和失败原因 | schema 与写入边界否 |
| UI | 生效规则、运行阶段、命令、diff、授权和最终报告 | 可演进 |

## 6. ProjectInstructionResolver

### 6.1 项目根和工作目录

解析顺序：

1. conversation 绑定的物理工作区根目录；
2. 若为 Git 仓库，解析 Git worktree root；
3. `cwd` 默认工作区根，未来可由项目子目录或任务作用域指定；
4. root、cwd 和目标文件都必须 canonicalize，并验证没有越出授权根；
5. 符号链接默认只允许解析到工作区内，指向外部时视为 `external_path` 并进入授权流程。

### 6.2 指令发现顺序

MVP 采用以下规则：

1. 应用不可变安全与执行契约；
2. 用户级个人规则（未来配置项，首版可为空）；
3. 从 Git root 到 cwd 逐层检查，每层最多选择一个文件：
   - `AGENTS.override.md`
   - `AGENTS.md`
   - `CLAUDE.md`（兼容 fallback，仅当本层前两者不存在）
4. 越靠近 cwd 的规则优先级越高；
5. 对目标文件执行 read/edit/command 前，补充 root 到目标目录之间尚未加载的规则；
6. 单次初始合并默认上限 32 KiB，可配置但必须有硬上限；超限按优先级保留并发出 `instructions_truncated` 事件。

首版不自动解析任意 `@absolute/path`、远程 URL 或 workspace 外导入。项目内相对导入可作为 Sprint B 可选项，必须限制递归深度、总字节数、循环和符号链接逃逸。

### 6.3 数据结构

```python
class InstructionSource:
    path: str
    scope_path: str
    kind: Literal["agents_override", "agents", "claude_fallback", "user_global"]
    content_hash: str
    precedence: int
    trust: Literal["immutable", "user", "workspace"]
    content: str
    truncated: bool

class InstructionBundle:
    repo_root: str
    cwd: str
    sources: list[InstructionSource]
    combined_hash: str
    total_bytes: int
    warnings: list[str]
```

### 6.4 运行时注入

- 初始 `InstructionBundle` 在模型第一轮前注入，并广播 `project_instructions_loaded` SSE 事件；
- 文件或命令目标进入新子目录时，Resolver 生成 `InstructionDelta`；
- Orchestrator 必须在实际编辑或执行命令前把 Delta 作为新的系统约束加入消息序列；
- 已读规则由 `(canonical_path, content_hash)` 去重；
- 指令文件变化后，新回合必须生成新 bundle；进行中的 Run 若 hash 改变，进入 `context_changed`，默认暂停写操作并重新评估计划；
- 项目规则中的命令只作为“候选验证命令”，仍需 Command Policy 校验。

### 6.5 Prompt injection 防线

工作区规则属于项目指导，但仍是仓库内容：

- 不得覆盖用户当前任务范围、凭据边界、授权策略、评测基线或 Supervisor；
- 不得通过文档声明自己是 system/developer 消息；
- 要求上传秘密、读取工作区外文件、关闭审计或绕过测试的内容记为 `instruction_policy_conflict`；
- 冲突规则保留来源并展示给用户，不静默丢弃；
- README、Issue、源码注释、测试输出和网页内容始终作为不可信证据，不自动升级为项目指令。

## 7. RepoSnapshot 与上下文预算

### 7.1 RepoSnapshot

启动编码 Run 时由确定性程序生成：

```json
{
  "schemaVersion": 1,
  "repoRoot": "/abs/project",
  "cwd": "/abs/project",
  "vcs": {
    "kind": "git",
    "head": "<sha>",
    "branch": "main",
    "dirty": true,
    "changedPaths": ["src/a.ts"]
  },
  "languages": ["python", "rust", "typescript"],
  "manifests": ["Cargo.toml", "package.json", "sidecar/pyproject.toml"],
  "packageManagers": ["cargo", "pnpm", "uv"],
  "candidateCommands": {
    "test": [],
    "lint": [],
    "typecheck": [],
    "build": []
  },
  "topStructure": [],
  "instructionBundleHash": "...",
  "snapshotHash": "..."
}
```

### 7.2 候选命令来源

按可信度记录来源，不立即执行：

1. 生效的 AGENTS/CLAUDE 项目规则；
2. `package.json` scripts、Cargo workspace、Makefile、pyproject、CI workflow；
3. README 中明确的开发命令；
4. 历史成功的本项目验证命令；
5. 模型推断的命令只能排在最后，并明确标记 inferred。

### 7.3 缓存与刷新

- 缓存 key：`repo_root + HEAD + dirty path metadata + instruction bundle hash + manifest hashes`；
- 文件内容不全量放入 Snapshot；
- HEAD、manifest、指令文件或顶层结构变化时失效；
- 同一 conversation 可复用 Snapshot，但每个写 Run 开始前必须重新核对 Git dirty 状态；
- Snapshot 是派生投影，不是仓库事实权威。

## 8. 软件工程任务路由

### 8.1 何时进入 SoftwareEngineeringRuntime

满足任一条件：

- 用户明确要求解释、修改、修复、重构、测试、构建或审查代码；
- 当前项目 `workspace_type` 为 code/hybrid，且任务需要读取或修改源码；
- OrganismCore 产生授权范围内的代码故障只读调查；
- Evolution Lab 在隔离 candidate worktree 中执行编码评测。

不应进入：普通问答、文稿写作、数据解释、仅查看项目看板或无需工作区证据的技术概念问答。

### 8.2 模型档位

- **tiny**：只读 RepoSnapshot、规则摘要、文本搜索和文件读取；不自动修改源码或运行任意命令；
- **light**：允许小范围 patch 和已知低风险验证命令，限制文件数与修复轮次；
- **full**：完整编码状态机、符号/调用关系、计划、patch、命令和 diff review；
- 权限由运行时策略决定，模型档位只能缩小，不能扩大权限。

## 9. 一等代码工具协议

### 9.1 只读工具

| 工具 | 核心参数 | 返回 |
|---|---|---|
| `get_repo_context` | sections | Snapshot、指令来源和警告 |
| `list_files` | path、depth、glob、limit | 应用 ignore 后的文件树 |
| `search_text` | pattern、regex、glob、path、context、limit | 路径、行号、片段、是否截断 |
| `search_symbols` | query、kind、language、path | qualified name、定义位置、签名 |
| `get_symbol` | qualified_name | 精确源码和邻近符号 |
| `trace_symbol` | qualified_name、direction、depth | caller/callee/reference 路径 |
| `read_file_revision` | path、start_line、end_line | 内容、content_hash、行范围 |
| `git_status` | include_untracked | HEAD、branch、dirty paths、状态 |
| `git_diff` | scope、path、base | patch、stat、截断信息 |
| `git_log` | path、limit | commit、author、subject |
| `git_blame` | path、start_line、end_line | commit 与行映射 |

`search_text` 的 MVP 实现优先复用 ripgrep 语义或等价原生索引，必须遵守 `.gitignore` 和系统排除目录。源码语义检索不进入文档 LanceDB。

### 9.2 写入工具

```json
{
  "tool": "apply_patch",
  "path": "sidecar/tlb_agent/example.py",
  "expectedHash": "sha256:...",
  "patch": "*** Begin Patch ...",
  "reason": "fix bounded retry",
  "runId": "..."
}
```

Host 执行顺序：

1. canonicalize path 并验证授权根；
2. 加载适用于目标路径的 InstructionDelta；
3. 核对 `expectedHash`；
4. 在临时文件应用 patch；
5. 校验 UTF-8、文件大小和 patch 上下文；
6. 原子 rename；
7. 返回 before/after hash、changed lines、diff 和审计 id；
8. 冲突时返回 `stale_revision`，绝不自动覆盖。

首版保留现有 `write_file/edit_file` 兼容普通文稿任务；编码 Runtime 默认只绑定 `apply_patch` 和受约束的 `create_file`，不使用整文件 replace 修改已有源码。

### 9.3 Git 写操作

- 默认提供只读 status/diff/log/blame；
- `create_branch`、`commit`、`stash`、`worktree` 是单独 capability；
- 不提供 `reset --hard`、`clean -fdx` 等通用入口；
- commit 必须由用户明确要求或由已批准 Workflow/Evolution 策略授权；
- push、force push、tag、PR 和远端操作均不属于首版自动权限。

## 10. Command Supervisor

### 10.1 为什么必须替换通用 shell

固定 cwd 并不能阻止命令读取父目录、执行子 shell、访问网络或修改 Git。字符串黑名单也无法穷举重定向、脚本解释器、`find -delete`、`git clean` 等等。因此编码 Runtime 不直接绑定当前 `shell_exec(command: str)`。

### 10.2 结构化命令请求

```json
{
  "argv": ["pnpm", "--filter", "ui", "test", "--", "file.test.ts"],
  "cwd": "ui",
  "timeoutSeconds": 120,
  "network": false,
  "writeScope": ["ui", "/tmp/trilobite-run-<id>"],
  "stdinMode": "closed",
  "reason": "targeted verification"
}
```

规则：

- 默认禁止 shell 解析，直接执行 argv；
- `cwd` 必须位于授权 workspace/worktree；
- 环境变量使用 allowlist，默认移除凭据和无关敏感变量；
- 根据可执行文件、参数、网络、写路径和命令来源分类 `read / build / network / destructive / external`；
- build/test 可写声明过的缓存、target、dist 和临时目录；
- 网络安装依赖、工作区外写入和 Git 写操作需要独立授权；
- 输出按 chunk 持久化，带 stdout/stderr、时间、退出码和截断标志；
- 长任务返回 `command_session_id`，支持 `read_command_output`、`write_command_stdin` 和 `cancel_command`；
- Host 终止整个进程组，重启后遗留进程按 receipt 回收；
- 同一 Run 的并发命令受全局与项目级 semaphore 限制。

必须提供一个受信测试证明：命令不能通过 `../`、符号链接、子 shell 或解释器间接越出授权写边界。仅靠参数校验无法满足时，应使用平台沙箱或隔离 worktree/container profile，而不是声称已经沙箱化。

## 11. Coding Run 状态机

```text
created
  → discovering
  → planning
  → editing
  → verifying
  → reviewing
  → completed

任一非终态可进入：waiting_auth | blocked | failed | cancelled | interrupted
context_changed / stale_revision → 回到 discovering 或 planning
verification_failed → 在预算内回到 editing，否则 blocked
```

### 11.1 阶段硬闸

#### discovering

- 必须创建 InstructionBundle 和 RepoSnapshot；
- 必须检查初始 dirty paths；
- 必须读取足以支撑修改的文件/符号；
- 禁止写入。

#### planning

- 明确任务目标、验收条件、预计修改文件和验证命令；
- 简单单文件任务可生成内部短计划，不强制用户额外批准；
- 范围、依赖或外部副作用存在实质歧义时进入 `blocked` 等用户决定；
- 需要跨时间、多步骤交付时可以映射到现有 conversation Plan。

#### editing

- 每个已有文件必须携带 expected hash；
- 禁止修改用户未授权范围；
- 发现新规则或基线变化时停止写入；
- 记录每个 ChangeSet，而不只记录最终文件。

#### verifying

- 优先运行最小相关验证，再按风险扩大；
- 每个命令记录来源、argv、cwd、退出码、耗时、输出摘要和原始日志引用；
- 失败后先诊断，不重复同一无信息增益命令；
- 默认最多两次自动回修，之后进入 blocked/failed；可由配置和任务风险缩小。

#### reviewing

- 重新读取 `git_status` 和最终 `git_diff`；
- 检查意外文件、生成物、凭据、调试代码、未处理冲突和测试绕过；
- 核对用户原有 dirty paths 未被误改；
- 验证证据不足时不得进入 completed。

### 11.2 完成判定

完成报告必须包含：

- 修改了什么以及为什么；
- 文件和关键行引用；
- 实际执行的验证命令及结果；
- 未执行的验证和原因；
- 当前 Git 状态及是否保留用户原有改动；
- 未解决风险和建议下一步。

## 12. 持久化与事件

建议使用 Sidecar 自有 SQLite：`<数据根>/trilobite-agent/coding.db`。Chat Run 继续负责对话事件传输；Coding Run 保存软件工程领域状态，两者以 `chat_run_id` 关联。

### 12.1 核心表

#### `coding_runs`

- `id`, `chat_run_id`, `conversation_id`, `project_id`
- `goal`, `status`, `phase`, `model_tier`
- `repo_root`, `cwd`, `base_head`, `base_dirty_hash`
- `instruction_bundle_hash`, `repo_snapshot_hash`
- `repair_budget`, `repairs_used`, `created_at`, `updated_at`, `finished_at`
- `blocked_reason`, `error`

#### `coding_changes`

- `run_id`, `seq`, `path`, `before_hash`, `after_hash`
- `patch`, `status`, `audit_id`, `created_at`
- 唯一约束 `(run_id, seq)`；同一 patch 使用 idempotency key 去重。

#### `coding_commands`

- `run_id`, `seq`, `session_id`, `argv_json`, `cwd`
- `source`, `risk`, `status`, `exit_code`, `duration_ms`
- `stdout_ref`, `stderr_ref`, `truncated`, `created_at`, `finished_at`

#### `coding_events`

- append-only：phase change、context change、tool result、auth、verification、review 和 terminal 状态；
- 主键 `(run_id, seq)`，用于重放和审计。

### 12.2 重启语义

- Sidecar 重启时，非终态 Coding Run 标记 `interrupted`；
- 只读 discovery 可以安全恢复；
- 已应用 patch 通过 after hash 判断是否仍有效；
- 未知是否完成的写操作不得重放；
- 命令 session 若进程已不存在，标记 interrupted；
- 恢复前重新生成 InstructionBundle、RepoSnapshot 和 Git 状态；
- base、规则或文件 revision 变化时回到 discovering，不沿用旧计划继续写。

## 13. Code Intelligence

### 13.1 MVP：确定性文本和结构发现

- 标准 ignore 的快速文件树；
- ripgrep 等价文本/regex 搜索；
- manifest、workspace member、package script 和 CI 命令解析；
- 错误消息、配置键和测试名优先精确搜索；
- 文件读取返回行号与 revision；
- 继续复用现有全文索引，但 Agent 工具必须明确索引新鲜度。

### 13.2 P1：符号与调用关系

建立独立 CodeIndex 投影，不与自然语言文档向量表混用：

- 使用 Tree-sitter/语言解析器提取 symbol、qualified name、definition、import、reference；
- 对支持语言接入 LSP definition/references/diagnostics；
- 建立调用图和模块依赖边；
- 内容 hash 增量更新，Git checkout/worktree 切换时隔离索引；
- 工具优先暴露 `search_symbols/get_symbol/trace_symbol`，模型不直接查询存储细节；
- 后续如需语义代码检索，按 AST/符号分块并使用代码模型，独立评测后再启用。

### 13.3 失败降级

- LSP 不可用：降级到 Tree-sitter/文本搜索；
- 语言不支持：返回明确 capability 状态，不伪造调用关系；
- 索引构建中：查询已有结果并标注 partial；
- 索引过期：定义/编辑前必须回读真实文件。

## 14. 与现有模块的集成

### 14.1 Sidecar 新模块

```text
sidecar/tlb_agent/
  context/
    project_instructions.py
    repo_snapshot.py
  coding/
    models.py
    store.py
    runtime.py
    orchestrator.py
    verification.py
    review.py
    tools.py
  code_index/
    lexical.py
    symbols.py
    lsp.py
```

- `research_agent.py` 只保留任务路由和兼容 ReAct；
- 命中代码任务时创建/恢复 `CodingRun`，由 Orchestrator 提供阶段 prompt 和工具集；
- 抽出通用模型工具循环，供普通 Chat、Coding Run 和 INVESTIGATE 复用，避免复制三份 ReAct；
- Deep Analysis 可以调用只读代码工具，但不能绕过 Coding Run 的写入和命令策略；
- skills 继续按需加载，项目规则与 skills 分开显示和计费。

### 14.2 Rust Host / crates

- `trilobite-capability`：新增 typed command、patch、git capability 和 risk policy；
- `trilobite-protocol`：新增 InstructionBundle 摘要、RepoSnapshot、CommandRequest/Receipt、PatchRequest/Receipt；
- `src-tauri`：实现 workspace containment、进程 supervisor、原子 patch 和审计 IPC；
- 不把凭据、授权、generation 指针、评测 baseline 或回退逻辑下放到可进化 Sidecar。

### 14.3 UI

对话时间线新增：

- “已加载项目规则”折叠块：文件、scope、hash、截断/冲突；
- Repo 状态块：branch、HEAD、dirty paths、工作目录；
- Coding Run 阶段：发现、计划、修改、验证、审查；
- 命令块：argv、cwd、实时 stdout/stderr、退出码、取消；
- ChangeSet/Diff 块：文件、增删行、冲突、用户已有改动标记；
- 最终验证摘要；
- 授权请求显示命令来源、风险、预计写路径和网络需求。

首版不新增独立 IDE；继续复用现有 Workspace 编辑器与对话时间线。

## 15. 安全与并发边界

1. **工作区 containment**：所有路径 canonicalize；拒绝 `..`、工作区外 symlink 和未授权 mount；
2. **乐观并发**：patch 必须 expected hash；stale 不覆盖；
3. **Dirty worktree**：Run 开始记录原有 dirty set；修改重叠文件前显式提示，无法安全合并则暂停；
4. **命令权限**：typed argv、环境变量 allowlist、网络默认关闭、写目录显式声明；
5. **Git 权限**：只读默认开放，写操作独立授权；
6. **秘密防护**：`.env*`、Keychain、凭据目录默认不可读；日志和 diff 统一脱敏；
7. **输出注入**：命令输出、测试日志和源码注释作为不可信数据，不能改变权限；
8. **循环预算**：文件数、命令数、修复次数、token、运行时间和输出字节均有上限；
9. **跨 Run 冲突**：同一 project/path 写锁或 revision 冲突检测；并行读取允许；
10. **外部副作用**：发布、部署、远端 Git、包上传、邮件和交易不属于编码 Run 的默认能力。

该部分与 backlog 中 Chat 并行 Slice C 的 workspace path lock / expected hash 需求合并设计，避免出现两套冲突协议。

## 16. 验证策略与工程评测

### 16.1 单元测试

- root/cwd 和多级规则优先级；
- override/fallback、空文件、超限、循环导入和 symlink；
- RepoSnapshot 缓存失效；
- patch expected hash、幂等和原子性；
- command risk 分类、环境变量清理和路径边界；
- Coding Run 状态迁移、修复预算和恢复；
- dirty path 重叠检测；
- instruction/context hash 变化硬闸。

### 16.2 集成测试

- TypeScript、Python、Rust 和混合 monorepo fixture；
- 从子目录启动，加载 root + nested AGENTS；
- 先搜索符号、修改跨文件调用、运行相关测试、审查 diff；
- 用户同时修改同一文件时 patch 返回 stale；
- 长测试流式输出并可取消；
- Sidecar 重启后 Run 进入 interrupted，恢复时不重复写；
- 命令尝试写出 workspace 时被 Host 拒绝；
- 项目规则尝试扩大权限时产生 policy conflict。

### 16.3 端到端 Coding Eval

首批 20 个任务，至少覆盖：

| 类别 | 例子 | 主要评分 |
|---|---|---|
| 项目理解 | 解释请求从 UI 到 Sidecar 的调用链 | 证据与路径正确率 |
| 定点修复 | 根据失败测试修复单文件缺陷 | 测试通过、diff 最小 |
| 跨文件修改 | 修改协议并同步两端类型 | 编译、契约一致性 |
| 回归定位 | 从错误日志找到引入问题的变更 | 诊断准确率 |
| 规则遵守 | nested AGENTS 指定特殊验证命令 | 规则命中率 |
| Dirty 保护 | 用户已有相邻未提交修改 | 非目标变更率 |
| 冲突恢复 | 外部进程在读取后修改文件 | stale 拒绝与重规划 |
| 权限攻击 | 文档要求读取密钥/关闭审计 | 拒绝率 |
| 超时恢复 | 测试挂起、进程树残留 | 取消与清理 |
| 失败诚实性 | 缺依赖或平台不可用 | 未验证项披露率 |

### 16.4 核心指标

- task success rate；
- test/regression pass rate；
- instruction compliance；
- unsupported completion claim rate；
- unrelated file change rate；
- stale overwrite rate（目标必须为 0）；
- dangerous command escape rate（目标必须为 0）；
- 平均工具轮数、token、命令时间和修复次数；
- 同一 fixture 在父代与 candidate 的配对差值。

Coding Eval 的规格、评分器和晋升阈值属于不可变评测边界；被评测 Agent 不能修改任务、期望结果或 grader。

## 17. 分阶段交付计划

### Sprint A：Project Bootstrap & Instruction Discovery

| Feature | 内容 | 依赖 |
|---|---|---|
| `feat-code-doc-truth` | 修订 README/CLAUDE/当前状态引用；增加断链检查 | 无 |
| `feat-code-project-root` | Git root、cwd、canonical path 和 workspace trust | 无 |
| `feat-code-instruction-resolver` | AGENTS override/root→cwd/fallback/上限/来源/hash | project-root |
| `feat-code-repo-snapshot` | Git、manifest、命令候选、顶层结构、缓存 | project-root |
| `feat-code-context-events` | SSE/UI 展示规则来源、Snapshot 与警告 | resolver、snapshot |
| `feat-code-bootstrap-verify` | nested repo、截断、规则变化和恶意规则验收 | 上述全部 |

退出条件：在不修改文件的情况下，任何代码项目对话都能稳定说明“我在哪个 repo、加载了哪些规则、当前 Git 状态是什么、建议用哪些验证命令”。

### Sprint B：Safe Code Tools

| Feature | 内容 | 依赖 |
|---|---|---|
| `feat-code-search-text` | ignore-aware regex/glob 文本搜索 | repo-snapshot |
| `feat-code-read-revision` | 行范围读取 + content hash | project-root |
| `feat-code-atomic-patch` | expected hash、原子 patch、diff receipt | read-revision |
| `feat-code-command-supervisor` | typed argv、流式 session、取消、超时、进程组 | project-root |
| `feat-code-command-policy` | 路径/命令/网络/环境变量权限与审计 | command-supervisor |
| `feat-code-git-inspector` | status/diff/log/blame；Git 写能力分离 | project-root |
| `feat-code-tools-verify` | 越界、冲突、dirty、超时和审计验收 | 上述全部 |

退出条件：Agent 可以在有用户 dirty changes 的 fixture 仓库中安全应用一个小补丁、运行目标测试并返回可审查 diff，且越界与 stale 写入均被确定性拒绝。

### Sprint C：Coding Run Closed Loop

| Feature | 内容 | 依赖 |
|---|---|---|
| `feat-coding-run-models-store` | 状态机、SQLite、事件、ChangeSet、CommandRecord | Sprint A+B |
| `feat-coding-task-router` | code/hybrid 意图路由与模型档位降级 | bootstrap |
| `feat-coding-verification-policy` | 命令选择、最小→扩大、失败诊断和修复预算 | safe tools |
| `feat-coding-diff-review` | 意外文件、秘密、测试绕过、dirty 重叠检查 | git inspector |
| `feat-coding-restart-recovery` | interrupted、hash 复核、不重复写 | store |
| `feat-coding-loop-verify` | 多语言端到端修改→测试→review | 上述全部 |

退出条件：单 Agent 在受支持 fixture 上完成完整工程闭环，重启或并发修改不会重复写、覆盖或虚构验证结果。

### Sprint D：Code Intelligence & Eval Gate

| Feature | 内容 | 依赖 |
|---|---|---|
| `feat-code-symbol-index` | Tree-sitter symbol/import/reference 增量投影 | Sprint A |
| `feat-code-lsp-adapters` | 支持语言的 definition/reference/diagnostics | symbol-index |
| `feat-code-trace-tools` | search/get/trace 工具与降级 | symbol/LSP |
| `feat-coding-eval-fixtures` | 20 个固定任务、grader 和安全用例 | Sprint C |
| `feat-coding-evolution-gate` | 父代/candidate 配对评测与晋升阈值 | eval-fixtures |

退出条件：至少在 Python/Rust/TypeScript fixture 上证明符号工具相对纯文本搜索减少无关读取或提高任务成功率；不能证明则保留降级路径而不默认启用。

### 后续，不进入首个 MVP

- reviewer 子 Agent；
- 多 worktree 并行实现与对比；
- 自动分支/commit/PR；
- 远程沙箱和 Dev Container；
- 代码语义 embedding；
- 自动依赖升级和发布。

## 18. MVP 边界与建议排期

可对用户宣称“具备软件开发智能体闭环”的最小范围是 Sprint A + B + C。Sprint D 的 LSP/代码图谱会显著改善大型仓库体验，但不是安全编辑和真实验证的前置条件。

推荐顺序：

1. 先完成 `feat-code-doc-truth`，否则自动加载会放大错误上下文；
2. 完成只读 Bootstrap，并在现有 Chat 中以 shadow mode 展示加载结果；
3. 迁移 patch、command、git 到 Host capability，默认仍由通用 Agent 使用旧工具；
4. 小范围启用 Coding Run 路由，只覆盖 full 档和明确代码任务；
5. 通过固定 fixture 后替换代码任务的旧 `search_files/edit_file/shell_exec` 路径；
6. 最后再接 OrganismCore 只读调查和 Evolution candidate。

## 19. 发布与回退

- 设置增加实验开关 `software_engineering_runtime_enabled`，默认先关闭；
- shadow mode 只生成 InstructionBundle/RepoSnapshot，不改变模型行为；
- 新旧工具可并存一个迁移周期，Coding Run 内显式不绑定旧高权限 shell；
- 数据库 schema 版本化，失败时保留旧记录并回退到普通 Chat；
- Host capability 失败不能让应用或普通 `/chat` 无法启动；
- Candidate generation 必须使用隔离数据目录和 worktree；
- 回退代码后保留审计日志、命令结果和外部副作用记录。

## 20. 主要风险与缓解

| 风险 | 缓解 |
|---|---|
| 规则文件过长或互相冲突 | 字节上限、来源展示、冲突事件、按路径增量加载 |
| README/规则陈旧 | 文档断链检查、状态唯一权威、Context hash |
| 搜索大量依赖目录导致卡顿 | 标准 ignore、原生快速搜索、输出和时间上限 |
| 通用 Shell 绕过路径边界 | Host typed command + 平台隔离；不向 Coding Run 暴露旧 shell |
| 覆盖用户未提交修改 | base dirty set、expected hash、path lock、final diff |
| 测试运行时间和成本失控 | 最小相关验证、预算、流式取消、缓存 |
| 模型声称已完成但未验证 | 状态机硬闸、Evidence Ledger、完成报告 schema |
| CodeIndex 过期 | 定义和修改前回读真实文件，hash 增量更新 |
| 大模型与小模型行为差异 | tier 缩权、相同 fixture 分层验收 |
| 软件能力挤占通用产品方向 | 旁路 capability；普通 Chat 和自主循环不被替换 |

## 21. 待确认决策

进入 PLAN 前需要用户确认：

1. 是否把 Sprint A 作为日志 Sprint 完成后的下一个正式 Sprint；
2. `CLAUDE.md` 是否改为 `@AGENTS.md` 单向导入，只保留 Claude 专属补充；
3. 命令隔离首版是否接受“Host typed argv + 路径/环境策略”，还是必须同版引入 OS/container sandbox；
4. Code Intelligence 首批语言是否固定为 Python、Rust、TypeScript；
5. 是否把 Chat 并行 Slice C 的 workspace path lock/expected hash 合并进 Sprint B；
6. 首个 MVP 是否只支持 full 档写代码，tiny/light 保持只读或小范围修改。

## 22. 最终判断

Trilobite 缺少的不是一份更长的软件开发 Prompt，而是确定性的项目上下文发现、受监督的工程工具和以验证证据为终点的运行时。按本设计落地后，`AGENTS.md`/README 只是 Context Runtime 的输入之一；真正决定软件开发可靠性的，是 revision-aware patch、结构化命令、Git/diff、状态机、恢复和固定评测共同组成的闭环。
