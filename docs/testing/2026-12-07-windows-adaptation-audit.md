# Windows 功能适配审查（2026-12-07）

阶段：VERIFY。审查基线：`86db0482`，版本 `0.4.143`，含当前工作区内容。

本次审查覆盖 Tauri/Rust、Python sidecar、前端入口、浏览器实验宿主、构建/维护脚本和已有验收记录。没有修改产品运行逻辑，没有变更 features 状态，也没有把历史通过记录当作当前完整验收。未执行联网安装、真实麦克风/相机采集、桌面截图或外部业务操作。

## 结论

项目已有相当一部分 Windows 适配：通用 Shell、worker UTF-8、CRLF/BOM 文件编辑、Python 路径边界、搜索/下载、实际系统上下文、文件链接等已实现。之后在 macOS 上增加的语音文件工具、离线语音安装、日程脚本、系统剪贴板、自我改进评测等仍存在平台缺口。

`features.json` 的 14 个 `feat-win-*` 中，9 个 true、5 个 false；另有 `feat-runtime-node-windows=false`。这些是既有功能状态，不能代表所有后续新增功能都通过 Windows 验收。

## 一、确认的功能缺口

### 1. 语音机器人本地文件和 Office/PDF 读取（建议第一批）

- `sidecar/tlb_agent/voice/query_worker.py:41` 的 `open_scoped()` 明确要求 POSIX 与 `O_NOFOLLOW`；Windows 直接返回 `file_queries_unsupported_on_this_platform`。
- Windows 原生调用 `file_query()` 已复现：`list_dir`、`read_file` 返回上述错误；`search_files` 在读取 `.gitignore` 时将平台拒绝包装为 `gitignore_unreadable`，容易误导诊断。
- `voice/context_queries.py:14,33` 的 PDF、Word、Excel、PPTX 读取共用 `read_bytes()`，因此同样受阻；这不是文档解析库本身不支持 Windows。
- `context_queries.py:216` 的工作区语义搜索逐条用 `open_scoped()` 核验命中，平台拒绝会被跳过，存在有索引却返回空命中的问题。主智能体历史文件的部分回读也使用同一读取器；不能据此断言语音自有历史查询全部不可用。
- `sidecar/tests/test_voice_read_tools.py:36` 的真实文件工具测试在 Windows 明确 skip，绿色回归不能证明此链路可用。
- 范围：上述语音专用查询链路；主 Agent 的通用文件工具属于另一条已做 Windows 适配的路径。
- 适配方向：实现 Windows 句柄级安全读取及目录枚举，保留链接/重解析点与可信根边界，不直接删掉 POSIX 安全闸门。

### 2. 本地离线语音的一键安装/默认发现（建议第一批）

- `sidecar/tlb_agent/voice/service.py:104` 默认解释器始终为 `voice-engine/venv/bin/python`。
- Windows `python -m venv` 的解释器应位于 `venv/Scripts/python.exe`。安装器创建 venv 后仍检查旧路径，默认流程会判定环境创建失败；即使环境已存在，状态检测也会找错位置。
- 原生属性探针确认 Windows 仍计算 `venv\bin\python`。本次没有安装引擎/下载模型。
- 可手工配置 `engine_python` 绕过默认发现，因此问题不等于所有语音或云端 ASR/TTS 均不可用。
- 适配方向：集中处理平台解释器布局，再验证安装、重启恢复、本地识别与合成。

### 3. 日程的 Shell 脚本执行和子进程超时清理（建议第一批）

- `sidecar/tlb_agent/core/agent_schedule/script_runner.py:42` 把 Shell 固定成 `/bin/sh`，扩展名固定 `.sh`；原生探针确认该程序路径不存在。
- `script_runner.py:70,112` 未复用已有 Windows Shell/Job 监督链路，`start_new_session=True` 不提供 Windows 进程组隔离。
- Windows 不存在 `os.killpg`，超时处理退化为只杀 `proc`；其派生进程未获得本执行器的进程树回收保证。DummyProcess 探针确认进入这一分支，没有启动或终止真实业务进程。
- 此问题针对 `action_kind=script` 中 Shell 路径及脚本树清理；不代表日程创建、存储、提醒或 prompt 执行全部失效。Python 脚本本体可以通过 `sys.executable` 启动。
- 适配方向：明确 Windows 脚本语言契约，复用共享进程监督、取消/超时、输出编码和隐藏窗口实现。

