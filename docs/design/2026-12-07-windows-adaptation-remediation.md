# Windows 适配缺口修复计划（2026-12-07）

阶段：PLAN（proposed，尚未实施）
来源：`docs/testing/2026-12-07-windows-adaptation-audit.md`（VERIFY，基线 `86db0482` / 0.4.143）
本计划复核基线：本机 HEAD `70a25669c2c8`，`version.json` = 架构 0 / 产品 4 / 迭代 143

本文件只做计划与判定，不含已完成的修复。所有 `feat` 状态在拿到 Windows 原生证据前保持 `false`。

---

## 一、当前 HEAD 复核结果

审查记录写于 `86db0482`；本轮在 Windows 本机对当前 HEAD 逐条重取证据，确认清单仍然成立（行号为当前 HEAD）：

| 编号 | 缺口 | 当前 HEAD 证据 | 判定 |
| --- | --- | --- | --- |
| W1 | 语音机器人本地文件与 Office/PDF 读取 | `sidecar/tlb_agent/voice/query_worker.py:45` 的 `open_scoped()` 要求 `os.name == "posix"` 且 `O_NOFOLLOW` | 仍存在 |
| W2 | 本地离线语音默认解释器 | `voice/service.py:106` 固定 `venv/bin/python` | 仍存在 |
| W3 | 日程脚本 Shell 与进程树清理 | `core/agent_schedule/script_runner.py:44` 固定 `/bin/sh`；`:114` 依赖 `os.killpg`；`create_subprocess_exec` 未传 Windows `creationflags` | 仍存在 |
| W4 | TUI 残留强制回收 | `tui/launcher.py:601` 直接访问 `signal.SIGKILL` | 仍存在 |
| W5 | 资源管理器文件粘贴 | `src-tauri/src/commands/workspace_fs.rs:598` 仅 macOS 分支读 AppKit 剪贴板 | 仍存在 |
| W6 | 源码候选隔离评测 | `companion_source_variants.rs:222` 依赖 `/usr/bin/sandbox-exec` | 仍存在 |
| W7 | CPU/RSS/内存/磁盘探测 | `status_telemetry.rs:177`、`runtime_hardware.rs:227,247` 非 macOS/Linux 返回 `None` | 仍存在 |
| W8 | Rust 工作区路径契约 | `crates/trilobite-capability/src/workspace.rs:32` 仅用 `is_absolute()` 拒绝 | 仍存在 |
| W9 | Tbrowser Windows 文件选择与打包 | `pick_files()` 恒 None、`bundle.rs` 非 macOS panic、构建脚本依赖 `.app` | 仍存在 |
| W10 | 版本校验 CRLF 误报 | `scripts/version.mjs:138` 对生成 TS 逐字节比较 | 仍存在 |

新增可利用事实（会改变方案，避免重复造轮子）：

1. **Windows Job Object 已有实现**：`sidecar/tlb_agent/tools/windows_job.py`（`KILL_ON_JOB_CLOSE`）与 `src-tauri/src/sidecar.rs` 已在用。W3/W4 应复用它，不新写 Win32 监督逻辑。
2. **W2 是单点修复**：`service.py` 的 `local_engine_python` 属性同时被状态检测（`:117`）与安装流程（`:159`）使用，改一处即覆盖两条路径。`scripts/build-chromium-runtime.py:36` 已有同款平台判断可参考。
3. **CRLF 问题已被本机孤立验证**：`git status` 的 4 个脏文件（`sidecar/uv.lock`、`src-tauri/Cargo.toml`、两份 `gen/schemas`）经 `git diff` 确认**内容无差异，仅行尾 LF→CRLF**。这说明「检出即 CRLF」在本机常态化，W10 不是偶发。

---

## 二、判定：哪些值得修，哪些不修

按「用户可见影响 × 修复成本 × 风险」分四档，明确不做的事也写清楚。

### 必须修（功能完全不可用，且用户可感知）

