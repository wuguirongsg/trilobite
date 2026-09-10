# Chat Timeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让一条 `/chat` 回复按 SSE 发生顺序展示思考、工具、计划快照和正文，计划清单在生命周期工具完成时出现在当前位置并冻结当时进度。

**Architecture:** 前端 `Message.blocks` 作为新气泡的展示顺序来源。纯函数 `streamBlocks.ts` 按事件追加/合并块；`AgentPanel` 在现有 SSE 循环里调用这些函数，并在计划生命周期工具成功后 `GET` 计划、插入冻结快照。`MessageBubble` 有 `blocks` 时按数组渲染，无 `blocks` 时保持旧分桶。Sidecar 不改。

**Tech Stack:** React 18 / TypeScript / Vitest。

**Spec:** `docs/design/2026-09-10-chat-timeline.md`

## Global Constraints

- 不编辑 `/Users/wuguirong/sourceCode/inknode`。
- 不改 sidecar ReAct 循环、工具轮次、硬闸、prompt。
- 不把 `blocks` 或完整 `toolCalls` 回传给模型。
- 不改深度分析卡内部思考流。
- 不把每一轮 ReAct 拆成多条 assistant 消息。
- 不做输入栏 Plan/Build 开关，不改 tiny/light 轮次。
- 每个任务有独立可运行测试；不要顺手重构无关代码。

## File map

| File | Responsibility |
|---|---|
| `ui/src/components/agent/types.ts` | `StreamBlock`；`Message.blocks` |
| `ui/src/components/agent/streamBlocks.ts` | SSE → blocks 纯函数；生命周期工具集合；legacy 字段同步 |
| `ui/src/components/agent/streamBlocks.test.ts` | helper 单测 |
| `ui/src/components/agent/MessageBubble.tsx` | 有 `blocks` 时按时间线渲染 |
| `ui/src/components/agent/MessageBubble.test.tsx` | 交错顺序、冻结快照、旧消息分桶 |
| `ui/src/components/AgentPanel.tsx` | SSE 写入 `blocks`；计划 GET 后插入快照 |
| `ui/src/components/agent/convStorage.test.ts` | 历史回传不含 `blocks` |
| `ui/src/components/agent/PlanCard.tsx` | 不改 API；时间线用已有 `PlanChecklist` |

---

### Task 1: StreamBlock 类型与纯函数

**Files:**
- Modify: `ui/src/components/agent/types.ts`
- Create: `ui/src/components/agent/streamBlocks.ts`
- Test: `ui/src/components/agent/streamBlocks.test.ts`

**Interfaces:**
- Consumes: `ToolCall`（`types.ts`）、`PlanRun`（`ui/src/lib/agentPlans.ts`）
- Produces:
  - `StreamBlock` 联合类型（见下方代码，与 spec 一致）
  - `PLAN_LIFECYCLE_TOOLS: ReadonlySet<string>`
  - `parsePlanId(output: string): string | null`
  - `applyThought(blocks: StreamBlock[] | undefined, chunk: string): StreamBlock[]`
  - `applyToolStart(blocks: StreamBlock[] | undefined, tool: ToolCall): StreamBlock[]`
  - `applyToolEnd(blocks: StreamBlock[] | undefined, name: string, output: string | undefined): StreamBlock[]`
  - `applyToken(blocks: StreamBlock[] | undefined, chunk: string): StreamBlock[]`
  - `applyReflection(blocks: StreamBlock[] | undefined, text: string, kind?: string): StreamBlock[]`
  - `appendPlanSnapshot(blocks: StreamBlock[] | undefined, planId: string, snapshot: PlanRun): StreamBlock[]`
  - `shouldRenderToolBlock(blocks: StreamBlock[], index: number): boolean`
  - `syncLegacyFields(blocks: StreamBlock[]): { thought: string; toolCalls: ToolCall[]; content: string; reflection?: string }`

- [ ] **Step 1: Write the failing test**

Create `ui/src/components/agent/streamBlocks.test.ts`:

