import { Brain, Check, CheckCircle2, ChevronDown, ChevronUp, Copy, FileText, GitBranch, Globe, Link2 } from "lucide-react";
import { memo, useState, type ReactNode } from "react";
import { writeText } from "@tauri-apps/plugin-clipboard-manager";
import { useLocale, useT, type TFunction } from "../../i18n";
import { useFileStore } from "../../stores/fileStore";
import { useAgentStore } from "../../stores/agentStore";
import { ensureProjectBoundConversation } from "../../lib/projectConversation";
import { api } from "../../lib/tauri";
import { AttachmentChip } from "./AttachmentChip";
import { MarkdownContent } from "./MarkdownContent";
import { AnalysisChecklist, AnalysisOutlineCard } from "./AnalysisCard";
import { A2uiActionRecord } from "../a2ui/A2uiActionRecord";
import { A2uiSurfaceCard } from "../a2ui/A2uiSurface";
import { PlanCard, PlanChecklist } from "./PlanCard";
import { ToolCallBlock, ToolCallGroup } from "./ToolCallBlock";
import { DeepAnalysisCard } from "./DeepAnalysisCard";
import { ArtifactPanel, collectFileChanges } from "./ArtifactPanel";
import { parseAnalysisCheckpoint, shouldRenderToolBlock } from "./streamBlocks";
import { ProcessFold, isProcessBlock, summarizeProcess } from "./ProcessFold";
import { ThoughtBlock } from "./ThoughtBlock";
import type { Message, ProjectBindingSelection, ProjectBindingSuggestion, ProjectDiscoveryOption, ProjectInstructions, RepoStatus, StreamBlock, ToolCall, WorldGrounding } from "./types";

function tryParsePlanId(output: string): string | null {
  try {
    const parsed = JSON.parse(output) as { plan_id?: unknown };
    return typeof parsed.plan_id === "string" ? parsed.plan_id : null;
  } catch {
    return null;
  }
}

export function formatMessageTime(createdAt: number, locale: string, now = Date.now()): string {
  const date = new Date(createdAt);
  if (Number.isNaN(date.getTime())) return "";
  const sameDay = new Date(now).toDateString() === date.toDateString();
  return new Intl.DateTimeFormat(locale, sameDay
    ? { hour: "2-digit", minute: "2-digit" }
    : { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }
  ).format(date);
}

/**
 * 气泡上显示的时间戳。
 *
 * 助手回复是流式产生的，`createdAt` 是「开始回复」的时刻；真正想展示的是「回复结束」。
 * 因此助手消息优先取 `completedAt`，旧数据或未收口的消息回落到 `createdAt`。
 */
export function messageDisplayTime(msg: Pick<Message, "role" | "createdAt" | "completedAt">): number | undefined {
  if (msg.role === "assistant" && msg.completedAt) return msg.completedAt;
  return msg.createdAt;
}

function MessageMetaBar({ msg, align }: { msg: Message; align: "start" | "end" }) {
  const t = useT();
  const locale = useLocale();
  const [copyState, setCopyState] = useState<"idle" | "copied" | "error">("idle");
  const text = msg.content.trim();
  const displayTime = messageDisplayTime(msg);
  const timeLabel = displayTime ? formatMessageTime(displayTime, locale) : "";
  if (!text && !timeLabel) return null;

  async function handleCopy() {
    try {
      await writeText(msg.content);
      setCopyState("copied");
    } catch {
      try {
        await navigator.clipboard.writeText(msg.content);
        setCopyState("copied");
      } catch {
        setCopyState("error");
      }
    }
    window.setTimeout(() => setCopyState("idle"), 1600);
  }

  const copyLabel = copyState === "copied"
    ? t("agent.copied")
    : copyState === "error"
      ? t("agent.copy_failed")
      : t("agent.copy");

  return (
    <div className={`flex items-center gap-1.5 px-0.5 ${align === "end" ? "justify-end" : "justify-start"}`}>
      {text ? (
        <button
          type="button"
          onClick={() => void handleCopy()}
          className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] text-on-surface-variant/55 hover:bg-surface-container hover:text-on-surface transition-colors"
          title={copyLabel}
          aria-label={copyLabel}
        >
          {copyState === "copied" ? <Check size={12} /> : <Copy size={12} />}
          <span>{copyLabel}</span>
        </button>
      ) : null}
      {timeLabel ? (
        <span className="text-[11px] text-on-surface-variant/45 tabular-nums">{timeLabel}</span>
      ) : null}
    </div>
  );
}

