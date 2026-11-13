import { useEffect, useState } from "react";
import { ToolCallBlock } from "../agent/ToolCallBlock";
import { useT, type TFunction } from "../../i18n";
import { cardsFromReview } from "./companionReviewCards";
import type { CompanionReviewTrace } from "./companionMessagesClient";
export { reviewError } from "./companionReviewCards";

/** 复核摘要：调用次数与来源读取次数来自审计记录，文案随语言切换。 */
export function reviewSummary(reviews: CompanionReviewTrace[], t: TFunction): string {
  const entries = reviews.flatMap((review) => review.entries);
  const calls = entries.filter((entry) => entry.event === "llm.attempt.start").length;
  const reads = entries.filter((entry) => entry.kind === "read_request").length;
  return t(reviews.some((r) => r.earlier_entries_omitted) ? "companion.review.summary_recent" : "companion.review.summary",
    { calls, reads });
}
export function CompanionReviewProcess({ reviews, active }: { reviews: CompanionReviewTrace[]; active: boolean }) {
  const t = useT();
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!active || !reviews.length) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active, reviews.length]);
  return <>{reviews.map((review) => <section key={review.review_id} aria-label={t("companion.review.section_aria")} className="flex min-w-0 flex-col gap-2">
    {cardsFromReview(review, active, now, t).map((card) => <ToolCallBlock key={card.id} tc={card.call} />)}
    {review.earlier_entries_omitted && <p className="text-xs text-on-surface-variant">{t("companion.review.omitted")}</p>}
  </section>)}</>;
}