```ts
import { describe, expect, it } from "vitest";
import type { PlanRun } from "../../lib/agentPlans";
import {
  PLAN_LIFECYCLE_TOOLS,
  appendPlanSnapshot,
  applyReflection,
  applyThought,
  applyToken,
  applyToolEnd,
  applyToolStart,
  parsePlanId,
  shouldRenderToolBlock,
  syncLegacyFields,
} from "./streamBlocks";
import type { StreamBlock } from "./types";

const snapshot = (completed: number): PlanRun => ({
  id: "plan-1",
  title: "调研",
  goal: "写对比",
  rationale: "",
  mode: "mixed",
  status: completed >= 2 ? "completed" : "running",
  context_scope: {},
  steps: [
    {
      id: "s1",
      index: 1,
      title: "检索",
      description: "",
      status: completed >= 1 ? "completed" : "pending",
      artifact_refs: [],
      created_at: 1,
      updated_at: 1,
    },
    {
      id: "s2",
      index: 2,
      title: "撰写",
      description: "",
      status: completed >= 2 ? "completed" : "pending",
      artifact_refs: [],
      created_at: 1,
      updated_at: 1,
    },
  ],
  artifacts: [],
  created_at: 1,
  updated_at: 1,
});

describe("streamBlocks", () => {
  it("merges consecutive thought chunks then starts a new thought after a tool", () => {
    let blocks: StreamBlock[] = [];
    blocks = applyThought(blocks, "先看目录");
    blocks = applyThought(blocks, "再读文件");
    expect(blocks).toHaveLength(1);
    expect(blocks[0]).toEqual({ type: "thought", text: "先看目录再读文件" });
    blocks = applyToolStart(blocks, { name: "list_dir", input: { path: "." }, status: "running" });
    blocks = applyThought(blocks, "接下来写入");
    expect(blocks.map((b) => b.type)).toEqual(["thought", "tool", "thought"]);
    expect(blocks[2]).toEqual({ type: "thought", text: "接下来写入" });
  });

  it("completes the matching running tool and appends tokens as text", () => {
    let blocks = applyToolStart(undefined, { name: "read_file", input: { path: "a.md" }, status: "running" });
    blocks = applyToolEnd(blocks, "read_file", "ok");
    blocks = applyToken(blocks, "结论");
    blocks = applyToken(blocks, "如下");
    expect(blocks[0]).toMatchObject({ type: "tool", tool: { status: "done", output: "ok" } });
    expect(blocks[1]).toEqual({ type: "text", text: "结论如下" });
  });

  it("parses plan_id and hides lifecycle tools only when the next block is a plan snapshot", () => {
    expect(parsePlanId('{"ok":true,"plan_id":"abc"}')).toBe("abc");
    expect(parsePlanId("not-json")).toBeNull();
    expect(PLAN_LIFECYCLE_TOOLS.has("mark_step_complete")).toBe(true);
    expect(PLAN_LIFECYCLE_TOOLS.has("get_plan_steps")).toBe(false);

    let blocks = applyToolStart(undefined, { name: "create_plan", input: {}, status: "running" });
    blocks = applyToolEnd(blocks, "create_plan", '{"plan_id":"plan-1"}');
    expect(shouldRenderToolBlock(blocks, 0)).toBe(true);
    blocks = appendPlanSnapshot(blocks, "plan-1", snapshot(0));
    expect(shouldRenderToolBlock(blocks, 0)).toBe(false);
    expect(blocks[1]).toMatchObject({ type: "plan", planId: "plan-1" });
    expect(blocks[1].type === "plan" && blocks[1].snapshot.steps[0].status).toBe("pending");
  });

  it("keeps two plan snapshots independent", () => {
    let blocks: StreamBlock[] = [];
    blocks = appendPlanSnapshot(blocks, "plan-1", snapshot(0));
    blocks = appendPlanSnapshot(blocks, "plan-1", snapshot(2));
    expect(blocks).toHaveLength(2);
    if (blocks[0].type !== "plan" || blocks[1].type !== "plan") throw new Error("expected plan blocks");
    expect(blocks[0].snapshot.steps.filter((s) => s.status === "completed")).toHaveLength(0);
    expect(blocks[1].snapshot.steps.filter((s) => s.status === "completed")).toHaveLength(2);
  });

  it("syncs concatenated thought, tools, content, and reflection without plan blocks", () => {
    let blocks: StreamBlock[] = [];
    blocks = applyThought(blocks, "想");
    blocks = applyToolStart(blocks, { name: "list_dir", input: {}, status: "running" });
    blocks = applyToolEnd(blocks, "list_dir", "[]");
    blocks = applyReflection(blocks, "任务复盘通过", "task_review");
    blocks = applyToken(blocks, "好了");
    blocks = appendPlanSnapshot(blocks, "plan-1", snapshot(0));
    expect(syncLegacyFields(blocks)).toEqual({
      thought: "想",
      toolCalls: [{ name: "list_dir", input: {}, output: "[]", status: "done" }],
      content: "好了",
      reflection: "任务复盘通过",
    });
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
cd /Users/wuguirong/sourceCode/trilobite/ui && npm test -- src/components/agent/streamBlocks.test.ts
```

