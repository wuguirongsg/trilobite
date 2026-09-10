# Conversational Plan Mode Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让计划的生成、对话批准和执行都走同一条 `/chat`，计划块只读展示，执行过程出现在后续消息里。

**Architecture:** 保留 `PlanStore` 与对话内计划工具。新增 `start_plan` / `cancel_plan`，用 request-scoped ContextVar 禁止「刚 create_plan 的同一轮就开始执行」。删除独立 Plan executor、PlanCard 上的执行/保存按钮，以及 `save_step_artifact` → `saveNote` 路径。产物只用 `write_file` / `edit_file`。`running` 计划当轮工具上限 100。

**Tech Stack:** Python 3.11 / FastAPI / LangChain / pytest、React 18 / TypeScript / Vitest、Tauri 2 / Rust。

**Spec:** `docs/design/2026-09-10-conversational-plan-mode.md`

## Global Constraints

- 不编辑 `/Users/wuguirong/sourceCode/inknode`。
- 不做输入栏 Plan/Build 模式开关。
- 不拆掉 `PlanStore` 改成纯 TodoWrite。
- 不改项目任务页 `planRunId` 摘要，不在任务页加执行按钮。
- 不改 tiny/light 档 2 / 3 轮硬顶。
- 普通 full 档默认仍 24 轮；仅 `running` 计划或本轮 `start_plan` 成功后该次 `/chat` 为 100。
- 计划产物禁止调用 `api.saveNote`。
- 新建计划的同一轮 `/chat` 必须拒绝 `start_plan` 和 `mark_step_complete`。
- `update_plan` 后允许同一轮 `start_plan`（边改边批）。
- 每个任务有独立可运行测试；不要顺手重构无关代码。

## File map

| File | Responsibility |
|---|---|
| `sidecar/inknote_agent/plans/storage.py` | `ready`/`running`/`completed` 状态；`start_plan`；步骤全完成则 completed |
| `sidecar/inknote_agent/plans/plan_tools.py` | 硬闸 ContextVar、`start_plan`/`cancel_plan`、去掉 `save_step_artifact` |
| `sidecar/inknote_agent/agents/research_agent.py` | prompt、可上调的 100 轮循环 |
| `sidecar/inknote_agent/server.py` | 删除独立 run/create/patch 端点 |
| `ui/src/components/agent/PlanCard.tsx` | 只读计划块 |
| `ui/src/lib/agentPlans.ts` | 只留 load/list/cancel |
| `sidecar/tests/test_plan_conversation.py` | 状态机与硬闸 |
| `sidecar/tests/test_max_tool_rounds.py` | cap 100 与 running 计划 100 轮 |
| `ui/src/components/agent/PlanCard.test.tsx` | 无执行/保存按钮 |

删除：`plans/executor.py`、`plans/runner.py`、`plans/planner.py`、`PlanModePanel.tsx`、`planExecutionStore.ts`。

---

### Task 1: PlanStore 生命周期

**Files:**
- Modify: `sidecar/inknote_agent/plans/storage.py`
- Modify: `sidecar/inknote_agent/plans/models.py`（若默认 status 仍为 `draft`，创建时显式写 `ready`）
- Test: `sidecar/tests/test_plan_conversation.py`
- Modify: `.harness/state/features.json`（追加 `feat-conversational-plan-mode`，`passes: false`）

**Interfaces:**
- Consumes: 现有 `PlanStore.create_plan_from_steps` / `replace_steps` / `mark_step_status` / `cancel_plan`
- Produces:
  - `PlanStore.create_plan_from_steps(...) -> PlanRun` 的 `status == "ready"`
  - `PlanStore.start_plan(plan_id: str) -> PlanRun | None`（`ready` → `running`；已是 `running` 则原样返回；其它状态返回 `None`）
  - `PlanStore.replace_steps(...)` 将未取消/未完成的计划设回 `ready`
  - `PlanStore.mark_step_status(...)` 若全部步骤 `completed`/`cancelled` 则计划 `completed`
  - `PlanStore.has_running_plan(conversation_id: str) -> bool`

- [ ] **Step 1: Write the failing test**

Create `sidecar/tests/test_plan_conversation.py`:

