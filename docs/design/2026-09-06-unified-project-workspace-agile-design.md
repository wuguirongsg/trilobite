# Trilobite 统一项目空间与敏捷项目管理设计文档

- **文档状态**：草案待确认 (DESIGN Draft)
- **创建日期**：2026-09-06
- **设计阶段**：Generation 0 → Generation 1
- **对应目标**：彻底剥离历史 InkNote 小说/写作心智，实现「空间即项目」与「简化敏捷工程管理」，支持项目内/外 Agent 统一协同。

---

## 1. 核心变革动机与设计北极星

### 1.1 历史痛点分析
当前系统由原 InkNote 演进而来，遗留了以下结构性割裂：
1. **概念重叠打架**：
   - 磁盘上存在 **Vault（笔记空间）**，底层是一个实际的本地文件目录；
   - 在 Vault 内部又存在一个 `.inknote/projects.db`，里面可以建若干个 **Project（项目）**；
   - 用户既需要在左下角切 Vault，又需要在项目管理页面切 Project，心智模型极度混乱。
2. **领域概念束缚**：
   - 原项目管理强绑定在**长篇小说/书籍创作**逻辑：包括 `novel/paper/book` 分类、章节多级树（第一部/第一章）、写作任务状态（`need_rewrite`, `need_material`）、小说专属上下文（角色、地点、线索、时间线）。
   - 这与 Trilobite 作为“持续感知、主动探索、可版本化自我改进的通用智能体”的技术与工程定位完全违背。
3. **对话与项目强耦合**：
   - 现有的对话历史与 Project 的 Binding 是隐式且固化的，缺少跳出项目边界的“全局通用思考”以及“自由切入项目空间”的双层能力。

### 1.2 本次重构的核心原则
- **1 Space = 1 Project（空间即项目）**：
  - 一个物理工作区目录（Space / Workspace）**就是一个项目**。
  - 打开一个项目 = 打开该项目的物理工作区（包含代码、Markdown 文档、配置、Git 仓库）。
  - 不再区分“Vault”与“Project”，概念彻底合一。
- **通用项目定义（去领域化）**：
  - 不区分小说、论文、书籍，统一为通用 Project（可用于软件工程、学术研究、产品规划、日常任务等）。
- **简化版敏捷管理（Lightweight Agile Management）**：
  - **需求管理（Requirements）**：替换原有“章节结构”，负责承载交付目标与用户故事（Story/Feature）。
  - **任务看板（Tasks Kanban）**：保留并改造为标准敏捷状态流（Backlog → Todo → In Progress → Review → Done），支持拖拽与 Agent 任务指派。
  - **参考材料（Materials）**：保留，用于沉淀设计稿、外部链接、参考文档。
  - **白板（Whiteboard）**：保留，用于思维导图、架构流程图绘制。
  - **上下文（Context）**：彻底移除（角色/地点/线索等小说资产全面退役）。
- **对话分层（In-Project vs Global Agent）**：
  - **项目内对话**：挂载项目文件系统与敏捷上下文，智能体具备项目感知力与工具操作权。
  - **项目外对话**：独立全局对话，用于日常咨询、跨项目思考、自由头脑风暴，可随时一键落盘为新项目或关联项目。

---

## 2. 整体架构与概念模型

### 2.1 概念模型统一映射

```mermaid
graph TD
    subgraph "旧体系 (已废弃)"
        OldVault["Vault (笔记库目录)"] --> OldFS["本地文件树"]
        OldVault --> OldDB[".inknote/projects.db"]
        OldDB --> P1["小说项目 1 (角色/地点/线索/章节)"]
        OldDB --> P2["论文项目 2"]
    end

    subgraph "新体系 (Trilobite 1 Space = 1 Project)"
        Project["空间项目 (Space / Project)"]
        Project --> PhysicalFS["物理目录空间 (Files/Code/Docs)"]
        Project --> AgileCore["敏捷管理核心 (.trilobite/project.db)"]
        
        AgileCore --> ReqPool["需求管理 (Requirements)"]
        AgileCore --> TaskBoard["任务看板 (Tasks Kanban)"]
        AgileCore --> MatRepo["参考材料 (Materials)"]
        AgileCore --> WBoard["架构白板 (Whiteboards)"]

        ReqPool -. "1 对多拆解" .-> TaskBoard
        MatRepo -. "关联参考" .-> ReqPool
        MatRepo -. "关联参考" .-> TaskBoard
    end
```

