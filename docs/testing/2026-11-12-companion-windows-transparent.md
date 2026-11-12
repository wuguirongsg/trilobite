# 伙伴挂件 Windows 黑框：窗口透明与菜单栏适配（0.4.74 → 0.4.75，experimental）

状态：代码已改并编译通过；**真机观感待用户重启宿主后确认**（本次未重启用户正在运行的应用）。

## 现象

用户在 Windows 上截图 + 现场截屏确认：伙伴语音机器人（`companion-control` 窗口的挂件态）外面有一圈纯黑矩形。

- 窗口约 235×234（逻辑像素），四角为系统圆角，客户区纯黑，机器人居中，四周黑边 10–30px。
- 窗口顶部另有一条原生菜单栏（`Trilobite 编辑 窗口 帮助`），压在机器人上方。

## 根因

1. **透明只在 macOS 生效。** `src-tauri/src/lib.rs` 的 `show_companion_control()` 里：

   ```rust
   #[cfg(target_os = "macos")]
   {
       cfg.transparent = true;
       cfg.shadow = false;
       cfg.accept_first_mouse = true;
   }
   ```

   三份窗口配置（`tauri.conf.json`、`tauri.macos.conf.json`、`tauri.windows.conf.json`）的 `companion-control` 都没有 `transparent`。
   于是 Windows 上窗口不透明，而窗口类背景是黑色，WebView2 也保持不透明底色 → 机器人外面就是黑框。

   前端侧本来就已经按"窗口透明"写好：`companionRobot.css` 的 `html.companion-compact` / `companionWorkspace.css` 的
   `html.companion-crystal` 都把 `html`/`body` 背景清成 `transparent`，`main` 元素用 `bg-transparent`。
   所以这是纯宿主侧的平台缺口，不需要改 UI。

2. **菜单栏占位。** `app.set_menu()` 是应用级菜单，Tauri 在 Windows 上会把菜单栏画进每个窗口的客户区。
   挂件态它是一条压在机器人上方的横条，并且挤小 `inner_size`，使 118:144 等比约束与实际可视区域不一致
   （现场窗口 235×234 已能看出比例被菜单高度带偏）。

## 改动（最小范围，`src-tauri/src/lib.rs`）

1. `transparent` / `shadow` 从 macOS 专属提升为所有平台；`accept_first_mouse` 仍保留在 macOS 分支（Windows 无对应语义）。

   Windows 侧链路已核对本地依赖源码（tauri 2.10.3 / tao 0.34.8 / wry 0.54.4）：
   - tao `window.rs`：`attributes.transparent && !no_redirection_bitmap` 时用 `DwmEnableBlurBehindWindow`（空区域）让窗口底色透明；
   - wry `webview2/mod.rs`：`attributes.transparent` 时把 WebView2 controller 默认背景设为 `(0,0,0,0)`，
     且 `transparent` 会覆盖 `background_color`。
   两者缺一都会留下不透明底，所以不能只靠已有的 `background_color(Color(0,0,0,0))`。

2. 建窗成功后，非 macOS 平台调用 `window.hide_menu()` 并把客户区尺寸拉回配置值。
   伙伴窗口是自绘界面（页签 + 关闭按钮），不需要系统菜单；展开态工作台也因此不再多出一条菜单栏。

## 验证

- `cargo check --manifest-path src-tauri/Cargo.toml`：exit 0，仅既有 18 条 warning，无新增。
- `cargo build --manifest-path src-tauri/Cargo.toml`（debug）：成功，产出新 `tlb-tauri.exe`。
- `pnpm version:bump` 0.4.74 → 0.4.75，`pnpm version:check` 一致。
- **真机确认（2026-11-12 15:16）**：用户重启后的 PID 16052，binary 编译于 15:06:02（已含本次改动）。
  屏幕截屏显示挂件直接浮在编辑器之上，**无黑框**、**无原生菜单栏**、窗口边界不可见 —— 两项均确认修复。
- 仍未验证：展开态工作台在透明窗口下的观感、等比拖动、跨 DPI 缩放。

## 待观察的风险

- Windows 上透明窗口没有 DWM 阴影，展开态工作台的圆角壳外是透明区（与 macOS 现有设计一致，但 Windows 观感需确认）。
- 透明区域仍然接收鼠标事件：挂件机器人之外的透明部分会挡住桌面点击（macOS 现状相同，本次未做点击穿透）。
- 若实测仍露黑底（部分机器的 WebView2 合成路径），回退方案是给挂件自绘一块圆角底板，把黑框变成有意设计的容器。