```python
from __future__ import annotations

import pytest

from inknote_agent.plans.storage import PlanStore


@pytest.fixture
def store(tmp_path):
    PlanStore._instance = None
    instance = PlanStore(db_path=tmp_path / "plans.db")
    PlanStore._instance = instance
    yield instance
    PlanStore._instance = None


def _create(store: PlanStore) -> object:
    return store.create_plan_from_steps(
        conversation_id="conv-1",
        title="调研方案",
        goal="写一份对比",
        rationale="先搜再写",
        mode="mixed",
        steps=[
            {"title": "检索资料", "description": "搜索来源"},
            {"title": "写对比", "description": "写入工作区文件"},
        ],
    )


def test_create_plan_is_ready(store: PlanStore) -> None:
    plan = _create(store)
    assert plan.status == "ready"
    assert all(step.status == "pending" for step in plan.steps)


def test_start_plan_ready_to_running(store: PlanStore) -> None:
    plan = _create(store)
    started = store.start_plan(plan.id)
    assert started is not None
    assert started.status == "running"


def test_start_plan_running_is_idempotent(store: PlanStore) -> None:
    plan = _create(store)
    store.start_plan(plan.id)
    again = store.start_plan(plan.id)
    assert again is not None
    assert again.status == "running"


def test_start_plan_rejects_cancelled(store: PlanStore) -> None:
    plan = _create(store)
    store.cancel_plan(plan.id)
    assert store.start_plan(plan.id) is None


def test_replace_steps_returns_to_ready(store: PlanStore) -> None:
    plan = _create(store)
    store.start_plan(plan.id)
    updated = store.replace_steps(
        plan.id,
        [{"title": "改后的步骤", "description": "只改这一步"}],
    )
    assert updated is not None
    assert updated.status == "ready"


def test_all_steps_complete_marks_plan_completed(store: PlanStore) -> None:
    plan = _create(store)
    store.start_plan(plan.id)
    for step in plan.steps:
        store.mark_step_status(plan.id, step.id, "completed")
    assert store.get_plan(plan.id).status == "completed"


def test_has_running_plan(store: PlanStore) -> None:
    plan = _create(store)
    assert store.has_running_plan("conv-1") is False
    store.start_plan(plan.id)
    assert store.has_running_plan("conv-1") is True
    assert store.has_running_plan("other") is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd sidecar && python -m pytest tests/test_plan_conversation.py -v`

Expected: FAIL（`start_plan` / `has_running_plan` 不存在，或 `status != "ready"`）

- [ ] **Step 3: Write minimal implementation**

In `create_plan_from_steps`，构造 `PlanRun` 时设 `status="ready"`。

在 `PlanStore` 增加：

```python
def start_plan(self, plan_id: str) -> PlanRun | None:
    plan = self.get_plan(plan_id)
    if plan is None:
        return None
    if plan.status == "running":
        return plan
    if plan.status != "ready":
        return None
    now = int(time.time() * 1000)
    with self._connect() as conn:
        conn.execute(
            "UPDATE plans SET status = 'running', updated_at = ? WHERE id = ?",
            (now, plan_id),
        )
        self._record_event(conn, plan_id, "plan_started", {})
    return self.get_plan(plan_id)


def has_running_plan(self, conversation_id: str) -> bool:
    return any(
        plan.status == "running"
        for plan in self.list_plans_by_conversation(conversation_id)
    )
```

`replace_steps`：在更新 title/rationale 的同一条 `UPDATE` 里，若当前 status 不是 `cancelled`/`completed`，加上 `status = 'ready'`。

`mark_step_status`：更新步骤后查询该计划全部步骤；若每一个 status 都在 `("completed", "cancelled")`，则 `UPDATE plans SET status = 'completed'`。

In `.harness/state/features.json` append:

```json
{
  "id": "feat-conversational-plan-mode",
  "description": "Plan 在同一条 /chat 对话中生成、批准和执行；计划块只读；产物走工作区文件；running 计划当轮上限 100",
  "acceptance": "建计划后同一轮不能执行；用户对话批准后工具与步骤出现在后续消息；无保存到笔记/执行全部按钮；running 计划当轮上限 100",
  "depends_on": ["feat-chat-world-grounding"],
  "passes": false
}
```

- [ ] **Step 4: Run the tests and make sure they pass**

Run: `cd sidecar && python -m pytest tests/test_plan_conversation.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add sidecar/inknote_agent/plans/storage.py sidecar/inknote_agent/plans/models.py sidecar/tests/test_plan_conversation.py .harness/state/features.json
git commit -m "$(cat <<'EOF'
feat: persist conversational plan ready/running/completed states

EOF
)"
```

---

### Task 2: 计划工具硬闸与 start/cancel

**Files:**
- Modify: `sidecar/inknote_agent/plans/plan_tools.py`
- Modify: `sidecar/inknote_agent/deep_analysis/tool.py`（排除列表用 `start_plan`/`cancel_plan` 替换 `save_step_artifact`）
- Modify: `sidecar/tests/test_task_completion_reflect.py`（`save_step_artifact` 改为 `write_file`）
- Test: `sidecar/tests/test_plan_conversation.py`（追加硬闸测试）

**Interfaces:**
- Consumes: Task 1 的 `start_plan` / `cancel_plan` / `mark_step_status`
- Produces:
  - `note_plan_created(plan_id: str) -> None`
  - `PLAN_TOOLS = [get_plan_steps, mark_step_complete, get_plan_artifacts]`（无 `save_step_artifact`）
  - `build_conversation_plan_tools(...)` 返回 `create_plan`、`update_plan`、`list_conversation_plans`、`start_plan`、`cancel_plan`
  - 所有变更类工具 JSON 都含 `plan_id`
  - 本轮刚 `create_plan` 的 `plan_id`：`start_plan` / `mark_step_complete` 返回 `ok: false`

- [ ] **Step 1: Write the failing tests**

Append to `sidecar/tests/test_plan_conversation.py`:

