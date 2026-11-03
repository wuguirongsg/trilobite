import type { ToolCall } from "../agent/types";
import type { CompanionReviewEntry, CompanionReviewTrace } from "./companionMessagesClient";

const PURPOSE: Record<string, string> = {
  next_task: "核对下一步工作", task_status: "检查 A 的进展", task_review: "验收 A 的结果",
  dispatch: "核对派发任务", procedure: "检查工作方法", procedure_plan: "检查执行计划",
  plan: "检查执行计划", decision: "评估本轮结果", decision_correction: "核对本轮决定", cycle: "评估本轮结果",
};
const ACTION: Record<string, string> = {
  inspect: "继续读取资料", execute: "进入执行", complete: "验收完成", wait: "等待新证据",
  dispatch: "派发任务", delegate_a: "交给 A 执行", defer: "稍后核对", revise: "调整计划",
  replan: "重新规划", plan: "形成计划", stop: "结束本轮", pause: "暂停任务", resume: "继续任务",
};
const SOURCE: Record<string, string> = {
  "a-run": "A 的工具结果", "goal-run": "B 的工具结果", "a-message": "A 的消息",
  message: "会话消息", node: "任务节点", work: "工作账本", review: "此前调研资料",
  history: "历史消息", "task-state": "A 的任务状态", "user-goal": "用户目标", "main-run": "主智能体记录",
};

export function reviewError(error: string): string {
  if (error.includes("review_dispatch_contract_mismatch")) return "派发条件或验收标准不一致，本轮未派发，需按当前节点重新核对。";
  if (error.includes("review_snapshot_changed")) return "任务状态已变化，本轮判断未执行，需按最新状态重新核对。";
  if (error.includes("structured output timeout")) return "等待模型结果超时，本轮未形成有效决定。";
  if (error.includes("review_source_not_found")) return "未找到这条来源，需重新核对引用。";
  return error;
}

export interface ReviewCard { id: string; kind: "model" | "read" | "result"; call: ToolCall }

function resultText(entry: CompanionReviewEntry): string {
  return [entry.action && `本轮决定：${ACTION[entry.action] ?? entry.action}`, entry.reason, entry.task,
    entry.wake_condition && `继续条件：${entry.wake_condition}`].filter(Boolean).join("\n");
}

/** Audit presentation only. These cards never enter business tool history or create tool receipts. */
export function cardsFromReview(review: CompanionReviewTrace, active: boolean, now: number): ReviewCard[] {
  const cards: ReviewCard[] = [];
  const pendingReads = new Map<string, ReviewCard[]>();
  let model: ReviewCard | undefined;
  const add = (entry: CompanionReviewEntry, kind: ReviewCard["kind"], name: string, input: Record<string, unknown>) => {
    const card: ReviewCard = { id: `${review.review_id}:${entry.seq}`, kind, call: { name, input, status: "running" } };
    cards.push(card);
    return card;
  };
  for (const entry of review.entries) {
    if (entry.kind === "model_progress") {
      if (entry.event === "llm.attempt.start" || !model) {
        model = add(entry, "model", "模型请求", { purpose: PURPOSE[review.purpose] ?? "独立调研与核对" });
      }
      const elapsed = entry.duration_ms != null ? ` · ${(entry.duration_ms / 1000).toFixed(1)} 秒` : "";
      const error = entry.error_summary || entry.error;
      if (entry.event === "llm.attempt.done") {
        model.call.status = "done";
        model.call.output = `模型请求完成${elapsed}`;
      } else if (entry.event === "llm.attempt.error" || entry.event === "llm.attempt.cancelled") {
        model.call.status = "error";
        model.call.output = error ? reviewError(error) : entry.event === "llm.attempt.cancelled" ? "模型请求已中断" : "模型请求失败";
      } else if (entry.event === "fallback.triggered") {
        model.call.output = [model.call.output, "切换请求方式重试"].filter(Boolean).join("\n");
      } else {
        const stage = entry.event === "llm.attempt.start" ? "正在请求模型" : "正在接收模型输出";
        model.call.output = stage + elapsed;
      }
      continue;
    }
    if (entry.kind === "read_request" || entry.kind === "read_result") {
      const key = JSON.stringify([entry.reference, entry.offset ?? 0]);
      let card = entry.kind === "read_result" ? pendingReads.get(key)?.shift() : undefined;
      if (!card) {
        const source = SOURCE[entry.reference?.split(":")[0] ?? ""];
        card = add(entry, "read", "来源读取", { purpose: source ? `读取${source}` : "读取调研资料",
          reference: entry.reference, offset: entry.offset ?? 0 });
      }
      if (entry.kind === "read_request") {
        pendingReads.set(key, [...(pendingReads.get(key) ?? []), card]);
        card.call.output = "正在读取来源…";
      } else {
        card.call.status = entry.error ? "error" : "done";
        card.call.output = [entry.error ? reviewError(entry.error) : `已读取 ${entry.chars ?? 0} 字符`,
          entry.preview, entry.next_offset != null && `还有后续内容，从第 ${entry.next_offset} 字符继续读取。`].filter(Boolean).join("\n\n");
      }
      continue;
    }
    if (entry.kind === "model_result") {
      const card = model ?? add(entry, "result", "分析结论", {});
      card.call.status = "done";
      card.call.output = resultText(entry) || "模型已返回判断结果。";
    } else if (entry.kind === "inspection_deferred" || entry.kind === "inspection_reused") {
      const card = add(entry, "result", entry.kind === "inspection_deferred" ? "保存调研进度" : "接续调研资料", {});
      card.call.status = "done";
      card.call.output = resultText(entry) || "沿用仍有效的已读资料。";
    }
  }
  for (const card of cards) {
    if (card.call.status !== "running") continue;
    if (active && !review.finished_at && review.status === "running") {
      if (card.kind === "model") {
        const progress = review.entries.filter((e) => e.kind === "model_progress");
        const latest = progress[progress.length - 1];
        if (latest) card.call.output += `\n距最近记录 ${Math.max(0, Math.floor(now / 1000 - latest.created_at))} 秒`;
      }
    } else {
      card.call.status = "error";
      card.call.output = review.error ? reviewError(review.error) : "本轮已结束，此项未收到完成回执。";
    }
  }
  const error = review.error ? reviewError(review.error) : "";
  if (error && !cards.some((card) => card.call.status === "error" && card.call.output?.includes(error))) {
    // A successful response can still fail validation; keep that distinct from a transport failure.
    cards.push({ id: `${review.review_id}:validation`, kind: "result", call: {
      name: "核对执行条件", input: {}, output: error, status: "error",
    } });
  }
  return cards;
}
