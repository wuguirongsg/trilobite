# InkNote — Agent 工作规范

> 由 HARNESS_SETUP 生成。只包含 AI 自己发现不了的信息。

---

## Session 协议（每次必须遵守）

- **开始前**：读 `.harness/SESSION_START.md` 并执行检查清单
- **结束前**：读 `.harness/SESSION_END.md` 并执行总结清单

## 架构约束（以架构 2.0 文档为准，不可推翻）

> 架构 2.0（2026-06-04）将 Agent/采集层 Python 化。详见 `docs/inknote-prd-architecture-v2.md` 与 ADR `registry/decisions/2026-06-04-python-agent-layer.md`。

- **双进程**：Tauri(Rust) 桌面壳 + Python sidecar（智能层），通过 sidecar spawn（端口握手 `INKNOTE_PORT=`）+ HTTP/SSE 协作
- **技术栈**：Rust 域 — Tauri 2 · React · TS · BlockNote · git2 · tantivy；Python 域 — Python 3.11 · LangGraph · LangChain · Scrapling · Playwright · LanceDB
- **单写入者**：笔记 `.md` 落盘 / git commit / tantivy 索引**只走 Rust**；Python 产出 `NoteDraft` 交回 Rust 保存，仅独占 LanceDB，不直接写笔记库（只写 `.inknote/agent-scratch/`）
- **LLM 调用统一走 Python LangChain `get_llm()` 工厂**（不再用 rig-core，不直接调 Anthropic/OpenAI SDK）
- **Rust crate 分层**：`inknote-core`（无依赖）← `inknote-storage` ← `inknote-tauri`（含 sidecar 生命周期）。`inknote-agent` / `inknote-ingestion` 已下沉 Python，不再保留
- **Python 包分层**：`core`（llm/base_agent/settings）← `agents` / `tools` / `rag` ← `server`
- API Key 存系统 Keychain（`keyring` crate），Rust 读后 spawn 时注入 sidecar env，不写明文、不进 Python 端 keychain
- **Python 随包部署**：各平台安装包内置该平台原生的完整 CPython 3.11、基础依赖与 sidecar 源码；Tauri 直接从只读资源目录启动。求解器与科学分析等可选 Python 组件不进基础环境，由用户触发后通过内置 Python 的 pip 安装到 app data；安装包必须在 Windows/macOS/Linux 对应原生主机构建
- 高权限工具（`shell` / `python_repl`）默认关闭，allowlist + 沙箱

## 文件索引

| 文件 | 说明 |
|------|------|
| `.harness/SESSION_START.md` | 每次 Session 开始必读 |
| `.harness/SESSION_END.md` | 每次 Session 结束必做 |
| `.harness/state/current-sprint.md` | 当前阶段目标 |
| `.harness/state/features.json` | 功能完成合约 |
| `.harness/state/constraints.md` | 已知约束（持续更新） |
| `.harness/registry/_index.md` | 决策索引（读最近 5 条） |
| `docs/inknote-prd-architecture-v2.md` | **当前架构（2.0）** — Python 智能层重构版，以此为准 |
| `docs/inknote-prd-architecture.md` | v0.1 原始 PRD（产品/UI/数据模型仍有效，后端架构已被 2.0 取代） |
