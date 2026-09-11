# 当前阶段目标

> 由 HARNESS_SETUP 初始化时填写。阶段切换时人工更新。

**阶段**：Phase 4 · 发布运行时（Release Runtime）
**目标**：让发布包成为可脱离开发环境的完整发行版：baseline 用 Rust 内嵌 `ui/dist` + bundled CPython sidecar 直接可跑；受管 Node 与 UI 构建依赖层作为**按需下载**的签名 artifact，只在首次 UI 进化时拉取；注册 bundled baseline generation 并接通 `active → previous-good → baseline` 回退；在无 Node/Python/Rust 机器上端到端验证。
**完成标准**：features.json 中本阶段所有条目 passes = true
**默认 Session 阶段**：BUILD
**当前版本**：v0.1.0（Runtime Foundation + Note 域退场，见 `docs/releases/v0.1.0.md`）
**规格**：`docs/design/2026-09-10-rust-foundation-source-runtime-refactor.md`（Phase 4）
**决策**：（本阶段功能集由 2026-09-11 Session 确认）
**计划**：`feat-runtime-node-artifact`、`feat-runtime-node-ui-build`、`feat-runtime-baseline-generation`、`feat-runtime-ui-build-catalog`、`feat-release-bundle-verify`、`feat-runtime-node-windows`
**平台策略**：架构跨平台设计，实现与验收先 darwin-arm64；windows-x64 为紧随功能；linux 留 backlog 待评估
**上一阶段**：Note 域退场（Workspace 文件语义收口）

---

## 阶段历史

| 阶段 | 完成时间 | 主要产出 |
|------|----------|----------|
| Generation 0 · 工作区文件化 | 2026-09-05 | Vault 全文件浏览、Monaco 编辑、Agent 文件工具与 Rust host 写入 |
| Generation 0 → 1 · 最小自主探索闭环 | 2026-09-08 | 议程/调度/测试传感器/有界观察/Outcome、情境图、网络世界、对话接地、对话式 Plan |
| Runtime Foundation · Phase 0 | 2026-09-10 | 隔离 source runtime：Rust-only Host、随机 UI 端口、源码 sidecar、独立数据目录 |
| Runtime Foundation · Phase 1 | 2026-09-10 | RuntimeInstanceManager、子进程自绑定端口、candidate 副作用隔离、receipt 进程树清理 |
| Runtime Foundation · Phase 2 | 2026-09-10 | 自定义协议加载外部 UI dist、generation 指针、UI-only build 原子切换/回退、移除 broad loopback IPC 授权 |
| Runtime Foundation · Phase 3（首批） | 2026-09-10 | 删除采集/手写/退役图谱/note_operations 遗留链；新建 trilobite-protocol crate（instance/generation schema） |
| Runtime Foundation · Phase 3b | 2026-09-10 | trilobite-runtime/capability/legacy 三个 crate；配置入 runtime；Note 模型+FsStorage 入 legacy；删除 inknote-core/inknote-storage |
| Note 域退场（Workspace 文件语义收口） | 2026-09-11 | 前端迁移到工作区文件语义（quick capture/plan/chat 引用/项目引用/app 路由/回收站）；删除 Note 后端命令、noteStore、types.ts Note 类型、sidecar note 工具与 trilobite-legacy |
| Phase 4 · 发布运行时（Release Runtime） | — | 进行中 |
