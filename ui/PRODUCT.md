# Product

<!-- impeccable:product-schema 1 -->

本文件只提供前端设计所需的产品语境，不替代仓库 `AGENTS.md`、功能状态或架构决策。全局产品方向以 `../AGENTS.md` 为准；功能完成状态以 `../.harness/state/features.json` 为准。

## Platform

web

界面以 React Web UI 运行在 Tauri 桌面宿主中，不是独立部署的网站。协作浏览器的交付优先级由用户于 2026-10-10 确认为 macOS 优先、Windows 随后；不意味着移动端在范围内。

## Users

协作浏览器首个已明确的使用场景：用户委托 Agent 做跨境电商选品，并在网站登录或需要人工判断时参与操作。其他目标用户画像尚未确认，不据此把通用智能体定位改成电商专用产品。

## Product Purpose

协作浏览器让用户和 Agent 在同一受管浏览器会话中完成任务：左侧是真实可见、可直接操作的网页视图，不是无头画面镜像；用户能够接管，完成登录后明确交还控制权。双方轮流控制同一页面与登录态，不同时输入。完整协作能力仍为 planned。当前在实现 experimental 的手动原型：Trilobite 内置独立窗口，右侧为未接入说明；首轮不接入 Agent，不把网页内容或输入发送给模型。验收状态只见 features.json。

## Operating Context

- 用户指定网站和任务；参考结构是浏览器在左、Agent 对话在右。
- 登录、验证码和涉及用户取舍的步骤需要人工参与。
- 1688 是用户提出的目标站点示例，尚无本项目真实兼容性验收证据。

## Capabilities and Constraints

- 现有桌面栈为 Tauri + React，智能层为 Python sidecar；本次不更换栈。
- 不全量重写现有界面，不破坏普通 Agent 对话。
- 分期与首轮范围见 `../docs/design/2026-10-10-browser-prototype-tasks.md`；人工接管及恢复见 `../docs/design/2026-10-10-shared-browser-implementation-plan.md`，属于后续 planned 能力。
- Atlas 是用户指定的人机协作浏览器体验参考，不仅是左右分栏；不代表复制品牌、视觉资产或推定其内部实现。
- 本轮按用户指定布局增量扩展，复用现有主题与组件，不改变全局视觉系统或设置长期构建偏好。
