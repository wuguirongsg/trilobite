import type { TFunction } from "../../i18n";
import type { DatabaseMeta } from "../../types";

export function cx(...classes: Array<string | false | null | undefined>) {
  return classes.filter(Boolean).join(" ");
}

export function statusClass(value: unknown) {
  const s = String(value ?? "");
  if (["已清洗", "已完成", "已读", "达成"].includes(s)) return "bg-primary/10 text-primary";
  if (["待复核", "进行中", "在读", "延期"].includes(s)) return "bg-amber-500/12 text-amber-700 dark:text-amber-300";
  if (["新导入", "待开始", "待读", "待定"].includes(s)) return "bg-sky-500/12 text-sky-700 dark:text-sky-300";
  return "bg-surface-container text-on-surface-variant";
}

export function formatCount(db: DatabaseMeta, t: TFunction) {
  const rows = db.tables.reduce((sum, tb) => sum + tb.rowCount, 0);
  return t("database.count_summary", { tables: db.tables.length, rows: rows.toLocaleString() });
}

export function secondaryButton(active = false) {
  return cx(
    "h-10 rounded-lg border px-3 text-sm font-medium transition-colors",
    active
      ? "border-primary/35 bg-primary/10 text-primary"
      : "border-outline-variant/30 text-on-surface-variant hover:bg-surface-container hover:text-on-surface",
  );
}