Expected: FAIL，找不到 `./streamBlocks` 或 `StreamBlock`。

- [ ] **Step 3: Add types**

In `ui/src/components/agent/types.ts`, after `ToolCall`:

```ts
export type StreamBlock =
  | { type: "thought"; text: string }
  | { type: "tool"; tool: ToolCall }
  | { type: "plan"; planId: string; snapshot: import("../../lib/agentPlans").PlanRun }
  | { type: "text"; text: string }
  | { type: "reflection"; text: string; kind?: string };
```

On `Message`, add `blocks?: StreamBlock[];` next to `toolCalls`.

Prefer a top-level `import type { PlanRun } from "../../lib/agentPlans"` if that file already has other imports; otherwise the inline import above is fine. Do not introduce a circular import: `agentPlans.ts` must not import `types.ts`.

- [ ] **Step 4: Implement streamBlocks.ts**

Create `ui/src/components/agent/streamBlocks.ts`:

```ts
import type { PlanRun } from "../../lib/agentPlans";
import type { StreamBlock, ToolCall } from "./types";

export const PLAN_LIFECYCLE_TOOLS: ReadonlySet<string> = new Set([
  "create_plan",
  "update_plan",
  "start_plan",
  "cancel_plan",
  "mark_step_complete",
]);

export function parsePlanId(output: string): string | null {
  try {
    const parsed = JSON.parse(output) as { plan_id?: unknown };
    return typeof parsed.plan_id === "string" ? parsed.plan_id : null;
  } catch {
    return null;
  }
}

function cloneBlocks(blocks: StreamBlock[] | undefined): StreamBlock[] {
  return blocks ? [...blocks] : [];
}

export function applyThought(blocks: StreamBlock[] | undefined, chunk: string): StreamBlock[] {
  const next = cloneBlocks(blocks);
  const last = next[next.length - 1];
  if (last?.type === "thought") {
    next[next.length - 1] = { type: "thought", text: last.text + chunk };
    return next;
  }
  next.push({ type: "thought", text: chunk });
  return next;
}

export function applyToolStart(blocks: StreamBlock[] | undefined, tool: ToolCall): StreamBlock[] {
  const next = cloneBlocks(blocks);
  next.push({ type: "tool", tool });
  return next;
}

export function applyToolEnd(
  blocks: StreamBlock[] | undefined,
  name: string,
  output: string | undefined,
): StreamBlock[] {
  const next = cloneBlocks(blocks);
  for (let i = next.length - 1; i >= 0; i--) {
    const block = next[i];
    if (block.type === "tool" && block.tool.name === name && block.tool.status === "running") {
      next[i] = { type: "tool", tool: { ...block.tool, output, status: "done" } };
      break;
    }
  }
  return next;
}

export function applyToken(blocks: StreamBlock[] | undefined, chunk: string): StreamBlock[] {
  const next = cloneBlocks(blocks);
  const last = next[next.length - 1];
  if (last?.type === "text") {
    next[next.length - 1] = { type: "text", text: last.text + chunk };
    return next;
  }
  next.push({ type: "text", text: chunk });
  return next;
}

export function applyReflection(
  blocks: StreamBlock[] | undefined,
  text: string,
  kind?: string,
): StreamBlock[] {
  const next = cloneBlocks(blocks);
  next.push({ type: "reflection", text, kind });
  return next;
}

export function appendPlanSnapshot(
  blocks: StreamBlock[] | undefined,
  planId: string,
  snapshot: PlanRun,
): StreamBlock[] {
  const next = cloneBlocks(blocks);
  next.push({
    type: "plan",
    planId,
    snapshot: structuredClone(snapshot),
  });
  return next;
}

export function shouldRenderToolBlock(blocks: StreamBlock[], index: number): boolean {
  const block = blocks[index];
  if (block?.type !== "tool") return false;
  if (!PLAN_LIFECYCLE_TOOLS.has(block.tool.name)) return true;
  return blocks[index + 1]?.type !== "plan";
}

export function syncLegacyFields(blocks: StreamBlock[]): {
  thought: string;
  toolCalls: ToolCall[];
  content: string;
  reflection?: string;
} {
  let thought = "";
  let content = "";
  let reflection = "";
  const toolCalls: ToolCall[] = [];
  for (const block of blocks) {
    if (block.type === "thought") thought += block.text;
    else if (block.type === "tool") toolCalls.push(block.tool);
    else if (block.type === "text") content += block.text;
    else if (block.type === "reflection") {
      reflection = reflection ? `${reflection}\n${block.text}` : block.text;
    }
  }
  return { thought, toolCalls, content, reflection: reflection || undefined };
}
```