```python
import json

from inknote_agent.plans import plan_tools as pt


def test_create_plan_blocks_start_and_complete_same_request(store: PlanStore) -> None:
    tools = {tool.name: tool for tool in pt.build_conversation_plan_tools("conv-1")}
    created = json.loads(
        tools["create_plan"].invoke({
            "title": "T",
            "goal": "G",
            "rationale": "R",
            "steps": [
                {"title": "一步", "description": "说明"},
                {"title": "二步", "description": "说明"},
                {"title": "三步", "description": "说明"},
            ],
        })
    )
    plan_id = created["plan_id"]
    started = json.loads(tools["start_plan"].invoke({"plan_id": plan_id}))
    assert started["ok"] is False
    assert "等待" in started["error"]
    complete = json.loads(
        pt.mark_step_complete.invoke({
            "plan_id": plan_id,
            "step_id": store.get_plan(plan_id).steps[0].id,
            "summary": "不应发生",
        })
    )
    assert complete["ok"] is False


def test_update_then_start_same_request_allowed(store: PlanStore) -> None:
    tools = {tool.name: tool for tool in pt.build_conversation_plan_tools("conv-1")}
    created = json.loads(
        tools["create_plan"].invoke({
            "title": "T",
            "goal": "G",
            "rationale": "R",
            "steps": [
                {"title": "一步", "description": "说明"},
                {"title": "二步", "description": "说明"},
                {"title": "三步", "description": "说明"},
            ],
        })
    )
    plan_id = created["plan_id"]
    pt.reset_plan_turn_guard()
    updated = json.loads(
        tools["update_plan"].invoke({
            "plan_id": plan_id,
            "steps": [{"title": "新一步", "description": "改过了"}],
            "title": "",
            "rationale": "",
        })
    )
    assert updated["ok"] is True
    started = json.loads(tools["start_plan"].invoke({"plan_id": plan_id}))
    assert started["ok"] is True
    assert started["status"] == "running"


def test_mark_step_complete_requires_running(store: PlanStore) -> None:
    plan = _create(store)
    pt.reset_plan_turn_guard()
    result = json.loads(
        pt.mark_step_complete.invoke({
            "plan_id": plan.id,
            "step_id": plan.steps[0].id,
            "summary": "太早了",
        })
    )
    assert result["ok"] is False


def test_cancel_plan_tool(store: PlanStore) -> None:
    tools = {tool.name: tool for tool in pt.build_conversation_plan_tools("conv-1")}
    created = json.loads(
        tools["create_plan"].invoke({
            "title": "T",
            "goal": "G",
            "rationale": "R",
            "steps": [
                {"title": "一步", "description": "说明"},
                {"title": "二步", "description": "说明"},
                {"title": "三步", "description": "说明"},
            ],
        })
    )
    pt.reset_plan_turn_guard()
    cancelled = json.loads(tools["cancel_plan"].invoke({"plan_id": created["plan_id"]}))
    assert cancelled["ok"] is True
    assert store.get_plan(created["plan_id"]).status == "cancelled"


def test_save_step_artifact_removed_from_plan_tools() -> None:
    assert "save_step_artifact" not in {tool.name for tool in pt.PLAN_TOOLS}
    names = {tool.name for tool in pt.build_conversation_plan_tools("conv-1")}
    assert "start_plan" in names
    assert "cancel_plan" in names
```

每个测试开头调用 `pt.reset_plan_turn_guard()`（除「同一请求创建并拦截」那个）。`create_plan` 测试不要先 reset 后再 create——create 自己会记入 guard。`test_create_plan_blocks_*` 不要在 create 前 reset 掉后再误清；fixture 里每个测试开始时 reset 一次，create 测试依赖这次 create 写入 guard。

把 `test_plan_conversation.py` 的 fixture 改成：

```python
@pytest.fixture
def store(tmp_path):
    from inknote_agent.plans import plan_tools as pt
    PlanStore._instance = None
    instance = PlanStore(db_path=tmp_path / "plans.db")
    PlanStore._instance = instance
    pt.reset_plan_turn_guard()
    yield instance
    PlanStore._instance = None
    pt.reset_plan_turn_guard()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd sidecar && python -m pytest tests/test_plan_conversation.py -v`

Expected: FAIL（无 `start_plan` 工具 / 无硬闸）

- [ ] **Step 3: Write minimal implementation**

Replace `sidecar/inknote_agent/plans/plan_tools.py` 顶部与工具实现的关键部分：

```python
from contextvars import ContextVar

_created_plan_ids: ContextVar[frozenset[str]] = ContextVar(
    "created_plan_ids_this_request",
    default=frozenset(),
)


def reset_plan_turn_guard() -> None:
    _created_plan_ids.set(frozenset())


def note_plan_created(plan_id: str) -> None:
    _created_plan_ids.set(_created_plan_ids.get() | {plan_id})


def _created_this_turn(plan_id: str) -> bool:
    return plan_id in _created_plan_ids.get()
```

`create_plan` 成功后：`note_plan_created(plan.id)`，返回 JSON 含 `plan_id`，并带 `"message": "计划已创建，请等待用户确认后再调用 start_plan。"`。

