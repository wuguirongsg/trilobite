# 伙伴智能体独立 UI 与常驻窗口系统设计

- 日期：2026-09-20
- 状态：**Proposed / UI execution baseline，待 PLAN**
- 关联设计：`2026-09-19-companion-agent-executable-design.md`
- 概念图：`../assets/2026-09-20-companion-ui-concept.png`
- 概念图生成提示：`../assets/2026-09-20-companion-ui-concept.prompt.md`
- 本次范围：伙伴智能体的窗口形态、信息架构、对话隔离、主动提醒和桌面生命周期；未实现运行代码，未修改 `features.json`

![伙伴智能体独立悬浮入口、快速面板与控制中心概念图](../assets/2026-09-20-companion-ui-concept.png)

---

## 1. 结论

采用用户提出的方向：

1. 伙伴智能体拥有独立于主窗口的桌面入口；
2. 平时表现为类似 Siri 的安静悬浮图标；
3. 点击后打开轻量快速面板；
4. 需要完整操作时打开独立的“Trilobite 伙伴”控制中心窗口；
5. 伙伴有自己独立的对话列表、会话存储和历史检索；
6. 关闭主窗口不等于停止伙伴；伙伴可继续由系统托盘/菜单栏 Host 托管运行；
7. 伙伴 UI 独立，但凭据、权限、审计和不可变监督边界不另起一套。

该形态比把伙伴塞进现有主窗口更符合产品定位：主窗口是用户主动打开的工作空间与执行 Agent；伙伴是长期在场、主动感知和持续推进的经理。

独立不等于完全割裂：两者共享经授权的 UserContext、项目绑定、Artifact、Capability Grant 和审计账本，但不共享默认会话列表，不把一个界面的内部状态偷偷注入另一个界面。

---

## 2. 产品心智模型

```text
主窗口 Agent
= 用户主动进入的工作台
= “我现在要做一件事”

伙伴智能体
= 长期在场的目标管理者
= “这些方向我一直替你关注和推进”

Research Agent
= 伙伴或用户调度的执行者
= “在明确边界内实际取证、分析和执行”
```

因此 UI 不能只是把现有 Agent 页面复制到第二个窗口：

- 主 Agent 首屏可以是输入框；
- 伙伴首屏必须是“正在关注什么、推进了什么、需要你决定什么”；
- 对话在伙伴中是解释、纠正和协商入口，不是长期状态的唯一载体；
- Research Agent 的工具运行显示在 Workstream 活动轨迹，不进入伙伴对话列表冒充对话。

---

## 3. 进程与窗口架构

### 3.1 推荐架构

```text
Tauri Host / Tray Supervisor（常驻、不可由伙伴修改）
├── Main Window                    主工作台，可关闭/隐藏
├── Companion Orb Window           无边框悬浮图标
├── Companion Quick Window         点击图标后的快速面板
├── Companion Control Window       完整独立控制中心
├── Companion Runtime Process      持续管理 Direction/Workstream
└── Research Agent Worker/Run      按需启动的执行任务
```

“独立常驻进程”建议实现为由现有 Host 管理的 Companion Runtime 子进程或独立运行单元，而不是第二套完全独立的 Trilobite 应用：

- 主窗口可以不存在，Companion Runtime 仍然运行；
- Host 仍持有凭据读取、授权、审计、崩溃恢复和退出权；
- Companion Runtime 崩溃时可单独重启，不拖垮主窗口；
- Research Agent 由伙伴按 DelegationTask 唤醒，不需要持续占用模型；
- 不复制 Keychain、代际指针、评测基线或能力授权实现。

### 3.2 关闭与退出语义

| 用户动作 | 结果 |
|---|---|
| 关闭主窗口 | 隐藏主工作台；伙伴继续运行 |
| 关闭伙伴控制中心 | 隐藏完整窗口；悬浮图标和伙伴继续运行 |
| 隐藏悬浮图标 | 图标消失；菜单栏/托盘仍可打开；伙伴继续运行 |
| 暂停伙伴 | 不发起新 Workstream/Delegation；保留状态并继续接收必要结果 |
| 停止伙伴 | 停止 Companion Runtime；保留可恢复状态 |
| 退出 Trilobite | Host、伙伴和所有受管 worker 安全退出 |
| 系统登录时启动伙伴 | 用户显式开启后，Host 以后台模式启动，不显示主窗口 |

