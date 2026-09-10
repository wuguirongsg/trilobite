# ADR：Phase 3 范围与遗留链路清理裁决

- 日期：2026-09-10
- 状态：Accepted（Phase 3 首批已实现：legacy 清理 + `trilobite-protocol` crate）
- 关联：`docs/design/2026-09-10-rust-foundation-source-runtime-refactor.md`、`docs/design/2026-09-08-legacy-note-dead-code-cleanup.md`

## 问题

Phase 3 名义上是 "Rust 包边界迁移"，但审计发现还有一批 inknote 遗留链路（文章采集、Agent 手写、退役图谱、note_operations）已无生产调用却仍占据代码与依赖。直接做 crate 迁移会把这些死代码一起搬，增加成本。需要先裁决清理范围与优先级。

## 审计结论（证据）

- **文章采集**：`ingest_url` 只有 `lib.rs` 注册，UI 无调用；`inknote-ingestion`、`inknote-agent` 只被 `commands/agent.rs` 使用。
- **Agent 手写**：`create_handwriting_draft` 只被 host API `/draft/handwriting` 与 `host_client.save_handwriting_note` 使用；工具未注册进实时工具面（`tools/__init__` 仅导出）。
- **退役图谱**：`/graph/extract` 等已固定下线，无 Rust/UI 调用；`graph_tools/graph_extraction/graph_store`、`ladybug` 均在。
- **note_operations**：没有当前生产创建者；UI 仅 `MessageBubble` 渲染历史 operation 卡片。
- **仍在使用、不可删**：`noteStore` 被项目页、AgentPanel `@笔记`、QuickCaptureWindow、Settings Trash/Vault、MessageBubble `openNote` 使用，后端 `crud/trash/annotations/encryption/export/git_history/links` 需等前端迁移到工作区文件语义后再收缩。

## 决策

1. **删除文章采集链**，连带删除 `crates/inknote-ingestion` 与 `crates/inknote-agent` 两个 crate、workspace 成员与 Cargo 依赖、TS `ingestUrl`。
2. **删除 Agent 手写链与退役图谱空壳**（原审计 C+D），含 sidecar 路由/工具/store/extraction、`ladybug` 依赖、icon/i18n/tests。
3. **删除 note_operations**：包括 `MessageBubble` 对历史 operation 卡片的渲染。没有生产创建者，历史卡片降级为普通文本即可，不再为兼容保留整条后端链。
4. **Phase 3 本阶段范围 = 遗留清理 + `crates/trilobite-protocol`**（先建接口不改行为）。
5. **runtime/capability crate 迁移与 `src-tauri` 收敛推迟**到后续阶段，记入 backlog「已规划」。

## 后果

- 删除量约两个 crate + 若干千行 sidecar/Rust/UI 死代码，减少后续 crate 迁移的搬运面；
- note_operations 历史卡片不再渲染，需确认可接受降级；
- Phase 3 只交付清理 + protocol 骨架，完整的包边界重画分阶段继续，现有 `/chat`、文件、项目、数据库、回退链路保持可用。

## 对应功能

- `feat-legacy-ingest-removal`
- `feat-legacy-handwriting-graph-removal`
- `feat-legacy-note-operations-removal`
- `feat-rust-protocol-crate`