### 2.2 数据模型定义（Rust / SQLite & 前端）

#### 1) Project 基础元数据
物理位置：当前工作区目录下的 `.trilobite/project.db`（或迁移期平滑兼容 `.inknote/projects.db`）。
```typescript
export interface ProjectInfo {
  id: string;              // 项目唯一 ID (UUID)
  title: string;           // 项目名称
  description: string;     // 项目描述/愿景
  path: string;            // 物理根路径
  status: "active" | "archived";
  created_at: string;
  updated_at: string;
}
```

#### 2) 需求实体 (Requirement) —— 替代原 DeliverableNode
敏捷中的核心承载物，描述“做什么”与“验收标准”：
```typescript
export type RequirementPriority = "p0" | "p1" | "p2" | "p3";
export type RequirementStatus = "draft" | "planned" | "in_progress" | "accepted" | "rejected";

export interface RequirementItem {
  id: string;
  reqNo: string;           // 友好编号，如 REQ-1, REQ-2
  title: string;           // 需求标题
  description: string;     // 需求详细背景与用户故事 (Markdown)
  status: RequirementStatus;
  priority: RequirementPriority;
  acceptanceCriteria: string; // 验收标准 (Checklist / Markdown)
  parentId?: string | null;  // 支持需求树/子需求拆解 (Epic -> Story)
  linkedMaterialIds: string[]; // 关联的参考材料
  sortOrder: number;
  createdAt: string;
  updatedAt: string;
}
```

#### 3) 任务实体 (ProjectTask) —— 敏捷看板重构
面向“执行与交付”，可独立存在，也可从属于某一个需求：
```typescript
export const AGILE_COLUMNS = [
  "backlog",     // 待排期池
  "todo",        // 待开发 (当前迭代就绪)
  "in_progress", // 开发/执行中
  "review",      // 待验收/测试中
  "done"         // 已完成
] as const;

export type AgileTaskStatus = (typeof AGILE_COLUMNS)[number];

export interface ProjectTask {
  id: string;
  reqId?: string | null;   // 关联所属需求 (Requirement)
  title: string;
  description: string;
  status: AgileTaskStatus;
  priority: number;        // 优先级数值 (0:普通, 1:高, 2:紧急)
  assignee: "user" | "agent" | "unassigned"; // 执行者：支持人类或智能体
  sessionId?: string | null; // 绑定的 Agent 会话 ID (若指派给智能体)
  dueDate?: string | null;
  linkedFilePaths: string[]; // 关联的代码/文档路径
  createdAt: string;
  updatedAt: string;
}
```

#### 4) 参考材料 (MaterialItem) —— 保留
```typescript
export interface MaterialItem {
  id: string;
  sourceType: "file" | "web" | "snippet";
  title: string;
  refPath?: string;        // 相对工程目录的文件路径
  url?: string;            // 外部网页/API 文档链接
  tags: string[];
  fileSize?: number;
  linkedReqIds: string[];  // 关联需求
  linkedTaskIds: string[]; // 关联任务
  createdAt: string;
  updatedAt: string;
}
```

#### 5) 白板 (Whiteboard) —— 保留
维持现有轻量白板与泳道图，供自由布局和方案整理。

---

## 3. 用户界面 (UI) 与交互流线设计

### 3.1 顶层导航骨架重构

在左侧主导航栏中，将原来分散的 `工作区`、`画廊`、`项目` 彻底清理重组：

