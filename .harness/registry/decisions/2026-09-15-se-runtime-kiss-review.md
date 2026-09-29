# 软件工程智能体运行时：KISS 评审与收窄决策

- 日期：2026-09-15
- 状态：**Proposed**（评审结论已定；替代版设计尚未落笔，见第 6 节待确认项）
- 评审对象：`docs/design/2026-09-15-software-engineering-agent-runtime.md`（22 节，34 KB）
- 评审立场：Unix KISS —— 不为"最终形态"付费，只为"当前能观察到的真实缺口"付费

---

## 1. 诊断

原设计方向正确，但**把 Codex 类产品的最终形态当成了第一版**。Codex 的复杂度服务于三个 Trilobite 不具备的约束：不受信任的代码、未知的用户仓库、云端多租户。搬过来成本照付，收益不来。

逐节结论：

| 档位 | 节 | 内容 | 判断 |
|---|---|---|---|
| 必须 | §6 | 项目指令发现（AGENTS/CLAUDE 分层加载） | 唯一能立刻见效的能力；但字段需砍 |
| 必须 | §4.4 / §9.2 | revision-aware 写（content hash + expected hash） | 性价比最高，约 2 天 |
| 必须 | §10 | 命令边界（但方案要换，见 §3） | 真实缺口；原方案会砍掉 60% 能力 |
| 必须 | §4.5 | 修改后验证 + 完成报告 | 洞察正确；但只需提示词规则，不需状态机 |
| 可延后 | §13.2 | 符号 / LSP / 调用图 | 与"安全编辑"正交，§18 自己也承认 |
| 可延后 | §7.3 | RepoSnapshot 缓存 + 失效策略 | `git status` 现查即可；缓存失效是 bug 温床 |
| 可延后 | §9.1 | git_log / git_blame 等 5 个 typed git 工具 | shell git 已可得；仅为权限模型服务 |
| 可延后 | §16 | 20 任务 Coding Eval 平台 | 领域正确，但前置是"已有稳定 Coding Run" |
| 应删 | §12 | 独立 `coding.db` + 4 张 coding_* 表 | **与 `chat_run_supervisor` 重复，见 §2** |
| 应删 | §5.1 / §14.1 | `SoftwareEngineeringRuntime` 14 文件模块树 | 复杂度超过被它管理的代码 |
| 应删 | §8.2 | tiny/light/full 三档权限 × 分档验收 | 一档都没跑通 |
| 应删 | §6.4 | `context_changed` 状态回退 | 规则中途变化是罕见事件 |
| 应删 | §14.3 | UI 新增 7 个块 | 先做 2 个（规则来源、diff） |
| 应删 | §13.3 / §15 / §20 | 降级矩阵 + 10 条边界 + 10 条风险 | 是完备性清单，不是设计 |

## 2. 关键发现：run/event 账本已存在，不应重建

原设计 §12 提议新建 `coding.db`，含 `coding_runs` / `coding_changes` / `coding_commands` / `coding_events` 四表，并定义重启语义与恢复协议。

实际上 `sidecar/tlb_agent/core/chat_run_supervisor.py` 已实现：

- `chat_runs` 表（`:32`）与 `chat_run_events` 表（`:46`），append-only；
- `(run_id, seq)` 事件主键、断线重连、取消、重启 `interrupted` 语义；
- 这些正是原设计 §2.1 自己承认"应复用"的能力。

**决策**：编码 Run 复用现有账本，不新建库。

- `chat_runs` 增加可空列：`phase`、`repo_root`、`base_head`、`dirty_paths`、`repair_budget`、`repairs_used`；
- 事件通过 `kind` 字段区分（`coding_phase` / `patch` / `command` / `verification` / `review`）；
- ChangeSet 与 CommandRecord 作为事件负载，不单独建表，直到出现"需要按 command 维度查询"的真实需求。

理由：KISS 第一条——**不为同一件事建第二套账本**。两套账本意味着两套恢复语义、两套重连逻辑、两套 schema 迁移，且必然漂移。

