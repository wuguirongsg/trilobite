# CEF C0：用户批准与实验边界

状态：**Accepted（仅 C0 实验），experimental（实现），C1–C3 planned**。
用户在迁移建议后回复“OK”，据此先验证 CEF 可行性，不推断为全部迁移授权。

新增隔离 Rust workspace `experiments/cef-browser/`，固定 matching cef-rs/CEF
与 macOS framework/helper 开发包；真实原生窗口、手动输入/缩放、专用 profile、
虚构 Cookie fixture 已实现。现有 Tauri/WK 入口、Python sidecar、凭据和主 UI 不改。

macOS 手动点击/粘贴/缩放、公共网页、虚构 Cookie 重启与退出清理已有原生证据；
5 项自动测试、构建/bundle/Clippy通过。中文 IME、有效 sandbox 审计、可信 UI
与外站隔离、Windows 原生最小启动仍未验收，`feat-browser-cef-feasibility` false。
不以“配置开启 sandbox”或“粘贴了中文”替代实机门槛。

下一步补齐 C0 四类剩余证据，再决定 C1 左网页右可信 UI、C2 接入分发与 C3
网站验收。不接 Agent、不登录真实账号、不自动解验证码；CEF 不保证消除站点风控。
默认浏览器后台组件网络仍存在，后续需隐私/更新策略与签名方案。

详情：`docs/testing/2026-10-12-cef-c0-feasibility.md`、
`docs/design/2026-10-12-chromium-browser-migration.md`。
