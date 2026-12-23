# 本机 macOS MCP 兼容性补丁

用户授权：2026-12-23微信发送停滞修复。补丁已经应用至本机 `/Users/wuguirong/mcp-servers/mcp-server-macos-use` 并编译，不是待应用清单。

- `macos-use-preserve-action-focus.patch`：正常动作保留其产生的前台应用，取消仍恢复。
- `macos-use-valid-window-capture.patch`：指定窗口系统截图、同窗口回退、拒绝全黑/透明图。
- `macos-use-report-capture-status.patch`：明确截图可用性，区分动作回执，避免重放。

换机器或恢复到上游未修改版本后，在该MCP源码根目录依次 `git apply --check <补丁绝对路径>`、`git apply <补丁绝对路径>`；已应用的环境不要重放。编译命令：

```sh
xcrun --toolchain com.apple.dt.toolchain.XcodeDefault swift build -c release --disable-automatic-resolution --skip-update
```

本机配置的可执行文件位于 `.build/out/Products/Release/mcp-server-macos-use`，辅助程序应在同目录。重新连接服务才会替换已运行的旧进程。补丁不修改服务schema/授权，不自动请求系统权限，不进行消息发送。窗口截图不可用仍需如实报错，不能把本补丁视为屏幕录制授权或所有应用兼容性保证。实机证据与限制见 `docs/testing/2026-12-23-voice-wechat-loop-audit.md`。
