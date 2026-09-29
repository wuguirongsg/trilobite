# ADR：OrganismCore V1 MVP 范围与无限制起步

- 状态：Accepted（用户 2026-09-12 确认）
- 日期：2026-09-12
- 设计规格：`docs/design/2026-09-12-organism-core-v1.md`（含第 19 节 MVP 修订）
- 上游决策：`decisions/2026-09-12-organism-v1-visible-exploration.md`

## 背景

设计规格提出完整 V1：真实工作区探索 + 实验室同版，含预算体系、统计优越性验收与 3～5 周排期。用户要求先做 MVP：**运行时间与 token 限制暂不加，只预留接口，先把闭环流程跑通，再决定如何加限制**。同时评审发现设计存在节拍错配、槽位偏好不持久、真实模式学习信号稀薄等问题。

## 决策

1. **预算只预留不启用**：统一 `BudgetPolicy(enforced=False)`；关闭时不预留额度、不写 `budget_ledger`、不门控；全局预算输入维度填常量、奖励成本项 `C=0`。保留单次 LLM/工具调用的**存活性超时**（防卡死，非预算）。
2. **OrganismService 自带 1 秒控制线程**，不挂在 15 秒 `AutonomyScheduler` 循环上；慢执行移入有界 worker，事件在事务提交后经队列投递，`snapshot()` 只读缓存。
3. **分阶段交付**：Slice A 协议/存储/实验室/服务/API/UI（无 torch）→ B SNN 控制器（可选依赖，Slice B 前单独确认安装）→ C 读出学习与测量 → D 真实接入 → E 硬化与 MVP 验收。
4. **学习证据只在实验室验收**：真实模式只验收参与与行为可追溯，不声称学习；统计优越性（20 seeds / 500 probes / bootstrap）推迟为 MVP 后独立 gate。
5. **槽位偏好限制如实标注**：槽位轮换重置读出，对象偏好仅在驻留期持久；作为 V1 已知限制记录，不阻塞 MVP。

## 影响与范围

- 新增 `features.json` 17 项（Slice A～E），全部初始 `passes=false`；不改动既有条目。
- 新分支 `feat-organism-core-v1`；Sprint 切换为 OrganismCore V1 MVP。
- 不修改既有 `/chat`、测试诊断与事件详情行为；organism 为旁路模块。
- 默认/源码运行时在无 torch 时仍可运行；不得用规则冒充 SNN。

## 备选与未采纳

- 直接实施完整 §12.1 预算与 §15 统计验收：被否，用户要求先跑通流程。
- 把 organism 挂到现有 15 秒 scheduler：被否，节拍错配且会阻塞事件循环。
- 把 PyTorch 打入默认发布包：被否，沿用既有"不进默认发布包"的约束。
