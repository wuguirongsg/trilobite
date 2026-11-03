import { useEffect, useState } from "react";
import type { CompanionReviewEntry, CompanionReviewTrace } from "./companionMessagesClient";

const PURPOSE: Record<string, string> = {
  next_task: "核对下一步工作", task_review: "验收 A 的结果", dispatch: "核对派发任务",
  procedure: "检查工作方法", plan: "检查执行计划", cycle: "评估本轮结果",
};
const ACTION: Record<string, string> = {
  inspect: "继续读取资料", execute: "进入执行", complete: "验收完成", wait: "等待新证据",
  dispatch: "派发任务", delegate_a: "交给 A 执行", defer: "稍后核对", revise: "调整计划", stop: "结束本轮",
};
export function reviewError(error: string): string {
  if (error.includes("review_dispatch_contract_mismatch")) return "派发条件或验收标准不一致，本轮未派发，需按当前节点重新核对。";
  if (error.includes("review_snapshot_changed")) return "任务状态已变化，本轮判断未执行，需按最新状态重新核对。";
  if (error.includes("structured output timeout")) return "等待模型结果超时，本轮未形成有效决定。";
  if (error.includes("review_source_not_found")) return "未找到这条来源，需重新核对引用。";
  return error;
}
export function reviewSummary(reviews: CompanionReviewTrace[]): string {
  const entries = reviews.flatMap((review) => review.entries);
  const calls = entries.filter((entry) => entry.event === "llm.attempt.start").length;
  const reads = entries.filter((entry) => entry.kind === "read_request").length;
  return `${calls} 次模型请求 · ${reads} 次来源读取${reviews.some((r) => r.earlier_entries_omitted) ? "（最近记录）" : ""}`;
}
function entryLabel(entry: CompanionReviewEntry): string {
  if (entry.kind === "read_request") {
    const kind = entry.reference?.split(":")[0] ?? "";
    const source: Record<string, string> = { "a-run": "A 的工具结果", "goal-run": "B 的工具结果",
      "a-message": "A 的消息", message: "会话消息", node: "任务节点", work: "工作账本",
      review: "此前调研资料", history: "历史消息", "task-state": "A 的任务状态", "user-goal": "用户目标", "main-run": "主智能体记录" };
    return `读取来源${source[kind] ? ` · ${source[kind]}` : ""}`;
  }
  if (entry.kind === "read_result") return entry.error ? "读取失败" : `已读取 ${entry.chars ?? 0} 字符${entry.next_offset != null ? "，还有后续内容" : ""}`;
  if (entry.kind === "model_result") return `本轮决定：${ACTION[entry.action ?? ""] ?? entry.action ?? "已返回"}`;
  if (entry.kind === "inspection_deferred") return "保存调研进度，稍后继续";
  if (entry.kind === "inspection_reused") return "沿用仍有效的已读资料";
  const names: Record<string, string> = {
    "llm.attempt.start": "请求模型", "llm.first_activity": "收到模型响应",
    "llm.stream.progress": "正在接收模型输出", "llm.attempt.done": "模型请求完成",
    "llm.attempt.error": "模型请求失败", "llm.attempt.cancelled": "模型请求已中断",
    "fallback.triggered": "切换请求方式重试",
  };
  return names[entry.event ?? ""] ?? "更新执行状态";
}
function clockLabel(value: number) {
  return new Date(value * 1000).toLocaleTimeString("zh-CN", { hour12: false });
}
export function CompanionReviewProcess({ reviews, active }: { reviews: CompanionReviewTrace[]; active: boolean }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!active || !reviews.length) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active, reviews.length]);
  return <>{reviews.map((review) => {
    const latest = review.entries[review.entries.length - 1];
    const waiting = active && !review.finished_at && latest;
    return <section key={review.review_id} className="companion-review" aria-label="独立调研执行记录">
      <div className="companion-review__heading"><strong>{PURPOSE[review.purpose] ?? "独立调研与核对"}</strong>
        <span>{review.status === "failed" ? "判断未生效" : review.finished_at ? "已结束" : active ? "进行中" : "已中断"}</span></div>
      {waiting && <p className="companion-review__activity" role="status">{entryLabel(latest)} · 距最近记录 {Math.max(0, Math.floor(now / 1000 - latest.created_at))} 秒</p>}
      {review.earlier_entries_omitted && <p>显示最近的执行记录，更早的记录仍保存在调研审计中。</p>}
      <ol className="companion-review__entries">{review.entries.map((entry) => <li key={entry.seq}>
        <time dateTime={new Date(entry.created_at * 1000).toISOString()}>{clockLabel(entry.created_at)}</time>
        <div><strong>{entryLabel(entry)}</strong>
          {entry.duration_ms != null && <span> · {(entry.duration_ms / 1000).toFixed(1)} 秒</span>}
          {entry.reference && <code>{entry.reference}{entry.offset != null ? ` · 从第 ${entry.offset} 字符` : ""}</code>}
          {entry.reason && <p>{entry.reason}</p>}
          {entry.task && <p>{entry.task}</p>}
          {entry.wake_condition && <p>继续条件：{entry.wake_condition}</p>}
          {(entry.error || entry.error_summary) && <p className="companion-review__failure">{reviewError(entry.error || entry.error_summary || "")}</p>}
          {entry.preview && <details><summary>查看读取内容片段</summary><pre>{entry.preview}</pre></details>}
        </div>
      </li>)}</ol>
      {review.error && <p className="companion-review__failure">{reviewError(review.error)}</p>}
    </section>;
  })}</>;
}
