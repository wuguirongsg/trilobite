# Windows 智能体工具兼容性审计

日期：2026-09-29。阶段：VERIFY。范围：当前主/伙伴 ReAct 共用的工具目录、Python 工具实现、Rust 文件与进程边界、运行时依赖、相关前端文件路由和开发 Hook。

本次产出是审计与改造建议，没有修改工具实现、当前 Sprint 或 features.json。下文的 implemented 指已有代码；experimental 指有限探针/测试证据；planned 指建议改造，尚未实施。已有 Windows 分支不等于完整实机验收通过。

## 1. 结论与工具清单

当前 Windows 迁移已有基础：原生命令可以启动；Playwright 离线抓取可运行；Host 已实现 Windows Job Object、隐藏 sidecar 控制台和 Windows Python 路径；文件写入也经过 Rust Host。主要缺口是 Unix 进程清理、Shell 语义/授权、文本与子进程编码、路径判定，以及少数设备/媒体工具和受管构建链。

| 优先级 | 工具/能力 | 当前问题 | 证据级别 | 建议 |
|---|---|---|---|---|
| P0 | shell_exec | 超时/取消清理直接使用 Unix 进程组 API；GBK 输出被固定 UTF-8 解码损坏 | API 调用与原生输出探针已复现 | 按 OS 清理本次命令进程树，明确 Shell，按输出契约解码 |
| P0 | shell_exec_global / shell_policy | Windows 只读命令不被识别；复合命令可能错误免授权；同步执行缺少统一取消清理 | 判定函数与原生 cmd 探针已复现；生命周期缺口为源码证据 | 按真实 Shell 保守判定，复用执行/取消机制 |
| P0 | start_python_job / start_*_job | 内部 UTF-8 JSON 与 worker 默认 cp936 标准流不一致，中文代码失败或中文输出乱码 | 真实后台 worker 及 UTF-8 对照已复现 | 固定 worker stdin/stdout/stderr 的 UTF-8 契约 |
| P0 | edit_file / write_file | CRLF 文件无法匹配 LF 多行片段；插入 LF 可产生混合换行 | 真实工具函数、模拟文件 I/O 与纯函数探针已复现 | 保留原始 hash，匹配/写回显式处理换行与编码 |
| P1 | list_dir / read_file / write_file / trusted_roots / legacy filesystem / science | 字符串前缀判断大小写敏感，部分没有组件边界；Windows 路径边界覆盖不足 | 大小写误判已复现，其余为源码/待验证 | 统一真实路径和组件包含判定，覆盖 UNC/junction/盘符 |
| P1 | search_files / read_text | 忽略 ps1/bat/cmd/psm1/psd1；UTF-16/GBK 文本拒绝或替换乱码 | 扩展名和 UTF-16 探针已复现 | 补 Windows 文本类型和可解释的编码探测 |
| P1 | wget_download / curl_fetch | 本机没有 wget；POSIX shlex 会破坏未加引号的 Windows 路径；默认文本解码依赖 cp936 | 本机依赖探测、参数解析探针和源码 | 下载优先使用现有 HTTP 库；curl 用真实可执行路径和结构化参数 |
| P1 | capture_camera / inspect_camera | Windows FFmpeg 后备路径把数字序号当 DirectShow 设备名 | 源码 + FFmpeg 官方契约；未拍摄真实设备 | 枚举设备名后映射序号，或使用可用 OpenCV 后端 |
| P1 | render_tikz / LaTeX 导出 | Ghostscript 只查找 gs；导出模板固定 Mac 字体；本机未安装 TeX/转换器 | 源码 + 官方命名；未实际编译 | 平台可执行名和字体探测，明确缺失依赖 |
| P1 | generate_video_script 的 MP4 渲染 | 手拼 file://Windows路径；FFmpeg 文本解码和生命周期不统一 | 源码；完整 MP4 尚未验证 | Path.as_uri()、中文/空格路径回归、统一进程封装 |
| P1 | UI 自进化/受管 Node 工具链 | 有 Windows catalog 和 junction 代码，但 pnpm 链接归档、还原与完整构建未收口 | implemented 分支 + 权威功能状态仍 false | Windows 原生 runner 验证受管 Node/依赖层/构建/回退 |
| P2 | 浏览器 UA / 文件链接 / 模型环境提示 / Harness Hook | UA 固定 Mac；盘符链接被当 URL scheme；模型缺少 OS/Shell 上下文；Hook 使用 Bash/POSIX 命令 | 离线浏览器已通过；其余源码/待验证 | 修正环境描述与路由，明确 Hook 的 Windows 执行环境 |