`start_plan` 工具：

```python
@tool
def start_plan(plan_id: str) -> str:
    """用户已在对话中批准该计划后调用，将计划标为 running 并开始按步骤执行。

    刚用 create_plan 建好的同一轮不能调用。计划已是 running 时再调用会成功并提示继续执行。
    """
    if _created_this_turn(plan_id):
        return json.dumps({"ok": False, "plan_id": plan_id, "error": "计划刚创建，必须等待用户下一条消息确认后再 start_plan"}, ensure_ascii=False)
    store = PlanStore.get()
    plan = store.start_plan(plan_id)
    if plan is None:
        return json.dumps({"ok": False, "plan_id": plan_id, "error": "计划不存在或当前状态不可开始"}, ensure_ascii=False)
    return json.dumps({"ok": True, "plan_id": plan.id, "status": plan.status}, ensure_ascii=False)
```

`cancel_plan` 工具调用 `store.cancel_plan`，返回 `{ok, plan_id, status}`。

`mark_step_complete`：若 `_created_this_turn(plan_id)` 或 `store.get_plan(plan_id).status != "running"`，返回 `ok: false`；成功时 JSON 含 `plan_id` 与 `step_id`。

`PLAN_TOOLS = [get_plan_steps, mark_step_complete, get_plan_artifacts]`。删除 `save_step_artifact` 函数。

`build_conversation_plan_tools` 的 return 改为 `[create_plan, update_plan, list_conversation_plans, start_plan, cancel_plan]`。

`deep_analysis/tool.py` 的 `DEEP_ANALYSIS_EXCLUDED_TOOL_NAMES`：删除 `save_step_artifact`，加入 `start_plan`、`cancel_plan`。

`test_task_completion_reflect.py` 里 `save_step_artifact` 记录改为 `write_file`。

- [ ] **Step 4: Run the tests and make sure they pass**

Run: `cd sidecar && python -m pytest tests/test_plan_conversation.py tests/test_task_completion_reflect.py tests/test_tools_catalog.py -v`

Expected: PASS。若 catalog 仍列出 `save_step_artifact`，从断言里拿掉并确认 `start_plan` 在 core 组。

- [ ] **Step 5: Commit**

```bash
git add sidecar/inknote_agent/plans/plan_tools.py sidecar/inknote_agent/deep_analysis/tool.py sidecar/tests/test_plan_conversation.py sidecar/tests/test_task_completion_reflect.py sidecar/tests/test_tools_catalog.py sidecar/inknote_agent/tools/catalog.py
git commit -m "$(cat <<'EOF'
feat: gate plan execution until the next chat turn

EOF
)"
```

---

### Task 3: 工具轮次 cap 100 与 running 计划 100 轮

**Files:**
- Modify: `sidecar/inknote_agent/agents/research_agent.py`（`_MAX_TOOL_ROUNDS_CAP`、`_full_max_tool_rounds`、新增 `_chat_max_tool_rounds`）
- Modify: `sidecar/tests/test_max_tool_rounds.py`
- Modify: `src-tauri/src/commands/config.rs`（clamp `5..=100`）
- Modify: `ui/src/components/settings/SettingsLlmTab.tsx`（`Math.min(100, ...)` 与 input `max={100}`）
- Modify: `ui/src/i18n/locales/zh-CN.json`、`ui/src/i18n/locales/en-US.json`（hint `5–100`）

**Interfaces:**
- Consumes: `PlanStore.has_running_plan`
- Produces:
  - `_MAX_TOOL_ROUNDS_CAP = 100`
  - `PLAN_EXECUTION_MAX_TOOL_ROUNDS = 100`
  - `_full_max_tool_rounds() -> int` clamp `5..100`，默认 24
  - `_chat_max_tool_rounds(conversation_id: str) -> int`：有 `running` 计划则 100，否则 `_full_max_tool_rounds()`

- [ ] **Step 1: Write the failing test**

Replace `sidecar/tests/test_max_tool_rounds.py` 中 clamp 用例，并追加：

```python
def test_full_max_tool_rounds_clamps(monkeypatch: pytest.MonkeyPatch) -> None:
    from inknote_agent.agents import research_agent as ra
    from inknote_agent.core.settings import AgentSettings

    monkeypatch.setenv("INKNOTE_MAX_TOOL_ROUNDS", "99")
    AgentSettings.model_config
    assert ra._full_max_tool_rounds() == 99

    monkeypatch.setenv("INKNOTE_MAX_TOOL_ROUNDS", "150")
    assert ra._full_max_tool_rounds() == 100

    monkeypatch.setenv("INKNOTE_MAX_TOOL_ROUNDS", "2")
    assert ra._full_max_tool_rounds() == 5


def test_chat_max_tool_rounds_uses_100_when_plan_running(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from inknote_agent.agents.research_agent import _chat_max_tool_rounds
    from inknote_agent.plans.storage import PlanStore

    PlanStore._instance = None
    store = PlanStore(db_path=tmp_path / "plans.db")
    PlanStore._instance = store
    monkeypatch.delenv("INKNOTE_MAX_TOOL_ROUNDS", raising=False)
    plan = store.create_plan_from_steps(
        conversation_id="conv-run",
        title="T",
        goal="G",
        rationale="R",
        mode="mixed",
        steps=[{"title": "a", "description": "d"}, {"title": "b", "description": "d"}],
    )
    assert _chat_max_tool_rounds("conv-run") == 24
    store.start_plan(plan.id)
    assert _chat_max_tool_rounds("conv-run") == 100
    PlanStore._instance = None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd sidecar && python -m pytest tests/test_max_tool_rounds.py -v`

