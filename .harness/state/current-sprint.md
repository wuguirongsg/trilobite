# 当前阶段目标

> 由 HARNESS_SETUP 初始化时填写。阶段切换时人工更新。

**阶段**：Generation 0 → Generation 1 · 最小自主探索闭环
**目标**：把 observe-only 反射旁路扩展为可见、可恢复、受预算并能对真实测试失败完成一次有限调查的自主闭环；在 Goal Agenda 后插入受监督的类型化应用动作协议与 L0 应用内控制，为后续主动消息建立不可绕过的宿主边界。
**完成标准**：features.json 中本阶段所有条目 passes = true
**默认 Session 阶段**：BUILD
**当前版本**：（由 RELEASE 阶段更新）
**规格**：`docs/superpowers/specs/2026-09-05-autonomy-control-center-design.md`
**计划**：`docs/superpowers/plans/2026-09-05-autonomy-control-center.md`
**插入设计**：`docs/design/2026-09-07-agent-self-operation-control-plane-design.md`（Phase 0–1）

---

## 阶段历史

| 阶段 | 完成时间 | 主要产出 |
|------|----------|----------|
| Generation 0 · 工作区文件化 | 2026-09-05 | Vault 全文件浏览、Monaco 编辑、Agent 文件工具与 Rust host 写入 |
