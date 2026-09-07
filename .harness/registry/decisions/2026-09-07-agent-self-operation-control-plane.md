# ADR：智能体自操作采用受监督的应用控制平面

- 日期：2026-09-07
- 状态：Proposed
- 详细设计：`docs/design/2026-09-07-agent-self-operation-control-plane-design.md`

## 背景

Trilobite 已能通过 Sidecar 工具和 Host API 读取、修改工作区文件与项目元数据，但导航页面、打开文件、切换设置页和发送聊天消息仍主要由 React 组件内的用户事件触发。产品希望智能体能够操作 Trilobite 自身，同时不能让被操作的智能体绕过监督器、凭据、预算、评测或不可逆副作用边界。

现有代码已提供可复用基础：`useUiStore.setView` 负责安全导航，`useFileStore.openFile` 负责文件打开及未保存确认，`AgentPanel` 通过唯一 `/chat` 入口启动对话，且已有 `inknote:agent-draft` 等应用事件。但这些能力尚未形成可被 Sidecar 调用、校验和审计的统一控制协议。

## 决策

### 1. 区分“自操作”与“自修改”

- 自操作：在当前应用能力范围内导航、展示内容、排队消息、读取设置或提出设置变更；
- 自修改：修改提示词、技能、工具路由、代码或代际版本，继续走隔离工作树、评测、晋升和回退系统；
- 自操作权限不得隐式扩大自修改权限，也不得触达最小不可变监督层。

### 2. 内部动作优先使用类型化控制协议

建立 `AppAction`/`AppCommand` 控制面，首批候选动作：

- `navigation.open_view(view, tab?)`
- `workspace.open_file(relative_path, line?)`
- `chat.queue_message(content, conversation_id?, reason)`
- `settings.read(section, keys?)`
- `settings.propose_change(section, patch, reason)`
- `autonomy.open_panel()` / `autonomy.pause()`

Sidecar 工具只提交动作意图；Tauri Host/Supervisor 负责 schema 校验、权限策略、审计和动作分发；React 端由统一 action bridge 调用现有 store/service，执行后返回结构化 receipt。内部能力不依赖坐标点击、OCR 或 DOM 选择器。

### 3. 自发消息必须通过异步 Outbox，禁止同步递归调用

智能体不得在当前 `/chat` run 内再次同步调用 `/chat`。`chat.queue_message` 只写入持久化 outbox，在当前 run 结束且调度器确认条件满足后启动新 turn。每条消息记录 `origin=agent|autonomy`、`parent_run_id`、`reason`、`depth`、去重键和预算。

必须具备最大连续自发 turn、冷却时间、重复内容检测、token/时间预算、全局暂停和可见的停止入口，防止模型自言自语形成无限循环。普通后台观察结果优先进入自主事件/议程；只有需要模型继续推理或值得通知用户时才排队消息。

### 4. 按风险分级授权设置动作

- L0 自动允许：打开页面、切换面板、打开工作区内文件、滚动/聚焦等可逆展示动作；
- L1 允许但审计：主题、布局等低风险可逆偏好；
- L2 先提议并由用户确认：模型/Provider 切换、工具启停、网络搜索策略、Git 行为、自主预算上调等会改变能力或成本的设置；
- L3 永不授予被控智能体：读取/修改凭据、授权边界、监督器、评测基线、晋升/回退实现、审计记录，以及代表用户执行不可逆外部副作用。

设置写入必须调用与设置 UI 相同的领域 service/command，而不是直接修改配置文件或模拟表单操作。

### 5. GUI 自动化只作为外围能力

视觉点击适合外部没有 API 的软件和端到端测试，不作为 Trilobite 内部自操作的主路径。若以后接入，必须运行在单独权限域，使用窗口身份校验、动作白名单、截图证据与用户可随时接管机制。

## 分阶段建议

1. MVP：只读 `app.get_state`，以及 L0 的 `open_view`、`open_file`、`open_settings_tab`；
2. 第二阶段：持久化 `chat.queue_message`、调度器唤醒、循环保护和审计回执；
3. 第三阶段：`settings.read` 与 `settings.propose_change`，先覆盖低风险设置；
4. 后续：在明确需求下增加外部软件 GUI 自动化，不与内部控制协议混为一层。

## 结果

该方案能让 Trilobite 形成“感知应用状态 → 选择内部动作 → 监督执行 → 接收结果 → 继续推理”的闭环，同时保持用户可见、可暂停、可追溯。它与当前自主议程/调度器方向兼容，但应作为待评估能力，不在未完成现有最小自主闭环时直接宣称 implemented。
