# 决定：可见浏览器内核由 WK 迁移至 CEF

日期：2026-10-12。状态：**已批准（用户拍板）**，执行中（C1→C2）。需求：REQ-84。

## 决定

将主应用可见浏览器工作区的内核从 WKWebView 迁移到 CEF（Chromium）。以现有隔离实验
宿主 `experiments/cef-browser` 为基础，先做成可手动操作的 CEF 工作区（C1），再把主应用
左侧图标切到受管 CEF helper（C2）。保留 WK 作为回退，直至 CEF 达到手动可用性。

## 为什么

- 用户判定 WK 手动浏览「不行」（站点风控/兼容）。
- 2026-10-12 以 `TLB_CEF_URL=https://www.baidu.com/` 启动 CEF C0 探针：百度正常加载、
  未出现安全验证（证据 `experiments/cef-browser/.impeccable/review/cef-baidu-probe.png`）。
- 结论倾向「内核/UA 指纹差异」而非偶发；同刻同网对照仍建议补，但不再作为迁移阻塞。

## 边界与已知风险

- 不接入 Agent/sidecar/凭据，不改聊天与 Python 层；本轮仍限「手动操作」。
- 未验门槛随迁移带入：中文 IME、有效 sandbox（实机日志有 `process_requirement.cc`
  签名校验告警 `Code=-67030`）、Windows 最小宿主、发行签名/更新。
- CEF 默认后台组件网络/更新策略需后续评审，不得以关闭安全更新作捷径。
- 主应用图标切换前，CEF 工作区必须先达到可用（地址栏/导航），避免出现
  「没有可用浏览器」的空窗。

## 下一步

1. C1：给 CEF 宿主加工具栏/地址栏 + 前进/后退/刷新（可用工作区）。
2. C1：CEF 内中文 IME 实机验证。
3. C2：主应用图标接入受管 CEF helper + 进程管理/退出清理 + WK 回退。
4. C0/C3：sandbox 有效化、Windows 最小宿主、站点验收（百度/1688 人工登录）。
