# 伙伴任务期间桌面闪退排查（VERIFY）

状态：FIX/implemented。已修复零比例 setter 和 AppKit 线程边界，编译/伙伴回归/原生 AppKit 属性及尺寸切换验证通过；完整应用鼠标拖边验收待重启后确认。

以下排查代码行号对应修复前版本。

## 崩溃证据

- 用户提供 macOS 崩溃报告，incident `28747AD9-E0EC-4FD7-8D72-8296BB986A88`。
- 2026-10-28 15:32:07 +0800，`tlb-tauri` PID 11015，macOS 26.6.2，ARM64；进程自 15:21:53 启动。
- `EXC_BREAKPOINT (SIGTRAP)`，SIGNAL 5，faulting thread 为 main/com.apple.main-thread。
- 栈由鼠标事件进入 `NSNextStepFrame _resize:` → `NSWindow _resizeWithEvent:` → `_setFrameCommon:display:fromServer:` → `_adjustNeedsDisplayRegionForNewFrame:` → AppKit trap；Tao 在事件转发层。
- 这份报告直接支持原生窗口交互缩放崩溃，没有显示伙伴 Python 任务异常导致宿主退出。报告无法给出具体窗口 label，也没有可读的 AppKit 断言正文。

## 代码与上游交叉核对

`src-tauri/src/lib.rs:166–185` 的 `set_companion_compact_aspect` 在 locked=false 时显式执行 `setContentAspectRatio: NSSize { width: 0.0, height: 0.0 }`。
`set_companion_window_mode` 为 async Tauri command，expanded 分支在放大工作台前调用该解除路径（314 行）。

最可能的触发链：伙伴窗口挂件/工作台切换 → 显式写入 0×0 aspect ratio → 后续用户拖动原生窗口边缘 → AppKit 更新显示区域时 trap → 整个宿主退出，表现为伙伴运行期间闪退。

上游独立复现 [SDL #14229](https://github.com/libsdl-org/SDL/issues/14229) 描述：Cocoa 显式设置零比例后，程序可以继续运行，但手动 resize 时触发 SIGTRAP；不调用零比例设置则正常。其 `_adjustNeedsDisplayRegionForNewFrame:` / `_resizeWithEvent:` 等关键栈与本报告吻合。结合本项目相同设置，根因判断置信度高，但尚未用本应用原生 A/B 实测封口。

Apple [contentAspectRatio](https://developer.apple.com/documentation/appkit/nswindow/contentaspectratio) 的默认值为 0×0；默认值并不证明主动调用 setter 写零能安全清除已有约束。[resizeIncrements](https://developer.apple.com/documentation/appkit/nswindow/resizeincrements) 说明缩放步长与比例约束互斥。

另外，当前 helper 直接通过裸 NSWindow 指针发送 AppKit 消息，调用源为 async command，未显式调度主线程。这是另一个需要修复的线程边界问题；不能仅凭此次主线程崩溃栈认定它是本次直接原因。

## 建议修复与验证（planned）

1. 解除等比约束时改用正常缩放步长（拟 `setContentResizeIncrements: 1×1`），不再主动给 aspect setter 传零。挂件保持 118:102；所有 AppKit 修改在主线程执行。
2. 原生确认工作台自由缩放，挂件等比缩放，重复 compact/expanded 后拖四边/四角不崩溃；同时核对最小/最大尺寸和窗口位置。
3. 先用空闲窗口复现/验证，再在单个伙伴目标运行时回归，不用模型任务是否成功替代窗口验收。

本次只读核对报告、代码及上游资料；未启动/停止伙伴任务，未改用户状态库，未改功能完成状态。工作区原有 `sidecar/tlb_agent/tools/advanced.py`、`sandbox_common.py` 改动保持原样。


## 15:43 修复与验证

implemented：

- 展开时改为 `setContentResizeIncrements: NSSize(1, 1)`，不再主动向 `setContentAspectRatio:` 写零；挂件仍使用 118:102。
- async IPC 命令经 `run_on_main_thread` 将整次形态切换提交到主线程，以 oneshot 等待真实完成并传回错误，保持约束/尺寸/位置操作顺序。
- 原生比例 helper 增加 MainThreadMarker 校验；ns_window 取得失败和线程错误不再静默吞掉。

验证：

- `rtk cargo check -p tlb-tauri --locked --offline`：通过（现有非相关 warnings）。
- `rtk cargo test -p tlb-tauri --lib companion --locked --offline`：34 passed / 3 ignored。首次外层沙箱中 6 项隔离测试因 sandbox-exec 无法嵌套失败；允许该测试调用后同命令全部通过。
- 原生 Swift/AppKit 探针 `/tmp/trilobite-window-resize-probe.swift`：主线程创建独立无显示 NSWindow，100 次设置挂件比例→恢复 1×1 步长→展开。每次断言 contentAspectRatio 已回到零（由步长 setter 内部清除），步长为 1×1；300 次分别改变宽高的 content size 精确匹配。进程正常退出。此探针验证原生 API 行为，不等同于完整应用鼠标拖动回归。
- `rtk cargo build -p tlb-tauri --bin tlb-tauri --locked --offline`：通过，新桌面二进制已构建（11 项既有 warnings）。
- `git diff --check`：通过。

原生验收仍待：完整退出并重新启动新 Host，伙伴工作台/挂件往返后拖动边缘和四角，观察不崩溃、挂件保持比例及工作台自由缩放；随后单目标运行回归。不会自动启动用户目标。
