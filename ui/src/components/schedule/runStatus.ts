import type { I18nKey, TFunction } from "../../i18n";

/** 只依赖 status/outcome：跨日程流水（ScheduleRunLog）与单日程 recent_runs 共用。 */
type RunLike = { status: string; outcome?: string | null };

/** 状态 → 文案键。新增状态（partial / success_unverified）缺键时回落到原值。 */
const RUN_STATUS_KEY: Record<string, I18nKey> = {
  success: "schedule.run_status_success",
  late: "schedule.run_status_late",
  failed: "schedule.run_status_failed",
  blocked: "schedule.run_status_blocked",
  skipped_busy: "schedule.run_status_skipped_busy",
  missed: "schedule.run_status_missed",
  partial: "schedule.run_status_partial",
  success_unverified: "schedule.run_status_success_unverified",
};

export function runStatusLabel(run: RunLike, t: TFunction): string {
  if (run.status === "failed" && run.outcome === "interrupted") {
    return t("schedule.run_status_interrupted");
  }
  const key = RUN_STATUS_KEY[run.status];
  return key ? t(key) : run.status;
}

/** 日历格子上的状态点配色：红=失败，琥珀=没做完/没核查，绿=成功。 */
export function runDotClass(run: RunLike): string {
  if (run.status === "failed") return "bg-red-500";
  if (run.status === "blocked") return "bg-red-500";
  if (run.status === "partial" || run.status === "success_unverified") return "bg-amber-500";
  if (run.status === "success" || run.status === "late") return "bg-emerald-500";
  return "bg-outline-variant";
}

export function runBadgeClass(run: RunLike): string {
  if (run.status === "failed" || run.status === "blocked") return "text-error";
  if (run.status === "partial" || run.status === "success_unverified") return "text-amber-600";
  if (run.status === "success") return "text-primary/80";
  return "text-on-surface-variant/55";
}
