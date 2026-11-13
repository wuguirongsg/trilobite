import type { TFunction } from "../../i18n";
import type { I18nKey } from "../../i18n/types";
import type { ToolCall } from "../agent/types";
import type { CompanionReviewEntry, CompanionReviewTrace } from "./companionMessagesClient";

/** 映射表只放「值 → key」，文案在语言包里；未知值原样显示。 */
const PURPOSE_KEYS: Record<string, I18nKey> = {
  next_task: "companion.review_cards.purpose.next_task", task_status: "companion.review_cards.purpose.task_status",
  task_review: "companion.review_cards.purpose.task_review",
  dispatch: "companion.review_cards.purpose.dispatch", procedure: "companion.review_cards.purpose.procedure",
  procedure_plan: "companion.review_cards.purpose.procedure_plan", plan: "companion.review_cards.purpose.plan",
  decision: "companion.review_cards.purpose.decision",
  decision_correction: "companion.review_cards.purpose.decision_correction",
  cycle: "companion.review_cards.purpose.cycle",
};
const ACTION_KEYS: Record<string, I18nKey> = {
  inspect: "companion.review_cards.action.inspect", execute: "companion.review_cards.action.execute",
  complete: "companion.review_cards.action.complete", wait: "companion.review_cards.action.wait",
  dispatch: "companion.review_cards.action.dispatch", delegate_a: "companion.review_cards.action.delegate_a",
  defer: "companion.review_cards.action.defer", revise: "companion.review_cards.action.revise",
  replan: "companion.review_cards.action.replan", plan: "companion.review_cards.action.plan",
  stop: "companion.review_cards.action.stop", pause: "companion.review_cards.action.pause",
  resume: "companion.review_cards.action.resume",
};
const SOURCE_KEYS: Record<string, I18nKey> = {
  "a-run": "companion.review_cards.source.a_run", "goal-run": "companion.review_cards.source.goal_run",
  "a-message": "companion.review_cards.source.a_message", message: "companion.review_cards.source.message",
  node: "companion.review_cards.source.node", work: "companion.review_cards.source.work",
  review: "companion.review_cards.source.review", history: "companion.review_cards.source.history",
  "task-state": "companion.review_cards.source.task_state", "user-goal": "companion.review_cards.source.user_goal",
  "main-run": "companion.review_cards.source.main_run",
};
const ERROR_KEYS: Record<string, I18nKey> = {
  review_dispatch_contract_mismatch: "companion.review_cards.error.review_dispatch_contract_mismatch",
  review_snapshot_changed: "companion.review_cards.error.review_snapshot_changed",
  "structured output timeout": "companion.review_cards.error.structured_output_timeout",
  review_source_not_found: "companion.review_cards.error.review_source_not_found",
};

export function reviewError(error: string, t: TFunction): string {
  for (const [needle, key] of Object.entries(ERROR_KEYS)) {
    if (error.includes(needle)) return t(key);
  }
  return error;
}

export interface ReviewCard { id: string; kind: "model" | "read" | "result"; call: ToolCall }

function resultText(entry: CompanionReviewEntry, t: TFunction): string {
  const actionKey = entry.action ? ACTION_KEYS[entry.action] : undefined;
  const actionLabel = actionKey ? t(actionKey) : entry.action;
  return [actionLabel && t("companion.review_cards.result_decision", { action: actionLabel }), entry.reason, entry.task,
    entry.wake_condition && t("companion.review_cards.result_wake", { text: entry.wake_condition })].filter(Boolean).join("\n");
}