- [ ] **Step 5: Run tests**

```bash
cd /Users/wuguirong/sourceCode/trilobite/ui && npm test -- src/components/agent/streamBlocks.test.ts
```

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add ui/src/components/agent/types.ts ui/src/components/agent/streamBlocks.ts ui/src/components/agent/streamBlocks.test.ts
git commit -m "$(cat <<'EOF'
feat: add chat stream block helpers

Record thought, tool, plan, and text chunks in SSE order so the bubble can render a timeline later.
EOF
)"
```

---

### Task 2: MessageBubble 按 blocks 时间线渲染

**Files:**
- Modify: `ui/src/components/agent/MessageBubble.tsx`
- Test: `ui/src/components/agent/MessageBubble.test.tsx`

**Interfaces:**
- Consumes: `Message.blocks`、`shouldRenderToolBlock`、`PlanChecklist`、现有 `ThoughtBlock` / `ToolCallBlock` / `ReflectionBlock` / `DeepAnalysisCard` / `MarkdownContent`
- Produces: 有 `blocks` 时按数组顺序渲染；无 `blocks` 时保持现有分桶（工具 → 思考 → 正文）

- [ ] **Step 1: Write the failing tests**

Append to `ui/src/components/agent/MessageBubble.test.tsx`:

```ts
describe("MessageBubble timeline", () => {
  const planSnapshot = (completed: boolean) => ({
    id: "plan-1",
    title: "调研方案",
    goal: "写对比",
    rationale: "",
    mode: "mixed" as const,
    status: completed ? "completed" as const : "ready" as const,
    context_scope: {},
    steps: [
      {
        id: "s1",
        index: 1,
        title: "检索资料",
        description: "搜索来源",
        status: completed ? "completed" as const : "pending" as const,
        artifact_refs: [],
        created_at: 1,
        updated_at: 1,
      },
    ],
    artifacts: [],
    created_at: 1,
    updated_at: 1,
  });

  it("renders thought then tool then later thought then plan then text in block order", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "最终结论",
          thought: "旧字段不应单独成块",
          toolCalls: [{ name: "list_dir", input: {}, output: "[]", status: "done" }],
          blocks: [
            { type: "thought", text: "先看目录" },
            { type: "tool", tool: { name: "list_dir", input: { path: "." }, output: "[]", status: "done" } },
            { type: "thought", text: "可以建计划了" },
            { type: "tool", tool: { name: "create_plan", input: {}, output: '{"plan_id":"plan-1"}', status: "done" } },
            { type: "plan", planId: "plan-1", snapshot: planSnapshot(false) },
            { type: "text", text: "请确认后开始" },
          ],
        }}
      />,
    );
    const thought1 = html.indexOf("先看目录");
    const tool = html.indexOf("list_dir");
    const thought2 = html.indexOf("可以建计划了");
    const plan = html.indexOf("调研方案");
    const text = html.indexOf("请确认后开始");
    expect(thought1).toBeGreaterThan(-1);
    expect(tool).toBeGreaterThan(thought1);
    expect(thought2).toBeGreaterThan(tool);
    expect(plan).toBeGreaterThan(thought2);
    expect(text).toBeGreaterThan(plan);
    expect(html).not.toContain("旧字段不应单独成块");
    expect(html).toContain("回复确认后开始");
    expect(html).not.toContain("create_plan");
  });

  it("freezes earlier plan snapshots when a later snapshot is complete", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "",
          blocks: [
            { type: "plan", planId: "plan-1", snapshot: planSnapshot(false) },
            { type: "plan", planId: "plan-1", snapshot: planSnapshot(true) },
          ],
        }}
      />,
    );
    expect(html).toContain("检索资料");
    expect((html.match(/调研方案/g) ?? []).length).toBe(2);
    expect(html).toContain("0/1");
    expect(html).toContain("1/1");
  });

  it("keeps the bucket layout when blocks are missing", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "assistant",
          content: "正文",
          thought: "分桶思考",
          toolCalls: [{ name: "read_file", input: { path: "a.md" }, output: "x", status: "done" }],
        }}
      />,
    );
    const tool = html.indexOf("read_file");
    const thought = html.indexOf("分桶思考");
    const text = html.indexOf("正文");
    expect(tool).toBeGreaterThan(-1);
    expect(thought).toBeGreaterThan(tool);
    expect(text).toBeGreaterThan(thought);
  });
});
```

If `list_dir` does not appear as raw text in `ToolCallBlock` (it uses i18n description), assert with `html.indexOf("list_dir")` — `ToolCallBlock` already renders `tc.name` in the header. `create_plan` must not appear because it is skipped when followed by a plan block.

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /Users/wuguirong/sourceCode/trilobite/ui && npm test -- src/components/agent/MessageBubble.test.tsx
```