Expected: FAIL（99 仍被 clamp 到 50，或 `_chat_max_tool_rounds` 不存在）

- [ ] **Step 3: Write minimal implementation**

In `research_agent.py`:

```python
_MAX_TOOL_ROUNDS_CAP = 100
PLAN_EXECUTION_MAX_TOOL_ROUNDS = 100


def _full_max_tool_rounds() -> int:
    try:
        raw = int(AgentSettings().inknote_max_tool_rounds)
    except Exception:
        raw = _MAX_TOOL_ROUNDS
    return max(_MIN_TOOL_ROUNDS, min(_MAX_TOOL_ROUNDS_CAP, raw))


def _chat_max_tool_rounds(conversation_id: str) -> int:
    from inknote_agent.plans.storage import PlanStore
    if conversation_id and PlanStore.get().has_running_plan(conversation_id):
        return PLAN_EXECUTION_MAX_TOOL_ROUNDS
    return _full_max_tool_rounds()
```

`run_chat` 的 full 档把 `max_rounds = _full_max_tool_rounds()` 改成 `max_rounds = _chat_max_tool_rounds(req.session_id)`。本任务先不要改 `for _ in range`；下一任务再改成可中途上调。

Rust：`src-tauri/src/commands/config.rs` 注释与 `rounds.clamp(5, 100)`。

UI：`SettingsLlmTab.tsx` 的 `Math.min(100, Math.max(5, ...))`、`<input max={100}>`。i18n hint 改为「范围 5–100，默认 24」/ `Range 5–100, default 24`。

- [ ] **Step 4: Run the tests and make sure they pass**

Run: `cd sidecar && python -m pytest tests/test_max_tool_rounds.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add sidecar/inknote_agent/agents/research_agent.py sidecar/tests/test_max_tool_rounds.py src-tauri/src/commands/config.rs ui/src/components/settings/SettingsLlmTab.tsx ui/src/i18n/locales/zh-CN.json ui/src/i18n/locales/en-US.json
git commit -m "$(cat <<'EOF'
feat: raise plan execution tool-round cap to 100

EOF
)"
```

---

### Task 4: 对话 Agent prompt 与执行中上调轮次

**Files:**
- Modify: `sidecar/inknote_agent/agents/research_agent.py`
- Test: `sidecar/tests/test_plan_prompt.py`
- Modify: `sidecar/tests/test_research_agent_dsml.py`（capability guidance 仍含「多步骤规划」，并出现 `start_plan`）

**Interfaces:**
- Consumes: `PLAN_EXECUTION_MAX_TOOL_ROUNDS`、`start_plan` 工具名
- Produces: full 档 prompt 要求 create 后停止、批准后 `start_plan`、产物用 `write_file`/`edit_file`；`run_chat` 工具循环在 `start_plan` 成功后把 `max_rounds` 提到 100

- [ ] **Step 1: Write the failing test**

Create `sidecar/tests/test_plan_prompt.py`:

```python
from types import SimpleNamespace

from inknote_agent.agents.research_agent import _FULL_TIER_POLICY, _build_capability_guidance


def test_plan_policy_requires_user_confirmation() -> None:
    assert "start_plan" in _FULL_TIER_POLICY
    assert "write_file" in _FULL_TIER_POLICY
    assert "等待用户确认" in _FULL_TIER_POLICY


def test_capability_guidance_mentions_start_plan() -> None:
    text = _build_capability_guidance([
        SimpleNamespace(name="create_plan"),
        SimpleNamespace(name="start_plan"),
        SimpleNamespace(name="write_file"),
    ])
    assert "start_plan" in text
    assert "等待用户确认" in text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd sidecar && python -m pytest tests/test_plan_prompt.py -v`

Expected: FAIL（旧 prompt 不含 `start_plan`）

- [ ] **Step 3: Write minimal implementation**

Replace `_FULL_TIER_POLICY` 中计划那一行：

```
- 目标清楚且确实需要跨多个步骤、跨时间推进时，可调用 create_plan 创建 3–8 个有产出的步骤。创建后必须停止，用文字请用户确认；同一轮禁止 start_plan 或 mark_step_complete。用户批准后再 start_plan，按步骤使用工具，每步 mark_step_complete。修改计划用 update_plan：只改不批则再次等待；边改边批可紧接着 start_plan。取消用 cancel_plan。已是 running 的计划直接继续，不必再批准。步骤的真实产出用 write_file 或 edit_file，不要声称保存为笔记。简单任务直接完成，已有计划先 list_conversation_plans 再推进。
```