macOS 上点击关闭按钮默认隐藏窗口而非退出常驻 Host；菜单中的“退出 Trilobite”才是真正终止。Windows/Linux 对应使用系统托盘语义。

### 3.3 生命周期状态

```text
disabled → starting → idle ↔ working ↔ waiting
                         │          │
                         ├─ needs_user
                         ├─ paused
                         ├─ offline/degraded
                         └─ faulted → recovering
```

窗口只是状态视图，不能作为伙伴运行与否的权威来源。所有窗口关闭后，状态仍由 Companion Runtime 和持久化账本维护。

---

## 4. 四个用户界面层级

### 4.1 悬浮图标 Companion Orb

尺寸建议：默认 52–60 px，可选紧凑 40 px。无边框、可拖拽、吸附屏幕边缘，记录每个显示器的位置。

视觉不是拟人头像，也不模仿 Siri 商标；使用 Trilobite 自己的“甲壳/神经脉冲”抽象符号。

| 状态 | 表现 |
|---|---|
| idle | 极弱呼吸光，不持续旋转 |
| working | 外环缓慢流动，避免高频动画 |
| needs_user | 右上角琥珀色圆点和数量 |
| milestone | 一次性绿色扩散，随后恢复 idle/working |
| paused | 灰色静态环 |
| offline/faulted | 红色细点，不闪烁 |

交互：

- 单击：切换 Quick Panel；
- 拖拽：移动并自动吸附最近屏幕边缘；
- 右键/长按：打开菜单（打开控制中心、暂停、隐藏图标、设置、退出）；
- 不使用双击作为唯一入口，避免可发现性和无障碍问题；
- 拖动超过阈值时不得误触打开；
- 全屏演示、游戏或勿扰模式下默认隐藏或降低层级；
- 支持“始终置顶 / 仅桌面显示 / 自动隐藏”三种偏好。

### 4.2 Quick Panel

点击 Orb 后在其附近打开 360 × 520 左右的无边框面板。它用于 10 秒内完成一次查看或轻量操作，不承载完整管理。

信息顺序：

1. 伙伴状态：正在工作、等待、暂停或降级；
2. 当前最重要的一个 Workstream：方向、状态、最近进展、下一步；
3. “需要你”：最多展示一个最高优先级决策；
4. 轻量输入：“告诉伙伴……”；
5. “打开控制中心”。

允许的快速动作：

- 查看一个关键进展；
- 稍后提醒；
- 选择已被压缩成 2–3 个清晰选项的决策；
- 暂停/恢复；
- 输入一句纠正或新方向；
- 跳转到完整详情。

不在 Quick Panel 中展示完整历史、工具日志、大段报告、复杂权限说明或多层设置。

### 4.3 Companion Control Center

完整独立窗口，建议默认 1180 × 780，最小 960 × 640。可以与主窗口并排存在，拥有独立 Dock/任务栏窗口身份，但仍属于同一 Trilobite 应用和 Host。

桌面布局：

```text
┌──────────────┬────────────────────────────┬──────────────────┐
│ 伙伴导航      │ 主内容：方向与推进           │ 情境对话/详情      │
│              │                            │                  │
│ 首页          │ 今天，伙伴正在推进           │ 和伙伴对话         │
│ 推进中        │ Workstream cards           │ 当前事项上下文      │
│ 需要你        │ 最近里程碑                  │ 输入框              │
│ 对话          │ 维护观察                    │                  │
│ 记忆与理解     │                            │                  │
│              │                            │                  │
│ 伙伴对话      │                            │                  │
│ + 新对话      │                            │                  │
└──────────────┴────────────────────────────┴──────────────────┘
```

窗口宽度不足 1100 px 时，右侧情境对话收成抽屉；不足 820 px 时左导航收为图标栏。不能简单缩小成三列拥挤布局。

### 4.4 系统通知与菜单栏/托盘

