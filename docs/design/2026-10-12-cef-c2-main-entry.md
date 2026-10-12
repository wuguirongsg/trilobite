# CEF C2：主应用入口切换到受管 CEF helper（experimental）

状态：**代码完成，静态验证通过；运行时端到端待人工确认**，2026-10-12。需求 REQ-84。
这不是完整 C2 验收：中文 IME、有效 sandbox、Windows 未验；「关闭隐藏复用（close→hide）」
仍待做（当前 helper 关窗即退出，下次点击重新启动）。

## 接线

- 主应用启动时 `manage(CefHelperState)`（`src-tauri/src/cef_helper.rs`），并注册命令
  `open_cef_browser_workspace`。
- UI 左侧图标（`NavRail.tsx` → `browserClient.open()`）现在调用
  `open_cef_browser_workspace`；原 `open_browser_workspace`（WK 工作区）仍保留为回退。
- 命令行为：
  1. 只允许 `main` 视图调用（`guard_browser_ipc` 仍拦截外站页面）；
  2. 若已有存活 helper → 用 `open <bundle>` 把它置前（复用，不重复启动）；
  3. 否则解析 helper 包路径：`TLB_CEF_HELPER` 覆盖 → 打包侧位置 → 开发构建
     `experiments/cef-browser/target/c0-bundle/trilobite-cef-c0.app`；找不到则**回退到既有
     WK 工作区**；
  4. 以 `TLB_CEF_DATA_ROOT=<data_root>/browser-cef` 直接启动
     `Contents/MacOS/trilobite-cef-c0`，并把子进程存入状态。
- 应用退出（`RunEvent::ExitRequested`）时 `CefHelperState::shutdown()`：kill + wait，
  确保不残留 CEF 宿主进程。

## 验证

- `cargo check`（src-tauri）通过。
- `cargo test --lib cef_helper::`：2 项通过（数据根是应用数据根下的专用子目录；helper
  可执行文件必须是 `Contents/MacOS/<name>`）。
- UI：`tsc --noEmit` 通过；`vitest run src/components/browser` 5 项通过（命令名断言已更新为
  `open_cef_browser_workspace`）。
- **运行时端到端（点左侧图标 → 弹出 CEF 窗口）尚未由我验证**：需 `pnpm tauri dev` 交互点击；
  命令端到端依赖完整应用（前端 + sidecar）启动。

## 未完成 / 阻断

- 「关闭隐藏复用（close→hide）」与 helper→主应用的窄 IPC（显示/导航/状态）未做。
- 中文 IME、有效 sandbox、Windows 最小宿主未验。
- macOS 上 CEF 的「Chromium Safe Storage」钥匙串授权框仍会（偶发）阻塞导航。
- 打包/签名：helper 目前是开发态 `c0-bundle`，尚未纳入发行打包与签名流程。

## 边界

未把 Agent/sidecar 接入浏览器；未改聊天与 Python 层；WK 入口保留为回退。
