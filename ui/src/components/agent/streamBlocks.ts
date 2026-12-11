import type { PlanRun } from "../../lib/agentPlans";
import { useI18n, type TFunction } from "../../i18n";
import { parseUiSurfacePayload } from "../a2ui/parseSurface";
import type { A2uiSurfaceSnapshot } from "../a2ui/types";
import type {
  AnalysisCheckpoint,
  AnalysisClaimKind,
  AnalysisMethodSlot,
  AnalysisOutline,
  AnalysisSlotReport,
  AnalysisStepStatus,
  Message,
  StreamBlock,
  ToolCall,
  ToolDisplay,
} from "./types";

export const PLAN_LIFECYCLE_TOOLS: ReadonlySet<string> = new Set([
  "create_plan",
  "update_plan",
  "start_plan",
  "cancel_plan",
  "mark_step_complete",
]);

export const ANALYSIS_CHECKPOINT_TOOL = "submit_analysis_checkpoint";

/** Agent 生成界面的工具名（结果经 tool_end 承载，见 docs/design/2026-09-30-agent-generated-ui-a2ui-m3.md §3.3）。 */
export const RENDER_UI_TOOL = "render_ui";

export function parseUiSurface(output: string | undefined): A2uiSurfaceSnapshot | null {
  return parseUiSurfacePayload(output);
}

export function appendUiSurfaceSnapshot(
  blocks: StreamBlock[] | undefined,
  snapshot: A2uiSurfaceSnapshot,
): StreamBlock[] {
  const next = cloneBlocks(blocks);
  const block: StreamBlock = { type: "ui_surface", snapshot: structuredClone(snapshot) };
  // 同一 surfaceId 原地更新：模型可以分多次调用把界面渐进补齐，不应刷出多张卡片
  const index = next.findIndex(
    (item) => item.type === "ui_surface" && item.snapshot.surfaceId === snapshot.surfaceId,
  );
  if (index >= 0) next[index] = block;
  else next.push(block);
  return next;
}

export const ANALYSIS_OUTLINE_TOOLS: ReadonlySet<string> = new Set([
  "submit_analysis_outline",
  "mark_analysis_step",
]);

export function parsePlanId(output: string): string | null {
  try {
    const parsed = JSON.parse(output) as { plan_id?: unknown };
    return typeof parsed.plan_id === "string" ? parsed.plan_id : null;
  } catch {
    return null;
  }
}

function asStringList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value
    .map((item) => String(item ?? "").trim())
    .filter(Boolean)
    .slice(0, 12);
}

function parseSlotReports(value: unknown): AnalysisSlotReport[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (!item || typeof item !== "object") return [];
    const id = String((item as { id?: unknown }).id ?? "").trim();
    if (!id) return [];
    const status =
      String((item as { status?: unknown }).status ?? "done") === "skipped" ? "skipped" : "done";
    const label = String((item as { label?: unknown }).label ?? "").trim();
    const note = String((item as { note?: unknown }).note ?? "").trim();
    const entry: AnalysisSlotReport = { id, status };
    if (label) entry.label = label;
    if (note) entry.note = note;
    return [entry];
  });
}

function parseMethodSlots(value: unknown): AnalysisMethodSlot[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (!item || typeof item !== "object") return [];
    const id = String((item as { id?: unknown }).id ?? "").trim();
    if (!id) return [];
    const label = String((item as { label?: unknown }).label ?? "").trim() || id;
    const question = String((item as { question?: unknown }).question ?? "").trim();
    const entry: AnalysisMethodSlot = { id, label };
    if (question) entry.question = question;
    return [entry];
  });
}

