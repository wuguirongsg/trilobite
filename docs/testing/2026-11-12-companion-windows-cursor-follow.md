# 伙伴挂件 Windows 不跟随鼠标转头（0.4.75 → 0.4.76）

状态：代码已改并编译通过；**真机跟随效果待重启宿主后确认**（当前运行 PID 16052 的 binary 编译于 15:06:02，早于本次改动）。

## 现象

Windows 上伙伴语音机器人（`companion-control` 挂件态）不跟随鼠标转头，始终朝正前方；macOS 上正常。

## 根因

光标跟随的整条宿主侧链路被 macOS 专属 cfg 关住了，Windows 上**从未推送过 `companion-pointer` 事件**：

- `src-tauri/src/lib.rs`：`#[cfg(target_os = "macos")] fn spawn_companion_pointer_watcher(...)`（原 588 行）
- 调用点同样带 `#[cfg(target_os = "macos")]`（原 779 行）

前端只监听这个事件，没有窗口内 `pointermove` fallback：

- `ui/src/components/companion/CompanionRobot.tsx:1278` `listen<[number, number]>("companion-pointer", ...)`
- `CompanionRobot.tsx:1082-1083`：`pointer.tracked ? clamp(pointer.x) * 0.62 : BASE_TILT.y`

所以 Windows 上 `tracked` 永远是 `false`，绘制层一直用默认朝向 —— 表现就是"不转头"。

## 为什么不能直接用 tauri 的 cursor_position()

`tauri` 2.10.3 有 `Window::cursor_position()`（Windows 走 `GetCursorPos`，物理像素、主屏左上原点）。
但 **macOS 实现有单位混用**：`tao-0.34.8/src/platform_impl/macos/util/mod.rs:101-106`

```rust
let point: NSPoint = msg_send![class!(NSEvent), mouseLocation];   // 逻辑点、左下原点
let y = CGDisplay::main().pixels_high() as f64 - point.y;         // 物理像素高度 - 逻辑 y
```

Retina 下 y 会偏，转头方向跟着歪。原实现手写 `CGEventCreate/CGEventGetLocation` 正是为了绕开这一点，
所以本次**不重构 macOS 路径**，只补 Windows 分支。

## 改动（`src-tauri/src/lib.rs`）

1. 抽出 `companion_cursor_point(window, scale) -> Option<(f64, f64)>`，统一「主屏左上原点、逻辑点」口径：
   - macOS：沿用原 CGEvent 读取（`_window`/`_scale` 不用，行为与改动前逐字等价）。
   - Windows：`window.cursor_position()`（GetCursorPos 物理像素）÷ 窗口 scale → 逻辑点。
2. `spawn_companion_pointer_watcher` 与调用点的 cfg 从 `target_os = "macos"` 放宽为
   `any(target_os = "macos", target_os = "windows")`；窗口中心、260pt 满量程、0.8% 去抖、
   仅挂件态推送（`compact && !bubble`）等逻辑完全共用。

多显示器不同缩放比时，光标在别的屏上按窗口缩放近似 —— 只影响偏转幅度，不影响方向。

## 验证

- `cargo check --manifest-path src-tauri/Cargo.toml`：exit 0，仅既有 18 条 warning，无新增。
- `pnpm version:bump` 0.4.75 → 0.4.76，`pnpm version:check` 一致。
- 排除了一个隐藏因素：Windows「在 Windows 中显示动画」开关为 **开**（`SPI_GETCLIENTAREAANIMATION=1`，
  ctypes 实测），所以 `prefers-reduced-motion` 不会让前端主动停掉转头。
- **未验证**：真实跟随效果（需要重启宿主）。当前运行的是 `E:\code\trilobite\target\debug\tlb-tauri.exe`
  （dev 构建，编译于 15:06:02），本次改动在其之后，重启会自动重编译。

## 重启后的判定方法

1. 鼠标在挂件周围绕圈 → 机器人头部应随光标方向偏转，离开挂件窗口范围后仍然跟随（这是本改动的关键点）。
2. 鼠标移到挂件中心 → 回正。
3. 气泡态（`bubble`）不跟随，这是既有设计（窗口中心不再等于机器人中心）。