系统通知只用于：

- 需要用户价值判断或权限；
- 有会改变决策的重要发现；
- 里程碑完成；
- 失败且无法自动恢复；
- 用户约定的时间提醒。

通知提供“查看”“稍后”“暂停此方向”等安全动作，不在通知中直接确认高风险操作。

菜单栏/托盘始终提供：运行状态、打开 Quick Panel、打开控制中心、暂停/恢复、隐藏/显示 Orb、设置、退出。

---

## 5. 控制中心信息架构

### 5.1 首页

首页不是欢迎页，也不以大输入框为核心。默认展示：

- 今日简报：伙伴当前运行状态、活动 Workstream 数、需要用户数；
- 首要推进：最多 3 张 Workstream 卡；
- 需要你：清晰说明为什么必须由用户决定；
- 最近里程碑：完成内容、证据和 AchievementReview；
- 维护观察：当前没有动作但保持监测的 Direction；
- 最近伙伴消息：只显示真正需要阅读的沟通。

### 5.2 推进中

按 Direction 分组，状态筛选包括：定向中、推进中、验证中、反思中、等待条件、维护观察、已暂停。

Workstream 卡至少包含：

```text
Direction / 当前 horizon
为什么与用户有关
当前采用的暂定解释与置信
状态与持续时间
最近完成的真实动作
证据/产物
下一步将自动做什么
唤醒条件或阻塞原因
```

点击进入详情页：

- Overview：目标、固定成功标准、约束；
- Timeline：ManagerDecision、Delegation、ResearchOutcome、授权和恢复；
- Evidence：事实、推断、反证、Artifact、回执；
- Reflection：AchievementReview、残余缺口和 successor；
- Conversation：与该 Workstream 关联的伙伴对话。

### 5.3 需要你

“需要你”是独立队列，不混在聊天未读里。每项必须回答：

- 伙伴已经自行查过什么；
- 为什么仍不能自主决断；
- 用户需要决定的是价值、事实还是权限；
- 每个选项的后果；
- 不处理时伙伴会等待、采用安全默认还是停止。

低风险偏好选择可直接操作；高风险/不可逆授权必须进入完整确认页。

### 5.4 对话

伙伴拥有独立于主 Agent 的对话空间：

- 普通伙伴对话：讨论方向、纠正理解、问进展；
- Workstream 对话：围绕一个持久推进事项；
- 里程碑回顾：讨论 AchievementReview 和下一 horizon；
- 系统生成的通知不是对话，除非用户回复后转成一条对话。

对话页面仍可使用熟悉的消息流和输入框，但顶部固定显示其关联 Direction/Workstream，避免聊天与长期状态脱节。

### 5.5 记忆与理解

展示伙伴对用户的可纠正理解：

- 用户明确目标与方向；
- 当前有效约束；
- 偏好与不希望被打扰的规则；
- 伙伴正在使用的推断及其置信；
- 被取代、争议或停用的理解。

用户可以纠正、停用或查看来源。未确认心理推断和敏感画像不得出现。

---

## 6. 伙伴对话与主 Agent 对话的隔离

### 6.1 结论

伙伴对话列表应独立。原因：

- 两种对话的责任不同：主 Agent 面向一次任务执行，伙伴面向长期方向管理；
- 混在一起会让用户分不清某条对话是否仍在后台推进；
- 伙伴需要独立未读、主动消息、Direction/Workstream 关联和检索排序；
- 主 Agent 的大量临时执行对话不应污染伙伴的长期关系历史。

### 6.2 数据契约

建议在统一 Conversation 基础协议上增加明确 namespace，而不是复制一套不兼容 schema：

```text
Conversation
- id
- namespace: main_agent | companion
- owner_runtime
- direction_id?
- workstream_id?
- project_binding?
- messages[]
- created_at, updated_at, archived_at?
```

规则：

- UI 列表默认严格按 namespace 隔离；
- 历史检索默认不跨 namespace；
- UserContext 可共享已确认事实，但必须保留来源；
- 用户可显式“引用主 Agent 对话到伙伴”或“交给主 Agent 深入执行”；
- 交接通过稳定引用和摘要完成，不复制整段聊天伪造同一会话；
- 删除原始对话时，派生引用按既有记忆删除/降级规则处理。

