# 伙伴独立对话 MVP 实施计划

- 日期：2026-09-22
- 状态：Confirmed / Planned
- 基线提交：`d9f2062`
- 上位 UI 设计：`2026-09-20-companion-ui-and-window-system.md`

## 1. 本阶段目标

先证明伙伴智能体作为独立用户入口能够稳定完成普通 Agent 对话与完整 ReAct 执行：

1. 提供真正独立的 Tauri「Trilobite 伙伴」控制中心窗口；
2. 在窗口内维护与主 Research Agent 严格隔离的伙伴对话列表；
3. 伙伴对话直接复用现有 Research Agent 的模型、工具、授权、ChatRunSupervisor、事件流、停止和重连能力；
4. 用户能够新建、切换、持久化、归档和恢复伙伴对话，并看到完整工具调用过程；
5. 通过真实应用冒烟证明一次带工具的多轮 ReAct 对话可完成并在重开窗口后恢复。

本阶段不证明伙伴的长期自主性，只证明它是一个独立、可用、可观察的完整 Agent 对话入口。

## 2. 明确非目标

- 不接入 Research Agent 委派；
- 不实现 Direction、Concern、Workstream、OutcomeRouter 或 AchievementReview；
- 不实现定时、自主或系统事件触发；
- 不实现 Orb、Quick Panel、主动通知或独立 Companion Runtime；
- 不实现关闭应用后继续执行；
- 不实现 SNN、自我进化策略或长期伙伴记忆；
- 不为了伙伴复制第二套模型、工具、授权、运行账本或监督系统。

## 3. 最小产品形态

首版只实现既有设计中的 Companion Control Center，并把尚未实现的长期区域收起：

```text
┌──────────────────┬──────────────────────────────────────┐
│ Trilobite 伙伴    │ 当前伙伴对话                         │
│                  │                                      │
│ 对话             │ 用户 / 伙伴消息                      │
│  ├─ 对话 A       │ 思考摘要 / 工具调用 / 结果            │
│  ├─ 对话 B       │                                      │
│  └─ 已归档       │                                      │
│                  │                                      │
│ + 新对话         │ 输入区 / 停止 / 模型与项目作用域       │
└──────────────────┴──────────────────────────────────────┘
```

这是真正的独立桌面窗口，不是在主窗口上叠加 Modal。默认尺寸沿用设计基线 `1180 × 780`，最小尺寸 `960 × 640`。关闭按钮隐藏伙伴窗口，不退出 Trilobite 或中断其他会话。

## 4. 会话隔离方案

不复制第二套不兼容的对话存储。扩展现有 Conversation 元数据：

```text
namespace: main_agent | companion
```

约束：

- 旧记录缺少 namespace 时按 `main_agent` 读取；
- 主窗口只列出 `main_agent`；伙伴窗口只列出 `companion`；
- 新伙伴对话 id 使用 `companion:<uuid>`，便于运行日志和诊断识别；
- 列表、自动归档、默认检索和未读统计按 namespace 隔离；
- 消息 schema、项目绑定、模型绑定、备注、归档和消息文件格式继续复用现有协议；
- Host 仍是会话持久化权威，不使用仅 WebView 可见的 localStorage 作为真相源。

物理上可以继续使用同一 conversations 根目录；隔离由 Host 命令和 namespace 强制，而不是仅靠前端过滤。这样既满足独立列表，也避免两套 CRUD、迁移和恢复语义漂移。

## 5. ReAct 复用方案

伙伴在本阶段与 Research Agent 使用完全相同的执行通道：

```text
Companion Window
  → startChatRun(session_id=companion:<uuid>)
  → /chat/runs
  → ChatRunSupervisor
  → research_agent.run_chat
  → 同一工具注册表、项目 scope、授权门和 SSE 事件
  → Companion Window MessageBubble
```

只增加一个很小的伙伴身份提示，说明当前是用户的伙伴对话；不改变工具能力，不增加 `delegate_research`，也不引入第二个 ReAct 实现。

必须复用：

- `chatRunClient` 的启动、取消、重连和事件去重；
- `MessageBubble` 的 token、thought、tool、授权、计划和产物展示；
- Host 会话项目绑定和对话级模型绑定；
- sidecar 的项目规则、技能、工具历史、usage 和运行纪律；
- 现有 `chat_runs` / `chat_run_events` 持久账本。

## 6. 功能切片

### Slice 1：独立窗口壳

- 新增 `companion-control` Tauri window label 和独立 HTML/React 入口；
- 主窗口与托盘提供“打开 Trilobite 伙伴”；
- 已存在时只显示并聚焦，禁止重复创建；
- 关闭窗口时隐藏；真正退出应用时统一退出；
- source runtime、自定义协议和 release dist 都能加载该入口。

### Slice 2：Conversation namespace

- Rust `ConvMetaEntry` 墕 `namespace`，缺省兼容 `main_agent`；
- list/save/search/自动归档按 namespace 工作；
- TypeScript `ConvMeta` 和存储调用透传 namespace；
- 主窗口历史不出现伙伴对话，伙伴窗口不出现主 Agent 对话；
- 项目绑定、模型绑定、归档、删除和标题更新保持可用。

### Slice 3：伙伴对话 UI

- 按控制中心视觉建立左侧伙伴对话列表和主聊天区；
- 支持新建、切换、重命名、归档、恢复和删除；
- 复用 MessageBubble、输入附件、项目作用域、模型配置和停止按钮；
- 不渲染虚假的 Workstream、进度或自主状态。

### Slice 4：伙伴 ReAct 运行

- `companion:<uuid>` 会话进入现有 `/chat/runs`；
- 注入最小伙伴身份提示；
- 全量复用 Research Agent 工具面和安全边界；
- token、工具开始/结束/失败、授权、usage、取消和重连在伙伴窗口正常工作；
- 伙伴窗口与主窗口的不同 conversation 可以并行，同一 conversation 保持单活动 Run。

### Slice 5：真实应用收口

- 在真实 Tauri 应用打开独立伙伴窗口；
- 新建伙伴对话并绑定测试项目；
- 完成一次至少包含两个工具步骤的 ReAct 任务；
- 验证工具事件可见、停止/重连有效；
- 关闭并重开伙伴窗口后对话与工具历史恢复；
- 主 Agent 对话列表始终不出现伙伴会话；
- UI、Rust、sidecar 自动化测试和生产 UI 构建通过。

## 7. 完成定义

只有 Slice 1–5 全部通过，并完成真实应用冒烟，才能宣布“伙伴独立对话 MVP 完成”。单独看到窗口、模型返回文本或单元测试通过都不算完成。

完成后才进入下一阶段讨论：伙伴对 Research Agent 的一次结构化委派。自主调度和系统事件触发继续后置。