把 `_build_capability_guidance` 里 `if "create_plan" in names` 的那一行改成：

```
- **多步骤规划**：目标清楚且需要多个有依赖的产出时使用 create_plan；创建后等待用户确认，同一轮不要 start_plan。用户批准后 start_plan，产物用 write_file/edit_file。已有 running 计划直接继续。
```

`run_chat` 把

```python
        for _ in range(max_rounds):
```

改成：

```python
        rounds_used = 0
        while rounds_used < max_rounds:
            rounds_used += 1
```

在处理完本轮 `tool_end` 之后（`for tc, output in results:` 循环内），若 `tc["name"] == "start_plan"` 且 output JSON `ok` 为 true：

```python
                    if tc["name"] == "start_plan":
                        try:
                            payload = json.loads(output)
                        except Exception:
                            payload = {}
                        if payload.get("ok"):
                            max_rounds = max(max_rounds, PLAN_EXECUTION_MAX_TOOL_ROUNDS)
```

- [ ] **Step 4: Run the tests and make sure they pass**

Run: `cd sidecar && python -m pytest tests/test_plan_prompt.py tests/test_research_agent_dsml.py tests/test_max_tool_rounds.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add sidecar/inknote_agent/agents/research_agent.py sidecar/tests/test_plan_prompt.py sidecar/tests/test_research_agent_dsml.py
git commit -m "$(cat <<'EOF'
feat: keep plan execution in the chat agent loop

EOF
)"
```

---

### Task 5: 删除独立 Plan executor 与 HTTP 执行入口

**Files:**
- Delete: `sidecar/inknote_agent/plans/executor.py`
- Delete: `sidecar/inknote_agent/plans/runner.py`
- Delete: `sidecar/inknote_agent/plans/planner.py`
- Delete: `sidecar/tests/test_plan_task_completion_review.py`
- Modify: `sidecar/inknote_agent/server.py`（去掉 `POST /plans`、`POST /plans/{id}/run`、`POST /plans/{id}/steps/{id}/run`、`PATCH /plans/{id}/steps/{id}` 及对应 import）
- Modify: `sidecar/inknote_agent/plans/storage.py`（删除仅被 HTTP `POST /plans` 使用的 `async def create_plan`）
- Modify: `sidecar/tests/test_deep_analysis_tool.py`（去掉 `_build_executor_tools`）
- Modify: `ui/src/lib/agentPlans.ts`（删除 `createAgentPlan`、`runAgentPlanStep`、`runAgentPlanFull`、`updateAgentPlanStepStatus`；保留 `loadAgentPlan`、`listAgentPlans`、`cancelAgentPlan`）

**Interfaces:**
- Consumes: 无
- Produces: sidecar 不再提供第二条计划执行通道；`GET /plans`、`GET /plans/{id}`、`POST /plans/{id}/cancel` 仍在

- [ ] **Step 1: Write the failing test**

Add `sidecar/tests/test_plan_http_routes.py`：

```python
from fastapi.routing import APIRoute

from inknote_agent.server import app


def test_plan_execute_routes_removed() -> None:
    paths = {
        (route.path, tuple(sorted(route.methods)))
        for route in app.routes
        if isinstance(route, APIRoute)
    }
    assert ("/plans", ("POST",)) not in paths
    assert not any(path == "/plans/{plan_id}/run" for path, _ in paths)
    assert not any("/steps/{step_id}/run" in path for path, _ in paths)
    assert not any(path.endswith("/steps/{step_id}") and "PATCH" in methods for path, methods in paths)
    assert ("/plans/{plan_id}", ("GET",)) in paths or any(
        path == "/plans/{plan_id}" and "GET" in methods for path, methods in paths
    )
```

FastAPI 的 `route.methods` 常含 `GET` 与 `HEAD`。断言用 `"POST" not in methods` / `"PATCH" not in methods`，不要要求 methods 精确等于单元素元组。更稳妥：

```python
def _methods(path: str) -> set[str]:
    found: set[str] = set()
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path == path:
            found |= set(route.methods)
    return found

def test_plan_execute_routes_removed() -> None:
    assert "POST" not in _methods("/plans")
    assert "POST" not in _methods("/plans/{plan_id}/run")
    assert "POST" not in _methods("/plans/{plan_id}/steps/{step_id}/run")
    assert "PATCH" not in _methods("/plans/{plan_id}/steps/{step_id}")
    assert "GET" in _methods("/plans/{plan_id}")
    assert "POST" in _methods("/plans/{plan_id}/cancel")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd sidecar && python -m pytest tests/test_plan_http_routes.py -v`

Expected: FAIL（旧 POST 仍在）

- [ ] **Step 3: Write minimal implementation**

`server.py`：删除 `from inknote_agent.plans.executor import run_plan_executor`、`from inknote_agent.plans.runner import run_plan_step`，以及四个端点函数；更新该段注释为「计划只经 /chat 工具写入 PlanStore；本文件只提供 GET 与 cancel」。

