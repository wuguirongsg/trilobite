# CEF 多标签启动崩溃修复（experimental）

## 问题与改动

用户提供的 2026-10-15 23:26 报告：`CrBrowserMain` 在启动约 1.3 秒后 `EXC_BAD_ACCESS / KERN_INVALID_ADDRESS at 0xe0`。本机旧 bundle 与报告中的主程序、CEF framework UUID 相同。

匹配 SDK 的 `include/views/cef_browser_view.h:53–54` 明确说明：BrowserView 加入视图树后才创建底层 Browser。旧实现却在 `BindPendingTab` 读到 Browser 后才挂载视图，形成循环依赖；窗口创建末尾还对未挂载视图直接请求焦点。

Implemented：

- 首个 BrowserView 在窗口构造时挂入 tab stack，后续新标签同样先挂载。
- 排队 UI task 只负责 Browser 登记和激活，不再重复挂载视图；移除过时的 attached 状态及补挂逻辑。
- 移除窗口构造末尾的直接 request_focus；沿用激活路径的窗口存在性检查。
- 已有单一 pending 槽忙碌时拒绝下一次新建，避免未完成标签被覆盖。
- 同文件关闭标签函数按 Clippy 要求将等价 let-else 改为 `?`。

## 自动验证

- `cargo test --locked --offline --no-default-features`：48 passed。
- `cargo clippy --locked --offline --bins -- -D warnings`：通过。
- `cargo build --locked --offline --bins`：通过。
- `cargo run --locked --offline --bin cef-c0-bundle`：通过；全部 bin 已重建，开发 bundle 已更新。
- `git diff --check`：通过。

## 原生验证与限制

使用独立临时 Profile 和虚构页面、私有 stdin/stdout 管道；不连接模型、不读取用户凭据或日常浏览器数据。普通沙箱内 GUI 启动失败，因此原生探针在允许的 macOS GUI 环境运行。

首轮原生启动已得到 `C0 content browser created`、`C0 tab activated` 和 `C0 tab bound`，内置页面 observe 返回元素；新建第二个标签及来回切换成功。关闭第二个标签却使整个窗口正常退出（exit 0），暴露既有单标签关闭策略问题，本轮不扩展修复。

后续 loopback 页面测试中 observe 多次超时；记录为未通过，不将标签注册成功等同页面观察链全面通过。

`Observers can only be added once!` 仍出现，但修复后的进程可以继续运行，未将其视为已解决。开发签名 validation category 错误也仍存在。

最终开发包原生回归：同一临时 Profile 连续启动两次，分别关闭及开启随机 loopback DevTools 端口；两次均完成内置 data URL 页面的 observe（至少两个元素）、首标签就绪、再创建三个标签并逐次来回切换、保持四标签运行 15 秒，最后关闭流程 exit 0。两次均未再出现 0xe0 启动崩溃或首标签 bind waiting。日志位于临时目录 `/var/folders/9n/nrpr7x2d77n28d5zyrsgwhm40000gn/T/tlb-cef-lifecycle-lyf7485b/`；探针 `/tmp/tlb-cef-lifecycle-probe.py`。

主应用正式入口、真实站点和完整浏览器验收仍待独立验证，features.json 不变。