export function parseAnalysisCheckpoint(output: string): AnalysisCheckpoint | null {
  try {
    const parsed = JSON.parse(output) as {
      ok?: unknown;
      checkpoint_id?: unknown;
      method?: unknown;
      conclusion?: unknown;
      claims?: unknown;
      evidence?: unknown;
      objections?: unknown;
      unresolved_questions?: unknown;
      outline_id?: unknown;
      step_id?: unknown;
      uncovered_steps?: unknown;
      complexity?: unknown;
      judgement?: unknown;
      slots?: unknown;
      method_slots?: unknown;
    };
    if (parsed.ok === false) return null;
    if (typeof parsed.checkpoint_id !== "string" || !parsed.checkpoint_id) return null;
    const claims = Array.isArray(parsed.claims)
      ? parsed.claims.flatMap((item) => {
          if (!item || typeof item !== "object") return [];
          const text = String((item as { text?: unknown }).text ?? "").trim();
          if (!text) return [];
          const rawKind = String((item as { kind?: unknown }).kind ?? "inference");
          const kind: AnalysisClaimKind =
            rawKind === "fact" || rawKind === "assumption" || rawKind === "unknown"
              ? rawKind
              : "inference";
          return [{ text, kind }];
        })
      : [];
    const evidence = Array.isArray(parsed.evidence)
      ? parsed.evidence.flatMap((item) => {
          if (typeof item === "string") {
            const text = item.trim();
            return text ? [{ text }] : [];
          }
          if (!item || typeof item !== "object") return [];
          const text = String((item as { text?: unknown }).text ?? "").trim();
          if (!text) return [];
          const source = String((item as { source?: unknown }).source ?? "").trim();
          return source ? [{ text, source }] : [{ text }];
        })
      : [];
    return {
      checkpointId: parsed.checkpoint_id,
      method: typeof parsed.method === "string" ? parsed.method : null,
      outlineId: typeof parsed.outline_id === "string" ? parsed.outline_id : null,
      stepId: typeof parsed.step_id === "string" ? parsed.step_id : null,
      conclusion: typeof parsed.conclusion === "string" ? parsed.conclusion : "",
      claims,
      evidence,
      objections: asStringList(parsed.objections),
      unresolvedQuestions: asStringList(parsed.unresolved_questions),
      uncoveredSteps: asStringList(parsed.uncovered_steps),
      complexity: typeof parsed.complexity === "string" ? parsed.complexity : null,
      judgement: typeof parsed.judgement === "string" ? parsed.judgement : "",
      slots: parseSlotReports(parsed.slots),
      methodSlots: parseMethodSlots(parsed.method_slots),
    };
  } catch {
    return null;
  }
}

function asStepStatus(value: unknown): AnalysisStepStatus {
  return value === "active" || value === "completed" || value === "skipped" ? value : "pending";
}

