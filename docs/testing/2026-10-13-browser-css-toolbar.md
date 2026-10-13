# 浏览器顶部栏精修（experimental）

用户反馈原生按钮过大、无圆角/悬停且与 Stitch 稿差距较大，要求继续修正。本轮仅顶部栏，不重做右侧、不接 Agent。

## 实现

- 固定本地 HTML/CSS 工具栏替代原生 LabelButton/Textfield 组合；原生窗口按钮和左右拖拽区保留。
- 导航目标28px、SVG18px、间隔2px；6px圆角hover/pressed背景、禁用态；模式标签5px圆角；地址框34px/8px圆角、绿色焦点边框；打开32px/8px圆角、深绿hover/pressed；120ms颜色过渡与 reduced-motion。
- 无新增位图，图标来自 Lucide/Feather 系统，许可证随 HTML 保留。右侧 CSP 和静态能力不变。
- 工具栏独立 no-Cookie context，CSP禁止页面脚本/资源/连接，只允许固定命令 origin 的表单意图。宿主在联网前取消所有意图 URL。
- 只有已登记toolbar browser + 精确本地main frame URL + GET + 用户手势 + 非redirect可发出 back/forward/reload/open；未知命令/多余参数拒绝。外部网页导航和popup均拒绝命令域名。
- Open仍走原外部导航门；下一UI task派发避免跨Browser回调重入。地址/历史状态只写入固定toolbar，base64编码后作为文本，不执行URL内容。
- Client复用固定 life/request/load handler实例；不能据此声称已解决CEF观察者警告，日志仍有该警告。缩放只作用于外部网页，不缩放工具栏。

## 证据

- 13项测试（11库 + 2夹具）通过，覆盖来源/手势/frame/redirect/方法/命令/参数反例、保留导航门和文本转义。
- binaries 构建及 bundler 通过。按先build再bundle顺序。
- macOS 1180×760 / 最小1024×520实际窗口验证；圆角、刷新hover底色、后退/前进状态与底部输入区均正常。
- 独立 profile `/private/tmp/trilobite-cef-visual`，本地虚构夹具端口55995：回车打开HTTP夹具并显示Cookie检查、按钮打开、刷新、后退回data夹具（地址隐藏且前进启用）、前进恢复HTTP地址与页面均验证。
- 早期截图早于页面完成，不能据“未立即跳转”断言导航失效。公共站点未完成本轮回归；握手日志也见于本地测试，不能直接归因于目标网站。未放宽证书、sandbox或导航边界。
- 一次样式检测发现模式标签10px偏小，改11px；颜色/圆角/13px字号 advisory 已作为此次有意的工具栏令牌记入 DESIGN.md，不反复扫描。
- 截图保存在实验目录 `.impeccable/review/manual-css-toolbar-*.png`，不是运行资源。
- 关闭回归初次触发 CEF teardown watchdog；修正为协调所有BrowserView关闭，并在浏览器全部关闭且原生窗口销毁后才退出消息循环。最终实机日志记录三次view closed、native window destroyed，进程exit 0。测试夹具服务已停止，最终版本恢复默认本地测试页。

未验收：Windows、IME、安全审计/有效sandbox、完整公网兼容性与辅助技术全链路。无Agent、采购、登录或凭据访问。features passes保持原样。
