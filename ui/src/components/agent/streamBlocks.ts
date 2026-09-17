import type { PlanRun } from "../../lib/agentPlans";
import type { Message, StreamBlock, ToolCall, ToolDisplay } from "./types";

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
  ok = true,
  display?: ToolDisplay,
): StreamBlock[] {
  const next = cloneBlocks(blocks);
  for (let i = next.length - 1; i >= 0; i--) {
    const block = next[i];
    if (block.type === "tool" && block.tool.name === name && block.tool.status === "running") {
      next[i] = {
        type: "tool",
        tool: { ...block.tool, output, status: ok ? "done" : "error", ...(display ? { display } : {}) },
      };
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

export function patchMessageBlocks(message: Message, blocks: StreamBlock[]): Message {
  return { ...message, blocks, ...syncLegacyFields(blocks) };
}

export function thoughtPreview(text: string, maxLen = 56): string {
  const compact = text.trim().replace(/\s+/g, " ");
  if (!compact) return "";
  const sentenceEnd = compact.search(/[。！？!?]/);
  const first = sentenceEnd >= 0 ? compact.slice(0, sentenceEnd + 1) : compact;
  if (first.length <= maxLen) return first;
  return `${first.slice(0, maxLen).trimEnd()}…`;
}

export function summarizeToolCalls(tools: { name: string }[]): string {
  if (tools.length === 0) return "";
  const counts = new Map<string, number>();
  for (const tool of tools) {
    counts.set(tool.name, (counts.get(tool.name) ?? 0) + 1);
  }
  const parts = [...counts.entries()].map(([name, count]) =>
    count > 1 ? `${name} ×${count}` : name,
  );
  if (counts.size === 1) return parts[0] ?? "";
  return `${tools.length} 次工具调用 · ${parts.join(" · ")}`;
}
