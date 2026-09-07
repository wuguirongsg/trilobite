# ADR：项目总览读取更新工具系统与设置弹窗去小说化

- 日期：2026-09-07
- 状态：Implemented
- 分支：`feat/unified-project-agile`

## 背景

在项目与工作空间深度融合后，智能体和用户在操作项目总览信息时仍存在两项断层：
1. **智能体无法直接更新项目总览**：智能体通过感知物理工作空间（README.md、Cargo.toml、package.json 等）能洞察项目真实目标与阶段，但 Host API 未提供更新总览端点，智能体缺乏 `update_project_overview` 工具，无法自动把感知结论对齐到项目元数据；
2. **前端项目设置界面存在旧小说遗留**：项目设置弹窗（`ProjectSettingsModal`）中硬编码展示小说时代的“目标读者”与“目标规模”字段，对于代码工程、数据分析及通用敏捷项目显得格格不入且干扰用户体验。

## 决策

### 1. 后端 Host API 新增项目总览更新接口
- 提取并复用底层 `update_project_in_db` 逻辑；
- 在 Host API 暴露 `POST /projects/:project_id/overview` 端点；
- 升级 `normalize_kind`：支持 `code`, `writing`, `data`, `general` 等现代项目形态，不再强行回退到 `blank`；
- 更新成功后触发 `inknote:projects-changed` 桌面事件，保证前端与各面板数据实时一致。

### 2. Sidecar 工具扩充与自对齐提示词 (Step 1.5)
- 在 `host_client.py` 增加 `update_project_overview` 请求封装；
- 在 `project_tools.py` 增加 `update_project_overview` 工具与 Pydantic 参数校验；
- 在 `research_agent.py` 系统提示词场景 P 中引入 **Step 1.5 项目总览信息自检与对齐**：智能体介入工作空间时，将物理文件真实情况与当前项目设定的总览对比；若不一致或为空，主动调用 `update_project_overview` 修正。

### 3. 前端项目设置弹窗去小说化
- 在 `ProjectsPage.tsx` 的 `ProjectSettingsModal` 中，判定是否为文学写作项目（`isWritingProject`）；
- 仅当为写作项目时才渲染「目标读者」与「目标规模」；
- 增加项目形态类型 `kind` 选择，优化网格布局，使代码/数据项目界面整洁专业。

## 影响与收益
- 智能体形成了“感知工作空间 -> 比对项目总览 -> 自主修正对齐”的闭环；
- UI 交互更加契合代码仓库与通用工作空间，去除冗余陈旧概念。