删除 `executor.py` / `runner.py` / `planner.py` / `test_plan_task_completion_review.py`。

`storage.py` 删除 `async def create_plan` 及 `from inknote_agent.plans.planner import create_initial_plan`。

`test_deep_analysis_tool.py`：删除 `from inknote_agent.plans.executor import _build_executor_tools` 与 `plan_names = ...` / `assert "run_deep_analysis" not in plan_names`。

`agentPlans.ts` 删除 create/run/patch helpers，保留：

```typescript
export async function listAgentPlans(): Promise<PlanListItem[]> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<PlanListItem[]>(port, "/plans");
}

export async function loadAgentPlan(planId: string): Promise<PlanRun> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<PlanRun>(port, `/plans/${planId}`);
}

export async function cancelAgentPlan(planId: string): Promise<PlanRun> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<PlanRun>(port, `/plans/${planId}/cancel`, { method: "POST" });
}
```

`TasksTab.tsx` 继续只用 `loadAgentPlan`。

- [ ] **Step 4: Run the tests and make sure they pass**

Run: `cd sidecar && python -m pytest tests/test_plan_http_routes.py tests/test_deep_analysis_tool.py tests/test_plan_conversation.py tests/test_tools_catalog.py -v`

Expected: PASS。再 `cd sidecar && python -m pytest tests/test_plan_task_completion_review.py -v` 应报 file not found / collected 0，不要再引用该文件。

- [ ] **Step 5: Commit**

```bash
git add -A sidecar/inknote_agent/plans sidecar/inknote_agent/server.py sidecar/tests/test_plan_http_routes.py sidecar/tests/test_deep_analysis_tool.py sidecar/tests/test_plan_task_completion_review.py ui/src/lib/agentPlans.ts
git commit -m "$(cat <<'EOF'
refactor: drop the separate plan executor session

EOF
)"
```

---

### Task 6: 只读计划块与去掉执行 UI

**Files:**
- Modify: `ui/src/components/agent/PlanCard.tsx`（重写成只读）
- Create: `ui/src/components/agent/PlanCard.test.tsx`
- Delete: `ui/src/components/agent/PlanModePanel.tsx`
- Delete: `ui/src/stores/planExecutionStore.ts`
- Modify: `ui/src/components/AgentPanel.tsx`（`PLAN_MUTATING_TOOLS` 加入 `start_plan`/`cancel_plan`，去掉 `save_step_artifact`）
- Modify: `ui/src/components/agent/toolMeta.ts` 与 `zh-CN.json` / `en-US.json` 的 `agent.tools.actions.*`
- Modify: `ui/src/components/agent/MessageBubble.tsx`（`create_plan` 仍渲染 PlanCard；`start_plan`/`mark_step_complete` 走普通 `ToolCallBlock`）

**Interfaces:**
- Consumes: `loadAgentPlan`、`inknote:plan-updated`
- Produces: 计划块展示标题、步骤勾选、rationale、提示「回复确认后开始，也可以直接说要改哪一步」；无「执行全部」「运行」「保存到笔记」「取消计划」；无内部 live 工具流

- [ ] **Step 1: Write the failing test**

Create `ui/src/components/agent/PlanCard.test.tsx`。为避免挂载时请求 sidecar，从 `PlanCard.tsx` 导出纯展示组件 `PlanChecklist`（props: `plan: PlanRun`）。测试只渲染它：

```tsx
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { PlanChecklist } from "./PlanCard";
import type { PlanRun } from "../../lib/agentPlans";

const plan: PlanRun = {
  id: "p1",
  title: "对比方案",
  goal: "写对比",
  rationale: "先搜再写",
  mode: "mixed",
  status: "ready",
  context_scope: {},
  steps: [
    {
      id: "s1",
      index: 1,
      title: "检索资料",
      description: "搜索来源",
      status: "pending",
      artifact_refs: [],
      created_at: 1,
      updated_at: 1,
    },
  ],
  artifacts: [],
  created_at: 1,
  updated_at: 1,
};

describe("PlanChecklist", () => {
  it("shows steps and confirmation hint without execution actions", () => {
    const html = renderToStaticMarkup(<PlanChecklist plan={plan} />);
    expect(html).toContain("对比方案");
    expect(html).toContain("检索资料");
    expect(html).toContain("回复确认后开始");
    expect(html).not.toContain("执行全部");
    expect(html).not.toContain("保存到笔记");
    expect(html).not.toContain("取消计划");
    expect(html).not.toContain("运行");
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ui && pnpm exec vitest run src/components/agent/PlanCard.test.tsx`

Expected: FAIL（`PlanChecklist` 未导出，或旧卡片仍含按钮文案）

- [ ] **Step 3: Write minimal implementation**

`PlanCard.tsx` 只保留：加载、`inknote:plan-updated` 刷新、`PlanChecklist`。删除 `saveArtifactToNote`、`executeStep`、`runAllSteps`、`handleStopExecution`、`appendPlanSummaryToConversation`、`planExecutionStore`、`AuthDialog`、产物列表。

`PlanChecklist` 结构：

