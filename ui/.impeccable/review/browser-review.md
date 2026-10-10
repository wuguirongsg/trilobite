# 手动浏览器原型审阅证据

- 范围：macOS 手动独立窗口 experimental UI；不认证 IME、真实账户、外站 IPC/plugin、网络沙箱或 B01 全部验收。
- 原生截图：`browser-desktop.png` = 1240×800 logical / 2480×1600 pixels；`browser-compact.png` = 903×603 logical / 1806×1206 pixels。由原生 CUA 截取最终 UI 构建的无凭据 smoke host，无生产 raster 资产。
- 一次检测：`[]`；没有重复检测。
- 首次独立 finish reviewer：fix。导航错误因 attach 成功被清除；13px 实验标签 primary 在浅色/Vivid 对比不足。
- 修复：连接与导航错误分离，回归测试通过；实验标签局部使用 `--ink-on-surface`。原生导航拒绝后宽窄缩放，拒绝原因保持可见；截图显示焦点环与无覆盖布局。
- Documenter：No changes。检查 BrowserWorkspace/CSS/browserClient/NavRail/App.css/themeStore、PRODUCT 与 surface brief；普通扩展不重写现有系统。全局 DESIGN.md 缺失及既有装饰性标题栏漂移不在本轮修复或规范化。
- 最终独立 finish reviewer：ship（限定前述两项修复清单，均 resolved）。源码标签对比度：浅色 17.85:1、Vivid 17.50:1、暗色 15.48:1。此结论仅允许手动原型界面范围交付，不改变 B01 `passes=false`。
