# CEF 整窗点击失效修复（experimental）

用户报告标签、地址栏、网页及原生关闭按钮全部无法点击。隔离测试页同样复现。主线程采样位于 NSApplication/CFRunLoop 等待系统事件，未见互斥锁等待或忙循环。

## 对照证据

| 版本 | 用户实机结果 |
| --- | --- |
| 原有控制 Overlay | 整窗无法点击 |
| 关闭 CSS/动态拖动区域，保留 Overlay | 整窗无法点击 |
| 不挂载 Overlay | 点击恢复正常 |
| Overlay 改 can_activate=false、去掉 request_focus | 整窗仍无法点击 |
| 移除 Overlay，使用原生菜单，恢复动态拖动 | 用户确认“点击、菜单控制和拖动都正常” |

因此本次故障定位到控制 Overlay 的原生输入路径；CEF 内部具体缺陷尚未追到框架函数。没有把签名错误或重复 observer 日志认定为死锁原因：修复后的正常窗口仍打印相同错误。

## implemented

- 地址栏右侧状态按钮打开 CefMenuModel 原生菜单，保留隐私、我来操作、交还给 Agent、立即停止及连接状态。
- 通过原生菜单选择回调排队执行既有 ChatIntent，复用私有管道与操作门禁；普通网页没有新增命令入口。
- 不再创建控制面板 BrowserView/Overlay，移除对应请求、同步及关闭生命周期；宿主退出时仍发送 stop。
- 顶部动态 drag/no-drag 与地址栏动态转到箭头保留；按钮声明 aria-haspopup=menu。

## 验证与限制

- `cargo test --locked --offline --no-default-features`：50 passed。
- 工具栏/正文快照 JS：8 passed。
- native bins 严格 Clippy、构建与重打包通过。
- `probe-controls-ui.py`：全宽页面、输入转到箭头、无旧控制 BrowserView、私有管道接管门禁、拖动区域回调、末标签退出 exit 0 与父进程 stop 通知 通过。原生菜单属于系统 UI，不以 CDP renderer 输入冒充菜单选择或真实拖窗；脚本已相应更新。
- `probe-tab-ui.py`：新增/切回保留输入、后台关闭、关闭初始标签、1024px 工具栏和末标签 exit 0 通过。脚本改用聚焦后的 Input.insertText，并等待切换已生效再关闭，避免异步工具栏同步与连续点击竞争。日志目录：`/var/folders/9n/nrpr7x2d77n28d5zyrsgwhm40000gn/T/tlb-cef-tab-ui-fk85x3ff/`。
- 用户实机确认网页/地址栏/菜单控制/拖动正常；日志也记录实际窗口 bounds 从 311,34 移至 37,114，以及新增/关闭标签。
- `cargo clippy --all-targets -- -D warnings` 仍被既有 `src/lib.rs:1281` 的 bool assert 风格诊断阻止；本次未修改该无关测试。生产 bins 严格 Clippy 通过。
- CEF 完整可行性/签名/沙箱等未完验收仍独立跟踪，features passes 不变。

人工候选日志目录：`/var/folders/9n/nrpr7x2d77n28d5zyrsgwhm40000gn/T/tlb-cef-native-menu-bk1kd0og/`。
自动控制回归日志目录：`/var/folders/9n/nrpr7x2d77n28d5zyrsgwhm40000gn/T/tlb-cef-tab-ui-uhsdd2r3/`。
