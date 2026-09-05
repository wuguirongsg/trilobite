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
    <div className="max-w-[92%] rounded-lg border border-outline-variant/15 bg-surface-container/60 text-on-surface-variant/70 overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center gap-1.5 px-3 py-1.5 text-2xs font-medium uppercase tracking-wider hover:bg-surface-container transition-colors"
      >
        <Brain size={11} />
        <span>{streaming ? "正在思考" : "思考过程"}</span>
        <span className="ml-auto text-on-surface-variant/35">
          {open ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
        </span>
      </button>
      {open && (
        <div className="px-3 pb-2 text-2xs leading-relaxed whitespace-pre-wrap max-h-40 overflow-y-auto">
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
      <details className="group max-w-[92%] overflow-hidden rounded-lg border border-emerald-200/70 bg-emerald-50/70 text-emerald-950/80">
        <summary className="flex cursor-pointer list-none items-center gap-1.5 px-3 py-1.5 text-2xs font-medium text-emerald-700/90 transition-colors hover:bg-emerald-100/60 [&::-webkit-details-marker]:hidden">
          <CheckCircle2 size={12} />
          <span>任务复盘通过</span>
          <ChevronDown size={12} className="ml-auto transition-transform group-open:rotate-180" />
        </summary>
        <div className="border-t border-emerald-200/50 px-3 py-2 text-2xs leading-relaxed whitespace-pre-wrap">
          {detail || "已对照用户目标检查，本轮交付未发现明显缺口。"}
        </div>
      </details>
    );
  }

  return (
    <div className={`max-w-[92%] rounded-lg border px-3 py-2 text-2xs leading-relaxed whitespace-pre-wrap ${
      isTaskReview
        ? "border-sky-200/70 bg-sky-50/80 text-sky-950/80"
        : "border-amber-200/70 bg-amber-50/80 text-amber-900/80"
    }`}>
      <div className={`mb-1 font-medium uppercase tracking-wider ${
        isTaskReview ? "text-sky-700/80" : "text-amber-700/80"
      }`}>
        {isTaskReview ? "任务复盘" : "自检修正"}
      </div>
      {reflection}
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
          className={`max-w-[92%] rounded-lg px-4 py-2.5 leading-relaxed ${
            isUser
              ? "bg-primary text-on-primary text-sm rounded-tr-sm"
              : "bg-surface-container-lowest border border-outline-variant/20 text-on-surface rounded-tl-sm"
          }`}
        >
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
