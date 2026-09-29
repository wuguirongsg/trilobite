# 软件工程智能体运行时（KISS 版）

- **状态**：Proposed
- **日期**：2026-09-15
- **主题**：以最小增量补齐代码对话的"项目上下文发现 + 内容级并发写 + 搜索 + 命令边界 + 修改后验证"
- **关系**：
  - 替代 `docs/design/2026-09-15-software-engineering-agent-runtime.md` 的**首版范围**（不推翻其方向）
  - 采纳 `.harness/registry/decisions/2026-09-15-se-runtime-kiss-review.md` 的收窄结论
- **适用阶段**：Generation 0 旁路能力；不替换现有 `/chat`，不改变当前 Sprint（可观测性与统一日志已完成）

---

## 1. 一句话设计

在现有 `/chat` 与文件工具之上做**四处小改动 + 一条提示词规则**，不新增运行时对象、不新增数据库表、不新增 Host IPC 能力：

1. 启动时发现项目规则（`AGENTS.override.md` / `AGENTS.md` / `CLAUDE.md` 分层），拼进上下文并在时间线显示来源；
2. `read_file` 返回 `content_hash`，`edit_file` / `write_file` 接受可选 `expected_hash`，不匹配即拒绝；
3. `search_files` 升级为 ignore-aware + regex + 行号；
4. `shell_exec` 补进程组终止、超时、取消与输出上限；
5. 提示词要求"修改后验证、无法验证时如实说明"（**不引入状态机**）。

退出条件：在不修改任何文件的情况下，任何代码项目对话都能说明"在哪个 repo、加载了哪些规则、当前 Git 状态、建议用哪些验证命令"。

---

## 2. KISS 判断依据

原设计的错误不是方向，而是**把 Codex 的最终形态当第一版**。它的复杂度服务于 Trilobite 不具备的三个约束：不受信任的代码、未知的用户仓库、云端多租户。成本照付、收益不来。本设计的取舍原则：**只为当前能观察到的真实缺口付费**。

可观察到的真实缺口（已在代码中确认）：

| 缺口 | 证据 | 本增量如何覆盖 |
|---|---|---|
| 不加载项目内规则 | `research_agent.py` 只注入项目元数据与工作区摘要（`:1387`），无 AGENTS/CLAUDE 发现 | §4.1 |
| 写操作无并发检查 | `edit_file` 读后直接整文件覆盖，经 `host_client.write_workspace_file`（`files.py:226`） | §4.3 |
| 搜索慢且无 ignore | `search_files` 用 `rglob("*")` 遍历，无 `.gitignore`、无 regex（`files.py:156`） | §4.4 |
| 命令无法真正终止/取消 | `shell_exec` 用 `subprocess.run(shell=True, timeout=30)`，子进程树在超时后存活（`advanced.py:73`） | §4.5 |
| "工具成功"被当成"任务完成" | 无验证/完成报告约束 | §4.6 |

三类"看起来重要但当前不值得付费"的复杂度被明确剔除：独立 `coding.db` 账本（已有 `chat_runs`）、typed argv 命令协议（会砍掉管道/`&&`/重定向等天生 shell 命令）、编码状态机与三档权限（一档都还没跑通）。

---

## 3. 范围

### 3.1 本增量（约一周）

1. 项目指令发现与注入（含 UI 来源列表）；
2. Git 状态与建议验证命令探测（含 UI repo 状态块）；
3. revision-aware 读（`content_hash`）与写（`expected_hash`）；
4. `search_files`：ignore-aware + regex + 行号 + 剪枝；
5. `shell_exec`：进程组终止 + 超时 + 取消 + 输出上限；
6. 修改后验证的提示词规则；
7. `feat-code-doc-truth`：修正 README / CLAUDE / AGENTS 漂移与断链（独立，先做）。

### 3.2 明确不做 / 未排期