Expected: FAIL，时间线顺序断言失败（当前仍先画全部工具）。

- [ ] **Step 3: Render blocks in MessageBubble**

In `ui/src/components/agent/MessageBubble.tsx`:

1. Import `shouldRenderToolBlock` from `./streamBlocks` and `PlanChecklist` (already imports `PlanCard`; add `PlanChecklist` to that import).
2. Keep the existing `role === "plan"` branch unchanged.
3. After computing `isUser` / `hasTools` / etc., if `!isUser && !isPlan && msg.blocks && msg.blocks.length > 0`, render the timeline path and **return early** after the user-mention/attachment handling is not needed for assistant timeline (assistant messages do not use mentions). Structure:

```tsx
  if (!isUser && !isPlan && msg.blocks && msg.blocks.length > 0) {
    return (
      <div className="flex flex-col gap-2 w-full items-start">
        {hasDeepAnalysis && (
          <div className="w-full space-y-2">
            {msg.deepAnalysis!.map((run) => <DeepAnalysisCard key={run.runId} run={run} />)}
          </div>
        )}
        {/* existing inference badge JSX, unchanged */}
        {hasWorldGrounding && <WorldGroundingBlock grounding={msg.worldGrounding!} />}
        {msg.blocks.map((block, i) => {
          if (block.type === "thought") {
            const live = Boolean(msg.streaming) && i === msg.blocks!.length - 1;
            return <ThoughtBlock key={i} thought={block.text} streaming={live} />;
          }
          if (block.type === "tool") {
            if (!shouldRenderToolBlock(msg.blocks!, i)) return null;
            if (block.tool.name === "run_deep_analysis" && hasDeepAnalysis) return null;
            if ((block.tool.name === "analyze_note" || block.tool.name === "transform_note") && block.tool.status === "done" && block.tool.output) {
              const operationId = tryParseNoteOperationId(block.tool.output);
              if (operationId) return <NoteOperationCard key={i} operationId={operationId} />;
            }
            return <ToolCallBlock key={i} tc={block.tool} />;
          }
          if (block.type === "plan") {
            return <PlanChecklist key={i} plan={block.snapshot} />;
          }
          if (block.type === "reflection") {
            return <ReflectionBlock key={i} reflection={block.text} />;
          }
          if (block.type === "text") {
            return (
              <div
                key={i}
                className="relative leading-relaxed w-full bg-surface border border-outline-variant/40 rounded-lg p-3.5 sm:p-4 text-on-surface text-xs sm:text-[13px] shadow-sm chamfer-tr overflow-hidden"
              >
                <MarkdownContent content={block.text} streaming={Boolean(msg.streaming) && i === msg.blocks!.length - 1} />
              </div>
            );
          }
          return null;
        })}
      </div>
    );
  }
```