### 4. 从资源管理器复制文件后粘贴到工作区

- `src-tauri/src/commands/workspace_fs.rs:602` 仅实现 AppKit 文件剪贴板；非 macOS 分支直接返回空数组。
- `paste_workspace_entries_from_clipboard()` 随后在 `workspace_fs.rs:306` 返回 `clipboard has no files`。前端支持 Ctrl，瓶颈在宿主读不到系统文件列表。
- 影响 Windows 资源管理器到应用的文件粘贴；应用文件树内部的复制/剪切不是同一通道。
- 适配方向：实现 Windows `CF_HDROP` 文件列表读取与现有导入/路径校验衔接。

### 5. 受监督的源码候选隔离评测

- `src-tauri/src/companion_source_variants.rs:222` 依赖 `/usr/bin/sandbox-exec`，非 macOS 明确返回 `source_evaluation_sandbox_unavailable`。
- `src-tauri/src/companion_policy.rs:477` 同时把该候选准备能力标成不可用。
- Windows 上这条源码候选评测/后续晋升链路未接通；不能扩大成所有提示词/技能演进或用户直接开发都不可用。
- 适配方向：补 Windows 隔离评测实现与相应基线，保留监督边界，不能通过取消闸门宣称完成。

### 6. 状态栏资源监测与本地模型硬件建议

- `src-tauri/src/status_telemetry.rs:178` 的 Windows `process_usage()` 直接返回 `None`，Host/sidecar CPU 和 RSS 数据缺失。
- `src-tauri/src/runtime_hardware.rs:228,250` 的非 Unix 内存/可用磁盘探测返回空；非 macOS 加速器只提供未知 Vulkan 占位，没有可靠 CUDA/显存探测。
- 影响资源展示和模型适配建议；不等于 llama.cpp 推理引擎没有 Windows 构建，也不等于 GPU 推理必然不可用。
- 适配方向：Windows 进程、内存、磁盘 API；加速器探测与实际运行时能力分开验证。

### 7. TUI 残留 sidecar 的强制回收分支

- `sidecar/tlb_agent/tui/launcher.py:601` 无保护地访问 `signal.SIGKILL`，Windows 没有此常量。
- 原生安全探针以伪造 owner 记录、存活检查和信号发送器复现 `AttributeError: module 'signal' has no attribute 'SIGKILL'`；没有向任何真实 PID 发信号。
- 仅在首次 SIGTERM 后仍被判定存活、进入升级清理时触发，不能说每次 TUI 启动都会失败。
- `launcher.py:717` 的残留诊断使用 `pgrep`，Windows 缺命令时返回空，不能当作无残留证据；独立启动的进程隔离也仍需原生验证。
- `scripts/tlb-tui` 是 Unix shell 启动器；可用 `python -m tlb_agent.tui.launcher` 进入 Python 入口，仍需修复上述生命周期缺口。
- 旧验证文档关于 Windows 会退化为 SIGTERM 的描述与当前源码不一致，以本轮原生复现为准。

### 8. Rust 工作区路径解析的跨平台语义不一致

- `crates/trilobite-capability/src/workspace.rs:27,139` 使用 `Path::is_absolute()` 后拆分并忽略开头空组件。
- Windows 对 `/etc/passwd` 的 `has_root=true`、`is_absolute=false`。本轮提取原 `resolve_in_vault`、`parse_relative_parts`、`resolve_for_create` 函数，用原生 rustc 编译运行，确认两个解析器都可将它解释为 vault 内的 `etc/passwd`，而不是拒绝。
- 使用临时 vault，未读取系统密码文件或产品数据。此证据说明路径契约不一致/可能选错文件，不证明能够逃出 vault；canonicalize 边界仍存在。
- 适配方向：统一有根路径、盘符相对路径和绝对路径的拒绝契约，补 Windows 根路径及重解析点回归。

### 9. 版本校验会把 Windows CRLF 检出误报为版本漂移

- `scripts/version.mjs:69` 的生成模板为 LF，`:138` 对生成 TypeScript 整段按字节比较。
- 本机 `git ls-files --eol` 显示 `i/lf w/crlf`；`pnpm version:check` 初次执行失败，尽管版本常量均为 `0.4.143`。
- 原生比对确认原文不等、仅将 CRLF 规范为 LF 后与模板完全一致。属于开发校验的平台问题，不是版本号真的不同。
- 本轮收尾通过官方 `pnpm version:sync` 重新生成并复检，不手改派生位置、不递增版本；这只修复当前检出，未根治以后 CRLF 检出的误报。
- 后续方向：选择生成文件固定 LF 或校验时规范换行，并保持真实内容漂移仍可检出。