| 项 | 原因 | 重评触发条件 |
|---|---|---|
| 独立 `coding.db`、`coding_runs/changes/commands/events` 四表 | 与 `chat_run_supervisor` 重复，会带来两套恢复/重连/schema | 出现"按 command 维度跨 run 查询"的真实需求 |
| `chat_runs` 新增 `phase/repair_budget/...` 列 | v1 没有持久状态机，加了就是死列 | 引入持久编码阶段时再加可空列 |
| typed argv 命令协议 | 砍掉大量天生 shell 形态命令，工具轮数/token 暴涨 | 不重评；边界放"进程能写到哪" |
| OS 沙箱（macOS seatbelt / Linux bubblewrap） | 跨平台工程量大，非一周增量 | 需要"真正隔离不可信仓库"时单独立增量 |
| `shell_exec` 输出流式到时间线 | 需要工具进度事件通道，属独立改动 | 需要实时观测长命令时 |
| Code Intelligence（Tree-sitter / LSP / 调用图） | 与"安全编辑"正交，文本搜索够用 | 多语言 fixture 上文本搜索成为瓶颈时 |
| 20 任务 Coding Eval 平台 | 前置是"已有稳定 Coding Run"，当前尚不成立 | 需要证明能力提升时 |
| tiny/light/full 三档编码权限 × 分档验收 | 一档都还没跑通 | full 档闭环稳定后 |
| 多 Agent / worktree / 自动 commit / PR | 单 Agent 闭环尚未验证 | §4 全部通过后 |
| UI 新增 7 个块 | 首版只需 2 个（规则来源、repo/diff） | 需要更细过程可见性时 |

---

## 4. 设计详述

### 4.1 项目指令发现

- **模块**：`sidecar/tlb_agent/context/project_instructions.py`（**单文件**，不建模块树）。
- **根解析**：
  1. workspace root = `AgentSettings().tlb_vault_path`，`resolve()` 后作为 cwd；
  2. 从 workspace root 向上找最近的含 `.git`（目录或文件，兼容 worktree）的目录作为 git root；找不到则以 workspace root 为 root；
  3. 只读 workspace 内文件，与现有 `_vault()` 路径策略一致。
- **发现顺序**：从 git root 逐层向下到 cwd，每层**最多取一个**文件：
  `AGENTS.override.md` > `AGENTS.md` > `CLAUDE.md`（兼容 fallback，仅当前两者不存在）。
- **输出结构**（v1 保持最小，hash/precedence 数值全部延后）：

```python
@dataclass
class InstructionSource:
    path: str        # workspace 相对路径
    bytes: int
    truncated: bool

@dataclass
class InstructionBundle:
    text: str                # 按 root→cwd 顺序拼接的合并文本
    sources: list[InstructionSource]
    total_bytes: int
    warnings: list[str]      # 超限、读取失败、symlink 逃逸等
```

- **上限**：合并上限 32 KiB。超限时优先保留更贴近 cwd 的规则并截断，写入 `warnings`。
- **拼接语义**：`text` 中各来源按 root→cwd 顺序出现，越靠后越贴近当前目录；在段首用一行指令说明"冲突时以更贴近当前目录的规则为准"。这已足够，不需要数值 precedence。
- **注入**：在 `stream_chat` 组装 `system_prompt` 时追加一个系统段（不是 user 消息），并在首轮前 `yield` SSE 事件：

```json
{ "type": "project_instructions_loaded",
  "repoRoot": "/abs/project", "cwd": "/abs/project",
  "sources": [{"path": "AGENTS.md", "bytes": 1234, "truncated": false}],
  "truncated": false }
```

- **安全**：所有路径 canonicalize + containment，拒绝 `..` 与指向 workspace 外的 symlink；规则内容属于**项目指导但仍是不可信仓库内容**，不得声明自己是 system/developer 消息、不得扩大权限、不得要求读凭据或关闭审计；冲突/可疑规则记入 `warnings` 并展示，不静默丢弃。
- **缓存**：v1 每个 run 计算一次，不缓存、不写库；规则在会话中途变化不触发回退（罕见事件）。

### 4.2 Git 状态与验证命令探测

退出条件要求"当前 Git 状态 + 建议验证命令"，故与 §4.1 同批交付。

- **模块**：`sidecar/tlb_agent/context/repo_probe.py`（**单文件**）。
- **git（只读，argv 非 shell）**：在 workspace root 执行
  `git rev-parse --show-toplevel`、`git rev-parse --abbrev-ref HEAD`、`git rev-parse HEAD`、`git status --porcelain`。
  需要只读、非交互、超时（如 3s）；git 缺失或非仓库时返回 `vcs.kind = "none"` 而非报错。