| 导航项 | 标识 / 图标 | 职责与视图内容 |
| :--- | :--- | :--- |
| **项目工作台 (Workspace / Project)** | `FolderKanban` | 当前打开的空间项目总入口。包含**文件代码工作区**与**敏捷管理工作台**。 |
| **智能体 (Agent)** | `Bot` | 全局 Agent 对话与自主探索控制中心（独立于具体项目的全局视图）。 |
| **版本与演进 (Git / Evolution)** | `GitBranch` | 当前项目的版本树、变更记录、代际演进与分支状态。 |
| **系统设置 (Settings)** | `Settings2` | 模型配置、快捷键、系统偏好。 |

*(注：原「画廊 Gallery」与「长篇小说项目」从主导航退役)*

---

### 3.2 项目空间内的布局架构

进入某个项目空间后，顶部与内容区采用模块化设计：

```
+-----------------------------------------------------------------------------------------------+
| [项目切换: Trilobite ▾]   [文件视图 | 项目管理]              [分支: main]  [Agent 对话 ◨] [设置] |
+-----------------------------------------------------------------------------------------------+
| <侧边栏>    | <主工作区 (根据顶部切换)>                                                         |
|             |                                                                                 |
| [项目空间]   | 当处于「项目管理」视图时：                                                           |
| ├ 总览      | +-----------------------------------------------------------------------------+ |
| ├ 需求管理  | | [Tab: 📋 总览]  [📌 需求池]  [📊 任务看板]  [📎 参考材料]  [🎨 白板]           | |
| ├ 任务看板  | +-----------------------------------------------------------------------------+ |
| ├ 参考材料  | |                                                                             | |
| └ 白板      | |  需求管理列表 (支持树状折叠、按优先级筛选、一键拆解为任务)                           | |
|             | |  - REQ-1: 支持工作区与项目统一 [In Progress] [P0] -> [关联任务: 3/4 已完成]      | |
| [FILES]     | |  - REQ-2: 简化敏捷看板改造     [Planned]     [P1] -> [关联任务: 0/2 已完成]      | |
| ├ crates/   | |                                                                             | |
| ├ ui/       | +-----------------------------------------------------------------------------+ |
| └ ...       |                                                                                 |
+-----------------------------------------------------------------------------------------------+
| 底部状态栏: [● EVO_CORE: 0 ERRORS] [BRANCH: main] [STATE: IDLE] [● AUTONOMY: OBSERVING]       |
+-----------------------------------------------------------------------------------------------+
```

#### 关键设计亮点：
1. **顶栏空间切换器 (Space/Project Switcher)**：
   - 统一由顶部的 `[项目名称 ▾]` 取代原有的左下角“切 Vault”。
   - 点击下拉可快速：
     - 切换到最近打开过的项目。
     - “打开本地文件夹作为项目...”。
     - “新建空白项目”。
2. **双模式自如切换**：
   - **文件模式 (File View)**：即现在的 Monaco + 全文件树，专心写代码、读文档、改配置。
   - **管理模式 (Agile Board)**：敏捷项目管理，聚焦需求、任务推进与材料。
   - 两者共享左侧的项目文件目录和右侧的 Agent 对话能力。
3. **敏捷联动 (Requirements ↔ Tasks)**：
   - 在「需求管理」页，用户或 Agent 编写用户故事与验收标准，点击“+ 拆解为任务”，直接在任务看板生成对齐的任务卡片。
   - 在「任务看板」页，卡片顶部标记所属需求徽章（如 `[REQ-1]`），拖拽任务完成时，需求进度自动刷新。
   - **智能体指派**：任务卡片上一键“指派给 Agent”，Agent 自动加载该任务描述、关联需求及项目文件，在后台或会话中开展工作。

---

### 3.3 智能体对话的“双轨制”交互

用户特别指出：**“和智能体的对话可以在项目空间里进行，也可以在项目空间外面进行。”**