```tsx
export function PlanChecklist({ plan }: { plan: PlanRun }) {
  const completedCount = plan.steps.filter((s) => s.status === "completed").length;
  const waiting = plan.status === "ready" || plan.status === "draft";
  const isCancelled = plan.status === "cancelled";
  return (
    <div className={`rounded-xl border overflow-hidden w-full ${isCancelled ? "border-outline-variant/20 bg-surface-container-lowest" : "border-primary/20 bg-primary/5"}`}>
      <div className="px-3 py-2.5">
        <div className="flex items-center gap-1.5">
          <span className="text-2xs font-bold uppercase tracking-widest text-primary/70">计划</span>
          <span className="text-2xs text-on-surface-variant/45">{completedCount}/{plan.steps.length} 完成</span>
          {isCancelled && <span className="text-2xs px-1.5 py-0.5 rounded-full bg-on-surface-variant/10">已取消</span>}
        </div>
        <div className="mt-0.5 text-sm font-medium">{plan.title}</div>
      </div>
      {plan.rationale && (
        <div className="mx-3 mb-2.5 px-2.5 py-2 rounded-lg bg-surface-container-lowest border border-outline-variant/15 text-2xs text-on-surface-variant/60">
          {plan.rationale}
        </div>
      )}
      <div className="px-3 pb-2 divide-y divide-outline-variant/10">
        {plan.steps.map((step) => (
          <div key={step.id} className="flex gap-2.5 py-2">
            {step.status === "completed" ? <CheckCircle2 size={13} className="text-primary flex-shrink-0 mt-0.5" /> : <Circle size={13} className="text-on-surface-variant/30 flex-shrink-0 mt-0.5" />}
            <div className="min-w-0">
              <span className={`text-xs ${step.status === "completed" ? "text-on-surface-variant/50 line-through" : "text-on-surface"}`}>
                {step.index}. {step.title}
              </span>
              {step.description && step.status !== "completed" && (
                <p className="mt-0.5 text-2xs text-on-surface-variant/45">{step.description}</p>
              )}
            </div>
          </div>
        ))}
      </div>
      {waiting && !isCancelled && (
        <div className="border-t border-outline-variant/15 px-3 py-2 text-2xs text-on-surface-variant/55">
          回复确认后开始，也可以直接说要改哪一步
        </div>
      )}
    </div>
  );
}
```

`PlanCard` 加载后渲染 `<PlanChecklist plan={plan} />`。

`AgentPanel.tsx`：

```typescript
const PLAN_MUTATING_TOOLS = new Set([
  "create_plan",
  "update_plan",
  "start_plan",
  "cancel_plan",
  "mark_step_complete",
]);
```

`MessageBubble.tsx`：继续只对 `create_plan` 渲染 `PlanCard`；不要把 `start_plan` 替换成卡片。

删除 `PlanModePanel.tsx`、`planExecutionStore.ts`。全库 grep 确认无剩余 import。

`toolMeta.ts`：删除 `save_step_artifact`；增加 `start_plan`、`cancel_plan` 的 icon 与 i18n key。`zh-CN.json` / `en-US.json` 的 `agent.tools.actions` 增加 `start_plan`（开始执行计划 / Starting the plan）、`cancel_plan`（取消计划 / Cancelling the plan），删除 `save_step_artifact`。

- [ ] **Step 4: Run the tests and make sure they pass**

Run:

```bash
cd ui && pnpm exec vitest run src/components/agent/PlanCard.test.tsx src/components/agent/MessageBubble.test.tsx
cd ui && pnpm exec tsc --noEmit
```

Expected: tests PASS；`tsc` 无因删除 store/run API 产生的错误。

- [ ] **Step 5: Commit**

```bash
git add ui/src/components/agent/PlanCard.tsx ui/src/components/agent/PlanCard.test.tsx ui/src/components/agent/PlanModePanel.tsx ui/src/stores/planExecutionStore.ts ui/src/components/AgentPanel.tsx ui/src/components/agent/toolMeta.ts ui/src/components/agent/MessageBubble.tsx ui/src/i18n/locales/zh-CN.json ui/src/i18n/locales/en-US.json
git commit -m "$(cat <<'EOF'
feat: show plan progress as a read-only conversation block

EOF
)"
```

实现全部完成后，把 `.harness/state/features.json` 里 `feat-conversational-plan-mode` 的 `passes` 改为 `true`（仅 false→true），再跑一遍：

```bash
cd sidecar && python -m pytest tests/test_plan_conversation.py tests/test_max_tool_rounds.py tests/test_plan_http_routes.py tests/test_plan_prompt.py tests/test_tools_catalog.py tests/test_deep_analysis_tool.py -v
cd ui && pnpm exec vitest run src/components/agent/PlanCard.test.tsx
```

然后 commit：`test: mark conversational plan mode as passing`。

冒烟（人工）：`/chat` 让 Agent 建一个 3 步计划 → 同一轮不得执行 → 回复「开始」→ 后续消息出现工具与 `mark_step_complete` → 计划块打勾 → 无「保存到笔记」。