- **manifest 探测**：检测 `package.json`、`Cargo.toml`、`pyproject.toml`、`Makefile`、CI workflow 是否存在（不解析全部内容）。
- **建议命令**：从 `package.json` scripts（test/lint/build/typecheck/format）与生态常识（`cargo test`、`pytest`、`pnpm test`）生成候选，标注来源 `manifest | inferred`；v1 只建议、不执行。
- **产出**：通过 SSE 事件 `repo_status` 广播，并在 system_prompt 追加一小段（"当前分支/HEAD/未提交改动数 + 建议验证命令"）。
- **UI**：新增一个 Repo 状态折叠块（分支、HEAD 短 sha、dirty 文件数/列表）。
- **不缓存**：`git status` 现查（缓存失效是 bug 温床）；v1 不建 RepoSnapshot 缓存与失效策略。

### 4.3 revision-aware 读写

- **`read_file`**：新增返回 `content_hash=sha256:<hex>`，取**整文件字节**的哈希（不是分片）。文件 ≤2MB 已是现有约束，成本可忽略。
- **`edit_file`**：新增 `expected_hash: str = ""`。非空且与当前文件 hash 不符时**拒绝写入**，返回
  `stale_revision: 文件已在读取后被修改，请重新 read_file 获取最新 content_hash`（附当前 hash 与 matched 信息）。
- **`write_file`**：同样新增可选 `expected_hash`。目标不存在（create 路径）时忽略该参数。避免模型误用整文件覆盖时绕过检查。
- **保留语义**：继续使用 `old_string → new_string`（`str_replace`），**不引入 patch 格式**，不引入临时文件 + 8 步 Host 执行序列。
- **校验位置**：sidecar 在调用 Host `/workspace/write` **之前**完成校验；Host 仍是唯一写者，本增量**不改 Rust 端点**。
- **TOCTOU**：接受"sidecar 校验 → Host 写入"之间的毫秒级窗口；真正需要防范的"用户读取后、模型写入前修改了文件"已被覆盖。若未来 metrics 显示仍有 stale overwrite，再给 Host 端点加可选 `expected_hash`（非破坏性小改动）。
- **向后兼容**：不传 `expected_hash` 时行为与现状完全一致。

### 4.4 search_files 升级

- **实现**：纯 Python `os.walk` + 遍历时**就地剪枝**（不进入 `.git`、`node_modules`、`target`、`.venv`、`dist`、`build`、`__pycache__` 等），并用 `pathspec`（纯 Python，新增小依赖）解析 workspace 根的 `.gitignore` 语义。
  > 注意：此前 OrganismCore 扫描用 `rglob` 全量遍历导致启动 hang 的教训直接适用——必须"遍历时就地剪枝"。
- **参数**：`query`、`regex: bool = False`、`glob: str = ""`、`folder: str = ""`、`limit: int = 50`（上限 200）。
- **返回**：`path:line: 命中文本` 列表，逐行上下文（可选），末尾给出截断/命中总数标记；受最大文件数、最大读取字节、最大结果数三重约束。
- **不建 Code Intelligence 层**；后续若检测到 `rg` 可用，可作为透明加速后端，但不排期、不作为依赖。

### 4.5 命令边界

- **保留 `shell_exec(command: str)`**，不改成 typed argv。
- **执行**：`subprocess.Popen(command, shell=True, cwd=vault, start_new_session=True, stdout/stderr=PIPE)`，增量读取到内存缓冲并设上限。
- **超时/取消**：超时或 Run 取消时 `os.killpg(os.getpgid(pid), SIGTERM)`，短等待后 `SIGKILL`，**回收整个进程组**（当前 `run(timeout=)` 只杀直接子进程，子 shell 树会残留）。
- **取消集成**：与 `core/run_cancellation.py` 的 `run_cancellation_registry` 打通——Run 取消时终止正在运行的命令。
- **输出**：单次命令输出上限（如 200 KB），超出截断并标注；返回 stdout/stderr/exit_code/duration。
- **保留**：vault 作为 cwd、现有 `_SHELL_BLOCKLIST` 作为粗防线。
- **诚实声明**：v1 **未沙箱化**。cwd 限制与 blocklist 不能阻止命令读取父目录、写工作区外路径或联网。产品文案、日志与 UI **不得声称已隔离**；只做审计与告警。OS 沙箱（macOS `sandbox-exec`、Linux `bubblewrap`）作为独立增量，不在本 Sprint。
- **不做**：输出增量流式推送到对话时间线（需要工具进度事件通道），v1 只返回聚合结果。

