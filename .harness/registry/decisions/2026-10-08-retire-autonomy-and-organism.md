# ADR: 退役「世界观察」与 SNN「自驱探索」

- 日期：2026-10-08
- 状态：已采纳（用户确认「彻底删 + 清理数据」）
- 关联需求：REQ-80 / REQ-80-1 / REQ-80-2 / REQ-80-3

## 背景

Generation-0 自主层（世界观察：事件库、传感器、情境图、对话接地）与 OrganismCore（SNN 自驱探索）
在设计中未收敛，长期停留在半成品状态，并且是仓库中唯一依赖 `torch` + `snntorch`（venv 约 582 MB）的模块。
用户判断其维护成本已超过价值，决定整体退役。

## 决定

删除以下内容：

- **后端**：`sidecar/tlb_agent/autonomy/`（event_store、observer、reflex、scheduler、situation、world_context、sensors、organism 全部）
- **工具**：`tools/world_tools.py`（`consult_world`）、`tools/app_control.py::open_autonomy_panel`
- **API**：`server.py` 中全部 `/autonomy/*` 路由、相关请求模型与 lifespan 调度启动
- **钩子**：`main.py::install_log_error_sensor`、`core/chat_observer.py` 的自主遥测
- **提示词**：`research_agent.py` 的世界接地注入、`consult_world`/`open_autonomy_panel` 能力指引；`inner_agent.py` 只读白名单项
- **前端**：AutonomyDashboard、OrganismPanel、ObservationsOverlay、autonomyStore/organismStore、lib/autonomy、lib/organism、底部状态条自主指示灯、i18n `autonomy.*` 与 `statusbar.autonomy_*`、`toolMeta` 条目、`autonomy.open_panel` 宿主 action
- **依赖**：`pyproject.toml` 的 optional 组 `organism`；venv 卸载 torch + snntorch
- **数据**：`<数据根>/trilobite-autonomy/`（events.db 与 organism/，28 MB）

## 关键发现：对伙伴智能体的影响

伙伴欲望循环（`core/companion_loop.py`、`core/inner_agent.py`、`core/inner_context.py`）**功能上不依赖**世界观察或 SNN，
也不读取其数据。唯一的硬耦合是 `core/chat_observer.py` 的模块级 `from tlb_agent.autonomy import PerceptEvent, get_autonomy_runtime`——
伙伴与主 Agent 都经该模块取事件，直接删目录会导致 import 失败、sidecar 起不来。
本次先摘除该 import 与 `record_autonomy_event` 调用，再删包。

## 验证证据

- sidecar 冒烟：`import tlb_agent.server / core.chat_observer / core.companion_loop / core.inner_agent / tools.registry / tools.catalog` 通过
- sidecar 全量回归：`pytest tests --ignore=tests/test_sidecar_process_lifecycle.py` → 1141 passed / 9 skipped；
  2 项失败（`test_shell_exec` 后台进程清理、`test_vision_tool` 图片重定向）已在干净 HEAD 工作树上同样复现，属既有环境问题
- 前端：`tsc --noEmit` 通过；`vitest run` 47 文件 365 用例通过；`npm run build` 通过
- Rust：`cargo check -p tlb-tauri` 通过；`cargo test -p tlb-tauri --lib app_control` 10 passed

## 未决 / 例外

- `features.json` 的 `_readme` 规定「只允许把 passes 从 false 改成 true，禁止删除条目」，因此本次**未**改动 features.json；
  其中 36 条 autonomy/organism/world 相关条目仍为 `passes=true`，与该文件之外的代码现实不一致。
  要消除该不一致需要用户明确放宽 features.json 的协议约束。
- `docs/` 下的历史设计/决策/归档文档按"不改写历史"原则保留。