export function parseAnalysisOutline(output: string): AnalysisOutline | null {
  try {
    const parsed = JSON.parse(output) as {
      ok?: unknown;
      outline_id?: unknown;
      method?: unknown;
      title?: unknown;
      steps?: unknown;
      completed?: unknown;
      total?: unknown;
      complexity?: unknown;
    };
    if (parsed.ok === false) return null;
    if (typeof parsed.outline_id !== "string" || !parsed.outline_id) return null;
    if (typeof parsed.method !== "string" || typeof parsed.title !== "string") return null;
    const steps = Array.isArray(parsed.steps)
      ? parsed.steps.flatMap((item) => {
          if (!item || typeof item !== "object") return [];
          const id = String((item as { id?: unknown }).id ?? "").trim();
          const title = String((item as { title?: unknown }).title ?? "").trim();
          if (!id || !title) return [];
          return [{
            id,
            title,
            purpose: String((item as { purpose?: unknown }).purpose ?? "").trim() || undefined,
            status: asStepStatus((item as { status?: unknown }).status),
            summary: String((item as { summary?: unknown }).summary ?? "").trim() || undefined,
          }];
        })
      : [];
    if (steps.length < 2) return null;
    return {
      outlineId: parsed.outline_id,
      method: parsed.method,
      title: parsed.title,
      steps,
      completed: typeof parsed.completed === "number" ? parsed.completed : steps.filter((s) => s.status === "completed").length,
      total: typeof parsed.total === "number" ? parsed.total : steps.length,
      complexity: typeof parsed.complexity === "string" ? parsed.complexity : null,
    };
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

// 2026-10-21 起末位不再有工具来源参数（原 `source?: ToolCall["source"]` 已移除，因当时唯一的
// 设置方 chatRunClient 已停止传入）。JS 运行期对多传的实参保持容忍，调用签名其余部分不变。
export function applyToolEnd(
  blocks: StreamBlock[] | undefined,
  name: string,
  output: string | undefined,
  ok = true,
  display?: ToolDisplay,
  callId?: string,
  evidence?: string,
): StreamBlock[] {
  const next = cloneBlocks(blocks);
  // 优先按 callId 精确配对：同一轮并发多个同名工具时，按「名字 + 后进先出」会把
  // A 的结果回填到 B 的卡片上（读取内容显示到另一个文件的面板）。callId 来自后端
  // tool_start/tool_end，旧账本事件没有该字段。
  let index = -1;
  if (callId) {
    for (let i = next.length - 1; i >= 0; i--) {
      const block = next[i];
      if (block.type === "tool" && block.tool.callId === callId && block.tool.status === "running") {
        index = i;
        break;
      }
    }
  }
  if (index < 0) {
    // 无 callId（历史事件）或卡片已收尾：退回按名匹配，保持原有行为不回归。
    for (let i = next.length - 1; i >= 0; i--) {
      const block = next[i];
      if (block.type === "tool" && block.tool.name === name && block.tool.status === "running") {
        index = i;
        break;
      }
    }
  }
  if (index >= 0) {
    const block = next[index];
    if (block.type === "tool") {
      next[index] = {
        type: "tool",
        tool: {
          ...block.tool,
          output,
          status: ok ? "done" : "error",
          ...(display ? { display } : {}),
          ...(evidence ? { evidence } : {}),
        },
      };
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

export function appendAnalysisSnapshot(
  blocks: StreamBlock[] | undefined,
  snapshot: AnalysisCheckpoint,
): StreamBlock[] {
  const next = cloneBlocks(blocks);
  next.push({
    type: "analysis",
    snapshot: structuredClone(snapshot),
  });
  return next;
}

export function appendAnalysisOutlineSnapshot(
  blocks: StreamBlock[] | undefined,
  snapshot: AnalysisOutline,
): StreamBlock[] {
  const next = cloneBlocks(blocks);
  next.push({
    type: "analysis_outline",
    snapshot: structuredClone(snapshot),
  });
  return next;
}

export function shouldRenderToolBlock(blocks: StreamBlock[], index: number): boolean {
  const block = blocks[index];
  if (block?.type !== "tool") return false;
  if (PLAN_LIFECYCLE_TOOLS.has(block.tool.name)) {
    return blocks[index + 1]?.type !== "plan";
  }
  if (ANALYSIS_OUTLINE_TOOLS.has(block.tool.name)) {
    return blocks[index + 1]?.type !== "analysis_outline";
  }
  if (block.tool.name === ANALYSIS_CHECKPOINT_TOOL) {
    return blocks[index + 1]?.type !== "analysis";
  }
  if (block.tool.name === RENDER_UI_TOOL) {
    return blocks[index + 1]?.type !== "ui_surface";
  }
  return true;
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

/** 解析后端 MCP 工具标签（事件字段 `mcp_display`）；缺失或非法时返回 undefined。 */
export function parseToolLabel(raw: unknown): ToolCall["mcpLabel"] {
  if (!raw || typeof raw !== "object") return undefined;
  const record = raw as { server?: unknown; title?: unknown };
  const server = typeof record.server === "string" ? record.server.trim() : "";
  if (!server) return undefined;
  const title = typeof record.title === "string" ? record.title.trim() : "";
  return { server, title: title || server };
}

export function summarizeToolCalls(
  tools: { name: string; mcpLabel?: ToolCall["mcpLabel"] }[],
  t: TFunction = useI18n.getState().t,
): string {
  if (tools.length === 0) return "";
  const counts = new Map<string, number>();
  for (const tool of tools) {
    // MCP 工具按服务名聚合：一串 mcp_xxx__yyy 既读不懂也占地方。
    const key = tool.mcpLabel?.server?.trim() || tool.name;
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  const parts = [...counts.entries()].map(([name, count]) =>
    count > 1 ? `${name} ×${count}` : name,
  );
  if (counts.size === 1) return parts[0] ?? "";
  return t("agent.proc.tool_calls", { count: tools.length, parts: parts.join(" · ") });
}