Copy the inference badge markup from the existing branch (the `msg.inference` block) into the timeline branch so it stays above the timeline. Do not render `msg.thought` / `msg.toolCalls` / `msg.content` / `msg.reflection` on this path.

Leave the existing return (bucket layout) intact for messages without `blocks`.

Do not listen to `inknote:plan-updated` in the timeline path. `PlanChecklist` is already a frozen view of `plan`.

- [ ] **Step 4: Run tests**

```bash
cd /Users/wuguirong/sourceCode/trilobite/ui && npm test -- src/components/agent/MessageBubble.test.tsx
```

Expected: PASS（含原有 reflection / deep analysis / grounding / mermaid 用例）。

If the 0/1 vs 1/1 assertion fails because `PlanChecklist` formats counts differently, match the actual markup (`completedCount}/{plan.steps.length}` currently renders as `0/1` and `1/1`).

- [ ] **Step 5: Commit**

```bash
git add ui/src/components/agent/MessageBubble.tsx ui/src/components/agent/MessageBubble.test.tsx
git commit -m "$(cat <<'EOF'
feat: render assistant messages as a chronological timeline

Use Message.blocks order for thought, tools, frozen plan snapshots, and text; keep the old bucket layout for history without blocks.
EOF
)"
```

---

### Task 3: AgentPanel 按 SSE 写入 blocks 并插入计划快照

**Files:**
- Modify: `ui/src/components/AgentPanel.tsx`

**Interfaces:**
- Consumes: `applyThought` / `applyToolStart` / `applyToolEnd` / `applyToken` / `applyReflection` / `appendPlanSnapshot` / `parsePlanId` / `PLAN_LIFECYCLE_TOOLS` / `syncLegacyFields`；`loadAgentPlan`
- Produces: 流式 assistant 消息带 `blocks`；生命周期工具成功且 GET 成功时追加冻结 `plan` 块；GET 失败时不追加，工具条可见；仍 dispatch `inknote:plan-updated` 给旧 `PlanCard`

- [ ] **Step 1: Add a reducer helper test in streamBlocks (covers the patch used by AgentPanel)**

Append to `ui/src/components/agent/streamBlocks.test.ts`:

```ts
import { patchMessageBlocks } from "./streamBlocks";
import type { Message } from "./types";

it("patchMessageBlocks writes blocks and legacy fields together", () => {
  const last: Message = { role: "assistant", content: "", streaming: true };
  const next = patchMessageBlocks(last, applyThought(last.blocks, "hello"));
  expect(next.blocks?.[0]).toEqual({ type: "thought", text: "hello" });
  expect(next.thought).toBe("hello");
  expect(next.streaming).toBe(true);
});
```

- [ ] **Step 2: Run to verify it fails**

```bash
cd /Users/wuguirong/sourceCode/trilobite/ui && npm test -- src/components/agent/streamBlocks.test.ts
```