## 二、部分适配，不能宣称完整可用

| 功能 | 当前代码事实与缺口 |
| --- | --- |
| Tbrowser/CEF 可见浏览器 | 已有 `experiments/cef-browser/src/win.rs`、Windows main 分支和 `src-tauri/src/cef_helper.rs` 的 exe/DLL 查找与启动支持，旧文档“完全未实现”已过时。但 `win.rs:109` 的 `pick_files()` 恒为 None，网页文件选择/上传/相关保存对话框会被当成取消；`src/bundle.rs:103` 在非 macOS 直接 panic，`scripts/tbrowser-build.sh` 仍依赖 .app/codesign/rsync。Windows 完整构建、分发与原生交互证据不足。 |
| 旧内置浏览器与系统 Chrome 路径 | `src-tauri/src/browser_workspace.rs:171` 的旧 WK 原型明确拒绝 Windows，CEF 缺失时 Windows 无此回退。`sidecar/.../visible_browser.py:56` 的 CDP 自动发现只覆盖 Mac 应用路径及 Linux 命令，没有 Windows Chrome 标准安装位置；默认 Windows 走另一条 Playwright 路径，不能说所有浏览器工具不可用。 |
| Windows 摄像头/截图 | 已有 Pillow 截图和 DirectShow 名称枚举实现；Host `host_api.rs:490` 的避让只控制 main，不覆盖伙伴/浏览器/结果窗口，也没保存各窗口原可见状态。多屏不同 DPI、真实设备/权限/占用、原生窗口避让仍未完成组合验收；`feat-win-device-tools=false`。 |
| 受管 Node 与 UI 自构建 | catalog 已有 windows-x64 Node，generation 模块有 junction 回退；`feat-runtime-node-windows=false`，无系统 Node、pnpm 链接打包/解包保真与干净机器构建仍待验收，不能归为完全没有 Windows 分支。 |
| source-runtime 源码快照包 | `scripts/package_source_runtime.py:160` 默认主机名无 .exe，打包输出也固定 tlb-tauri/start.sh；`src-tauri/src/runtime_mode.rs:165` Windows venv 复制明确未支持。这是源码快照/受管源码启动缺口；`scripts/build-local-release.py:45` 已有独立 Windows NSIS 路径，不能据此否定所有 Windows 安装包。 |
| 动态 HTML/白板/语音展示 | presentation builder 已有 win-x64/win-arm64 Node 和 Windows Job 分支。现有文档仍留 Windows WebView2、工具链下载/取消、重启离线、原生语音和导出组合待验，不应仅因在 Mac 验过就标记 Windows 可用；外站原生 fallback 还依赖上述浏览器入口。 |

## 三、遗留/开发维护功能

- **TikZ/LaTeX**：`tools/tikz.py:91` 查找 `gs`，未发现 Windows 常用 `gswin64c/gswin32c`；`tools/latex_export.py:564` 示例固定 `PingFang SC`，缺跨平台中文字体选择。TeX/转换器安装发现与中文输出尚未完成 Windows 验收。既有用户决定为 deferred，不在本轮恢复实施。
- **视频生成**：`tools/video_generation.py:881` 使用 `file://{preview_path}`，未用 `Path.as_uri()`，Windows 盘符、反斜杠和特殊字符兼容不完整；ffmpeg 执行链路也未完成平台收口。既有状态 deferred。
- **Harness 开发 Hook**：`.codex/hooks.json` 与 `.harness/hooks/*.sh` 依赖 Bash、POSIX shell 语法、grep/python3；原生 PowerShell 无直接等价入口。它们属于开发生命周期工具，不是产品 Agent 全部能力。既有用户约束要求共享 Hook 保持原样；本轮未改，独立平台入口另议。
- **备份/恢复/定时备份**：`scripts/trilobite-backup.sh`、`trilobite-restore.sh` 是 Bash，备份默认同步 iCloud 路径，定时配置 `com.trilobite.backup.plist` 使用 launchd 和 Mac 用户绝对路径。没有对应 Windows 原生备份入口与任务计划配置。
- **快捷键提示**：主要实际监听已有 Ctrl/Meta 双分支，但多语言 `document_copy_hint`、`commit.hint`、`shortcuts` 仍显示 ⌘。属于提示未平台化，不应误报为所有 Ctrl 快捷键失效。

