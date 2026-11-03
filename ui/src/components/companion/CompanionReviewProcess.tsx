import { useEffect, useState } from "react";
import { ToolCallBlock } from "../agent/ToolCallBlock";
import { cardsFromReview } from "./companionReviewCards";
import type { CompanionReviewTrace } from "./companionMessagesClient";
export { reviewError } from "./companionReviewCards";

export function reviewSummary(reviews: CompanionReviewTrace[]): string {
  const entries = reviews.flatMap((review) => review.entries);
  const calls = entries.filter((entry) => entry.event === "llm.attempt.start").length;
  const reads = entries.filter((entry) => entry.kind === "read_request").length;
  return `${calls} 次模型请求 · ${reads} 次来源读取${reviews.some((r) => r.earlier_entries_omitted) ? "（最近记录）" : ""}`;
}
export function CompanionReviewProcess({ reviews, active }: { reviews: CompanionReviewTrace[]; active: boolean }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!active || !reviews.length) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active, reviews.length]);
  return <>{reviews.map((review) => <section key={review.review_id} aria-label="独立调研执行记录" className="flex min-w-0 flex-col gap-2">
    {cardsFromReview(review, active, now).map((card) => <ToolCallBlock key={card.id} tc={card.call} />)}
    {review.earlier_entries_omitted && <p className="text-xs text-on-surface-variant">显示最近的执行记录，更早的记录仍保存在调研审计中。</p>}
  </section>)}</>;
}