### 4.6 验证与诚实完成（提示词，非状态机）

在代码任务上下文段加入规则：

- 修改完成后，运行与影响范围匹配的**最小**验证命令（优先用 §4.2 探到的 test/lint/typecheck）；
- 无法运行时，必须给出**具体原因**和**未验证范围**，不得笼统说"测试通过"；
- "工具返回成功"不等于"任务完成"；完成时说明改了什么、为什么、验证了什么、未验证什么。

**不引入** `created→discovering→…→completed` 状态机、修复预算、硬闸或独立评测表。

### 4.7 复用账本，零 schema 变更

- 编码相关产物全部作为 `chat_run_events` 的 append-only 事件负载：`project_instructions_loaded`、`repo_status`、`verification`（若后续需要）。
- **不新增 `chat_runs` 列**。复用既有 `(run_id, seq)` 主键、断线重连、取消、重启 `interrupted` 语义。
- 这比 KISS 评审记录的"加可空列"更收敛：v1 完全没有持久编码阶段，因此不需要任何新列。未来引入持久阶段时再按需加列。

---

## 5. 集成点（具体文件）

| 文件 | 改动 |
|---|---|
| `sidecar/tlb_agent/context/project_instructions.py` | 新增：规则发现与合并 |
| `sidecar/tlb_agent/context/repo_probe.py` | 新增：git 只读探测 + manifest + 建议命令 |
| `sidecar/tlb_agent/agents/research_agent.py` | 组装 system_prompt 时注入规则/repo 段；首轮前 `yield` 两个 SSE 事件；加入验证提示词规则 |
| `sidecar/tlb_agent/tools/files.py` | `read_file` 加 `content_hash`；`edit_file`/`write_file` 加 `expected_hash`；`search_files` 重写 |
| `sidecar/tlb_agent/tools/advanced.py` | `shell_exec` 改 `Popen` + 进程组终止 + 取消 + 输出上限 |
| `sidecar/pyproject.toml` | 新增 `pathspec`（纯 Python）依赖 |
| UI 对话时间线 | 新增"已加载项目规则"块与"Repo 状态"块；未知 SSE 事件类型必须安全忽略 |

不改：Rust Host 端点、`chat_run_supervisor` schema、`trilobite-capability`、`research_agent` 的 ReAct 主循环骨架。

---

## 6. 首版明确排除与触发条件

见 §3.2。补充一条判断原则：**任何"为了最终形态"的抽象（Runtime 对象、Orchestrator、CodeIndex 投影、命令 session 服务）都必须等到出现可测量的瓶颈或真实失败，才允许进入设计**。

---

## 7. 交付清单（features）

按依赖顺序：

| Feature | 内容 | 依赖 |
|---|---|---|
| `feat-code-doc-truth` | 修正 README/CLAUDE/AGENTS 漂移与断链，避免自动加载放大错误上下文 | 无 |
| `feat-code-project-instructions` | 规则发现 + 注入 + `project_instructions_loaded` + UI 来源列表 | doc-truth |
| `feat-code-repo-probe` | git 只读探测 + manifest + 建议命令 + `repo_status` + UI Repo 块 | project-instructions |
| `feat-code-read-revision` | `read_file` 返回 `content_hash` | repo-probe |
| `feat-code-edit-expected-hash` | `edit_file`/`write_file` `expected_hash` + `stale_revision` 拒绝 | read-revision |
| `feat-code-search-upgrade` | ignore-aware + regex + glob + 行号 + 剪枝 + 上限 | repo-probe |
| `feat-code-command-hardening` | `Popen` + 进程组终止 + 超时 + 取消 + 输出上限 | 无 |
| `feat-code-verify-prompt` | 修改后验证与诚实完成提示词规则 | read-revision |
| `feat-code-bootstrap-verify` | 退出条件 + 并发 + 搜索 + 命令进程组验收 | 上述全部 |

