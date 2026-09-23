# ADR：伙伴采用独立悬浮入口、控制中心与对话空间

- 日期：2026-09-20
- 状态：Accepted as UI design baseline / 未实现、未排期
- 详细设计：`../../../docs/design/2026-09-20-companion-ui-and-window-system.md`
- 概念图：`docs/archive/companion-pre-reset-2026-09-23/assets/2026-09-20-companion-ui-concept.png`

## 背景

伙伴智能体已经被定义为跨时间常驻的目标管理者和推进者。若继续把它放在主 Agent 页面中，用户会把它理解为另一个按消息触发的聊天入口，也难以表达主窗口关闭后仍持续感知、推进和提醒的运行语义。

## 决策

1. 伙伴提供独立 Companion Orb、Quick Panel 和 Companion Control Center 三层窗口。
2. 主窗口关闭后，Host 与 Companion Runtime 可以继续运行；退出 Trilobite 才终止所有受管进程。
3. 伙伴对话使用统一 Conversation 协议下的独立 `companion` namespace，列表、未读和默认检索与 `main_agent` 隔离。
4. Control Center 以 Direction/Workstream、需要用户、里程碑和维护观察为主；对话是协作入口，不是长期状态权威。
5. Research Agent 的后台运行进入 Workstream Timeline，不为每个 run 自动创建伙伴对话。
6. UI 和运行单元独立，但凭据、Capability Grant、审计、崩溃恢复和不可变监督层继续由 Host 统一控制，不建立第二套监督系统。
7. Orb 可隐藏，菜单栏/托盘始终提供退路；通知只用于重要成果、真实阻塞、用户决策和故障。

## 结果

- 下一次 PLAN 按多窗口壳与生命周期 → 独立伙伴对话 → Workstream 控制中心 → Orb/Quick Panel/通知 → 记忆与无障碍拆分。
- 首版必须同时验证关闭主窗口继续运行、真正退出无孤儿进程、会话 namespace 隔离和 Research Run 不污染对话列表。
- 本次只形成 UI 设计和概念图，不修改 `features.json`。