Expected: FAIL，`patchMessageBlocks` 未导出。

- [ ] **Step 3: Implement patchMessageBlocks**

Add to `ui/src/components/agent/streamBlocks.ts`:

```ts
import type { Message, StreamBlock, ToolCall } from "./types";

export function patchMessageBlocks(message: Message, blocks: StreamBlock[]): Message {
  return { ...message, blocks, ...syncLegacyFields(blocks) };
}
```

Keep the existing `ToolCall` import; merge with the types import from Task 1.

- [ ] **Step 4: Wire AgentPanel**

In `ui/src/components/AgentPanel.tsx`:

1. Import `loadAgentPlan` from `../lib/agentPlans` (or existing relative path used by the file).
2. Import from `./agent/streamBlocks`:

```ts
import {
  PLAN_LIFECYCLE_TOOLS,
  appendPlanSnapshot,
  applyReflection,
  applyThought,
  applyToken,
  applyToolEnd,
  applyToolStart,
  parsePlanId,
  patchMessageBlocks,
} from "./agent/streamBlocks";
```

3. Delete the local `PLAN_MUTATING_TOOLS` constant. Use `PLAN_LIFECYCLE_TOOLS` wherever it was used.

4. When creating the streaming assistant message, initialize `blocks: []`:

```ts
{ role: "assistant", content: "", thought: "", toolCalls: [], blocks: [], streaming: true }
```

5. Replace the `thought` / `token` / `reflection` / `tool_start` / `tool_end` updaters as follows.

`thought`:

```ts
} else if (evt.type === "thought") {
  updateLastAssistant((last) =>
    patchMessageBlocks(last, applyThought(last.blocks, String(evt.content ?? ""))),
  );
```

`token`:

```ts
} else if (evt.type === "token") {
  updateLastAssistant((last) =>
    patchMessageBlocks(last, applyToken(last.blocks, evt.content as string)),
  );
```

`reflection` — keep the existing `labeled` string construction, then:

```ts
  updateLastAssistant((last) =>
    patchMessageBlocks(last, applyReflection(last.blocks, labeled, kind)),
  );
```

`tool_start` — keep `nextToolIdx` / `runningTools` as they are (tool_end still uses them as a fallback for matching). Also write blocks:

```ts
} else if (evt.type === "tool_start") {
  const toolIdx = nextToolIdx++;
  runningTools.set(evt.name as string, toolIdx);
  const toolInput = (evt.input as Record<string, unknown>) ?? {};
  const toolName = evt.name as string;
  updateLastAssistant((last) =>
    patchMessageBlocks(last, applyToolStart(last.blocks, {
      name: toolName,
      input: toolInput,
      status: "running",
    })),
  );
```

`tool_end`:

```ts
} else if (evt.type === "tool_end") {
  const mappedIdx = runningTools.get(evt.name as string);
  runningTools.delete(evt.name as string);
  const toolOutput = evt.output as string | undefined;
  const toolName = evt.name as string;
  updateLastAssistant((last) =>
    patchMessageBlocks(last, applyToolEnd(last.blocks, toolName, toolOutput)),
  );
  if (PLAN_LIFECYCLE_TOOLS.has(toolName) && toolOutput) {
    const planId = parsePlanId(toolOutput);
    if (planId) {
      window.dispatchEvent(new CustomEvent("inknote:plan-updated", { detail: { planId } }));
      try {
        const snapshot = await loadAgentPlan(planId);
        updateLastAssistant((last) =>
          patchMessageBlocks(last, appendPlanSnapshot(last.blocks, planId, snapshot)),
        );
      } catch {
        // GET 失败：不插 plan 块，生命周期工具条保持可见
      }
    }
  }
}
```

Delete `runningTools`、`nextToolIdx` 和 `tool_end` 里按索引改 `toolCalls` 的旧逻辑。`applyToolEnd` 从后往前匹配同名 `running` 工具；`syncLegacyFields` 会重建 `toolCalls`。若同文件其它分支仍引用这两份索引，才保留。

