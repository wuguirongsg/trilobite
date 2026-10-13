# 手动浏览器视觉改造验证（experimental）

## 范围与实现

用户确认采用 Stitch 的整体视觉语言，右侧“对话优先，过程折叠”，仅手动浏览；未来能力只预留静态界面。

- 原生 CEF 工具栏 48px，右栏 360px；冷白、淡蓝紫灰、深绿，沿用现有导航图标。
- 右栏改为固定本地 HTML：示例对话、默认折叠的过程/结果、固定底部输入区。
- 发送、附件、接管、停止和导出均禁用；明确 Agent 尚未接入，不展示虚构执行或安全保证。
- 保留独立 request context 和 CSP；无脚本、外部资源、表单提交或桥接。

## 实测

- `cargo test --locked --offline --no-default-features`：10 项通过。
- `cargo build --locked --offline --bins`、`cargo run --locked --offline --bin cef-c0-bundle`：通过；先重编全部 binary 再打包。
- macOS 原生窗口：1180×760 与最小 1024×520 均验证；右侧线程可独立滚动、输入区持续可见，过程区可展开。
- 本地夹具 `target=_blank` 用户点击转当前页 example.com，日志 `C0 user link routed to current view`；前进、后退、刷新通过。
- 独立数据目录 `/private/tmp/trilobite-cef-visual`，未登录真实账号。
- 独立视觉复核结论 ship，仅适用于此次手动版视觉范围。一次检测的 cramped-padding 提示经截图/源码核对为误报：线程有水平内边距，折叠行有 13px 垂直内边距。
- 最小尺寸输入框出现微小内滚动条，调整高度为 48px 后重新构建并复测正常。
- 严格 Clippy 仍被既有 `host.rs` 的 collapsible-if 警告阻挡；未改动无关逻辑。

原生截图保存在实验目录 `.impeccable/review/manual-desktop.png` 和 `manual-minimum.png`，不作为运行资源。

## 未验收/未实现

Agent 对话、同页操作、隐私模式、控制权交接和导出仍 planned。Windows、中文 IME、有效 sandbox 与完整网站兼容性未因本轮视觉验证而通过。功能状态保持原样。

## 顶部栏补充改造（13:51）

用户要求顶部标题/地址栏也对齐设计稿：56px 栏高、32px 导航/按钮、36px 原生圆角地址框、8px 控件间距、品牌与手动标签、绿色打开按钮。保留原生窗口按钮及现有图标，不加入锁/TLS/安全遥测等未经验证的状态或未来操作。原生强调背景保留矩形，不声称像素级还原 HTML 圆角。

10 项测试、全 binaries 构建、打包通过；一次样式检测无发现。macOS 普通1180×760及最小1024×520实机验证；点击打开/回车提交分别访问 example.org，原有刷新可用。构建时更正 CEF 颜色 ID，启动时补齐必需的 label delegate；实机发现背景被主题重置，已在控件主题回调恢复。窗口未激活时按钮文字另明确采用白色，避免默认灰色低对比度。没有新增 Agent、IPC 或外部副作用。