// ── 消息气泡 ──────────────────────────────────────────────────

function ReflectionBlock({ reflection }: { reflection: string }) {
  const t = useT();
  const trimmed = reflection.trim();
  // 与提示词输出格式耦合：前缀必须保持中文原样，翻译会让复盘卡识别失效。
  const isPassedTaskReview = /^任务复盘通过(?:[：:]|$)/.test(trimmed);
  const isTaskReview = trimmed.includes("任务复盘") || /task review/i.test(trimmed);

  if (isPassedTaskReview) {
    const detail = trimmed.replace(/^任务复盘通过[：:]?\s*/, "");
    return (
      <div className="w-full my-1 font-mono text-xs">
        <details className="group">
          <summary className="flex cursor-pointer list-none items-center space-x-2 [&::-webkit-details-marker]:hidden">
            <div className="flex items-center space-x-1.5 px-2.5 py-0.5 rounded-full bg-primary/10 border border-primary/30 text-primary text-[11px] font-semibold shadow-sm hover:bg-primary/15 transition-colors flex-shrink-0">
              <CheckCircle2 size={13} className="text-primary" />
              <span>{t("agent.review.passed")}</span>
              <ChevronDown size={11} className="opacity-70 text-primary transition-transform group-open:rotate-180" />
            </div>
            <div className="h-[1px] flex-1 bg-gradient-to-r from-primary/30 to-transparent" />
          </summary>
          <div className="mt-1.5 rounded-lg border border-primary/20 bg-primary/5 px-3 py-2 text-2xs leading-relaxed whitespace-pre-wrap text-on-surface">
            {detail || t("agent.review.default_detail")}
          </div>
        </details>
      </div>
    );
  }

  return (
    <div className={`w-full rounded-lg border px-3 py-2 text-2xs leading-relaxed whitespace-pre-wrap font-mono ${
      isTaskReview
        ? "border-secondary/40 bg-secondary/10 text-secondary"
        : "border-tertiary/40 bg-tertiary/10 text-tertiary"
    }`}>
      <div className="mb-1 font-semibold uppercase tracking-wider">
        {isTaskReview ? t("agent.review.task_review") : t("agent.review.self_check")}
      </div>
      <div className="text-on-surface">{reflection}</div>
    </div>
  );
}

