# 机器人语音回退到12次精简实现

日期：2026-11-06。状态：implemented rollback；原生语音待重新加载后复测。版本：0.4.39 → 0.4.40。

## 用户授权与范围

用户明确要求回退本会话改动到最初12次限制、精简提示词的语音实现，保留期间独立修改的机器人UI。

基线是首次长程执行提交 `ff3018f1` 的父提交 `f4a2f94a`。仅恢复该基线中的17个运行/测试文件，并删除本会话新增的 `voice/foreground.py`、`voice/robot.py` 与实验测试 `test_voice_robot.py`；恢复原 `test_voice_b_offer.py`。没有重置分支、回退其他提交、删除本地历史或改真实任务状态。

- 恢复精简 `voice/react.py`、原 `TOOL_PROMPT`、12次工具预算/12轮模型限制及额度耗尽后征询用户再交B的原有机制。
- 恢复 `dialogue.py` 直接使用原语音LLM（none/512）、原流式回复、普通异步工具生命周期和B桥/通知入口；不再进入共享主Agent/full工具执行。
- 移除新增机器人后台/前台执行适配、原请求书签、全工具注入、独立原子工具适配、后加的等待/重试特殊策略；主ReAct、ChatRequest和通用重试恢复基线。
- Host只回退本会话新增的机器人执行会话注册配套，原B语音会话注册保留。
- 前端只回退本会话配套修改的 `ui/src/lib/voice/dialogue.ts` 及其测试；这属于语音协议接线，不涉及机器人视觉组件。

## UI保留证据

`git diff --exit-code HEAD -- ui/src/components/companion src-tauri/src/lib.rs` 在回退后通过，证明外观组件/样式/手势及原生窗口配置与回退前相同。

以下独立提交保留：`fdfefe9f`（非活动窗口首点响应）与 `75e986b1`（屏幕拖窗、鼠标滚轮翻页）。期间更早的机器人外观、字幕与语音设置UI也未回退。

## 验证

- 指定运行与语音协议文件与 `ff3018f1^` 的 `git diff --exit-code` 通过：是恢复原实现，不是只改一个12常量。
- 后端组合463 passed：全部voice（包括恢复的B确认委托测试）、通用重试、主工具轮数/DSML、共享B/执行控制/审批/嵌套父策略和上下文。
- 前端172 passed：语音及保留的屏幕拖动/滚轮与RobotHandle回归。
- Host会话25 passed；UI类型/生产构建、版本检查及debug包构建通过：`target/debug/bundle/macos/Trilobite.app`。

原实验说明/验证文档保留为历史，不再代表当前运行状态；对应feature保留passes=false并标明已回退。实验SQLite/会话与执行历史不删除、不重放；B已有任务和当前应用未自动启停。

新包需完整退出旧应用后再打开，确保Host、UI、Python一起重新加载。代码与自动化验证不等于已恢复真实供应商容量，实际问候/天气/插话需重新测试。