### 6.3 Research Run 不是伙伴对话

伙伴调用 Research Agent 后：

- 工具调用、进度和结果进入 Workstream Timeline；
- 伙伴在需要时把结果综合成一条用户可读消息；
- 不为每个后台 Research Run 自动创建一条伙伴对话；
- 用户点击某次运行可以打开证据详情，但不会污染对话列表。

### 6.4 三方消息在 UI 中如何出现

用户实际看到两套对话和一套执行轨迹：

| 关系 | UI 载体 | 是否是对话列表 |
|---|---|---:|
| 用户 ↔ Research Agent | 主窗口 `main_agent` conversation | 是 |
| 用户 ↔ Companion | 伙伴窗口 `companion` conversation | 是 |
| Companion → Research Agent | Workstream 中的 Delegation 卡、进度与 Outcome | 否 |

伙伴对话中可以出现结构化系统卡：

```text
已委派给 Research Agent
目标：验证重启后能否继续推进
状态：正在读取运行账本
查看执行轨迹 · 取消 · 在主工作台接管
```

不能把 Research Agent 的运行轮次逐条复制成“伙伴发言”。最终由伙伴在收到 ResearchOutcome 后生成一条面向用户的综合消息，并附“查看协作记录与执行轨迹”入口；但这不意味着过程对用户隐藏。

点击入口打开只读 `DelegationTrace Viewer`，提供五个视图：

| 视图 | 内容 |
|---|---|
| 对话 | Companion 与 Research Agent 实际发送的 instruction/question/answer/amendment/outcome，按时间顺序展示 |
| 上下文 | 创建任务时的目标、成功标准、停止条件、已注入指令、Context ref 清单及可展开快照 |
| 工具 | 两个 Agent 的工具名、参数、状态、耗时、脱敏结果和错误 |
| 证据 | Evidence/Artifact/receipt 引用及它们支持的结论 |
| 运行信息 | run/delegation id、模型、usage、版本、取消/暂停/stale 原因 |

默认视图只显示易读的协作往返；用户可以切换“全部事件”查看完整的持久化交互。所谓完整是指模型实际收到的可审计输入、Agent 对外发出的消息和工具事件，不包括模型供应商不返回的隐藏思维链、凭据、访问令牌或受保护监督指令；敏感字段显示脱敏占位与审计原因。

`DelegationTrace` 不是第三套普通对话：它不可直接发送消息、不出现在对话列表，也不具有独立长期目标。用户要介入时可以在伙伴对话中补充要求，形成 TaskAmendment；或者选择“在主工作台接管”。

Research Agent 在后台遇到阻塞时，UI 先显示为 Workstream 的 `BlockedRequest`。只有 Companion 判断确实需要用户时，才进入“需要你”队列；用户不会同时收到伙伴和 Research Agent 的两份澄清问题。

### 6.5 接管与返回

用户可以从 Delegation 卡选择“在主工作台接管”：

1. 后台 run 在安全边界暂停；
2. 主窗口创建新的 `main_agent` conversation；
3. 通过引用带入 DelegationTask、已有证据、工具回执和剩余问题；
4. 用户与 Research Agent 直接协作；
5. 完成后将 Outcome ref 返回原 Workstream；
6. Companion 继续负责长期 Direction 和下一步，而不是与前台 Research Agent 同时执行。

接管不是把一条伙伴 conversation 迁移成主 Agent conversation；两者 ID、所有者和历史保持独立。

---

## 7. 主动沟通规则

### 7.1 Orb 不承担完整通知

Orb 只表达“有状态变化”，不持续播放动画或弹文字气泡。用户可从颜色和 badge 感知：工作中、需要我、完成、暂停或故障。

### 7.2 未读与待决策分开

- 绿色/中性数字：伙伴有新进展；
- 琥珀色数字：需要用户决定；
- 红色点：运行故障；
- 不把后台工具日志计为未读。

### 7.3 打扰策略

默认打扰等级：

