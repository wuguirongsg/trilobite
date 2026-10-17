# A2UI 选择型交互：显式确认 + 一次提交多个问题（2026-10-17）

关联需求：REQ-104（单选显式确认）、REQ-105（`Form` 表单容器）。
承接文档：`docs/design/2026-09-30-agent-generated-ui-a2ui-m3.md` §11.5（`ChoiceGroup`）、
`docs/design/2026-10-07-a2ui-design-lint-rules.md`（design-lint 规则集）。

## 1. 触发与证据

用户在真实对话里看到一张"三个决定"的决策页（截图：1688 下单边界 / 多标签是否硬需求 /
先做哪个），三个问题都是 `ChoiceGroup(mode="single")`。实际行为：

| 现象 | 代码位置 | 后果 |
|---|---|---|
| 单选**点某一项即提交** | `ui/src/components/a2ui/components/choice.tsx` `chooseSingle()` → `fire()` | 误点 / 改主意都来不及，点一下就已经起了一轮 run |
| 一屏三个问题 = 三次提交 | 同上，每个组件各自 `ctx.submit()`，幂等键 `surfaceId:componentId:revision:actionName` 只覆盖**单个组件** | 用户为三个问题点三次，模型收到三轮不完整答案（每轮只有一题） |

用户判断：这是交互设计问题，应该"做个显式的提交按钮"。核对契约后确认这是**契约层语义**而非纯视觉问题：
`catalog.py` 里 `ChoiceGroup.action` 是**必填**，`mode="single"` 的定义就是"点某项即提交"。

同类不一致：`mode="multi"` 本来就有显式确认按钮（`confirmLabel`），单选却没有——同一个组件两种提交语义。

## 2. 决定

### D1（REQ-104）单选改为显式确认，一点即走改为显式开启

- 新增 `ChoiceGroup.submit`：`"confirm"`（默认）/ `"instant"`。
  - `confirm`：点某项**只选中**，点确认按钮才提交（`context.selected = <该项文本>`）；
  - `instant`：旧行为（点某项即提交），**只有 `mode="single"` 可用**；
  - `mode="multi"` 语义不变（勾选若干项 + `confirmLabel` 提交）。
- 默认值刻意选 `confirm`：误点一次的代价是**一轮 run 与一次可能真实的下单/付款授权**，
  多点一次的代价只是一次点击。成本不对称，默认应偏向"不可逆代价小"的一侧。

### D2（REQ-105）新增 `Form` 容器：一屏多问，只提交一次

- 新增容器组件 `Form(children, action!, confirmLabel?)`：子树里的字段组件由它统一收口，
  点一次按钮提交**全部答案**，只起一轮 run。
- 字段组件（`ChoiceGroup` / `TextField`）新增 `name`（1~40 字符）：提交时它就是
  `action.context` 的键名。`context` 形状 = `{...Form.action.context, ...{name: 答案}}`，
  答案优先（字段值覆盖同名基线键）。
- 字段在 `Form` 里**不再自己提交**：`ChoiceGroup.action` 因此从"必填"改为"可选"，
  由 lint 守住"独立 ChoiceGroup 必须有 action"这条更强的语义（见 §4）。
- 收口机制：前端用 React Context（`Form` 提供、字段注册），因此字段可以放在
  `Column` / `Card` 等排版容器里，不必是 `Form` 的直接子节点。
- 未答字段：**不阻塞提交**，只是不出现在 `context` 里；至少要有 1 个答案才可点提交
  （与 `multi` 现有"空选择不给提交"一致）。多字段时按钮旁显示 `已答 n/m`。
  为什么不强制全答：用户可能确实不关心某一问，强制全答会把人卡死在表单里；
  代价更高的失败是"交不出去"而不是"少答一题"（模型看得到缺哪些键，可以追问）。

### 为什么不用"两次点击确认弹窗"（自问自答）