- **W1**：机器人能对话但查目录/读文档全失败，还会把平台拒绝伪装成 `gitignore_unreadable`，误导排障。
- **W2**：一键安装后仍显示未安装，用户会认为功能坏了。
- **W3**：`action_kind=script` 的 Shell 路径直接不可执行，超时不保证回收派生进程。

### 应修（日常体验断裂，成本可控）

- **W5**：资源管理器复制→应用粘贴是高频动作，且前端已支持 Ctrl，瓶颈只在宿主读不到文件列表。
- **W4**：触发面窄（仅 SIGTERM 后仍存活），但会抛 `AttributeError`，属明确的程序缺陷。
- **W8**：路径语义不一致会让 `/xxx` 被当成工作区内相对路径。审查未发现逃逸证据，但契约不一致本身应修。

### 需先做可行性再修（不确定能否达标，不能硬上）

- **W6**：Windows 没有 `sandbox-exec` 等价物，需先验证受限令牌/AppContainer 能否跑 python+git、能否禁网、能否限制写范围。未验证前保持失败关闭（现状是安全的）。
- **W9**：CEF 已有 Windows 宿主，但文件对话框与打包链需要独立工作量。
- **W7**：技术上确定可做，但价值低于前两批，排在后面。

### 只修契约、不扩功能

- **W10**：只让校验对 CRLF 免疫，真实漂移仍必须报错。

### 建议不做（本轮不纳入）

- **平台化快捷键提示**（`⌘` → 按平台渲染）：纯文案，价值低，可随时插队。
- **备份/恢复 Windows 入口**：涉及用户现有 Bash + iCloud + launchd 流程的替代方案，需用户先决定范围，不在本轮擅自设计。
- **LaTeX/TikZ、视频生成、Harness Hook**：维持既有 `deferred` 与「共享 Hook 保持原样」约束，不复活。

---

## 三、分批实施计划

排序原则：**先拿确定性证据，再动大件**。批次 A 全是单点改动、当场可验证，用来确认 Windows 原生验证链路（pytest / cargo test）在我这边真的可跑；批次 B 才是用户最痛的核心链路。

### 批次 A — 小切口契约修复（预计半天）

#### A1 · W2 本地语音解释器布局

- 方案：`service.py` 增加 `_venv_python(root)` —— Windows 返回 `venv/Scripts/python.exe`，其余返回 `venv/bin/python`；`local_engine_python` 与安装后的存在性检查共用它。手配 `engine_python` 优先级不变。
- 不改：`LocalVoiceEngine` 接口、pip 安装命令、模型下载。
- 验收：Windows 探针确认默认路径为 `Scripts\python.exe`；已存在 venv 时状态显示已安装；空环境创建后判定成功；POSIX 分支逐字不变。

#### A2 · W4 TUI 强制回收

- 方案：新增 `_force_kill(pid)` 抽象 —— POSIX 发 `SIGKILL`；Windows 复用现有 `signal_pid(pid, SIGTERM)`（映射 `TerminateProcess`）并在更长等待后二次调用；`pgrep` 残留诊断在 Windows 明确返回「无诊断能力」，不再以空结果暗示「无残留」。
- 验收：伪造 owner 探针不再抛 `AttributeError`，返回结构化状态；POSIX 文案与行为不变。

#### A3 · W8 Rust 路径契约