## 3. 关键分歧：保留 shell 语法，把边界放到 OS 层

原设计 §10.1 正确指出"字符串黑名单无法穷举重定向、脚本解释器、`find -delete`、`git clean`"。但结论错了。

它的结论是"默认禁止 shell 解析，直接执行 argv"。这会砍掉软件开发中大量天生 shell 形态的命令：`pnpm test 2>&1 | tail -50`、`cargo build && cargo test`、`for f in *.py; do ...`、环境变量前缀、重定向、管道过滤。封掉后模型必须把组合命令拆成多次调用，**工具轮数与 token 双双暴涨**；而模型在 argv 形式上的表现反而不如 shell 字符串（训练分布决定）。

**决策**：保留 `shell_exec(command: str)`，边界不靠命令形状，靠进程能写到哪。

- 边界机制按优先级：① 平台沙箱（macOS `sandbox-exec`、Linux `bubblewrap`/namespace）限制工作区外写入与网络；② 进程组终止 + 超时 + 流式输出 + 取消；③ `cwd` 必须位于授权 workspace。
- 首版若不引入 OS 沙箱，须**如实声明"未沙箱化"**，只做审计与告警，不得声称已隔离。原设计 §10.2 自己要求"必须提供受信测试证明不能越界，否则不得声称已沙箱化"——这条保留。

架构约束中"高权限工具默认关闭 + allowlist"不变；本决策只反对把边界实现成 argv 形态检查。

## 4. 收窄后的首个增量（约一周）

不新增模块、不新增表：

1. **指令发现**：Git root → cwd 逐层找 `AGENTS.override.md` / `AGENTS.md` / `CLAUDE.md`，拼接注入系统提示；UI 显示来源列表。首版只需"一个拼好的字符串 + 一个来源列表"，hash / delta / precedence 数值排序全部延后。
2. **`search_files` 升级**：接入 `.gitignore` 语义 + regex + 返回行号。不建 Code Intelligence 层。
3. **revision-aware 写**：`read_file` 返回 `content_hash`；`edit_file` 接受 `expected_hash`，不匹配即拒绝并提示重读。**保留 `old_string → new_string` 语义**，不引入 `*** Begin Patch` 格式——模型对该语义更熟，且省掉临时文件 + 8 步 Host 执行序列。
4. **命令**：`shell_exec` 补进程组终止、超时、流式取消、工作区外写入审计。

退出条件：在不修改任何文件的情况下，任何代码项目对话都能说明"在哪个 repo、加载了哪些规则、当前 Git 状态、建议用哪些验证命令"。

原设计的 Sprint A/B/C 排期在收窄后合并为一个增量；`feat-code-doc-truth`（修正 README/CLAUDE 漂移）独立保留，因为自动加载会放大错误上下文。

## 5. 与既有决策的关系

- 不推翻 `2026-09-15` 原设计记录的方向判断（旁路 capability、不替换普通 `/chat`、不默认自动 commit/push）；
- 收窄的是**首版范围与实现形态**，不是目标；
- 与 `2026-09-14-multi-conversation-parallel-runs.md` 的并发约束一致：复用 `chat_runs` 才能让编码 Run 天然继承既有的并行/重连语义。

## 6. 待用户确认（进入 PLAN 前）

1. 是否接受"复用 `chat_runs` 账本、不建 `coding.db`"？
2. 是否接受"保留 shell 语法 + 边界放 OS 层"，还是坚持原设计的 typed argv？
3. 命令隔离首版是否接受"审计但未沙箱"，还是必须同版引入 OS 沙箱？
4. 首版 `edit_file` 是否只加 `expected_hash`、不引入 patch 格式？
5. 原设计的 §13 代码图谱 / §16 评测平台是否正式降为"未排期"？
6. 是否要落一份替代版设计文档（KISS 版），还是直接以本决策记录 + 收窄后的增量进入 PLAN？
