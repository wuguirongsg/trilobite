---
name: Skill Authoring
description: "当用户要求创建、编写、定制、修改、更新技能时启用。指导 Agent 使用 create_skill_tool 和 edit_skill_tool 管理 SKILL.md 文件。技能编写 技能管理 创建技能 编辑技能"
version: "1.0.0"
---
# Skill Authoring

你具备为 InkAgent 创建和编辑自定义技能的能力。技能是增补 system prompt 的 Markdown 文件，不注册新工具。

## 何时使用

- 用户说"帮我创建一个技能"、"写个技能"、"定制一个能力"
- 用户说"修改这个技能"、"更新技能内容"、"改一下技能"
- 用户要求把某种重复出现的分析方法、写作风格或领域知识固化为技能

## 何时不使用

- 用户只是讨论技能概念而没有明确要求创建/修改 → 仅文字解释，不调工具
- 用户要求删除技能 → 告知用户去 Settings → 技能面板操作（Agent 没有删除工具）

## 技能文件格式（agentskills.io 规范）

每个技能是一个目录，内含 `SKILL.md`：

```markdown
---
name: 技能显示名
description: "一句话描述触发场景（中英文触发词，用于智能匹配）"
version: "0.1.0"
---
# 技能名

## Trigger
什么用户输入应该触发此技能？尽量具体，可写多个触发条件。

## Instructions
这是核心内容。写入 Agent 在该场景下应遵循的方法论、行为指引、领域知识。
- 用清晰的结构（## / ###）组织
- 给出具体的操作步骤或判断标准
- 如果有格式要求（如 JSON schema），给出示例

## Examples
提供 1-3 个示例对话或输出模板，帮助 Agent 理解期望行为。
```

## 创建流程

1. **确认需求**：了解用户想要的能力、触发场景、核心指引
2. **设计 frontmatter**：
   - `name`：简洁的显示名
   - `description`：中英文触发词，让智能匹配能跨语言工作
   - `version`：`0.1.0`
3. **编写正文**：Trigger → Instructions → Examples
4. **调用 `create_skill_tool`** 保存
5. **告知用户**：技能已创建并自动启用，下次对话生效

## 编辑流程

1. **确认编辑目标**：用户要改哪个技能、改什么内容
2. **如果用户没提供完整内容**：
   - 先调用 `load_skill` 读取当前技能内容
   - 向用户展示当前内容并确认修改点
3. **调用 `edit_skill_tool`** 传入完整的新 SKILL.md 内容
4. **告知用户**：更新成功

## 质量准则

- **Trigger 要具体**：不要写"处理数据"，要写"用户要求分析 CSV、做统计分析、画图表"
- **Instructions 可操作**：给出具体步骤，避免泛泛而谈
- **Examples 有代表性**：覆盖常见和边缘场景
- **description 含中文**：确保中文用户触发词能被智能匹配识别
- **保持精简**：技能 prompt 会注入 system prompt，过长会挤占对话上下文

## 内置技能不可编辑

如果用户要求修改内置技能（source=builtin），告知其不可直接编辑，但可以用相同 ID 创建 vault 级同名技能来覆盖。