function WorldGroundingBlock({ grounding }: { grounding: WorldGrounding }) {
  const t = useT();
  const [open, setOpen] = useState(true);
  if (grounding.silent) return null;

  if (!grounding.offered || grounding.facts.length === 0) {
    return (
      <div className="w-full rounded-lg border border-outline-variant/30 bg-surface px-3 py-1.5 text-[10px] font-mono text-on-surface-variant/80">
        <div className="flex items-center gap-1.5">
          <Globe size={12} className="text-secondary shrink-0" />
          <span className="font-semibold tracking-wider">{t("agent.grounding.title")}</span>
          <span className="text-on-surface-variant/60">{t("agent.grounding.none")}</span>
        </div>
      </div>
    );
  }

  return (
    <div className="w-full rounded-lg border border-secondary/30 bg-surface text-on-surface-variant overflow-hidden font-mono text-xs shadow-sm">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="w-full flex items-center justify-between px-3 py-1.5 text-[10px] font-semibold tracking-wider hover:bg-surface-container/60 transition-colors text-secondary cursor-pointer select-none"
      >
        <div className="flex items-center gap-1.5">
          <Globe size={12} className="shrink-0" />
          <span>{t("agent.grounding.title")}</span>
          <span className="text-on-surface-variant/70 font-normal">
            {t("agent.grounding.facts", { count: grounding.facts.length })}
          </span>
        </div>
        {open ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
      </button>
      {open && (
        <ol className="px-3 pb-2 space-y-1.5 border-t border-outline-variant/20 pt-1.5 text-[11px] leading-relaxed">
          {grounding.facts.map((fact, index) => (
            <li key={`${fact.url}-${index}`} className="text-on-surface/85">
              <span className="text-on-surface-variant/50 mr-1">{index + 1}.</span>
              {fact.url ? (
                <a href={fact.url} className="hover:underline text-secondary">
                  {fact.summary}
                </a>
              ) : (
                <span>{fact.summary}</span>
              )}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

function ProjectInstructionsBlock({ instructions }: { instructions: ProjectInstructions }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const total = instructions.sources.reduce((sum, source) => sum + source.bytes, 0);
  return (
    <div className="w-full rounded-lg border border-outline-variant/30 bg-surface text-on-surface-variant overflow-hidden font-mono text-xs shadow-sm">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="w-full flex items-center justify-between px-3 py-1.5 text-[10px] font-semibold tracking-wider hover:bg-surface-container/60 transition-colors text-secondary cursor-pointer select-none"
      >
        <div className="flex items-center gap-1.5">
          <FileText size={12} className="shrink-0" />
          <span>{t("agent.rules.title")}</span>
          <span className="text-on-surface-variant/70 font-normal">
            {t("agent.rules.loaded", { count: instructions.sources.length, bytes: total })}
          </span>
          {instructions.truncated && <span className="text-amber-500">{t("agent.rules.truncated_inline")}</span>}
        </div>
        {open ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
      </button>
      {open && (
        <ul className="px-3 pb-2 pt-1.5 space-y-1 border-t border-outline-variant/20 text-[11px] leading-relaxed">
          {instructions.sources.map((source) => (
            <li key={source.path} className="flex items-center justify-between gap-2 text-on-surface/85">
              <span className="truncate" title={source.path}>{source.path}</span>
              <span className="text-on-surface-variant/60 shrink-0">
                {source.bytes} B{source.truncated ? t("agent.rules.truncated") : ""}
              </span>
            </li>
          ))}
          {instructions.warnings.length > 0 && (
            <li className="text-amber-500/90 whitespace-pre-wrap">{instructions.warnings.join("\n")}</li>
          )}
        </ul>
      )}
    </div>
  );
}

function RepoStatusBlock({ status }: { status: RepoStatus }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const { vcs } = status;
  const isGit = vcs.kind === "git";
  const summary: string[] = [];
  if (isGit) {
    summary.push(vcs.branch || "unknown");
    if (vcs.head) summary.push(vcs.head.slice(0, 8));
    summary.push(t("agent.repo.dirty", { count: vcs.dirty }));
  }
  if (status.candidateCommands.length) summary.push(t("agent.repo.commands", { count: status.candidateCommands.length }));
  return (
    <div className="w-full rounded-lg border border-outline-variant/30 bg-surface text-on-surface-variant overflow-hidden font-mono text-xs shadow-sm">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="w-full flex items-center justify-between px-3 py-1.5 text-[10px] font-semibold tracking-wider hover:bg-surface-container/60 transition-colors text-secondary cursor-pointer select-none"
      >
        <div className="flex items-center gap-1.5">
          <GitBranch size={12} className="shrink-0" />
          <span>{t("agent.repo.title")}</span>
          <span className="text-on-surface-variant/70 font-normal">{summary.join(" · ")}</span>
        </div>
        {open ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
      </button>
      {open && (
        <ul className="px-3 pb-2 pt-1.5 space-y-1 border-t border-outline-variant/20 text-[11px] leading-relaxed">
          <li className="truncate text-on-surface/85" title={status.repoRoot}>repo: {status.repoRoot}</li>
          {isGit && vcs.dirtyPaths.length > 0 && (
            <li className="text-on-surface/85 whitespace-pre-wrap">dirty: {vcs.dirtyPaths.join(", ")}</li>
          )}
          {status.manifests.length > 0 && (
            <li className="text-on-surface/85">manifests: {status.manifests.join(", ")}</li>
          )}
          {status.candidateCommands.map((candidate, index) => (
            <li key={`${candidate.command}-${index}`} className="text-on-surface/85">
              {candidate.command} <span className="text-on-surface-variant/60">({candidate.source})</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function isRegularVisibleTool(
  blocks: StreamBlock[],
  index: number,
  hasDeepAnalysis: boolean,
): boolean {
  const block = blocks[index];
  if (block?.type !== "tool") return false;
  if (!shouldRenderToolBlock(blocks, index)) return false;
  if (block.tool.name === "run_deep_analysis" && hasDeepAnalysis) return false;
  return true;
}

function renderRegularTools(tools: ToolCall[], key: string, streaming?: boolean) {
  if (tools.length >= 2) {
    return <ToolCallGroup key={key} tools={tools} streaming={streaming} />;
  }
  return <ToolCallBlock key={key} tc={tools[0]!} />;
}

function renderTimelineRange(
  blocks: StreamBlock[],
  from: number,
  to: number,
  streaming: boolean | undefined,
  hasDeepAnalysis: boolean,
  t: TFunction,
) {
  const nodes: ReactNode[] = [];
  let i = from;
  while (i < to) {
    if (isRegularVisibleTool(blocks, i, hasDeepAnalysis)) {
      const start = i;
      const tools: ToolCall[] = [];
      while (i < to && isRegularVisibleTool(blocks, i, hasDeepAnalysis)) {
        const block = blocks[i];
        if (block.type === "tool") tools.push(block.tool);
        i += 1;
      }
      nodes.push(renderRegularTools(tools, `tools-${start}`, Boolean(streaming) && i === to));
      continue;
    }

    const block = blocks[i];
    const key = i;
    i += 1;
    if (block.type === "thought") {
      nodes.push(
        <ThoughtBlock
          key={key}
          thought={block.text}
          streaming={Boolean(streaming) && key === to - 1}
        />,
      );
      continue;
    }
    if (block.type === "commentary") {
      if (!block.expressionPending || block.spokenText) {
        nodes.push(<p key={key} className="text-xs text-on-surface-variant leading-relaxed" aria-label={t("agent.proc.commentary")}>{block.spokenText ?? block.text}</p>);
      }
      continue;
    }
    if (block.type === "tool") {
      if (!shouldRenderToolBlock(blocks, key)) continue;
      if (block.tool.name === "run_deep_analysis" && hasDeepAnalysis) continue;
      nodes.push(<ToolCallBlock key={key} tc={block.tool} />);
      continue;
    }
    if (block.type === "plan") {
      nodes.push(<PlanChecklist key={key} plan={block.snapshot} />);
      continue;
    }
    if (block.type === "analysis_outline") {
      nodes.push(<AnalysisOutlineCard key={key} snapshot={block.snapshot} />);
      continue;
    }
    if (block.type === "analysis") {
      nodes.push(<AnalysisChecklist key={key} snapshot={block.snapshot} />);
      continue;
    }
    if (block.type === "ui_surface") {
      nodes.push(<A2uiSurfaceCard key={key} snapshot={block.snapshot} />);
      continue;
    }
    if (block.type === "reflection") {
      nodes.push(<ReflectionBlock key={key} reflection={block.text} />);
      continue;
    }
    if (block.type === "text") {
      nodes.push(
        <div
          key={key}
          className="relative leading-relaxed w-full bg-surface border border-outline-variant/40 rounded-lg p-3.5 sm:p-4 text-on-surface text-xs sm:text-[13px] shadow-sm chamfer-tr overflow-hidden"
        >
          <MarkdownContent content={block.text} streaming={Boolean(streaming) && key === to - 1} />
        </div>,
      );
    }
  }
  return nodes;
}

/** 兼容入口：整条消息按原始顺序渲染，不折叠过程。 */
function renderTimelineBlocks(
  blocks: StreamBlock[],
  streaming: boolean | undefined,
  hasDeepAnalysis: boolean,
  t: TFunction,
) {
  return renderTimelineRange(blocks, 0, blocks.length, streaming, hasDeepAnalysis, t);
}

/**
 * 助手正文渲染：过程（思考 / 工具 / 旁白）折成一个面板，其余块留在面板外。
 *
 * 只有「已收口」的消息才折叠：`streaming` 为真说明这一轮还在跑，过程必须实时可见。
 * 收口后一律收起，不区分成败——失败痕迹由面板标题的徽标与描边承担（`outcome`），
 * 展开与否跟成败无关：报错时把整段过程摊开只会把最终回答挤出屏幕。
 */
function renderAssistantTimeline(
  blocks: StreamBlock[],
  streaming: boolean | undefined,
  hasDeepAnalysis: boolean,
  t: TFunction,
  content: string | undefined,
  processLazy: boolean,
) {
  const summary = summarizeProcess(blocks, content ?? "", hasDeepAnalysis, t);
  if (streaming || summary.blockCount === 0) {
    return renderTimelineBlocks(blocks, streaming, hasDeepAnalysis, t);
  }

  // 按「过程 / 非过程」切成连续区间；所有过程区间合并进一个面板，落在第一个过程块的位置，
  // 其余块保持原有顺序与渲染方式（含工具卡片的成组合并）。
  const segments: { process: boolean; from: number; to: number }[] = [];
  let from = 0;
  let isProcess = isProcessBlock(blocks[0]);
  for (let i = 1; i <= blocks.length; i += 1) {
    if (i === blocks.length || isProcessBlock(blocks[i]) !== isProcess) {
      segments.push({ process: isProcess, from, to: i });
      from = i;
      if (i < blocks.length) isProcess = isProcessBlock(blocks[i]);
    }
  }

  const processSegments = segments.filter((segment) => segment.process);
  const nodes: ReactNode[] = [];
  let folded = false;
  segments.forEach((segment, index) => {
    if (!segment.process) {
      nodes.push(...renderTimelineRange(blocks, segment.from, segment.to, false, hasDeepAnalysis, t));
      return;
    }
    if (folded) return;
    folded = true;
    nodes.push(
      <ProcessFold
        key={`process-${index}`}
        summary={summary}
        defaultOpen={false}
        lazy={processLazy}
      >
        {processSegments.map((processSegment) =>
          renderTimelineRange(blocks, processSegment.from, processSegment.to, false, hasDeepAnalysis, t),
        )}
      </ProcessFold>,
    );
  });
  return nodes;
}

async function bindProjectToCurrentConversation(project: Pick<ProjectDiscoveryOption, "projectId">): Promise<void> {
  const detail = await api.getProject(project.projectId);
  await ensureProjectBoundConversation({
    projectId: project.projectId,
    projectTitle: detail.project.title,
    workspacePath: detail.project.path ?? detail.workspaceProfile?.rootPath,
    workspaceType: detail.workspaceProfile?.workspaceType,
    bindCurrentIfUnbound: true,
  });
}

function ProjectBindingSuggestionCard({
  suggestion,
  messageId,
}: {
  suggestion: ProjectBindingSuggestion;
  messageId?: string;
}) {
  const t = useT();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  function setDecision(decision: ProjectBindingSuggestion["decision"]) {
    if (!messageId || !decision) return;
    const conversationId = useAgentStore.getState().selectedConversationId;
    useAgentStore.getState().setMessages(conversationId, (messages) => messages.map((message) => (
      message.messageId === messageId
        ? { ...message, projectBindingSuggestion: { ...suggestion, decision } }
        : message
    )));
  }

  async function bindProject() {
    setPending(true);
    setError("");
    try {
      await bindProjectToCurrentConversation(suggestion);
      setDecision("accepted");
    } catch (cause) {
      setDecision("error");
      setError(cause instanceof Error ? cause.message : t("agent.bind.failed"));
    } finally {
      setPending(false);
    }
  }

  if (suggestion.decision === "accepted") {
    return (
      <div className="w-full rounded-lg border border-primary/25 bg-primary/5 px-3 py-2 text-xs text-primary">
        {t("agent.bind.bound_to", { title: suggestion.title })}
      </div>
    );
  }
  if (suggestion.decision === "rejected") return null;

  return (
    <div className="w-full rounded-lg border border-secondary/30 bg-secondary/5 p-3 text-xs text-on-surface shadow-sm">
      <div className="flex items-start gap-2">
        <Link2 size={15} className="mt-0.5 shrink-0 text-secondary" />
        <div className="min-w-0 flex-1">
          <p className="font-semibold">{t("agent.bind.suggest_title", { title: suggestion.title })}</p>
          <p className="mt-1 text-on-surface-variant">{suggestion.reason || t("agent.bind.default_reason")}</p>
          <p className="mt-1.5 text-[11px] text-on-surface-variant/75">
            {suggestion.kind} · {suggestion.stage || t("agent.bind.no_stage")} · {suggestion.status || t("agent.bind.no_status")}
            {suggestion.goal ? ` · ${suggestion.goal}` : ""}
          </p>
          {error && <p className="mt-2 text-red-500">{error}</p>}
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              disabled={pending}
              onClick={() => void bindProject()}
              className="rounded-md bg-primary px-2.5 py-1.5 text-xs font-medium text-on-primary disabled:opacity-60"
            >
              {pending ? t("agent.bind.binding") : t("agent.bind.bind_this")}
            </button>
            <button
              type="button"
              disabled={pending}
              onClick={() => setDecision("rejected")}
              className="rounded-md border border-outline-variant/50 px-2.5 py-1.5 text-xs text-on-surface-variant disabled:opacity-60"
            >
              {t("agent.bind.not_now")}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

function ProjectBindingSelectionCard({
  selection,
  messageId,
}: {
  selection: ProjectBindingSelection;
  messageId?: string;
}) {
  const t = useT();
  const [pendingProjectId, setPendingProjectId] = useState("");
  const [error, setError] = useState("");

  function setDecision(decision: ProjectBindingSelection["decision"]) {
    if (!messageId || !decision) return;
    const conversationId = useAgentStore.getState().selectedConversationId;
    useAgentStore.getState().setMessages(conversationId, (messages) => messages.map((message) => (
      message.messageId === messageId
        ? { ...message, projectBindingSelection: { ...selection, decision } }
        : message
    )));
  }

  async function chooseProject(project: ProjectDiscoveryOption) {
    setPendingProjectId(project.projectId);
    setError("");
    try {
      await bindProjectToCurrentConversation(project);
      setDecision("accepted");
    } catch (cause) {
      setDecision("error");
      setError(cause instanceof Error ? cause.message : t("agent.bind.failed"));
    } finally {
      setPendingProjectId("");
    }
  }

  if (selection.decision === "accepted") {
    return (
      <div className="w-full rounded-lg border border-primary/25 bg-primary/5 px-3 py-2 text-xs text-primary">
        {t("agent.bind.bound_ok")}
      </div>
    );
  }
  if (selection.decision === "rejected") return null;

  return (
    <div className="w-full rounded-lg border border-secondary/30 bg-secondary/5 p-3 text-xs text-on-surface shadow-sm">
      <div className="flex items-start gap-2">
        <Link2 size={15} className="mt-0.5 shrink-0 text-secondary" />
        <div className="min-w-0 flex-1">
          <p className="font-semibold">{t("agent.bind.pick_title")}</p>
          <p className="mt-1 text-on-surface-variant">{selection.reason}</p>
          <div className="mt-3 grid gap-2">
            {selection.projects.map((project) => (
              <button
                key={project.projectId}
                type="button"
                disabled={Boolean(pendingProjectId)}
                onClick={() => void chooseProject(project)}
                className="rounded-md border border-outline-variant/50 bg-surface px-3 py-2 text-left hover:border-secondary/60 disabled:opacity-60"
              >
                <span className="font-medium">{pendingProjectId === project.projectId ? t("agent.bind.binding") : project.title}</span>
                <span className="mt-0.5 block text-[11px] text-on-surface-variant/75">
                  {project.kind} · {project.stage || t("agent.bind.no_stage")} · {project.status || t("agent.bind.no_status")}
                  {project.goal ? ` · ${project.goal}` : ""}
                </span>
              </button>
            ))}
          </div>
          {error && <p className="mt-2 text-red-500">{error}</p>}
          <button
            type="button"
            disabled={Boolean(pendingProjectId)}
            onClick={() => setDecision("rejected")}
            className="mt-3 rounded-md border border-outline-variant/50 px-2.5 py-1.5 text-xs text-on-surface-variant disabled:opacity-60"
          >
            {t("agent.bind.not_now")}
          </button>
        </div>
      </div>
    </div>
  );
}

export const MessageBubble = memo(function MessageBubble({
  msg,
  processLazy = true,
}: {
  msg: Message;
  /**
   * 收起的过程面板是否延迟挂载子块（REQ-242）。
   *
   * 长会话里每轮的工具卡都是重内容：面板收起后它们仍会留在 DOM 里，滚动与重渲染
   * 都要为它们付代价。默认惰性；只有需要静态检查折叠正文的用例才显式关掉。
   */
  processLazy?: boolean;
}) {
  const t = useT();
  const isUser = msg.role === "user";
  const isPlan = msg.role === "plan";
  const hasTools = !isUser && !isPlan && msg.toolCalls && msg.toolCalls.length > 0;
  const hasDeepAnalysis = !isUser && !isPlan && Boolean(msg.deepAnalysis?.length);
  const hasThought = !isUser && !isPlan && Boolean(msg.thought?.trim());
  const hasWorldGrounding = !isUser && !isPlan && Boolean(msg.worldGrounding) && !msg.worldGrounding?.silent;
  const hasProjectInstructions = !isUser && !isPlan && Boolean(msg.projectInstructions?.sources.length);
  const hasRepoStatus = !isUser && !isPlan && Boolean(msg.repoStatus)
    && (msg.repoStatus!.vcs.kind === "git" || msg.repoStatus!.manifests.length > 0);
  const hasProjectBindingSuggestion = !isUser && !isPlan && Boolean(msg.projectBindingSuggestion);
  const hasProjectBindingSelection = !isUser && !isPlan && Boolean(msg.projectBindingSelection);
  const hasReflection = !isUser && !isPlan && Boolean(msg.reflection?.trim());
  const inferenceFellBack = Boolean(
    msg.inference
    && msg.inference.requested_effort !== msg.inference.effective_effort,
  );
  const openFile = useFileStore((s) => s.openFile);

  // 本轮产物：收口后才展示（过程折叠面板之外的结果区），数据来自工具卡的 display.files。
  const fileChanges = !isUser && !isPlan && msg.blocks ? collectFileChanges(msg.blocks) : [];

  const hasMentions = isUser && msg.mentions && msg.mentions.length > 0;
  const hasAttachments = isUser && msg.attachments && msg.attachments.length > 0;

  // 计划卡片：内联展示在消息流里
  if (isPlan && msg.planId) {
    return (
      <div className="flex flex-col items-start w-full">
        <PlanCard planId={msg.planId} />
      </div>
    );
  }

  if (!isUser && !isPlan && msg.blocks && msg.blocks.length > 0) {
    return (
      <div className="flex flex-col gap-2 w-full items-start">
        {hasDeepAnalysis && (
          <div className="w-full space-y-2">
            {msg.deepAnalysis!.map((run) => <DeepAnalysisCard key={run.runId} run={run} />)}
          </div>
        )}
        {msg.inference && (
          <div
            className="flex items-center justify-between px-1 py-0.5 text-on-surface-variant/60 text-[10px] font-mono w-full"
            title={msg.inference.warnings.join("\n") || `${msg.inference.provider} · ${msg.inference.model}`}
          >
            <div className="flex items-center gap-1.5 text-secondary">
              <Brain size={12} className="text-secondary" />
              <span>{t("agent.inference.label", { effort: msg.inference.effective_effort })}</span>
              {inferenceFellBack && <span className="text-amber-500">{t("agent.inference.fell_back")}</span>}
              {!inferenceFellBack && msg.inference.warnings.length > 0 && (
                <span className="text-amber-500">{t("agent.inference.param_hint")}</span>
              )}
              <span className="text-on-surface-variant/40 font-normal">
                · {msg.inference.provider} · {msg.inference.model}
              </span>
            </div>
          </div>
        )}
        {hasWorldGrounding && (
          <WorldGroundingBlock grounding={msg.worldGrounding!} />
        )}
        {hasProjectInstructions && (
          <ProjectInstructionsBlock instructions={msg.projectInstructions!} />
        )}
        {hasRepoStatus && (
          <RepoStatusBlock status={msg.repoStatus!} />
        )}
        {hasProjectBindingSuggestion && (
          <ProjectBindingSuggestionCard
            suggestion={msg.projectBindingSuggestion!}
            messageId={msg.messageId}
          />
        )}
        {hasProjectBindingSelection && (
          <ProjectBindingSelectionCard
            selection={msg.projectBindingSelection!}
            messageId={msg.messageId}
          />
        )}
        {renderAssistantTimeline(msg.blocks, msg.streaming, hasDeepAnalysis, t, msg.content, processLazy)}
        {!msg.streaming && fileChanges.length > 0 && <ArtifactPanel changes={fileChanges} />}
        <MessageMetaBar msg={msg} align="start" />
      </div>
    );
  }

  return (
    <div className={`flex flex-col gap-2 w-full ${isUser ? "items-end" : "items-start"}`}>
      {hasDeepAnalysis && (
        <div className="w-full space-y-2">
          {msg.deepAnalysis!.map((run) => <DeepAnalysisCard key={run.runId} run={run} />)}
        </div>
      )}
      {hasTools && (
        <div className="w-full space-y-1.5">
          {(() => {
            const nodes: ReactNode[] = [];
            const toolCalls = msg.toolCalls!.filter((tc): tc is ToolCall => tc != null);
            let i = 0;
            while (i < toolCalls.length) {
              const tc = toolCalls[i];
              if (tc.name === "run_deep_analysis" && hasDeepAnalysis) {
                i += 1;
                continue;
              }
              if (tc.name === "create_plan" && tc.status === "done" && tc.output) {
                const planId = tryParsePlanId(tc.output);
                if (planId) {
                  nodes.push(<PlanCard key={i} planId={planId} />);
                  i += 1;
                  continue;
                }
              }
              if (tc.name === "submit_analysis_checkpoint" && tc.status === "done" && tc.output) {
                const snapshot = parseAnalysisCheckpoint(tc.output);
                if (snapshot) {
                  nodes.push(<AnalysisChecklist key={i} snapshot={snapshot} />);
                  i += 1;
                  continue;
                }
              }
              const start = i;
              const tools: ToolCall[] = [];
              while (i < toolCalls.length) {
                const next = toolCalls[i];
                if (next.name === "run_deep_analysis" && hasDeepAnalysis) break;
                if (next.name === "create_plan" && next.status === "done" && next.output && tryParsePlanId(next.output)) break;
                if (next.name === "submit_analysis_checkpoint" && next.status === "done" && next.output && parseAnalysisCheckpoint(next.output)) break;
                tools.push(next);
                i += 1;
              }
              if (tools.length > 0) nodes.push(renderRegularTools(tools, `legacy-${start}`));
            }
            return nodes;
          })()}
        </div>
      )}

      {!isUser && !isPlan && msg.inference && (
        <div
          className="flex items-center justify-between px-1 py-0.5 text-on-surface-variant/60 text-[10px] font-mono w-full"
          title={msg.inference.warnings.join("\n") || `${msg.inference.provider} · ${msg.inference.model}`}
        >
          <div className="flex items-center gap-1.5 text-secondary">
            <Brain size={12} className="text-secondary" />
            <span>{t("agent.inference.label", { effort: msg.inference.effective_effort })}</span>
            {inferenceFellBack && <span className="text-amber-500">{t("agent.inference.fell_back")}</span>}
            {!inferenceFellBack && msg.inference.warnings.length > 0 && (
              <span className="text-amber-500">{t("agent.inference.param_hint")}</span>
            )}
            <span className="text-on-surface-variant/40 font-normal">
              · {msg.inference.provider} · {msg.inference.model}
            </span>
          </div>
        </div>
      )}

      {hasThought && (
        <ThoughtBlock thought={msg.thought!} streaming={msg.streaming} />
      )}

      {hasWorldGrounding && (
        <WorldGroundingBlock grounding={msg.worldGrounding!} />
      )}

      {hasProjectInstructions && (
        <ProjectInstructionsBlock instructions={msg.projectInstructions!} />
      )}

      {hasRepoStatus && (
        <RepoStatusBlock status={msg.repoStatus!} />
      )}

      {hasProjectBindingSuggestion && (
        <ProjectBindingSuggestionCard
          suggestion={msg.projectBindingSuggestion!}
          messageId={msg.messageId}
        />
      )}

      {hasProjectBindingSelection && (
        <ProjectBindingSelectionCard
          selection={msg.projectBindingSelection!}
          messageId={msg.messageId}
        />
      )}

      {hasReflection && (
        <ReflectionBlock reflection={msg.reflection!} />
      )}

      {/* 引用笔记 chips */}
      {hasMentions && (
        <div className="flex flex-wrap gap-1.5 max-w-[92%] justify-end">
          {msg.mentions!.map((m, i) => (
            <button
              key={i}
              onClick={() => {
                void import("../../stores/uiStore").then(({ useUiStore }) => {
                  useUiStore.getState().setView("workspace");
                });
                void openFile(m.path);
              }}
              className="flex items-center gap-1 px-2 py-0.5 rounded-full bg-primary/15 text-primary text-xs hover:bg-primary/25 transition-colors font-mono"
            >
              <FileText size={11} />
              <span className="max-w-[160px] truncate">{m.title}</span>
            </button>
          ))}
        </div>
      )}

      {hasAttachments && (
        <div className="flex flex-wrap gap-1.5 max-w-[92%] justify-end">
          {msg.attachments!.map((a, i) => (
            <AttachmentChip key={i} attachment={a} maxNameWidth="160px" />
          ))}
        </div>
      )}

      {(msg.content || msg.streaming) && (
        <div
          className={`relative leading-relaxed ${
            isUser
              ? msg.uiAction
                ? "w-full max-w-[92%]"
                : "max-w-[85%] rounded-lg px-3.5 py-2 bg-primary/10 border border-primary/30 text-on-surface text-sm shadow-sm font-sans"
              : "w-full bg-surface border border-outline-variant/40 rounded-lg p-3.5 sm:p-4 text-on-surface text-xs sm:text-[13px] shadow-sm chamfer-tr overflow-hidden"
          }`}
        >
          {!isUser && (
            <>
              <div className="absolute -top-6 -right-6 w-16 h-16 bg-primary/10 rounded-full blur-xl pointer-events-none" />
              <div className="absolute top-0 right-0 w-6 h-6 bg-primary/10 rounded-bl pointer-events-none" />
            </>
          )}
          {isUser ? (
            msg.uiAction ? (
              <A2uiActionRecord payload={msg.uiAction} />
            ) : (
              <span className="text-sm whitespace-pre-wrap">{msg.content}</span>
            )
          ) : (
            <MarkdownContent content={msg.content} streaming={msg.streaming} />
          )}
        </div>
      )}
      <MessageMetaBar msg={msg} align={isUser ? "end" : "start"} />
    </div>
  );
});