1. 静默更新控制中心；
2. Orb badge；
3. 系统通知；
4. 紧急通知——仅用户明确配置的高优先级方向。

每个 Direction 可独立设置通知级别、静默时段和摘要频率。`not_now` 只延迟本次提醒，不删除方向。

---

## 8. 关键交互流程

### 8.1 首次开启

```text
设置中开启伙伴
→ 解释常驻、权限、数据与退出语义
→ 选择是否登录时启动
→ 选择 Orb 显示方式
→ 给出一个方向或允许伙伴从现有项目发现候选
→ 伙伴进入 Orientation Loop
→ Orb 显示 working，Quick Panel 可查看首个定向进展
```

首次开启不要求用户定义完整目标、任务清单和验收标准。

### 8.2 从主动提醒到用户决定

```text
后台发现需要价值判断
→ Workstream = needs_user
→ Orb 琥珀 badge + 系统通知
→ 用户点击 Orb
→ Quick Panel 展示已完成取证与 2–3 个选项
→ 简单选择直接完成；复杂/高风险进入控制中心确认页
→ 伙伴恢复 Workstream 并继续推进
```

### 8.3 从伙伴交给主 Agent

```text
伙伴识别到适合前台深度协作的任务
→ 用户选择“在主工作台打开”
→ 创建显式 handoff：目标、约束、证据、Workstream ref
→ 主窗口打开独立 main_agent conversation
→ 执行结果以 Outcome ref 回到伙伴
→ 伙伴继续管理长期 Direction
```

### 8.4 关闭主窗口后继续

```text
用户关闭主窗口
→ Host 保留托盘与 Companion Runtime
→ 已授权后台 Research Run 继续
→ 伙伴只在关键节点通知
→ 用户点击 Orb 打开 Quick Panel/Control Center
```

---

## 9. 视觉系统

沿用当前 Trilobite 主窗口：

- 明亮的蓝灰/暖白背景；
- 深蓝黑主文字；
- 绿色表示主动推进和健康；
- 琥珀色只表示“需要用户”；
- 蓝灰表示维护观察；
- 红色只表示错误或风险；
- 细边框、低对比阴影、12–16 px 圆角；
- 信息密度比营销产品高，但不做 IDE 式满屏日志。

伙伴专属差异：

- 顶部持续状态文案而非模型名称；
- Workstream 状态环替代普通聊天气泡图标；
- 轻微呼吸/流动动画表达生命状态；
- 动画必须支持 `prefers-reduced-motion`；
- 不使用夸张拟人表情、眼睛、语音波形或霓虹科幻球。

---

## 10. 无障碍与桌面行为

- Orb、Quick Panel 和控制中心全部可键盘到达；
- 提供全局快捷键打开/隐藏 Quick Panel，默认不抢占常用系统组合；
- 所有状态不能只靠颜色表达；
- 屏幕阅读器朗读“伙伴正在工作 / 需要 2 项决定”等语义；
- 200% 缩放下 Quick Panel 改为可滚动且不截断关键动作；
- 多屏移动、拔插显示器和分辨率变化后保证窗口回到可见区域；
- Orb 不遮挡 Dock、菜单栏、任务栏和系统关键控件；
- 默认不抢焦点；用户点击输入框后才取得键盘焦点；
- 用户开始屏幕共享时可一键隐藏 Orb 和敏感通知预览。

---

## 11. 错误、降级与恢复

| 状态 | UI 行为 |
|---|---|
| 模型不可用 | 保留方向与工作流；显示“暂时无法继续推理”，不伪造进展 |
| Research Agent 失败 | 卡片显示已尝试、失败原因、自动恢复策略或需要用户 |
| Companion Runtime 重启 | Orb 显示 recovering；恢复后按持久状态继续，不重复副作用 |
| Host 不可用 | Orb 不应成为失去监督的孤儿进程；自动退出或只读降级 |
| 网络离线 | 本地工作继续；网络任务 waiting，恢复后按幂等键续接 |
| 主窗口升级/重载 | 不影响 Companion Runtime 与 Orb 所有权 |

---

## 12. 实施切片

### Slice A：多窗口壳与生命周期