不需要新增第二套确认机制：`confirm` 本身就是"选中 + 确认"两步，且状态留在界面上可见可改选。
弹窗会引入新的浮层与焦点管理，收益相同。

## 3. 协议与边界（不变式）

1. **不新增协议字段**：`Form` 与 `ChoiceGroup` 一样只是 `action.context` 的生产者；
   `ui_action` 载荷、幂等键、revision 门控、turnId 派生全部复用，零改动。
2. **一次提交仍只执行一次**：幂等键是 `surfaceId:componentId:revision:actionName`，
   `Form` 提交时 `componentId` = **Form 自身**的 id（不是字段 id）。
3. **上限沿用 §11.2**：字段名 ≤40 字符（= `MAX_CONTEXT_KEY_LEN`）、字段值 ≤200 字符
   （= `MAX_CONTEXT_VALUE_LEN`）、最多 20 个键 / 2048 字节。前端把表单里的
   `TextField` 输入框 `maxLength` 钉在 200，避免用户打出提交期必然被拒的长度。
4. **授权边界不变**：界面提交仍然是用户输入级别的授权，一次提交 = 一次 run，
   不成为任何审批旁路；也不因为"一次带上多个答案"而放大权限。

## 4. 确定性门禁（design-lint L7）

`ChoiceGroup.action` 变可选后，"点不动的选择组"不再由 catalog 结构校验拦住，
改由 design-lint 在**组件树上**判定（模型拿到反馈后可自纠）：

| 严重度 | 条件 | 提示 |
|---|---|---|
| error | 独立 `ChoiceGroup` 没有 `action` | 要么给 action，要么放进 `Form` |
| error | `Form` 里没有任何字段 | 空表单提交没有内容 |
| error | `Form` 里的字段缺少 `name` / `name` 重复 | 提交时无法区分答案 |
| error | `Form` 嵌 `Form` | 提交归属不明确 |
| warn | `Form` 里的字段自带 `action` | 会被忽略，提交由 Form 负责 |
| warn | `Form` 字段数 > 8 | 一次提交上限 20 键 / 2KB |

## 5. 被否决 / 未采纳

- **只改技能与提示词，不动契约**（用户选项 C）：拦不住模型误用，也没解决"一屏多问 = 多次提交"。
- **给单个 `ChoiceGroup` 加 `multiple` 式"多问题"字段**：把排版问题塞进一个组件的数组里，
  与 `option` 语义纠缠，且无法承载 `TextField`。
- **表单字段值嵌套在 `context.answers` 下**：`check_context` 只放行标量与字符串数组
  （§11.2），嵌套对象会被提交期拒绝；故采用**顶层扁平键名**。
- **强制所有字段必答才能提交**：见 D2 的取舍说明。
- **同屏 ≥2 个独立选择组就报 lint**：会打破零误报基线——项目既有 radix 样本里两个选择组
  是两次独立决定（"下一步先做哪个" / "验收时关注什么"），不是同一次决策的分屏。合并建议
  属于编排偏好，写在技能与工具描述里，不进门禁。
- **`Form` 支持任意子组件并收集其"提交"**：不采纳。只收集字段值，容器与展示组件照常渲染。

## 6. 验证方式（本轮范围）

- 程序化：`sidecar/tests/test_a2ui_contract.py`（契约 + 跨属性校验）、
  `test_a2ui_lint.py`（L7）、`ui/src/components/a2ui/A2uiSurface.test.tsx`（单选确认、
  表单一次提交、已提交态、无通道禁用）、`submit.test.ts`（值上限常量与 sidecar 对齐）。
- 类型与构建：`npx tsc --noEmit`、`npx vitest run`、`npm run build`。
- **未覆盖（须人工验收）**：真实模型是否会在一屏多问时改用 `Form`、真实点击观感
  （isTrusted 路径）、以及重启 sidecar / 新 UI 代际后的端到端行为。执行者不宣布通过。
