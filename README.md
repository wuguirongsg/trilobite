# Trilobite

Trilobite 是一个面向长期运行的通用智能体实验项目。它从 InkNote 的 Agent 能力分叉而来，但产品目标不再是笔记或知识库，而是研究并实现一种能够持续感知、主动形成探索目标、积累经验并版本化改进自身的智能体。

## 北极星

> 在没有用户逐条下达任务的情况下，Trilobite 仍能从真实环境与自身运行历史中发现值得处理的问题，选择有价值且有边界的行动，并通过可验证、可回退的迭代持续提高完成长期目标的能力。

自主不等于不停调用模型，也不等于随机浏览。我们把它定义为：

`自主性 = 内生目标形成 × 真实环境感知 × 跨时间持续性 × 反馈驱动适应`

任意一项为零，系统都只是另一种定时任务或聊天机器人。

## 当前状态：Generation 0

当前仓库从 InkNote 分叉而来。为保持 Agent 主流程可运行，Generation 0 保留部分导入的 UI 与产品域；**笔记域核心已退场**（笔记编辑、手写笔记、笔记图谱、文章采集链与 `note_operations` 已删除）。

- **已具备**：多模型 ReAct 对话、工作区文件工具、技能/工具包/计划/记忆、Chat 跨会话并行与可重连账本、统一日志与 `read_logs`、自主闭环（调度器 → 测试失败传感器 → 有界观察 → Outcome → 情境图 → 网络观察 → 对话式 Plan）。
- **推进中**：软件工程运行时（当前 Sprint）；项目开发过程模型（下一阶段）。
- **重新定位中**：伙伴智能体当前保留普通对话基线；旧 OrganismCore/伙伴/委派方案已归档，不再作为直接实施依据。
- **暂停/阻塞**：Phase 4 发布运行时（依赖外部环境）。

**文档真相源**：实时功能状态以 `.harness/state/features.json` 为唯一权威，阶段目标见 `.harness/state/current-sprint.md`。本 README 只做产品与开发入口，不复制生命周期状态。

## 核心原则

- **Agent-first**：先验证自主循环，再逐步删除旧产品域；不为改名重写成熟 UI。
- **Grounded**：主动探索必须由事件、目标、证据缺口或失败触发，不能把模型自己的输出当成外部事实。
- **Event-driven**：低成本反射层持续在线；只有通过价值阈值时才唤醒昂贵的 LLM 推理。
- **Versioned evolution**：允许智能体较自由地修改可进化区域，但每次变化形成独立代际，可评测、可比较、可回退。
- **Minimal immutable core**：监督器、凭据、版本指针和评测基线不能由被评测的智能体直接覆盖。
- **No fake autonomy**：没有长期循环、外部输入和自主目标形成，就不宣称“自主进化”。

## 目标架构

```text
外部事件 / 用户输入 / 执行结果 / 定时信号
                    │
                    ▼
          Perception Event Bus
                    │
                    ▼
     Reflex & Drive Engine（低成本常驻）
                    │
          形成 Exploration Candidate
                    │
                    ▼
       Cognitive Agent（现有 Agent 内核）
                    │
            工具调用与环境行动
                    │
                    ▼
       Outcome / Memory / Evaluation
                    │
                    ▼
 Evolution Lab（生成变体、隔离评测、晋升或回退）
```

如果未来引入 SNN，它只位于 `Perception Event Bus` 与 `Cognitive Agent` 之间，承担时序事件聚合、阈值触发和唤醒控制；它不是语言理解、目标规划或代码修改的大脑。Generation 0 使用更轻、更透明的规则反射引擎。

> **2026-10-08 变更**：Generation-0 反射自主层（世界观察）与 SNN（OrganismCore）自驱探索已整体退役——判为未收敛的半成品，维护成本高于价值。上图中的 Perception Event Bus / Reflex & Drive Engine 与 SNN 均不在当前实现范围内。详见 `.harness/registry/decisions/2026-10-08-retire-autonomy-and-organism.md`。

详细设计：

- [核心目标与度量](docs/architecture/core-goals.md)
- [版本化自我进化](docs/architecture/evolution-system.md)
- [SNN 决策记录](docs/research/snn-decision.md)
- [相关项目与可复用模式](docs/research/agent-landscape.md)
- [渐进式迁移路线](docs/architecture/migration-roadmap.md)

## 保留与退出范围

长期保留的能力：

- 多模型与本地模型适配
- 流式 ReAct 与工具授权
- 网页、浏览器、文件等外部感知工具
- Skills 与按需工具包
- 长期记忆、运行轨迹、任务复盘
- 计划、Deep Analysis、逻辑/运筹/博弈/科学工具
- Rust + Python Sidecar 的桌面运行架构
- 项目工作区与敏捷协同（需求 / 任务 / 资料 / 白板）：当前活跃产品域，**不在退出范围**

已退场的产品域：

- Markdown 笔记编辑、手写笔记和笔记图库
- 笔记知识图谱与 `note_operations`
- 文章采集并写入笔记的工作流
- 与上述领域绑定的 Rust 存储、菜单和 UI

仍保留、待评估：ZIM 知识库与笔记 RAG（`sidecar/tlb_agent/rag/`）是否随笔记域进一步收敛，后续按需决定。

网页搜索、浏览器和文档读取不会作为“采集功能”一起删除，因为它们是通用智能体感知真实世界的传感器。

## 本地开发

```bash
pnpm install
cd sidecar
uv sync
cd ..
pnpm dev
```

需要 Rust、Node.js 20+、pnpm 9+、Python 3.11 和 uv。LLM API Key 仍通过应用设置写入系统 Keychain。

> **Windows / 受限 agent 会话**：DSH、Codex 这类受限会话会给工作区打**可继承的 Low 完整性标签**
> （它们做写沙箱授权的一部分）。仓库内构建出的 `tlb-tauri.exe` 会继承该标签，Windows 从 Low 标签
> 映像启动时会把进程降为 Low，于是应用写不了数据根，启动即报
> `attempt to write a readonly database`。用 `.\scripts\dev.ps1` 在仓库之外构建即可规避（Windows
PowerShell 5.1 即可，不需要 `pwsh`）。
> 机制与判别方式见 `.harness/state/constraints.md`。

## 仓库策略

- `main` 指向当前可运行代际。
- 导入提交 `9cd6df8` 是从 InkNote 分叉的完整回退基线。
- 每次结构性删除前先证明主流程和替代能力可用。
- 自主进化生成的变体不得直接覆盖当前稳定代际；先进入隔离工作树和评测，再移动代际指针。