## 2. 命令执行：可启动，但清理与语义需要改造

### shell_exec

定位：`sidecar/tlb_agent/tools/advanced.py:69-87, 116-134`。

- `asyncio.create_subprocess_shell()` 默认使用本机 Shell。本机原生运行 `echo audit_ok` 得到 `audit_ok`。`start_new_session=True` 没有使整个工具在 Windows 上必然无法启动，不能把这个参数单独判成启动失败根因。
- 清理函数调用 `os.getpgid()`、`os.killpg()` 和 `signal.SIGKILL`；没有 Windows 分支。直接调用清理入口得到 `AttributeError: module 'os' has no attribute 'getpgid'`。超时/取消路径共用这个入口，因此会在清理时出错，不能保证命令树已终止。[Python os 文档](https://docs.python.org/3.11/library/os.html#os.killpg)
- 输出固定 `.decode('utf-8', errors='replace')`。向子进程 stdout 写入 GBK 的“中文”，工具返回四个替换字符。
- 工具只返回文本，没有退出码。命令失败但无输出时可能返回“无输出”；这是跨平台已有缺口，Windows Shell/依赖错误更容易触发它。

建议在小型进程封装中共享启动、退出码、解码、输出上限、超时和取消逻辑：Unix 保留进程组；Windows 为每次可取消命令建立可终止的 Job Object，或使用受监督的进程树清理方案。只杀本次命令及其子进程。Host 的 sidecar Job Object 已存在，负责整个 sidecar 的生命周期，不能代替单次工具取消，也不能通过杀整个 sidecar 来实现停止一条命令。

### shell_exec_global 与 Shell 授权

定位：`advanced.py:257-292`、`core/shell_policy.py:20-140`、`agents/research_agent.py:684-690`。

本机 `COMSPEC=C:\Windows\System32\cmd.exe`。向工具传 `Get-Location` 返回 cmd 的“不是内部或外部命令”，不会自动进入 PowerShell。[Python subprocess 文档](https://docs.python.org/3.11/library/subprocess.html)

需要明确 Windows 默认 Shell，并将真实名称/版本告诉模型。若选择 PowerShell，必须区分 Windows PowerShell 5.1 与 PowerShell 7 的语法；不能假设 pwsh 总已安装，更不能依赖本机 Codex 附带的 pwsh 路径。Mac 继续使用明确的 POSIX Shell。保留 shell 字符串能力，不把管道、循环、重定向全部裁掉，也不靠字符串替换自动翻译任意 Shell 命令。

目前策略中 `Get-Content`、`dir`、`type`、`git.exe status` 都不能识别为只读，`pnpm.cmd test` 不能识别为脚本。这会导致 Windows 操作频繁要求授权。

更严重的是以下字符串在判定函数中返回 `readonly=True`：

```text
echo ok & del audit-never-executed.txt
echo ok & powershell -Command Remove-Item audit-never-executed.txt
```

这里只执行了分类函数，从未执行这两条命令。根因是只检查第一个 token 和有限的 Unix 写关键词，忽略 cmd 的复合执行和 Windows 写入命令。即使首个命令只读，整体也未必只读；不能仅扩充 Get-Content/dir 白名单。

建议：首先让未知、复合执行、Shell 包装器、命令替换和脚本块走保守授权；对明确的单条命令再按当前 Shell、大小写和 exe/cmd 后缀做有限识别。现有授权/审计继续保留。该边界的修正属于基础版维护，不能交给自我进化的 Agent 修改监督授权规则。

global 工具目前用同步 `subprocess.run(shell=True, timeout=60, text=True)`，没有复用本地工具的进程树清理、取消与输出限制；这些也是跨平台共同问题。应一起收敛到同一内部执行机制，而不是只给本地 shell 添加 Windows 分支。

## 3. Python 后台任务与求解器：内部编码是实际故障

定位：`tools/async_exec.py:73-109`、`tools/sandbox_worker.py:22-28, 69`、`solver_worker_client.py:59-80`、`src-tauri/src/sidecar.rs:491-543`。

Windows 的隐藏进程标记和 `sys.executable -m ...` 已实现。故障发生在通信：父端将 `ensure_ascii=False` 的 JSON 编为 UTF-8，worker 使用未指定编码的 `sys.stdin.read()` / `print()`；本机默认 cp936。Rust sidecar 启动代码没有固定 `PYTHONIOENCODING` / `PYTHONUTF8`。

真实 `_supervise()` 探针：

| 输入/环境 | 结果 |
|---|---|
| `print('hello')` | completed，输出 hello |
| 代码直接包含中文 | failed，错误含 `surrogates not allowed` |
| 用 ASCII `\u4e2d\u6587` 转义表示中文 | completed，但输出四个替换字符 |
| worker 环境临时固定 `PYTHONIOENCODING=utf-8`，直接中文 | completed，输出正确中文 |

对照仅修改探针子进程环境，没有更改产品环境。适配时应固定内部 worker 协议为 UTF-8，并让同步/异步父端遵守相同契约。用户的任意外部命令则需要单独识别编码，不能假设所有 Windows CLI 都输出 UTF-8。

`kill_job()` / worker 硬超时使用 `proc.kill()`，已有相关 Windows 测试通过。若未来 worker 允许再创建子进程，需扩展到进程树；本次没有将其判成所有 worker 终止功能不可用。

Z3、OR-Tools、OpenSpiel 的工具逻辑没有必须迁到另一语言的证据。需要验证锁定包在目标 Python/架构上的 wheel 和 DLL。本机未安装这些可选求解器；不能把“未安装”当成“不支持 Windows”。项目锁定的 OpenSpiel 2.0.1 已提供 CPython 3.11 的 Windows x64 wheel，完整安装/求解仍待验证。[PyPI 发行文件](https://pypi.org/project/open-spiel/2.0.1/)

## 4. 文件编辑、读取和搜索

### 换行与编码

定位：`files.py:267-269, 450-485`、`notes.py:186-204`、`documents.py:131-137`。

`read_file` 和 `edit_file` 使用原始字节解码，原 CRLF 不会被统一为 LF；替换执行 `body.count(old_str)` / `body.replace(...)`。

探针以模拟文件 I/O 调用真实工具函数：CRLF 文件 `alpha\r\nbeta\r\n` 能被读取；模型式 LF 片段 `alpha\nbeta` 编辑返回 `old_str not found`。单行替换加入 `one\ntwo` 后得到 `one\ntwo\r\nbeta\r\n`，形成混合换行。

建议：保持原始字节的 `content_hash`；建立用于匹配的换行映射，写回时保留目标文件原有换行。支持 UTF-8 BOM，按 BOM 识别 UTF-16；对 GBK/未知编码给出明确结果和转换边界。不要无提示把整份文件改成另一种编码或统一仓库换行。`expected_hash` 继续用于避免覆盖较新内容。

目前 `read_file` 拒绝 UTF-16；`read_text` 的 UTF-8 `errors='replace'` 可能悄悄损坏内容；`search_files` 严格 UTF-8 读取失败后直接跳过文件。Windows PowerShell 生成的文本尤其需要覆盖这些场景。

### 路径与文件系统

定位：`files.py:46-83`、`trusted_roots.py:62-76, 176-193`、`advanced.py:43-48, 347-351`、`science.py:31-42`、`crates/trilobite-capability/src/workspace.rs:23-60, 87-108, 162-212`。

真实 Windows Path 语义认为 `E:/code/trilobite` 与 `e:/CODE/trilobite` 相等；但 `_within(E:/code/trilobite/new.txt, e:/CODE/trilobite)` 为 false。读写路由、可信根判定因此可能误拒绝或走错路径。

部分 legacy filesystem、科学工具和下载目标使用裸字符串前缀，没有目录分隔边界。同名前缀兄弟目录问题是跨平台已有缺口；junction/符号链接解析后会放大它。不能用简单的全局小写转换替代真实路径边界。

建议复用组件级路径包含判定，并统一 Python 与 Rust 边界。验收覆盖盘符大小写、正反斜杠、中文/空格、不同盘、盘符相对路径 `C:foo`、UNC、长路径、junction、同名前缀兄弟目录；拒绝 ADS/设备路径等不在文本文件契约内的对象。Rust 已有路径组件与 canonicalize 检查，保留这个入口，不另建直接写盘旁路。

Windows 的占用文件、只读属性和防病毒暂时锁文件需返回可解释错误；如增加重试，只对明确的暂时共享冲突做有限重试，不能绕过 stale_revision。Host 文件写入是 `fs::write()`，并非已实现原子替换；原子性属于共同完善项，不把它描述成 Windows 独有故障。

### 搜索范围

定位：`files.py:26-33, 176-193, 349-360`。

`ps1/bat/cmd/psm1/psd1` 的 `_is_text_name()` 全为 false，指定 glob 也不会绕过这个前置过滤。需要把 Windows 脚本加入文本类型并复核 Rust/编辑器相关分类。

本机还缺少 pyproject 已声明的 pathspec。`_gitignore_spec()` 在 ImportError 后返回 None，所以搜索会忽略 `.gitignore` 规则。此项属于依赖安装/健康诊断，不是 Windows 路径算法故障。

`read_pdf/read_word/read_excel/read_pptx` 使用跨平台 Python 解析库，没有调用 Mac Office 或 AppleScript。本次没有发现需要专门重写这些解析器的证据；共享路径、编码、权限和依赖诊断仍需统一。

## 5. 下载、浏览器、设备和媒体

### 下载

定位：`advanced.py:295-371`。

本机 `curl.exe` 可发现、wget 不可发现。wget_download 当前硬依赖外部 wget；建议复用已有 httpx 实现有界下载，保留授权、目标根和超时，不要求用户另装 Unix 工具。

curl_fetch 用 argv 启动，所以本机不会把 curl 误当 PowerShell 的 Invoke-WebRequest 别名。仍需解析真实 curl 可执行路径、说明其 extra_args 契约并处理输出编码。`shlex.split(r'-o C:\temp\output.txt')` 得到 `C:tempoutput.txt`；正确加引号的同一路径未损坏。POSIX shlex 不适合作为未经约定的 Windows Shell 参数解析器。[Python shlex 文档](https://docs.python.org/3.11/library/shlex.html)

### 浏览器

定位：`browser.py:10-61`、`crawler.py:186-219`、`scripts/build-chromium-runtime.py`、`src-tauri/src/sidecar.rs:546-549`。

调用真实 playwright_browse 打开 `data:text/html,<body>trilobite-windows-audit</body>`，返回预期正文。浏览器基础实现可运行，不能列为整体不兼容。安装包/源码两条启动链仍需分别验证 Chromium 版本、缓存路径和 DLL，尤其 Scrapling/Patchright 的 stealth 回退不能只据 Playwright 成功就确认。

两个分支的 UA 固定 Macintosh。不是 Windows 无法启动的根因，但会使网站看到的系统描述与实际环境不一致；可采用浏览器默认 UA 或一致的环境配置。

### 截图与摄像头

定位：`device_capture.py:22-51, 83-96, 140-162, 270-299`、`host_api.rs` 的 set_window_visibility。

- 截图已实现 `ImageGrab.grab(all_screens=True)`，Host 窗口隐藏也使用跨平台 Tauri API。无需把 Windows 截图重新从零实现。
- 主窗口避让只操作 main，伙伴窗口仍可能进入截图；这是已有多窗口语义缺口，不是 Windows 专属问题。验证多显示器、负坐标、混合 DPI、桌面锁定/远程会话、权限拒绝与恢复。
- 摄像头优先 cv2，但本机未安装 OpenCV；FFmpeg 后备代码传 `-f dshow -i video=0`。DirectShow 的 video= 后是设备名/替代名，数字 0 不代表通用第零台摄像头。[FFmpeg 设备文档](https://www.ffmpeg.org/ffmpeg-devices.html#dshow)
- 应先枚举设备名并建立序号映射，或显式使用可用 OpenCV 的 Windows 后端。保留现有设备授权。本次没有获取真实屏幕或摄像头画面。

### TikZ / LaTeX / 视频

定位：`tikz.py:63-98`、`latex_export.py:537-564, 897-912`、`video_generation.py:841-843, 881, 1004`。

TikZ 已使用 `ctex fontset=fandol`，中文字体处理有跨平台基础；但 PNG 分支只 `which('gs')`，Windows 通常是 `gswin64c.exe` / `gswin32c.exe`。[Ghostscript 官方说明](https://ghostscript.com/faq/)

LaTeX 导出是关联 HTTP 功能，未出现在本次 Agent 注册工具目录中，但与媒体链共享编译器。其导言区提示和 fallback 固定 PingFang SC/Songti SC；Windows 环境可能安装编译器后仍因字体缺失失败。需要统一可用 CJK 字体或随 TeX 分发的字体策略，并区分编译器、宏包、SVG/PNG 转换器缺失。本机没有 TeX/这些转换器，未进行实际编译。

MP4 渲染手工拼 `file://{preview_path}`，Windows 盘符、反斜杠、空格和 # 等需要改用 `Path.resolve().as_uri()`。FFmpeg 还使用默认 text=True、无统一超时/取消封装；补 Windows 安装提示和中文路径渲染验收。完整视频未生成，不能把静态审查写成成功实测。

科学分析的中文字体候选已经包含 Microsoft YaHei/SimHei 等，不需要仅因 Mac 开发背景重写字体模块。重点是组件安装、DLL 加载、工作区路径与后端输出。python_repl 的 Thread.join 超时后不杀线程是共同缺口；Windows 适配不能掩盖这个限制，可复用已有子进程方案另行完善。

## 6. 自进化构建链、模型提示与开发 Hook

受管 Node 定位：`scripts/node-runtime-catalog.json`、`scripts/build_ui_toolchain.py:80-112`、`crates/trilobite-runtime/src/generation.rs:214-238`、`src-tauri/src/runtime_install.rs:280-314`。

Windows node.exe 的 artifact/catalog、zip 解压和 node_modules junction 分支已实现。features.json 的 `feat-runtime-node-windows` 仍为 false：必须验证无系统 Node 时下载/校验/解压 → pnpm 依赖层 → UI build → 失败回退。工具链复制保留内部 symlink，但 ZIP 归档/还原与 Windows pnpm junction 布局需要实机证据；不能仅因有 mklink /J 就声称整条自进化链支持 Windows。基础包的 Rust 监督层修正属于官方升级，不能交给变体自行修改。

模型提示定位：`agents/research_agent.py:440-466`。当前自身运行上下文包含 mode/source/data/generation，没有明确 OS、Shell、Python 路径和实际可用 CLI。建议注入精简的、可缓存的真实环境事实，防止模型继续生成 export、Unix 路径或错误的 PowerShell/cmd 语法；不要暴露完整环境变量或凭据。

前端定位：`ui/src/lib/fileLinkRouting.ts:23-74`。已有反斜杠规范化，但 `C:\...` 会匹配 URL scheme 规则，isLikelyWorkspaceFileHref 可拒绝它；file:///C:/... 会被整理成 C:/... 而非工作区相对路径。需区分 URL、Windows 绝对路径和 workspace 相对路径，用已授权的根路由，不能只去掉盘符。

开发 Hook 定位：`.codex/hooks.json`、`.harness/hooks/*.sh`。命令使用 `$(git ...)`、环境变量前缀、bash/python3/grep 等；Windows PowerShell/cmd 无法直接解释整段。此项属于仓库开发工具，不是 Trilobite 注册工具。可以提供跨平台 Python 入口或明确受控 Git Bash 环境；同时适配 Bash matcher 与 Windows 命令事件，保留 AGENTS 的协议兜底。

本机 Git 还返回 dubious ownership，影响 repo_probe 只读探测。本次审计命令采用单次 `-c safe.directory=E:/code/trilobite`，没有更改用户全局配置。产品应保留 Git 错误诊断，不能自动 trust 所有目录。此项与所有权/运行身份有关，不是 Windows 必然错误。

## 7. 本次验证与边界

环境：Windows x64；项目 sidecar venv Python 3.11.15；默认 locale 编码 cp936；COMSPEC 为 cmd.exe；uvicorn 0.50.0 当前单进程 Windows 分支使用 ProactorEventLoop。没有证据要求重写事件循环，后续需在实际 Host 启动路径继续回归。

已执行：完整目录加载；真实原生命令输出探针；UTF-8/GBK 外部输出探针；真实 Python worker 与 UTF-8 对照；路径/授权/参数解析探针；离线 Playwright 抓取；现有相关 pytest。

相关 pytest 命令（项目 sidecar 目录）：

```text
python -m pytest tests/test_shell_exec.py tests/test_files.py tests/test_files_trusted_roots.py tests/test_shell_policy.py tests/test_trusted_roots.py tests/test_async_exec.py tests/test_solver_worker_client.py tests/test_device_capture.py -k "not test_start_z3_job_completes" -q --tb=short -p no:cacheprovider
```

结果：**67 passed，2 failed，1 deselected**。Z3 测试因本机未装可选求解器主动排除；设备测试为 mock，没有访问真实设备。

1. `test_shell_exec_cancel_terminates_process_group` 失败：测试命令为 `sleep 30`，不是原生 cmd 的可移植长任务，不能据该测试单独证明进程树杀不掉。生产清理入口的 Windows AttributeError 有独立证据。
2. `test_search_files_prunes_and_honors_gitignore` 失败：本机 pathspec 缺失，当前实现静默关闭 ignore 匹配。

首次 pytest 启动因审计临时父目录未创建而发生 fixture setup 错误，补齐父目录后得到上述有效结果；这不是产品故障。Codex 沙箱内的 asyncio 子进程探针曾受 WinError 5 影响，原生环境复测普通命令成功；这也没有被计入产品问题。

尚未验证：实际 Tauri 会话中所有工具的端到端表现、真实设备/权限、多 DPI、StealthyFetcher、完整媒体编译、求解器安装/求解、干净机器安装及受管 UI 自进化/晋升/回退。此次对运行时代码没有修复，既有 features 完成状态保持不变。

## 8. 建议实施顺序与验收

以下只是 planned 建议，没有创建 Sprint 或新增功能账本。

1. **先修开发闭环**：统一 shell 执行/清理与退出码；修复复合命令授权；固定 worker UTF-8；编辑保留 CRLF/编码；注入真实 OS/Shell。先让“读文件 → 编辑 → 执行测试 → 停止 → 报告”可靠工作。
2. **再补日常能力**：统一路径判断、Windows 文本扩展与编码；恢复 pathspec 健康；去掉 wget 硬依赖；修摄像头设备名、Ghostscript/字体、file URI；复核浏览器运行时和链接。
3. **最后收口分发/自进化**：Windows 原生 CI 与干净机器验证 Node/CPython/Chromium、DLL、pnpm 工具链归档、UI build 和失败回退；再按实际验收更新 feat-runtime-node-windows。

最低验收矩阵：Mac 原流程继续通过；Windows 原生 cmd/选定 PowerShell 实例均使用正确语法；中文/emoji 输出完整；带中文和空格的工作区可读写；CRLF 与 BOM 文件局部编辑无整文件改动；取消/超时后命令子进程不存在而 sidecar 仍在线；复合写命令不因首 token 只读而免授权；可信根之外拒绝、不同盘/UNC/junction 判定一致；ps1/bat/cmd 搜索生效；无外部依赖时明确 unavailable；相关实机闭环有可复查证据。
