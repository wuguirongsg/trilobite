# Windows 智能体工具适配计划

状态：**计划已获用户授权**；P0 与 W05/W06/W07/W11/W12 已实施，后续证据见 `docs/testing/2026-09-29-windows-tools-p1.md`。用户追加范围：TikZ/LaTeX 导出与视频生成当前不用，W09/W10 延期；共享 Hook 不得直接改写，W13 改动已撤回并延期。W08/W14 的设备/跨平台/真实应用验收继续待证据。首批证据见 `docs/testing/2026-09-29-windows-tools-adaptation.md`，原审计见 `docs/testing/2026-09-29-windows-agent-tools-audit.md`；完成状态只以 `.harness/state/features.json` 为准。

## 目标与排期

先让 Windows 原生环境下的“读文件 → 局部编辑 → 运行验证 → 取消/超时 → 报告结果”可靠工作，保持 macOS 原流程。下表为执行顺序与工程估算，单位为工作日；不是日历承诺，设备、干净机器和 macOS 验证所需等待时间另计。

| 批次 | 顺序 / 功能 | 任务与验收 | 依赖 | 估算 |
|---|---|---|---|---|
| P0 · 当前 | W01 `feat-win-shell-runtime` | 两个 shell 工具共用可取消执行；Windows 按命令监督进程树、隐藏窗口，POSIX 保留进程组；输出上限、退出码、Shell/编码说明；真实取消/超时不留子进程 | 无 | 1–2 |
| P0 · 当前 | W02 `feat-win-shell-policy` | 识别 Windows 只读命令/后缀；逐段检查管道与连接符，拒绝通过只读首 token 放行写命令或嵌套 Shell；保留可信根脚本策略 | 无 | 0.5–1 |
| P0 · 当前 | W03 `feat-win-worker-utf8` | 同步/异步 Python 与求解器 worker 固定 UTF-8 协议；中文/emoji 请求、结果、错误往返无乱码；父进程 locale 不影响协议 | 无 | 0.5 |
| P0 · 当前 | W04 `feat-win-file-eol` | LF 参数可匹配 CRLF 多行；局部替换/插入/追加保留原换行及 UTF-8 BOM；原始字节 hash 仍拦截陈旧编辑；拒绝误改其他编码 | 无 | 0.5–1 |
| P1 · 下一批 | W05 `feat-win-path-boundaries` | 统一现代与旧文件工具路径成员判断；大小写、组件边界、不同盘、UNC、junction，拒绝逃逸；保留可信根授权 | 无 | 1 |
| P1 · 下一批 | W06 `feat-win-text-search` | 搜索 ps1/bat/cmd/psm1/psd1；明确编码支持，补 UTF-16/GBK 读取策略；检查 pathspec 缺失并恢复 ignore 行为 | W05 | 0.5–1 |
| P1 · 下一批 | W07 `feat-win-download-tools` | wget 缺失时明确降级或受控替代；参数解析不吞 Windows 反斜杠；curl 使用真实可执行文件、输出编码/超时可诊断 | W01 | 0.5 |
| P1 · 下一批 | W08 `feat-win-device-tools` | 摄像头枚举 DirectShow 名称并以名称采集；截图主/伙伴窗口、DPI、缺依赖/权限验证，不冒充设备可用 | 无 | 1–2 + 设备验收 |
| 延期 · 遗留 | W09 `feat-win-latex-tools` | TikZ/LaTeX 导出当前不用，用户明确本轮不做；保留实现与验收记录 | 无 | 暂不排期 |
| 延期 · 遗留 | W10 `feat-win-media-uri` | 视频生成/预览当前不用，用户明确本轮不做；保留实现与验收记录 | W01 | 暂不排期 |
| P2 · 收口 | W11 `feat-win-runtime-context` | 系统提示包含真实 OS/默认 Shell/Python/必要依赖，浏览器 UA 与运行平台一致；不伪报能力 | W01 | 0.5 |
| P2 · 收口 | W12 `feat-win-file-links` | UI 正确路由盘符、file URI、中文/空格路径；保持授权的文件打开边界 | W05 | 0.5 |
| 延期 · 共享入口 | W13 `feat-win-harness-hooks` | 用户要求共享 Hook 保持原样，本轮撤回全部脚本/调用配置改动；以后独立论证 Windows 入口与 macOS 验证，不覆盖共用实现 | 无 | 暂不排期 |
| P2 · 收口 | W14 `feat-win-tools-ci` | Windows/macOS 回归矩阵；Windows 真进程取消、中文路径/输出、CRLF 与应用读改跑停闭环 | W01–W07、W11–W12 | 1–2 + 跨平台验收 |
| 分发验收 | 既有 `feat-runtime-node-windows` | 干净 Windows 机器受管 Node/CPython/Chromium、DLL、pnpm 归档、UI 构建/晋升/失败回退；复用原功能，不重复登记 | 既有工具链功能；W14 | 1–2 + 干净机器验收 |

## 当前批次实施边界

本轮按 W05 → W06 → W07 → W08 → W11 → W12 → W14 推进；单项实现、验证与提交后再开始下一项。W08 的设备/DPI、W14 的 macOS/真实应用与分发干净机器验收，缺实机证据时继续保持 false；不以本地测试冒充完成。W13 共享 Hook 经用户补充要求保持原样，不能为 Windows 适配重写共享脚本或调用配置。

按 W01 → W02 → W03 → W04 单项实施、验证、提交；不同时开展多个功能。W01 为 Windows 每条命令创建独立 Job Object，命令启动前完成绑定，避免超时清理误杀 sidecar；macOS/Linux 保留独立 session/process group。默认 Windows 使用 cmd.exe，PowerShell 命令通过显式 powershell.exe/pwsh 调用，工具说明和结果公开实际 Shell，不默默改变现有命令语义。

W02 是开发者对基础授权判定的维护，不允许进化 Agent 将其作为可自改区域。复杂语法无法证明符合免授权策略时继续要求授权；该启发式仍不是 OS 沙箱。保留已有授权队列和高权限审计。

W03 只固定内部 worker 协议，外部命令输出单独处理。W04 优先保证 UTF-8/UTF-8 BOM 的局部编辑安全；其他编码的搜索和转码属于 W06，不通过静默替换坏字节实现“兼容”。

## 验证与交接

- 每项有针对生产故障的回归测试；原生 Windows 子进程测试验证实际行为，不仅 mock。
- 执行环境使用项目 `.venv\Scripts\python.exe`，临时数据隔离到测试目录，不读取或改写真实用户数据。
- Windows 单机测试不能替代 macOS、设备、干净机器和真实 Tauri 端到端验收；W14/既有分发功能满足验收前保持 false。
- 延续原语音 Sprint 的真实云端/主伙伴窗口验收，不改其未完成状态。
