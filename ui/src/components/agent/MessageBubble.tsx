import { Brain, CheckCircle2, ChevronDown, ChevronUp, FileText } from "lucide-react";
import { useEffect, useState } from "react";
import { useNoteStore } from "../../stores/noteStore";
import { AttachmentChip } from "./AttachmentChip";
import { MarkdownContent } from "./MarkdownContent";
import { PlanCard } from "./PlanCard";
import { NoteOperationCard } from "./NoteOperationCard";
import { ToolCallBlock } from "./ToolCallBlock";
import { DeepAnalysisCard } from "./DeepAnalysisCard";
import type { Message, ToolCall } from "./types";

function tryParsePlanId(output: string): string | null {
  try {
    const parsed = JSON.parse(output) as { plan_id?: unknown };
    return typeof parsed.plan_id === "string" ? parsed.plan_id : null;
  } catch {
    return null;
  }
}

function tryParseNoteOperationId(output: string): string | null {
  try {
    const parsed = JSON.parse(output) as { task_id?: unknown };
    return typeof parsed.task_id === "string" ? parsed.task_id : null;
  } catch { return null; }
}

// ── 消息气泡 ──────────────────────────────────────────────────

function ThoughtBlock({ thought, streaming }: { thought: string; streaming?: boolean }) {
  const [open, setOpen] = useState(Boolean(streaming));

  useEffect(() => {
    setOpen(Boolean(streaming));
  }, [streaming]);

  return (
    <div className="max-w-[92%] rounded-lg border border-outline-variant/30 bg-surface-container/80 text-on-surface-variant overflow-hidden font-mono text-xs">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center gap-1.5 px-3 py-1.5 text-[10px] font-semibold tracking-wider hover:bg-surface-container transition-colors text-secondary"
      >
        <span className="w-1.5 h-1.5 rounded-full bg-secondary animate-pulse"></span>
        <span>{streaming ? "INTENT_THINKING..." : "INTENT_OBSERVATION // 思考过程"}</span>
        <span className="ml-auto text-on-surface-variant/40">
          {open ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
        </span>
      </button>
      {open && (
        <div className="px-3 pb-2 text-[11px] leading-relaxed whitespace-pre-wrap max-h-48 overflow-y-auto border-t border-outline-variant/20 pt-1 text-on-surface/80 font-mono">
          {thought}
        </div>
      )}
    </div>
  );
}

function ReflectionBlock({ reflection }: { reflection: string }) {
  const trimmed = reflection.trim();
  const isPassedTaskReview = /^任务复盘通过(?:[：:]|$)/.test(trimmed);
  const isTaskReview = trimmed.includes("任务复盘") || /task review/i.test(trimmed);

  if (isPassedTaskReview) {
    const detail = trimmed.replace(/^任务复盘通过[：:]?\s*/, "");
    return (
      <div className="w-full max-w-[92%]">
        <details className="group overflow-hidden rounded-full border border-primary/40 bg-primary/10 text-primary shadow-[0_0_8px_rgba(0,255,157,0.15)] font-mono text-xs">
          <summary className="flex cursor-pointer list-none items-center gap-1.5 px-3 py-1 text-[11px] font-medium transition-colors hover:bg-primary/15 [&::-webkit-details-marker]:hidden">
            <CheckCircle2 size={13} className="text-primary" />
            <span className="font-semibold">任务复盘通过</span>
            <ChevronDown size={12} className="ml-auto opacity-70 transition-transform group-open:rotate-180" />
          </summary>
          <div className="border-t border-primary/20 px-3 py-2 text-2xs leading-relaxed whitespace-pre-wrap text-on-surface">
            {detail || "已对照用户目标检查，本轮交付未发现明显缺口。"}
          </div>
        </details>
        <div className="h-[1px] w-full mt-1 bg-gradient-to-r from-primary/30 to-transparent"></div>
      </div>
    );
  }

  return (
    <div className={`max-w-[92%] rounded-lg border px-3 py-2 text-2xs leading-relaxed whitespace-pre-wrap font-mono ${
      isTaskReview
        ? "border-secondary/40 bg-secondary/10 text-secondary"
        : "border-tertiary/40 bg-tertiary/10 text-tertiary"
    }`}>
      <div className="mb-1 font-semibold uppercase tracking-wider">
        {isTaskReview ? "任务复盘" : "自检修正"}
      </div>
      <div className="text-on-surface">{reflection}</div>
    </div>
  );
}

export function MessageBubble({ msg }: { msg: Message }) {
  const isUser = msg.role === "user";
  const isPlan = msg.role === "plan";
  const hasTools = !isUser && !isPlan && msg.toolCalls && msg.toolCalls.length > 0;
  const hasDeepAnalysis = !isUser && !isPlan && Boolean(msg.deepAnalysis?.length);
  const hasThought = !isUser && !isPlan && Boolean(msg.thought?.trim());
  const hasReflection = !isUser && !isPlan && Boolean(msg.reflection?.trim());
  const inferenceFellBack = Boolean(
    msg.inference
    && msg.inference.requested_effort !== msg.inference.effective_effort,
  );
  const openNote = useNoteStore((s) => s.openNote);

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

  return (
    <div className={`flex flex-col gap-1.5 ${isUser ? "items-end" : "items-start"}`}>
      {hasDeepAnalysis && (
        <div className="w-full space-y-2">
          {msg.deepAnalysis!.map((run) => <DeepAnalysisCard key={run.runId} run={run} />)}
        </div>
      )}
      {hasTools && (
        <div className="w-full space-y-1">
          {msg.toolCalls!.filter((tc): tc is ToolCall => tc != null).map((tc, i) => {
            if (tc.name === "run_deep_analysis" && hasDeepAnalysis) return null;
            // create_plan 调用成功后直接内联展示计划卡片，而非通用工具调用摘要
            if (tc.name === "create_plan" && tc.status === "done" && tc.output) {
              const planId = tryParsePlanId(tc.output);
              if (planId) return <PlanCard key={i} planId={planId} />;
            }
            if ((tc.name === "analyze_note" || tc.name === "transform_note") && tc.status === "done" && tc.output) {
              const operationId = tryParseNoteOperationId(tc.output);
              if (operationId) return <NoteOperationCard key={i} operationId={operationId} />;
            }
            return <ToolCallBlock key={i} tc={tc} />;
          })}
        </div>
      )}

      {!isUser && !isPlan && msg.inference && (
        <div
          className={`flex max-w-[92%] items-center gap-1.5 rounded-full border px-2.5 py-1 text-2xs ${
            msg.inference.warnings.length
              ? "border-amber-300/50 bg-amber-50/70 text-amber-800"
              : "border-primary/15 bg-primary/5 text-primary/80"
          }`}
          title={msg.inference.warnings.join("\n") || `${msg.inference.provider} · ${msg.inference.model}`}
        >
          <Brain size={11} />
          <span>推理：{msg.inference.effective_effort}</span>
          {inferenceFellBack && <span>· 已回退</span>}
          {!inferenceFellBack && msg.inference.warnings.length > 0 && <span>· 参数提示</span>}
        </div>
      )}

      {hasThought && (
        <ThoughtBlock thought={msg.thought!} streaming={msg.streaming} />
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
              onClick={() => void openNote(m.path)}
              className="flex items-center gap-1 px-2 py-0.5 rounded-full bg-primary/15 text-primary text-xs hover:bg-primary/25 transition-colors"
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
          className={`relative max-w-[92%] rounded-lg px-4 py-3 leading-relaxed ${
            isUser
              ? "bg-primary/10 border border-primary/30 text-on-surface text-sm rounded-tr-none shadow-sm"
              : "bg-surface-container-lowest border border-outline-variant/30 text-on-surface text-sm rounded-tl-none chamfer-tr shadow-sm"
          }`}
        >
          {!isUser && (
            <div className="absolute top-0 right-0 w-6 h-6 bg-primary/10 rounded-bl pointer-events-none" />
          )}
          {isUser ? (
            <span className="text-sm whitespace-pre-wrap">{msg.content}</span>
          ) : (
            <MarkdownContent content={msg.content} streaming={msg.streaming} />
          )}
        </div>
      )}
    </div>
  );
}
