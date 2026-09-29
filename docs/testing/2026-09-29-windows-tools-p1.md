# Windows 工具适配后续批次

日期：2026-09-29。用户授权继续 Windows 适配；TikZ/LaTeX 导出、视频生成延期，共享 Hook 保持原样。

## 范围与状态

- **implemented**：W05 路径边界、W06 文本/脚本搜索、W07 下载、W11 实际运行环境上下文与浏览器 UA、W12 文件链接；对应验收满足后更新 features.json。
- **experimental / 部分实施**：W08 DirectShow 名称映射、设备错误/超时与截图取消恢复；主/伙伴窗口避让、多 DPI、真实相机仍待实机证据，passes=false。
- **planned / 配置已准备**：W14 GitHub Actions Windows/macOS 工具回归矩阵；YAML 结构检查通过，未触发云端执行，真实 Tauri 闭环和分发干净机器验收也未完成，passes=false。
- **deferred**：W09 TikZ/LaTeX、W10 视频、W13 共享 Hook；passes=false，不删除遗留代码，不算实施完成。W14 当前依赖移除 W10/W13。

## 实施内容与逐项证据

### W05 路径与可信根（09eff27）

`core/path_boundary.py` 供现代文件工具、旧 filesystem 工具和可信根共用；解析实际链接后按路径组件判断成员，避免 `vault-other` 的前缀混淆。Windows 使用原生大小写/盘符/UNC 语义；相对路径以显式工作区为根，拒绝 Windows `C:foo`、`\foo` 的隐式盘符 cwd 和 `..`。可信根必须是绝对路径，保留 suggested 不生效、ro/rw 和最具体根规则；UNC share/盘符根不能作为宽可信根。

回归 **156 passed**：路径组件/可信根/文件/换行/run 工作区/授权。包含真实 Windows junction 逃逸拒绝；UNC 和跨盘边界以路径组件测试验证，未访问网络共享。

### W06 Windows 脚本、编码与 ignore（02eb620）

新增 ps1/bat/cmd/psm1/psd1 搜索。读工具与搜索共用严格解码：auto 只接受 UTF-8、UTF-8 BOM、UTF-16 BOM；GBK/GB18030、无 BOM UTF-16 必须显式传 `encoding`。返回原始字节 content_hash 和读取编码，错误/跳过可诊断，不替换坏字节。编辑继续仅允许 UTF-8，不能把读出的非 UTF-8 静默覆盖。修复搜索子目录时忽略路径相对错位，过滤链接逃逸；pathspec 缺失明确不可用，不忽略 .gitignore。

回归 **87 passed**：五类脚本、UTF-16/显式 GBK 读取与搜索、原字节 hash、非 UTF-8 编辑拒绝、嵌套 gitignore 与缺依赖诊断及原文件/run 回归。

### W07 下载（bf2658a）

显式发现真实 curl.exe/wget.exe；不调用 PowerShell alias。extra_args 单/双引号用于参数分组，Windows 反斜杠保留；JSON 建议单引号包裹。统一字节输出解码、隐藏窗口与诊断元数据；超时、非零退出、缺依赖明确失败。wget 缺失不暗中替换命令；dest 共用显式工作区边界。任意 extra_args 仍是需要已有授权的高权限 CLI 参数，不宣称 OS 沙箱。

回归 **26 passed**：原生 curl 离线 UTF-8 中文/emoji 文件、Windows 参数、缺 wget、失败退出、工具目录/run 及账本。未做外网下载。

### W08 设备增量（02237f0，未完成验收）

Windows ffmpeg fallback 先枚举 DirectShow 视频名称，再把 device_index 映射成 `video=设备名`，避免传 `video=0`；枚举无视频、越界、权限/占用、退出与超时可诊断，超时/取消清理本次 ffmpeg 进程。用法依据 [FFmpeg DirectShow 文档](https://ffmpeg.org/ffmpeg-devices.html#dshow)。

截图避让失败明确报错，不能声称 desktop 已隐藏自身；把 compositor 等待放入恢复保护范围，期间取消也恢复窗口。**21 passed** 为模拟设备/窗口契约回归，未采集用户摄像头或桌面。现有宿主可见性 API 仍主要控制 main 窗口，伙伴窗口/DPI 与恢复前可见状态尚需单独适配与真实验收，本轮未修改该共用 API。

### W11 运行环境（91c6f1b）

Agent 所有档位注入实际 OS、默认 shell、Python 版本/可执行路径、PATH 工具发现与 Python 模块安装结果，提示 Windows 显式 PowerShell、长任务预算和受管生命周期。installed/found 不冒充浏览器资源、设备或权限可用。Playwright 移除写死的 macOS/Chrome 124 UA，使用实际 Chromium UA。

**50 passed**：环境元数据/缺依赖、Agent/实际聊天 SSE/内部执行；离线本机 Chromium `navigator.userAgent` 确认 Windows。

### W12 文件链接（0e1bd6b）

Windows 盘符/UNC 与 file URI 保留路径身份；URI 解码一次，保留编码的 # 和 %。绝对文件链接只映射到当前绑定项目根内的相对路径，再交原宿主 resolveWorkspacePath 检查实际文件/链接边界；其他盘、相邻目录、父路径和无绑定绝对路径拒绝。异步期间项目切换则不打开旧根文件。宿主授权没有放宽。

前端文件链接/文件存储 **12 passed**；包含聊天状态的组合回归 **27 passed**。TypeScript `--noEmit` 通过。本地 ui/.bin 缺 tsc shim，使用同一已安装的锁定 TypeScript 5.9.3 入口执行检查，未改依赖/锁文件。

## Hook 与兼容约束

用户追加要求共享 Hook 不可随 Windows 适配直接改写。本轮未提交的 Node Hook 与配置试改已全部撤回，新增两个脚本已删除；`.harness/hooks/`、`.codex/hooks.json`、`.claude/settings.json` 相对原版本无差异，不交付该方案。W13 延期；今后只能另行论证独立平台入口及 macOS 验证，不覆盖共用实现。

## 组合验证与边界

原生 Windows 组合后端 **385 passed**（127.26 秒）；涵盖当前宿主防护、shell/worker、路径/文件、下载、设备契约、环境上下文与聊天/运行监督相关回归。前端组合 **27 passed**，TypeScript 检查通过，Git diff --check 通过。相对本轮开始基线 e4840f4 核对，共享 Hook 与两处调用配置无差异。

CI 配置 `.github/workflows/agent-tools.yml` 使用 sidecar 锁文件和 pnpm 锁文件、原生 Windows/macOS runner、离线浏览器与进程/文本回归；并未运行远端 CI。W14 和设备/语音/分发验收继续 false。当前应用需重启 sidecar 后采用新 Python 工具代码，UI 链接需要重新加载对应前端代码；未自动中断用户应用。