```mermaid
sequenceDiagram
    autonumber
    actor User as 用户
    participant GlobalAgent as 全局 Agent 对话 (Outside Project)
    participant ProjectAgent as 项目内 Agent 对话 (In-Project)
    participant FS as 物理文件系统 / 工具链
    participant AgileDB as 项目敏捷数据库

    Note over User,GlobalAgent: 场景一：项目空间外对话 (Global Chat)
    User->>GlobalAgent: "帮我构思一个支持多工作流的轻量调度器架构"
    GlobalAgent-->>User: 输出架构设想与技术选型建议 (不受具体项目路径约束)
    User->>GlobalAgent: "方案很好，把这个方案初始化为一个新项目"
    GlobalAgent->>FS: 创建新目录与敏捷底座，自动切换为项目内对话

    Note over User,ProjectAgent: 场景二：项目空间内对话 (In-Project Chat)
    User->>ProjectAgent: "把刚才定下的调度器接口实现一下，并更新看板任务状态"
    ProjectAgent->>FS: read_file / write_file (在项目根目录工作)
    ProjectAgent->>AgileDB: update_project_task (标记任务进入 In Review)
    ProjectAgent-->>User: "代码已提交，看板任务已更新为待验收"
```

1. **项目外对话（Global Chat）**：
   - 入口：左侧主导航点击「智能体 Agent」。
   - 特点：上下文干净、通用；不强制依赖本地特定目录；可处理宽泛的知识检索、编程答疑、灵感发散。
   - 操作扩展：支持“将对话内容沉淀为项目需求”或“保存为新项目”。
2. **项目内对话（In-Project Chat）**：
   - 入口：在项目管理或文件工作区中，点击右上角 `[Agent 侧栏按钮]`，从右侧抽屉式滑出（或分屏常驻）。
   - 特点：自动挂载当前项目环境：
     - 系统提示词自动注入当前项目的基本信息、活跃需求与任务。
     - 工具箱解锁项目物理文件操作（`read_file`, `write_file`, `search_files` 等）。
     - 支持快捷上下文：选中代码行、某个需求项或任务卡片，一键 `@引用` 发送给 Agent。

---

## 4. 详细模块设计：需求管理与敏捷看板

### 4.1 需求管理模块 (Requirements Hub) —— 替代章节结构
原有的“章节结构”是一个层级树（第一部、第一章）。在敏捷项目中，需求池采用如下设计：

1. **结构表现**：
   - 支持**双层敏捷架构**：Epic/Feature（史诗/大特性） → User Story / Requirement（具体需求）。
   - 也可以退化为单层平铺列表（带标签分类），保持极简。
2. **需求详情抽屉**：
   - **标题与编号**（如 `REQ-04: 向量召回混合排序`）
   - **优先级**：`P0 (阻塞级)` / `P1 (核心)` / `P2 (重要)` / `P3 (体验优化)`
   - **状态流转**：`草稿 Draft` → `规划中 Planned` → `实现中 In Progress` → `已验收 Accepted` (或 `已废弃 Rejected`)
   - **用户故事与描述**：Markdown 格式，支持插入代码块和公式。
   - **验收标准 (Acceptance Criteria)**：支持交互式勾选清单（Checklist），方便人类与 Agent 自检。
   - **拆解任务列表**：展示所有由该需求衍生出的子任务及其实时看板状态。

### 4.2 任务看板模块 (Agile Tasks Kanban)
保留看板视图，但将列状态彻底敏捷化：

| 列名 (Status) | 说明 | 颜色规范 |
| :--- | :--- | :--- |
| **Backlog (需求池/待排期)** | 刚拆解出但尚未规划进当前执行期的任务 | 浅灰 `bg-surface-container` |
| **Todo (待开始)** | 已明确规格、随时可以动工的任务 | 蓝色 `bg-blue-500/10` |
| **In Progress (进行中)** | 正在编写代码或被 Agent 执行中的任务 | 琥珀黄 `bg-amber-500/10` |
| **Review (待验收/审核)** | 代码已完成，待运行测试或人工确认 | 紫色 `bg-purple-500/10` |
| **Done (已完成)** | 已完成并通过验收 | 翠绿 `bg-green-500/10` |

- **视图切换**：提供「看板视图 (Kanban)」与「清单视图 (List)」。
- **委派 Agent**：点击任务卡片上的 `[委派智能体]` 按钮，一键调起 In-Project Agent，自动生成任务提示词并启动执行。