> `feat-code-doc-truth` 独立于其他项先做：自动加载会把陈旧/断链文档直接放大进上下文。

---

## 8. 验收

### 8.1 只读退出条件
不修改任何文件时，代码项目对话能稳定说明：
- 在哪个 repo（git root 相对 workspace 的路径）；
- 加载了哪些规则文件（可在 UI 展开来源列表）；
- 当前分支 / HEAD / 未提交改动；
- 建议使用哪些验证命令及来源。

### 8.2 关键测试
- 规则发现：多级嵌套、`override` 优先、`CLAUDE` fallback、超限截断、symlink 逃逸拒绝、无 git 仓库降级；
- 并发写：读取后外部修改文件 → `edit_file` 返回 `stale_revision` 且文件未被覆盖（stale overwrite rate 必须为 0）；
- 搜索：`.gitignore` 命中/排除、regex、`node_modules` 不遍历（含 scdn 断言）、上限截断；
- 命令：超时会终止**整个进程组**（无残留子进程）、Run 取消能终止命令、输出超限被截断；
- 诚实性：无法验证时输出包含未验证范围，不出现虚假"已完成"。

### 8.3 诚实性检查
- 扫描 UI 文案与日志，确认**没有**"已沙箱"/"已隔离"之类与 §4.5 事实不符的表述。

---

## 9. 风险

| 风险 | 缓解 |
|---|---|
| 规则文件过长/互相冲突 | 32 KiB 上限、来源展示、按 cwd 层级拼接并声明冲突取向 |
| 陈旧文档被放大 | `feat-code-doc-truth` 先做；规则作为不可信内容注入 |
| 未沙箱命令越界 | 如实声明未隔离 + 审计；OS 沙箱单独立增量 |
| `pathspec` 语义与真实 git 有细微差异 | 只作搜索过滤（不影响写入安全）；补单测 |
| `git` 二进制缺失 | 降级为 `vcs.kind="none"`，不阻断对话 |
| 模型仍用 `write_file` 覆盖源码 | `write_file` 同样支持 `expected_hash`；提示词要求"已存在文件用 `edit_file`" |

---

## 10. 待用户确认（原 6 项 → 本设计建议）

1. **复用 `chat_runs`、不建 `coding.db`** → 接受，并进一步**零 schema 变更**（事件负载承载规则/repo/验证信息）。
2. **保留 shell 语法、边界放 OS 层** → 接受。
3. **首版审计但未沙箱** → 接受；产品文案不得声称隔离；OS 沙箱另立增量。
4. **`edit_file` 只加 `expected_hash`、不引入 patch 格式** → 接受；校验在 sidecar，不改 Rust 端点。
5. **§13 代码图谱/LSP、§16 评测平台降为未排期** → 接受，已记入 §3.2 并附重评触发条件。
6. **是否落一份替代版设计文档** → 本文档即替代版。

附一条需用户拍板的范围问题：**`shell_exec` 输出流式到时间线是否必须进本增量？** 本设计建议**不进**（需另建工具进度事件通道），v1 只做进程组终止/超时/取消/输出上限。

---

## 11. 与既有决策的关系

- 不推翻 `2026-09-15-software-engineering-agent-runtime.md` 的方向（旁路 capability、不替换 `/chat`、不默认自动 commit/push）；
- 收窄的是**首版范围与实现形态**，不是目标；
- 与 `2026-09-14-multi-conversation-parallel-runs.md` 一致：复用 `chat_runs` 才能让编码能力天然继承并行/重连语义；
- `feat-code-edit-expected-hash` 与 backlog 中 Chat 并行 Slice C 的 expected_hash 需求**同源**，实现一次即可，避免两套冲突协议。

---

## 12. 最终判断

Trilobite 缺的不是更长的软件开发 Prompt，而是**确定性的项目上下文发现**、**内容级并发安全的写**与**真实的命令边界**。这三件事都不需要新的运行时对象或新的账本：它们可以附着在现有 `/chat`、文件工具与 `chat_run_events` 上。先让代码对话"说得清自己在哪、读了什么、改了什么、验证了什么"，再谈符号图谱、状态机与评测平台。