## 四、已有适配及验收边界

- 已实现：通用 shell/runtime、worker 通信、CRLF/BOM 文件编辑、Python 可信路径与 Windows 脚本搜索、下载 CLI、真实环境上下文、Windows 文件链接。
- 伙伴窗口透明与去菜单栏已有 Windows 用户实机证据（`docs/testing/2026-11-12-companion-windows-transparent.md`）；鼠标跟随有 Windows 实现，混合 DPI 与重启后真实效果不能仅凭旧记录宣布通过。
- 当前工作区 keyring 配置包含 `windows-native`，不列为缺 Windows 凭据后端；未操作真实凭据，亦未认证干净安装后的凭据全链路。
- `.github/workflows/agent-tools.yml` 已有 Windows/macOS Python/UI 矩阵，但不构建 Rust/Tauri/CEF，也未覆盖新增语音文件/本地语音/日程脚本链路。此次未查远端 CI 执行状态，不声称 CI 未运行或已通过。
- `feat-win-tools-ci` 仍 false，真实应用读改跑停与干净机器安装验收不能由单元测试替代。

## 五、本轮验证

1. Windows Python 3.11.15 原生临时目录探针：语音 list/read/search、默认本地语音解释器、日程 Shell argv 与超时清理分支。结果见第一节；未联网、未使用产品数据根。
2. TUI 伪造记录探针：仅替换 owner/存活/信号接口，原生触发缺失 SIGKILL 的 AttributeError；没有终止真实进程。
3. Rust 原函数提取探针：只编译路径解析相关三个原函数，复现有根路径被当成工作区相对路径；不是完整 Cargo 回归。
4. 定向 pytest：

   ```text
   sidecar/.venv/Scripts/python.exe -m pytest
     sidecar/tests/test_windows_path_boundaries.py
     sidecar/tests/test_windows_device_capture.py
     sidecar/tests/test_runtime_context.py
     sidecar/tests/test_voice_read_tools.py::test_real_file_workers_page_read_hash_and_search_names_or_contents
     -q -rs -p no:cacheprovider --basetemp <全新系统临时目录> --tb=short
   ```

   **14 passed / 2 failed / 1 skipped**。两项失败分别是当前受限宿主无法创建 junction、当前沙箱浏览器缓存没有 Playwright 要求的 Chromium headless shell 1228；不能把它们单独算作产品平台代码回归。skip 是语音真实文件 worker 明确仅支持 POSIX，属适配缺口证据。初次指定仓库不存在的 `.tmp` 父目录导致 fixture 初始化错误，已改用全新系统临时目录重跑，上述数字来自重跑。

5. 初次 `pnpm version:check` 因生成文件 CRLF 误报失败；换行归一对比定位原因，随后 `pnpm version:sync` 仅重新生成版本 TypeScript，`pnpm version:check` 通过，版本保持 `0.4.143`，无版本递增或语义变更。

未执行完整 Python/Rust/前端回归或完整 Tauri 构建；未启动用户应用、重启 sidecar、下载依赖、触发相机/麦克风、采集屏幕、操作系统剪贴板或评估真实候选代码。明确的平台短路以源码/小探针认定，原生 UI 与设备体验继续 pending。

## 六、建议实施次序（proposed，未启动修复）

1. **第一批：恢复核心语音/持续执行**——Windows 安全文件与文档查询、本地语音解释器发现、日程脚本平台契约与进程树清理。
2. **第二批：恢复日常桌面交互**——系统文件粘贴、Tbrowser 文件选择与 Windows 打包/安装定位、截图多窗口避让和混合 DPI。
3. **第三批：补持续性和自我改进**——TUI 回收、Rust 路径契约、Windows 隔离评测器、受管源码/Node 干净环境验收、硬件/资源监测。
4. **开发与遗留项**——版本校验换行契约、备份恢复入口、平台化提示；Hook/LaTeX/视频遵循既有延期约束，另行选择范围。

每批以实际 Tauri + sidecar 链路和失败/取消/重启场景验收，再变更对应 features；不能以删除安全检查、静默回退或模拟设备测试代替 Windows 适配。
