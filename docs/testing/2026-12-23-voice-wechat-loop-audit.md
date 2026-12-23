# 微信发送任务反复识屏诊断

状态：VERIFY / confirmed observations；修复 planned，未修改运行代码或重试发送。

## 范围

用户要求解释机器人给文件传输助手发送“你好”失败。核对本机 2026-12-23 10:17–10:26 的 voice-turns、MCP audit、sidecar process.log 与缓存截图；未操作微信。

## 已确认

- thread_id=cbe277670d0443e5bceb47e290ebd73b；首次 request_id=213319c4-fb28-4486-b74f-648fea1bb560，重试=7d541c3f-51de-4d1c-aac7-4ec8523902ef。
- MCP audit 在该时段记录五次调用：四次 open（一次中文 identifier “微信”发现失败），一次 click(x=633,y=246,pid=14581)。未见输入文字或 Return 发送调用。首次回合被停止，没有 assistant 工具摘要落入 voice-turns，不能由此认为底层没有执行记录。
- process.log 同一 open 操作先记录 `application 'WeChat' active (pid: 14581)`，收尾又记录 `restored focus to 'tlb-tauri' (PID 22154)`；三次成功 open 均如此。它解释了应用树显示窗口存在、但接下来的桌面画面没有微信的矛盾。焦点恢复是直接证实的干扰；无法仅凭日志排除其他窗口层级问题。
- 10:25 重试共九次工具调用：路由、加载包、两次目录、open、两次 shell 读树、inspect_screen、shell 激活/窗口状态查询；未走到输入和发送。inspect_screen 花费 26599ms；前一解释回合的一次识屏花费 20909ms。识屏成本放大了停滞。
- 保存的 screen_20261223_102543_207.png 实际是 WPS 加机器人/对话浮窗，无微信。MCP 自己生成的 1797992716963_open_application_and_traverse.png 显示全黑，不能作为有效微信观察；黑图具体成因未定。
- 对应 AX 文本虽然有 155 个元素，主要为菜单和窗口按钮，缺少有效聊天区/输入框目标；不能将遍历成功当成可执行发送。
- 当前 device_capture.py:350–374 的 desktop 截图仅请求窗口避让后全屏采集，再恢复窗口；target=app 也不是指定微信的窗口捕获。现场浮窗仍进入截图，说明当前避让结果不足以保证机器人浮窗全隐藏，具体窗口归属待查。

## 诊断与后续

主要故障链为：激活微信 → MCP收尾恢复Trilobite焦点 → 全桌面观察看不到微信 → 再次找窗口/识屏。执行策略没有及时用窗口标识、前台应用及有效截图化解矛盾，导致反复检查且未推进发送。

修复方向（planned）：核对MCP焦点恢复策略；动作与观察绑定同一目标窗口；拒绝黑图和无效AX树；对没有新证据的重复观察提供停滞处理；停止/中断也保存本轮工具证据。需另行实现并做原生闭环验收，不预先标记features通过。

本次未重新发送消息；未修改版本及features。
