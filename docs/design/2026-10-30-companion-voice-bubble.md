# 伙伴挂件语音气泡对话框（REQ-173）

日期：2026-10-30
状态：已确认方案，实施中

## 目标

语音对话时在桌面机器人的一侧弹出半透明气泡，按角色显示用户转写与机器人回复，并允许在其中打字；
气泡在机器人四周按当前屏幕可用空间自动选边，X 或 30 秒无新内容自动收起。

同时消除一处功能重复：屏上菜单第 1 页「对话」此前调用的就是表情态轻点的 `onVoice()`，
两者完全同一条路径，改为一键唤出气泡。

## 已核对的现状

- `companion-control` 是**单窗双形态**：`compact`(118×102 逻辑，等比锁定、置顶) / `expanded`(1180×780)。
  形态切换由 Rust 的 `set_companion_window_mode` 执行，挂件尺寸记在 `CompanionWindowMemory`。
- 语音会话由窗口层 `useCompanionVoiceSession` 持有（`VoiceLoop` 采集 + `VoiceDialogue` 编排），
  挂件/工作台两处 React 子树共用同一份会话对象。
- 文本通路目前**两头都没落界面**：`loop.onText(final)` 只被拿去 `dialogue.reply()`，
  `dialogue` 的 `handlers.onText` 在挂件里是 `() => undefined`。
  `dialogue.onText("")` 表示新一轮开始，随后每次 `sentence` 事件把**累计全文**回传。

## 决策（用户 2026-10-30 拍板）

1. **气泡长在同一个窗口里**，不新开独立气泡窗口。
   理由：语音文本与 TTS 状态都在同一个 React 树里，独立窗口需要双向事件桥 + 新 html 入口 + 新的
   构建产物，而收益只是「机器人窗口尺寸不变」。
2. **30 秒自动收气泡时只收气泡**，语音会话与麦克风继续；再点机器人或菜单可唤回。
3. **会话未开始时气泡输入框只给提示**「轻点机器人开始语音对话」，不自动开麦克风。

## 窗口形态：新增第三档 `bubble`

进入气泡时窗口由 118×102 临时放大成「机器人 + 间隙 + 气泡」的包围盒：

```
方向 right： W = robotW + gap + bubbleW,  H = max(robotH, bubbleH)
方向 up：    W = max(robotW, bubbleW),    H = robotH + gap + bubbleH
```

- 机器人**屏幕位置一格不动**：窗口原点按 `robotInset` 反向补偿，
  `windowX = robotScreenX - insetX * scale`。
- 必须先解除 macOS 的 `setContentAspectRatio`（挂件等比锁）与 `COMPANION_COMPACT_MAX`，
  否则 1180 级别的尺寸会被钳回 236。
- 退出气泡按进入前记录的挂件尺寸与机器人屏幕矩形复原，不改写用户的缩放记忆。
- 气泡态不参与 `keep_companion_compact_aspect` 的兜底纠正（`memory.compact` 仍为 true，
  但新增 `bubble` 标记让 Resized 纠正在气泡态让路）。

## 选边算法（纯函数，可测）

输入：机器人屏幕矩形、气泡逻辑尺寸、当前显示器**工作区**矩形、间隙。

1. 四向可用余量：`up = robotY - workY`，`down = workBottom - robotBottom`，左右同理。
2. 能完整容纳（余量 ≥ 气泡对应边长 + gap）的方向里，取**余量最大**的一侧。
3. 都不能完整容纳时取余量最大的一侧，气泡按该方向可用空间收敛，内容内部滚动。
4. 窗口 frame 统一 clamp 回工作区；机器人侧不参与 clamp（机器人必须原地）。

## 显示时机状态机

| 触发 | 结果 |
|---|---|
| 语音会话出现首条助手回复文本 | 自动弹出 |
| 点屏上菜单「对话」页 | 手动弹出（空态给引导文案） |
| 点 X | 收起，等出现**新的**助手回复再自弹 |
| 30 秒无新内容 | 收起；输入框有焦点或草稿非空时不收 |
| 会话停止 / 切工作台 / 窗口隐藏 | 收起并复原窗口 |

「新内容」= 新的用户转写、新的助手回复段落、用户刚发送的输入。计时器在每次新内容时重置。

## 数据通路

- `useCompanionVoiceSession` 增加 `messages: { role, text }[]`、`sendText(text)`、`lastActivityAt`。
- `loop.onText(final)` → 写入用户消息 → `dialogue.reply(text)`。
- `dialogue.onText("")` → 新建一条空助手消息；`dialogue.onText(generated)` → 更新最后一条助手消息（流式累加）。
- 气泡输入框 → `sendText` → `dialogue.reply(text)`（会话必须已在进行）。

## 风险与已知取舍

- 窗口放大后，气泡与机器人之间的**空隙会吃掉桌面点击**（透明窗口仍在接收鼠标）。
  缓解：布局紧贴包围盒，不加大留白；气泡本身可关，30 秒自动收。
- 气泡态下光标跟随转头暂停（Rust 的指针 watcher 以窗口中心计算偏转，放大后中心不再等于机器人中心）。
  先按「暂停跟随」处理，后续可改为用记忆中的机器人矩形中心。
- 多显示器：仅按机器人当前所在显示器的工作区计算，跨屏拖动后需重新选边（拖动结束重算）。

## 未验证范围

- 真实 macOS 双屏 / 缩放比下的观感与键盘焦点进入气泡输入框的时序。
- 语音链路真实回复时的自动弹出时机（需要可用语音服务实测）。