Leave `deep_analysis_*`, `world_grounding`, `inference_config`, `done`, `error`, stop handling unchanged.

- [ ] **Step 5: Run helper tests and UI tests**

```bash
cd /Users/wuguirong/sourceCode/trilobite/ui && npm test -- src/components/agent/streamBlocks.test.ts src/components/agent/MessageBubble.test.tsx
```

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add ui/src/components/AgentPanel.tsx ui/src/components/agent/streamBlocks.ts ui/src/components/agent/streamBlocks.test.ts
git commit -m "$(cat <<'EOF'
feat: assemble chat timelines from SSE events

Write thought, tool, and token chunks into Message.blocks in order, and insert a frozen plan snapshot after lifecycle tools succeed.
EOF
)"
```

---

### Task 4: 历史回传不含 blocks，并跑 typecheck

**Files:**
- Modify: `ui/src/components/agent/convStorage.test.ts`

**Interfaces:**
- Consumes: 现有 `toSidecarChatHistory`（不要改实现，除非测试证明它把多余字段 spread 出去——当前是显式字段列表，应已不含 `blocks`）
- Produces: 回归测试锁定「不发送 `blocks` / `toolCalls`」

- [ ] **Step 1: Write the failing-or-passing regression test**

Append to `ui/src/components/agent/convStorage.test.ts`:

```ts
  it("does not send blocks or toolCalls to the sidecar", () => {
    const messages: Message[] = [
      { role: "user", content: "开始" },
      {
        role: "assistant",
        content: "请确认",
        thought: "先建计划",
        toolCalls: [{ name: "create_plan", input: {}, output: "{}", status: "done" }],
        blocks: [
          { type: "thought", text: "先建计划" },
          { type: "text", text: "请确认" },
        ],
      },
    ];
    const history = toSidecarChatHistory(messages);
    expect(history[1]).not.toHaveProperty("blocks");
    expect(history[1]).not.toHaveProperty("toolCalls");
    expect(history[1].content).toBe("请确认");
    expect(history[1].thought).toBe("先建计划");
  });
```

- [ ] **Step 2: Run the test**

```bash
cd /Users/wuguirong/sourceCode/trilobite/ui && npm test -- src/components/agent/convStorage.test.ts
```

Expected: PASS without changing `convStorage.ts`. If it fails because extra properties leak, change `toSidecarChatHistory` to keep the explicit field list (do not `...message`).

- [ ] **Step 3: Typecheck**

```bash
cd /Users/wuguirong/sourceCode/trilobite/ui && npx tsc --noEmit
```

Expected: exit 0.

- [ ] **Step 4: Commit**

```bash
git add ui/src/components/agent/convStorage.test.ts ui/src/components/agent/convStorage.ts
git commit -m "$(cat <<'EOF'
test: keep sidecar chat history free of stream blocks

Lock the existing explicit history mapping so timeline blocks stay UI-only.
EOF
)"
```

If `convStorage.ts` was not modified, omit it from `git add`.

---

## Spec coverage

| Spec | Task |
|---|---|
| `StreamBlock` / `Message.blocks` | 1 |
| thought 合并、tool_start/end、token、reflection | 1、3 |
| 生命周期工具 + 冻结 plan 快照 | 1、2、3 |
| GET 失败退回工具条 | 1 `shouldRenderToolBlock`、3 `catch` |
| 时间线排版；思考仅当前块展开 | 2 |
| 无 blocks 旧分桶 | 2 |
| 不把 blocks 回传模型 | 4 |
| `inknote:plan-updated` 仍给旧 PlanCard | 3 |
| sidecar 不改 | Global Constraints |
| 深度分析仍走 `deepAnalysis` 字段 | 2 跳过 `run_deep_analysis` 工具格（与现逻辑相同）；3 不改 `deep_analysis_*` |

## Manual smoke

实现全部任务后，在对话里：建计划 → 回复「开始」→ 执行。确认思考出现在对应工具之前；`create_plan` / `mark_step_complete` 后当前位置出现计划清单；回看时较早清单不是全勾。