- 方案：`resolve_in_vault` / `resolve_for_create` / `parse_relative_parts` 显式拒绝 `has_root()`（Windows 上 `/etc/passwd` 为 true）、`Component::Prefix`（含盘符相对 `C:foo`）、UNC 与 `\\?\` 前缀。`canonicalize` 边界保持不动。
- 验收：上述四类输入全部拒绝；backlog 记录的既有失败用例（`resolve_rejects_parent_and_absolute` / `resolve_for_create_rejects_parent_and_absolute`）转绿；`cargo test -p trilobite-capability` 通过；macOS 语义不退化。

#### A4 · W10 版本校验换行契约

- 方案：`version.mjs` 比对前把两侧内容 CRLF→LF 归一（**仅校验侧**），生成仍写 LF。
- 不做：不批量改 `.gitattributes`（会改变全仓检出行为，影响面超出本项）。
- 验收：本机 CRLF 检出下 `pnpm version:check` 通过；手工改错任一版本号仍报漂移；`export`/`sync` 不产生额外改动。

### 批次 B — 恢复核心链路（预计 1 天）

#### B1 · W3 日程脚本平台契约 + 进程树

- 方案：
  1. `_command(path, lang)` 按平台给 Shell：Windows 用 `COMSPEC`（`cmd.exe /d /s /c <script>`），脚本扩展名 `.cmd`；POSIX 保持 `/bin/sh`。
  2. 启动时 Windows 加 `creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP`，并把子进程绑定到 `WindowsJob`（`KILL_ON_JOB_CLOSE`）。
  3. 超时/取消：先关 job 句柄回收整棵树，再补一次 `proc.kill()` 兜底；job 绑定失败要明确告警，**不得静默退化为只能杀单进程**。
- 复用：`tools/windows_job.py`，不新写 Win32 监督代码。
- 验收：Windows 上 shell 脚本成功 / 非零退出 / 中文输出可诊断；超时后派生孙进程全部退出（探针脚本 spawn 子进程后核对 PID 消失）；无控制台窗口闪现；Python 脚本路径不变；POSIX 回归通过。

#### B2 · W1 Windows 句柄级安全读取（最大件）

- 方案：在 `query_worker` 内新增平台适配层，Windows 走：
  1. 逐层用 `CreateFileW(FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS)` 打开，检查每层父目录不含 `FILE_ATTRIBUTE_REPARSE_POINT`（等价 NOFOLLOW）；
  2. `GetFinalPathNameByHandleW` 校验最终路径仍在可信根之下（大小写不敏感前缀比较）；
  3. 打开后 `GetFileInformationByHandle` 校验 `nNumberOfLinks == 1`，对齐 POSIX 拒绝硬链接；
  4. 目录枚举走 `FindFirstFileW/FindNextFileW`（或 `scandir` + 逐项最终路径校验），保留 `directory=True` 语义。
- 结构：Windows 无 `dir_fd`，不能直接返回 fd。改为返回内部 `ScopedFile`/`ScopedDir` 对象，`read_bytes()` / `entries()` 统一走该对象；**POSIX 分支完全不动**。
- 诚实边界：Windows 实现无法做到与 POSIX descriptor walk 完全相同强度（存在极窄 TOCTOU 窗口）。这一点必须同时写进代码注释与本文档，不得对外宣称「等价安全」。
- 语义修正：`.gitignore` 不可读时区分 `unsupported_on_platform` 与真正的 `gitignore_unreadable`，避免把平台限制伪装成内容问题。
- 验收：Windows 原生跑通 `list_dir` / `read_file` / `search_files`、PDF/DOCX/XLSX/PPTX 读取、语义命中核验；junction/symbolic link 指向根外被拒；硬链接被拒；`test_voice_read_tools.py` 不再对 Windows `skip`（POSIX 专属断言留在 POSIX 分支）；语音全量回归不退化。

### 批次 C — 桌面交互与资源（预计 1 天）

#### C1 · W5 CF_HDROP 文件粘贴

- 方案：`workspace_fs.rs` 增加 Windows 分支 —— `OpenClipboard` + `GetClipboardData(CF_HDROP)` + `DragQueryFileW` 读路径列表；`src-tauri/Cargo.toml` 增 `Win32_System_DataExchange`、`Win32_UI_Shell`。复用既有导入与路径校验，**不放宽可信根**。
- 验收：资源管理器复制→应用粘贴成功；文本剪贴板仍提示「无文件」；macOS 分支不变；`cargo check` / 定向测试通过。

#### C2 · W7 资源与硬件探测

- 方案：`process_usage` → `GetProcessTimes` + `K32GetProcessMemoryInfo`；内存 → `GlobalMemoryStatusEx`；可用磁盘 → `GetDiskFreeSpaceExW`。加速器探测无可靠来源时继续返回「未知」，**不编造显存数字**。
- 验收：状态栏 Windows 显示真实 CPU/RSS/内存/磁盘，数值与任务管理器同量级；探测失败返回 `None`，界面显示未知而不是 0。

### 批次 D — 需单独授权（工作量与风险最高）

#### D1 · W6 Windows 隔离评测器

- 前置：先做可行性探针（受限令牌 / AppContainer 能否运行 python + git、网络是否被拒、能否限制写 home），**探针不通过就不接入**。
- 硬约束：不动评测基线与晋升规则；不以「取消闸门」冒充适配；未接入前保持 `source_evaluation_sandbox_unavailable`（失败关闭即当前安全状态）。

#### D2 · W9 Tbrowser Windows

- `pick_files()` 接 Win32 文件对话框；`bundle.rs` 加平台分支（Windows 复制 exe + 资源，不 codesign）；构建脚本改跨平台入口。

#### D3 · 备份/恢复 Windows 入口

- 需用户先决定是否纳入范围（现有 Bash + iCloud + launchd 没有 Windows 等价物，替换方案要另行设计）。

---

## 四、验证矩阵与不变量

每批收尾必须给出**实际执行的命令与输出**，不接受「看起来绿了」：

- Python：`sidecar/.venv/Scripts/python.exe -m pytest <定向文件> -q`
- Rust：`cargo test -p trilobite-capability` / `cargo check`（`src-tauri` 改动后）
- 前端（如涉及）：`tsc` + `vite build`
- 版本：`pnpm version:check`

不变量（任何批次都不得破坏）：

1. 不删除、不绕过 POSIX 安全闸门；不放宽可信根与授权边界。
2. 不修改监督层：凭据边界、generation 指针与回退、评测基线与晋升规则。
3. 未拿到 Windows 原生证据前，不把对应 `feat` 的 `passes` 改为 `true`。
4. 维持 LaTeX / 视频 / Hook 的既有 `deferred` 状态。
5. 每个 W 项单独 commit（`fix: ...` + 引用 req 编号），不夹带既有的 CRLF 脏文件。

---

## 五、风险与依赖

| 风险 | 说明 | 处置 |
| --- | --- | --- |
| W1 安全强度不等价 | Windows 无 `dir_fd`，最强也只能做到「逐层 reparse 检查 + 最终路径校验」 | 文档与注释写明弱化点；拒绝宣称等价 |
| W3 job 绑定失败 | 极端情况下无法建 job | 明确告警 + 单进程兜底，不静默 |
| Cargo feature 增量 | 新增 windows-sys feature 触发重编 | 本机 cargo target 已隔离到数据根，构建时间可接受 |
| 既有脏文件 | 4 个脏文件经 diff 确认为 CRLF-only | 提交时逐文件确认，不夹带 |
| W8 与已通过的 `feat-win-path-boundaries` 关系 | 该项 `passes=true`，但其验收未覆盖「有根路径/盘符相对」语义 | 新建独立 feature 记录本缺口，不篡改历史通过项 |

---

## 六、待确认的 features 登记（用户确认后写入 `features.json`）

全部初始 `passes=false`：

| 建议 id | 对应 | 依赖 |
| --- | --- | --- |
| `feat-win-voice-file-read` | W1 | — |
| `feat-win-voice-local-engine` | W2 | — |
| `feat-win-schedule-script` | W3 | `feat-win-shell-runtime` |
| `feat-win-tui-reclaim` | W4 | — |
| `feat-win-clipboard-files` | W5 | — |
| `feat-win-source-eval-sandbox` | W6 | `feat-win-vault-path-contract` |
| `feat-win-resource-telemetry` | W7 | — |
| `feat-win-vault-path-contract` | W8 | — |
| `feat-win-tbrowser-files` | W9 | — |
| `feat-win-version-eol` | W10 | — |

## 七、本轮未做的事

- 没有修改任何产品运行代码，没有改 `features.json` / `current-sprint.md`（按 Harness 协议，需用户确认功能列表后再写入）。
- 没有执行完整 Python/Rust/前端回归；批次 A 会以定向测试作为第一道真实证据。
- 未验证真实麦克风、相机、桌面窗口与干净机器安装——这些不因本计划而视为已通过。
