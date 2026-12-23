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


## 用户授权修复（implemented，0.4.160 → 0.4.161）

- 修改实际使用的本机 MCP 源码 `~/mcp-servers/mcp-server-macos-use`：正常动作不恢复调用方焦点；Esc取消仍恢复。保留动作产生的跨应用切换，避免被错误切回调用方后误报handoff。外部仓库开始时工作树干净，本次只修改 `Sources/MCPServer/main.swift`、`Sources/ScreenshotHelper/main.swift`；可复现补丁保存在本仓库 `scripts/patches/`。使用已解析依赖编译到配置中的 `.build/out/Products/Release`，没有修改服务配置、授权或schema。
- Host截图恢复移除显式 `set_focus()`，显示主窗口不再主动索要键盘焦点；此部分经cargo check，当前运行的旧Host尚未加载。
- MCP窗口截图优先系统 `screencapture -l`，仅回退同一窗口的CG捕获；不扩大成全桌面。两条路径都拒绝全黑/透明图。回执明确返回 `screenshot_status: unavailable`，保留实际动作的成功状态，提示不得为补图重放动作。
- 语音单个前台请求内保留画面观察计数，不受成功shell/目录/MCP查询清理。160×100 RGB缩略图比较，忽略最多16个采样像素的微小渲染变化；与最初锚点比较，避免慢变化被相邻帧抵消。第二次无变化提示换路径，第三次在视觉推理前拒绝并终止本批后续动作与本轮循环。目标分开计数，真实画面变化可继续；新用户请求不继承停滞。它是图像近似保护，不等同于理解所有语义进展。
- 全黑、透明图在本地拒绝，不送视觉/Jev；连续三次无效图终止。提示补充真实应用身份、前台焦点和有效观察优先，以及封闭问题用questions的现有路径。主Agent的inspect_screen也获得空图拒绝，但本轮语音请求级重复保护不宣称覆盖所有主Agent循环。

### 验证

- 定向42项通过；完整语音/设备捕获/Jev/Windows捕获组合 **689 passed, 2 skipped**（128.33秒），仅既有Starlette弃用提示。新增覆盖换措辞重复、黑/透明图不进入模型、微小噪声/真实变化、目标隔离，以及穿插成功shell仍停止并跳过后续预生成调用。
- Rust `cargo check --manifest-path src-tauri/Cargo.toml`通过，保留既有13条警告；`pnpm version:check`和差异检查通过。Cargo.lock同步本包版本（此前为0.4.159）。未改前端逻辑，无额外UI构建。
- 实机临时独立MCP会话两次仅激活微信：PID14581/bundle com.tencent.xinWeChat，调用结束后仍是前台应用，验证焦点修复。测试未输入、发送或点击微信消息，结束后按测试开始时的前台应用恢复。最终回执 `/tmp/macos-use/1797993626515_open_application_and_traverse.txt`，服务日志 `/tmp/trilobite-wechat-focus-smoke.log`。
- **实际微信窗口图仍不可用**：系统截图返回 `could not create image from window`，CG路径也无有效图；具体系统权限/窗口捕获条件未确认。现在返回明确unavailable，不提供黑图，不把它算作有效观察。不能声称截图已恢复或发送已成功。
- 需要完整重启开发Host/sidecar并重连MCP以加载全部修复；未擅自终止当前应用或任务。真实麦克风/云模型“定位文件传输助手→输入→发送→读回”尚未验收，features保持原值。


## 10:46重试后的继续诊断（VERIFY，仅观察）

- 用户反馈仍看不到微信，核对 request_id=a3b56bd0-5261-4f9c-9957-37040343b498。真实原图 `~/.trilobite-dev/cache/captures/screen_20261223_104743_252.png` 菜单栏是微信，但主体是VS Code及机器人浮窗，没有微信聊天区。故不能将此轮主因描述成“图中有微信但模型漏认”。
- 已加载新MCP：服务日志不再记录恢复调用方焦点；窗口44855仍由系统截图返回 `could not create image from window`，新回执明确unavailable。新语音保护也已加载，最终一次inspect_screen返回screen_no_progress并终止循环。
- 本轮路径读图又连续三次path_outside_scope：模型试读`/tmp/macos-use/cur.png`，复制到Downloads再读，以及改读另一个/tmp文件。均未获得图片读取授权，不是视觉模型识别失败；本次不扩大目录授权，也未改代码。这类换位置重试仍浪费步骤。
- 系统设置的录屏列表显示Codex Computer Use已开启。用该独立原生CUA通道读微信主窗口：AX仍只有窗口按钮/菜单，截图为880×640白图；同一通道打开微信设置页则能正常显示设置内容。未发送、输入消息，未切换任何权限/隐私设置，已关闭测试打开的微信设置窗口。
- 这组对照高度符合微信主窗口特有的共享/截图隐藏行为，但尚未确认这台机器具体开关、触发原因。公开相同现象报告见 https://jiwenkang.com/posts/2026/wechat-screenshot-blank/ 与 https://v2ex.com/t/1258255 （第三方资料，不作本机配置证据）。
- 独立Swift探针返回preflight=false，且对所有对照应用都返回sharingState=0，不能据此断言微信独有NSWindowSharingNone。系统TCC数据库只读访问被操作系统拒绝，没有尝试提权绕过或重置权限。不同进程的授权不能互相代替。
- 区分结论：原始画面缺失已确认；主要倾向主窗口捕获/共享限制；尚未确认具体设置及各实际截图进程的完整权限归属。上次焦点/停滞修复并未证明窗口采集恢复。此轮仅诊断，版本/features不变。
