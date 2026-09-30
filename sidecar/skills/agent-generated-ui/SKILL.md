---
name: Agent 生成界面（A2UI）
description: "在对话里生成 Material 3 界面：多方案对比、表单选择、表格与数值、多步操作。触发词：生成界面、做个界面、UI 卡片、表单、方案对比、选择卡片、A2UI、render_ui。"
version: "1.0.0"
---

# Agent 生成界面（A2UI + Material 3）

用 `render_ui` 在对话里生成一块**真界面**（A2UI 协议 + M3 设计语言），而不是把结构硬塞进 Markdown 表格。

## 何时使用

- 多方案 / 多字段的**结构化对比**（并列卡片比长文清楚）
- 需要用户**选择或填写**（表单、单选、参数）
- **表格、数值、进度**类结果
- **多步操作**与状态回显（向导、检查清单）
- 卡片化信息摘要（实体 + 关键指标 + 后续动作）

## 何时不用

- 解释性回答、短结论、代码、需要推理链的论证 → 继续用文本
- 一次说清的事实、用户只想读一段结论 → 文本更省事

判据只有一条：**界面是否真的降低用户的操作成本**，不是界面好不好看。

## 怎么做

1. 先想清楚"展示什么 + 用户要做什么"。需要用户点击后由你继续处理的地方，给 Button 加
   `action={"name":"choose_plan","context":{...}}` —— 这会生成一条**用户可见的操作记录**，并触发新一轮。
2. 一次调用可带多条消息，按序生效：`createSurface` → `updateComponents` → `updateDataModel`。
3. 同一块界面用**同一个 surface_id 原地更新**（新界面换新 id），revision 自增。
4. `theme.themeId` 按内容语义选：`celebratory` 庆祝/节日、`serious` 财务/法务、`technical` 终端/日志、
   `editorial` 长文/报告、`premium` 推荐/选购、`urgent` 告警、`nature` / `calm` / `playful`，
   没把握就用 `neutral`。**每块界面最多一个视觉强调点**，不要处处都在喊。
5. `summary` 必填：一句话说明这块界面展示了什么；它会进上下文、历史记录与无障碍朗读。

## 规矩

- **必须同时给文字摘要**：界面是增强，不是唯一载体。界面失败或能力开关关闭时，回答本身仍要完整可读。
- 组件与属性必须在目录白名单内；`children` 用组件 id 引用；根组件 id 固定为 `root`。
- 校验失败会返回 `errors`（带 `path`），**最多按错误修正重试一次**；仍失败就改用文本，不要反复重试。
- 界面**不是授权旁路**：写文件、外部副作用、删除等高风险操作仍走既有工具审批。
- 不要把长文塞进一个 Text 或 Card 里逃避排版；也不要用界面重复正文已经说清的内容。

## 示例

用户：「帮我在这三个部署方案里选一个」

→ 一次 `render_ui(surface_id="deploy_plan", messages=[createSurface(themeId="neutral"),
  updateComponents(root=Column[Card×3, Button(选择，action.name="choose_plan")]),
  updateDataModel({选项数据})], summary="三个部署方案的成本/延迟对比与选择按钮")`

→ 回复正文再补一段可独立读懂的对比结论（哪两个维度差异最大、你的建议）。