/** Audit presentation only. These cards never enter business tool history or create tool receipts. */
export function cardsFromReview(review: CompanionReviewTrace, active: boolean, now: number, t: TFunction): ReviewCard[] {
  const cards: ReviewCard[] = [];
  const pendingReads = new Map<string, ReviewCard[]>();
  let model: ReviewCard | undefined;
  const add = (entry: CompanionReviewEntry, kind: ReviewCard["kind"], name: string, input: Record<string, unknown>) => {
    const card: ReviewCard = { id: `${review.review_id}:${entry.seq}`, kind, call: { name, input, status: "running" } };
    cards.push(card);
    return card;
  };
  const purposeKey = review.purpose ? PURPOSE_KEYS[review.purpose] : undefined;
  for (const entry of review.entries) {
    if (entry.kind === "model_progress") {
      if (entry.event === "llm.attempt.start" || !model) {
        model = add(entry, "model", t("companion.review_cards.card_model"),
          { purpose: purposeKey ? t(purposeKey) : t("companion.review_cards.purpose.fallback") });
      }
      const elapsed = entry.duration_ms != null
        ? t("companion.review_cards.seconds", { seconds: (entry.duration_ms / 1000).toFixed(1) }) : "";
      const error = entry.error_summary || entry.error;
      if (entry.event === "llm.attempt.done") {
        model.call.status = "done";
        model.call.output = t("companion.review_cards.model_done", { elapsed });
      } else if (entry.event === "llm.attempt.error" || entry.event === "llm.attempt.cancelled") {
        model.call.status = "error";
        model.call.output = error ? reviewError(error, t)
          : entry.event === "llm.attempt.cancelled" ? t("companion.review_cards.model_cancelled")
            : t("companion.review_cards.model_failed");
      } else if (entry.event === "fallback.triggered") {
        model.call.output = [model.call.output, t("companion.review_cards.fallback_retry")].filter(Boolean).join("\n");
      } else {
        const stage = entry.event === "llm.attempt.start"
          ? t("companion.review_cards.stage_requesting") : t("companion.review_cards.stage_receiving");
        model.call.output = stage + elapsed;
      }
      continue;
    }
    if (entry.kind === "read_request" || entry.kind === "read_result") {
      const key = JSON.stringify([entry.reference, entry.offset ?? 0]);
      let card = entry.kind === "read_result" ? pendingReads.get(key)?.shift() : undefined;
      if (!card) {
        const sourceKey = entry.reference ? SOURCE_KEYS[entry.reference.split(":")[0] ?? ""] : undefined;
        card = add(entry, "read", t("companion.review_cards.card_read"), {
          purpose: sourceKey ? t("companion.review_cards.read_purpose", { source: t(sourceKey) })
            : t("companion.review_cards.read_purpose_fallback"),
          reference: entry.reference, offset: entry.offset ?? 0 });
      }
      if (entry.kind === "read_request") {
        pendingReads.set(key, [...(pendingReads.get(key) ?? []), card]);
        card.call.output = t("companion.review_cards.read_running");
      } else {
        card.call.status = entry.error ? "error" : "done";
        card.call.output = [entry.error ? reviewError(entry.error, t)
          : t("companion.review_cards.read_chars", { chars: entry.chars ?? 0 }),
          entry.preview, entry.next_offset != null
            && t("companion.review_cards.read_next", { offset: entry.next_offset })].filter(Boolean).join("\n\n");
      }
      continue;
    }
    if (entry.kind === "model_result") {
      const card = model ?? add(entry, "result", t("companion.review_cards.card_result"), {});
      card.call.status = "done";
      card.call.output = resultText(entry, t) || t("companion.review_cards.result_fallback");
    } else if (entry.kind === "inspection_deferred" || entry.kind === "inspection_reused") {
      const card = add(entry, "result", entry.kind === "inspection_deferred"
        ? t("companion.review_cards.defer_title") : t("companion.review_cards.reuse_title"), {});
      card.call.status = "done";
      card.call.output = resultText(entry, t) || t("companion.review_cards.defer_output");
    }
  }
  for (const card of cards) {
    if (card.call.status !== "running") continue;
    if (active && !review.finished_at && review.status === "running") {
      if (card.kind === "model") {
        const progress = review.entries.filter((e) => e.kind === "model_progress");
        const latest = progress[progress.length - 1];
        if (latest) card.call.output += t("companion.review_cards.elapsed_note",
          { seconds: Math.max(0, Math.floor(now / 1000 - latest.created_at)) });
      }
    } else {
      card.call.status = "error";
      card.call.output = review.error ? reviewError(review.error, t) : t("companion.review_cards.unfinished");
    }
  }
  const error = review.error ? reviewError(review.error, t) : "";
  if (error && !cards.some((card) => card.call.status === "error" && card.call.output?.includes(error))) {
    // A successful response can still fail validation; keep that distinct from a transport failure.
    cards.push({ id: `${review.review_id}:validation`, kind: "result", call: {
      name: t("companion.review_cards.validation_card"), input: {}, output: error, status: "error",
    } });
  }
  return cards;
}