- Tauri Host 后台/托盘模式；
- Orb、Quick Panel、Control Center 三个 window label；
- 单实例、位置持久化、多屏恢复、关闭/退出语义；
- Companion Runtime 独立健康与重启。

### Slice B：独立伙伴对话

- Conversation namespace；
- 伙伴专属列表、未读、归档和检索；
- 主 Agent ↔ 伙伴显式 handoff；
- Research Run 不进入对话列表；
- Delegation/Progress/Blocked/Outcome 卡片和“主工作台接管”流程。

### Slice C：控制中心首页与 Workstream

- 首页、推进中、需要你、Workstream 详情；
- Timeline/Evidence/Reflection；
- 维护观察和 AchievementReview。

### Slice D：Quick Panel 与主动通知

- Orb 状态机和 badge；
- Quick Panel；
- 通知等级、静默时段、not_now；
- 系统通知深链。

### Slice E：记忆与理解、可访问性收口

- UserClaim/Direction 可视化和纠正；
- 动画降级、键盘、读屏、多屏、缩放；
- 崩溃恢复和端到端验收。

---

## 13. 验收标准

1. 主窗口关闭后，伙伴继续运行，Orb/托盘仍能打开 Quick Panel 与控制中心。
2. “退出 Trilobite”能终止 Host、Companion Runtime 和所有受管 Research worker，无孤儿进程。
3. Orb 在 idle/working/needs_user/paused/faulted 状态下可辨认但不过度打扰。
4. 用户从 Quick Panel 可在 10 秒内确认当前最重要事项、最近进展和是否需要自己。
5. 控制中心首页首先展示 Workstream，而不是空聊天输入框。
6. 伙伴对话与主 Agent 对话列表、未读和默认检索严格隔离。
7. 显式 handoff 后，两侧可以通过稳定引用查看来源与结果，不复制或混淆会话身份。
8. Research Agent 后台运行只出现在 Workstream Timeline，不自动生成伙伴对话。
9. Delegated Research Run 的 BlockedRequest 先回到 Companion；只有 Companion 判断必要时才生成一项“需要你”，用户不会收到两个 Agent 的重复提问。
10. 用户选择“在主工作台接管”时，后台 Delegation 先暂停，再创建独立 main_agent conversation；两边不会同时执行同一目标。
11. 用户可以从 Delegation 卡打开只读 Trace Viewer，查看完整的 Agent 往返、上下文清单、工具参数/结果、证据与运行元数据；敏感信息和隐藏思维链不会泄露。
12. 伙伴自己调用工具和委派 Research 使用统一的工具事件 UI；每条记录清楚标出 actor，用户能够判断是谁执行了动作。
13. 需要用户的事项独立排队，能说明伙伴已做的工作、为什么不能自主决定和不处理的后果。
14. 关闭控制中心不会停止伙伴；暂停伙伴不会丢失 Workstream；重启不会重复外部副作用。
15. 多屏、缩放、减少动画、键盘和读屏验收通过。
16. UI 不把概念状态、模型自述或普通工具日志表述为真实进展。

---

## 14. 本次设计裁决

1. 接受“独立悬浮入口 + 独立控制中心 + 独立伙伴对话列表”。
2. UX 和会话空间独立，Host 监督、凭据与授权边界共享。
3. 关闭主窗口不停止伙伴；真正退出应用才停止全部受管进程。
4. Orb 只负责状态与入口；Quick Panel 负责轻量处理；Control Center 负责完整管理。
5. Workstream 是控制中心主对象，对话是协作入口，Research Run 是活动轨迹。
6. 伙伴对话使用统一 Conversation 协议下的独立 namespace，避免复制两套不兼容基础设施。
7. 第一版同时实现托盘退路；用户隐藏 Orb 后仍可找到伙伴。
8. 用户侧有两套可写对话；Companion ↔ Research Agent 的自然语言往返完整进入可审计的只读 DelegationTrace，不建立第三套普通 Conversation。
9. Companion 与 Research Agent 使用同构 ReAct/工具 UI；具体任务优先委派是提示行为而非角色权限限制，轨迹必须标明实际 actor。
