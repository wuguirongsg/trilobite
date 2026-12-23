# Trilobite 协作终端

状态：**experimental**。当前接入本地 PTY、独立窗口、多 Tab、WebGL/默认渲染、搜索/字体缩放及主智能体按需工具。SSH 保存连接、SFTP、Windows 原生及完整性能/真实模型组合验收仍为 planned / 待验收，以 `.harness/state/features.json` 为准。

## 代码边界

- `src/`：根 Cargo workspace 中的会话内核，不依赖 Tauri 或模型。
- `ui/`：pnpm workspace 包 `@trilobite/terminal-ui`，由主 UI 构建独立 `terminal.html`。
- `../../src-tauri/src/terminal_workspace.rs`：独立窗口、可信 IPC、二进制通道与宿主会话管理。
- `../../sidecar/tlb_agent/tools/terminal.py`：主智能体工具。对话统一在主智能体界面。

## 使用入口

按主项目开发流程重新构建并重启宿主后，从顶部“应用”下拉菜单中的“人机协作终端”图标打开。手动新建本地终端；需要协作时点击“交给主智能体”，再在主对话明确指定目标终端。主智能体按需加载 `terminal` 工具包，先列会话和观察，再按明确 session_id 输入。

切换标签不结束会话、不改变在途工具的目标。关闭窗口会隐藏窗口并保留当前会话；关闭标签会结束该会话。用户开始输入或点击接管后，旧 Agent 操作权立即失效，观察也暂停。输入已写入不代表命令已完成。

## 验证

```sh
cargo test -p trilobite-terminal
cargo test -p tlb-tauri terminal_workspace::tests --lib
```

隔离原生验证不启动主宿主的 Keychain、数据库或模型。先从 `ui/` 启动 Vite 至 31421，再在根目录执行：

```sh
TLB_TERMINAL_SMOKE_AUTOTEST=1 TLB_TERMINAL_SMOKE_EXIT=1 cargo run -p tlb-tauri --example terminal_smoke
```

这只验证真实本地 PTY/原生 WebView/xterm 与输入屏障，不代替主模型任务、Windows 或性能验收。完整证据见 `../../docs/testing/2026-12-23-collaborative-terminal.md`。
