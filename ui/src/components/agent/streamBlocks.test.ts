import { beforeEach, describe, expect, it } from "vitest";
import { useI18n } from "../../i18n";

beforeEach(() => {
  useI18n.setState({ locale: "zh-CN" });
});
import type { PlanRun } from "../../lib/agentPlans";
import {
  ANALYSIS_CHECKPOINT_TOOL,
  ANALYSIS_OUTLINE_TOOLS,
  PLAN_LIFECYCLE_TOOLS,
  appendAnalysisOutlineSnapshot,
  appendAnalysisSnapshot,
  appendPlanSnapshot,
  applyReflection,
  applyThought,
  applyToken,
  applyToolEnd,
  applyToolStart,
  parseAnalysisCheckpoint,
  parseAnalysisOutline,
  parsePlanId,
  patchMessageBlocks,
  shouldRenderToolBlock,
  summarizeToolCalls,
  syncLegacyFields,
  thoughtPreview,
} from "./streamBlocks";
import type { Message, StreamBlock } from "./types";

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

  it("marks a tool as error when the runtime reports ok=false", () => {
    let blocks = applyToolStart(undefined, {
      name: "shell_command",
      input: { command: "ls" },
      status: "running",
    });
    blocks = applyToolEnd(blocks, "shell_command", "未知工具: shell_command", false);
    expect(blocks[0]).toMatchObject({ type: "tool", tool: { status: "error" } });
  });

  it("attaches file diff display data to the finished tool block", () => {
    const display = {
      files: [
        {
          path: "a/b.md",
          added: 2,
          removed: 1,
          hunks: [
            {
              header: "@@ -1 +1 @@",
              lines: [
                { kind: "del" as const, text: "old", old_no: 1, new_no: null },
                { kind: "add" as const, text: "new", old_no: null, new_no: 1 },
              ],
            },
          ],
          truncated: false,
          omitted_hunks: 0,
          omitted_lines: 0,
          full_cover: false,
        },
      ],
    };
    let blocks = applyToolStart(undefined, {
      name: "edit_file",
      input: { path: "a/b.md" },
      status: "running",
    });
    blocks = applyToolEnd(blocks, "edit_file", "已更新：a/b.md", true, display);
    expect(blocks[0]).toMatchObject({ type: "tool", tool: { status: "done", display } });
  });

  it("omits display when not provided (no empty display field)", () => {
    let blocks = applyToolStart(undefined, { name: "read_file", input: {}, status: "running" });
    blocks = applyToolEnd(blocks, "read_file", "ok");
    const tool = blocks[0].type === "tool" ? blocks[0].tool : null;
    expect(tool).not.toBeNull();
    expect(tool && "display" in tool).toBe(false);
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

  it("parses analysis checkpoints and hides the tool chip after a snapshot", () => {
    const output = JSON.stringify({
      ok: true,
      checkpoint_id: "ck-1",
      method: "systems_thinking",
      conclusion: "重试放大了排队",
      claims: [{ text: "p99 与重试同向上升", kind: "fact" }],
      evidence: [{ text: "近 7 天检索", source: "web_search" }],
      objections: ["也可能是配额抖动"],
      unresolved_questions: ["网关层是否关闭重试"],
    });
    expect(parseAnalysisCheckpoint(output)?.checkpointId).toBe("ck-1");
    expect(parseAnalysisCheckpoint('{"ok":false}')).toBeNull();

    let blocks = applyToolStart(undefined, { name: ANALYSIS_CHECKPOINT_TOOL, input: {}, status: "running" });
    blocks = applyToolEnd(blocks, ANALYSIS_CHECKPOINT_TOOL, output);
    expect(shouldRenderToolBlock(blocks, 0)).toBe(true);
    const parsed = parseAnalysisCheckpoint(output);
    if (!parsed) throw new Error("expected checkpoint");
    blocks = appendAnalysisSnapshot(blocks, parsed);
    expect(shouldRenderToolBlock(blocks, 0)).toBe(false);
    expect(blocks[1]).toMatchObject({ type: "analysis", snapshot: { checkpointId: "ck-1" } });
  });

  it("parses analysis outlines and hides outline tools after a snapshot", () => {
    const output = JSON.stringify({
      ok: true,
      outline_id: "ol-1",
      method: "systems_thinking",
      title: "重试延迟",
      completed: 0,
      total: 2,
      steps: [
        { id: "s1", title: "界定系统", purpose: "边界", status: "pending" },
        { id: "s2", title: "对打假设", purpose: "解释", status: "pending" },
      ],
    });
    expect(parseAnalysisOutline(output)?.outlineId).toBe("ol-1");
    expect(ANALYSIS_OUTLINE_TOOLS.has("mark_analysis_step")).toBe(true);

    let blocks = applyToolStart(undefined, { name: "submit_analysis_outline", input: {}, status: "running" });
    blocks = applyToolEnd(blocks, "submit_analysis_outline", output);
    const parsed = parseAnalysisOutline(output);
    if (!parsed) throw new Error("expected outline");
    blocks = appendAnalysisOutlineSnapshot(blocks, parsed);
    expect(shouldRenderToolBlock(blocks, 0)).toBe(false);
    expect(blocks[1]).toMatchObject({ type: "analysis_outline", snapshot: { outlineId: "ol-1" } });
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

  it("patchMessageBlocks writes blocks and legacy fields together", () => {
    const last: Message = { role: "assistant", content: "", streaming: true };
    const next = patchMessageBlocks(last, applyThought(last.blocks, "hello"));
    expect(next.blocks?.[0]).toEqual({ type: "thought", text: "hello" });
    expect(next.thought).toBe("hello");
    expect(next.streaming).toBe(true);
  });

  it("takes the first sentence of a thought as the collapsed preview", () => {
    expect(thoughtPreview("先看目录结构。然后再读文件。")).toBe("先看目录结构。");
    expect(thoughtPreview("短句")).toBe("短句");
    expect(thoughtPreview("  ")).toBe("");
    expect(thoughtPreview("a".repeat(80)).endsWith("…")).toBe(true);
  });

  it("summarizes repeated and mixed tool names", () => {
    expect(summarizeToolCalls([{ name: "read_file" }, { name: "read_file" }])).toBe("read_file ×2");
    expect(summarizeToolCalls([
      { name: "read_file" },
      { name: "read_file" },
      { name: "list_dir" },
    ])).toBe("3 次工具调用 · read_file ×2 · list_dir");
    // MCP 工具按服务名聚合：不再把 mcp_xxx__yyy 原样塞进摘要。
    expect(summarizeToolCalls([
      { name: "mcp_blender_66104d__execute_blender_code", mcpLabel: { server: "Blender", title: "执行代码" } },
      { name: "mcp_blender_66104d__look", mcpLabel: { server: "Blender", title: "查看场景" } },
      { name: "read_file" },
    ])).toBe("3 次工具调用 · Blender ×2 · read_file");
  });
});
