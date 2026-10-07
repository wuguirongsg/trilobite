# Stitch 黑白稿与 A2UI 的实现边界

状态：**accepted / partially implemented**。日期：2026-10-07。

## 背景

用户提供的 Stitch 黑白稿把完整桌面工作台与中央 A2UI 组件画布放在一张图中。当前 A2UI 是对话消息流里的受校验 surface，组件由宿主目录渲染；设计稿 HTML 是静态 mock，包含尚未接入的工具栏和写死的遥测指标。

## 建议

以中央画布作为 A2UI 视觉对照目标：复用现有 Tabs、ChoiceGroup、Chip、Stat、Progress、DataTable，添加受控 Row 布局、Section 分区色与 ChoiceGroup 富选项契约。窗口顶栏、侧栏、输入区、导出/代码视图等作为应用外壳或独立产品功能处理。模型不输出任意 HTML/CSS、自由颜色和虚构运行指标；操作沿用 A2UI L2 提交边界。用户最新指令明确选择黑白稿本身的绿、青和语义点缀色，取代上一轮 Indigo 主色决定；文字保持灰阶。

## 理由与后续

这能复现截图最主要的信息结构，同时保持 A2UI 现有校验、回放和授权边界。先用固定 JSON 做浅暗、宽窄对照，再检查真实模型生成与真实 Tauri 窗口；整页工作台改造不作为中央画布完成的前置条件。详细映射见 `../../../docs/design/2026-10-07-a2ui-stitch-black-white-assessment.md`。
