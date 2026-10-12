# Chromium 可见工作区迁移建议

状态：Proposed / planned，非 Accepted；用户询问能否替换/下一步，未授权实施。

建议保留 Tauri 主应用，增加受管 CEF helper，拥有完整左网页右可信 UI 的独立工作区窗口；避免第一版跨进程原生视图嵌套及两套消息循环混合。现有 Playwright Chromium 是逐次无头工具，CEF 运行时和可信消息桥需另集成。

顺序：C0 可行性（含 Windows 最小启动）→ C1 手动工作区 → C2 Tauri 接入/分发 → C3 网站和双平台验收。Agent 隐私/接管与同页工具仍随后推进。C0 不通过先报告阻塞，不静默改框架或放弃 sandbox。

具体建议、门槛、成本与来源见 `docs/design/2026-10-12-chromium-browser-migration.md`。本轮仅文档；无依赖下载/运行代码修改，无 Sprint/features 变化，现有 B01 仍 false。
