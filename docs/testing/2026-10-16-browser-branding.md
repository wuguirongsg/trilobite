# 应用显示名与浏览器图标（experimental）

## implemented

- 浏览器对外名称为 **Tbrowser**：主 bundle 的 CFBundleName / CFBundleDisplayName、菜单、窗口标题和导航栏品牌名统一。
- 新增绿色地球与白色 T 字标图标，导出 SVG、1024px PNG 与多分辨率 ICNS。打包器复制 ICNS 并写入 CFBundleIconFile，随后沿用现有 ad-hoc 签名流程。
- 主应用保持现有 Trilobite 图标与 productName；补充 CFBundleDisplayName，并在 macOS 启动入口设置 NSProcessInfo.processName 为 Trilobite，覆盖未打包开发启动的 tlb-tauri 进程名。
- 浏览器也设置运行进程显示名。内部二进制名、bundle 路径、标识符与数据目录保持兼容。

## 验证与限制

- 图标 PNG 已实际渲染检查；ICNS 由 Pillow 生成，包含 macOS 各尺寸。
- 主应用 `cargo check --offline --bin tlb-tauri` 通过（保留原有 11 条警告）；CEF bins 严格 Clippy、构建、52 Rust 与 8 JS 测试通过。现有运行实例不会热更新 Dock 图标或名称。
- 自动审批服务恢复后，已重打包并签名浏览器；检查 CFBundleName/CFBundleDisplayName 均为 Tbrowser、CFBundleIconFile 指向实际 ICNS，包内图标字节与源文件一致。隔离原生窗口自动收起回归通过并正常退出，日志 `tlb-cef-tab-ui-ipswhfu7`。
- 主应用正式包已有 Trilobite 名称；本次主要补开发启动与 DisplayName。开发模式 Dock 最终呈现仍需重启人工确认。