### 4.3 参考材料 (Materials) 与 白板 (Whiteboards)
- **材料 (Materials)**：
  - 支持快捷导入：本地文件、设计图纸、API 文档网址、纯文本代码段。
  - 支持标签过滤与搜索。
  - 在编写需求或执行任务时，可从侧边栏直接关联引用。
- **白板 (Whiteboards)**：
  - 维持现状，采用 HTML5 Canvas / React Flow 架构，支持绘制架构块、数据流线、自由卡片。

---

## 5. 待用户确认的不清晰点与权衡建议

针对您提出的需求，整体架构方向非常清晰，以下有 **3 个具体的细节设计点** 请您确认或选择最符合您直觉的方案：

### 问题 1：项目管理视图与文件代码视图的组织方式
一个项目内既有“项目管理（需求、任务、材料、白板）”，又有“物理文件空间（文件树、Monaco 代码编辑）”。您更倾向哪种布局？
- **选项 A（推荐：顶部模式切换）**：
  - 顶栏提供 `[代码与文件]` 和 `[项目管理]` 两个模式切换。切到“项目管理”时，主屏幕呈现宽屏看板/需求池；切到“代码与文件”时，呈现 IDE 式的文件树与编辑器。右侧 Agent 侧栏随时通用。
- **选项 B（并存分栏）**：
  - 无论在哪个页面，左侧始终固定展示项目物理文件树，主内容区通过一级 Tab 切换（总览 / 需求 / 任务 / 文件编辑 / 材料 / 白板）。
- **选项 C（看板与编辑器分屏联动）**：
  - 类似 VS Code + Jira 插件，点击任务或需求里关联的文件，直接在右半侧滑出编辑器并排查看。

### 问题 2：任务看板列的命名与粒度
之前的状态列有写小说的遗留（`need_material`, `need_rewrite` 等）。改造后的敏捷看板，您倾向哪种列配置？
- **选项 A（标准敏捷 5 列，推荐）**：
  - `待排期 (Backlog)` → `待办 (Todo)` → `进行中 (In Progress)` → `待验收 (Review)` → `已完成 (Done)`
- **选项 B（极简 3 列）**：
  - `待办 (Todo)` → `进行中 (Doing)` → `已完成 (Done)`
- **选项 C（自定义列）**：
  - 允许在项目设置里增减看板列。

### 问题 3：需求与任务的关系定位
在敏捷管理中：
- **选项 A（轻量两级关联，推荐）**：
  - 需求（Requirements）负责统揽全局功能（例如“用户登录”），任务（Tasks）负责具体执行（例如“前端页面开发”、“后端接口适配”）。看板上的任务可以标记所属需求，也可以作为独立任务存在。
- **选项 B（扁平单级）**：
  - 不需要严格的父子从属关系，需求和任务是并列的两种卡片类型。

---

## 6. 实施路线图建议 (Implementation Roadmap)

1. **阶段一：数据层重构与清理（Rust / SQLite）**
   - 归档/移除 `ContextItem`（角色/地点等小说实体）及相关 Rust Tauri commands。
   - 将 `DeliverableNode`（章节结构）迁移重塑为 `RequirementItem`（敏捷需求管理）。
   - 任务看板状态重构：用标准敏捷状态替换 `need_material`, `need_rewrite`。
2. **阶段二：空间与项目概念合一（State & UI Routing）**
   - 统一 Workspace 与 Project 状态，实现选择一个项目目录即挂载工作区。
   - 左侧主导航重构，移除废弃的“画廊”与旧“项目列表”，梳理新导航架构。
3. **阶段三：敏捷项目管理前端组件交付**
   - 实现「需求管理」Tab（需求池树状列表、优先级、验收清单、关联任务）。
   - 优化「任务看板」Tab（敏捷状态列、卡片关联需求显示、拖拽流畅度）。
   - 保留与优化「参考材料」与「白板」。
4. **阶段四：项目内/外 Agent 对话与工具打通**
   - 实现全局对话（Outside Project）与项目内对话（In-Project）的无缝切换与状态注入。
   - 验证 Agent 自主任务委派与敏捷看板数据联动。
