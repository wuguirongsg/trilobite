import { Database, Plus, Trash2, Check } from "lucide-react";
import { useT } from "../../i18n";
import type { DatabaseMeta } from "../../types";
import { cx, formatCount } from "./shared";

function StatCard({ label, value, small = false }: { label: string; value: string | number; small?: boolean }) {
  return (
    <div className="rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-4">
      <div className="text-xs text-on-surface-variant/55">{label}</div>
      <div className={cx("mt-2 font-semibold text-on-surface", small ? "text-lg" : "text-2xl")}>{value}</div>
    </div>
  );
}

export function DatabaseOverview({
  databases,
  onCreateRequest,
  onDelete,
  onOpen,
}: {
  databases: DatabaseMeta[];
  onCreateRequest: () => void;
  onDelete: (db: DatabaseMeta) => void;
  onOpen: (db: DatabaseMeta) => void;
}) {
  const t = useT();
  const totalTables = databases.reduce((s, d) => s + d.tables.length, 0);
  const totalRows = databases.reduce((s, d) => s + d.tables.reduce((i, tb) => i + tb.rowCount, 0), 0);

  return (
    <div className="h-full bg-background overflow-y-auto">
      <div className="mx-auto max-w-7xl px-8 py-8">
        <div className="flex items-start justify-between gap-6">
          <div>
            <div className="flex items-center gap-2 text-primary">
              <Database size={18} />
              <span className="text-xs font-bold uppercase tracking-widest">Databases</span>
            </div>
            <h1 className="mt-3 text-3xl font-semibold tracking-tight text-on-surface">{t("database.overview_title")}</h1>
            <p className="mt-2 max-w-3xl text-sm leading-relaxed text-on-surface-variant/65">
              {t("database.overview_subtitle")}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button type="button" onClick={onCreateRequest} className="h-10 rounded-lg bg-primary px-4 text-sm font-medium text-on-primary hover:opacity-90">
              <Plus size={15} className="inline mr-2" />{t("database.new_db")}
            </button>
          </div>
        </div>

        <div className="mt-8 grid grid-cols-2 gap-3 lg:grid-cols-4">
          <StatCard label={t("database.stat_databases")} value={databases.length} />
          <StatCard label={t("database.stat_tables")} value={totalTables} />
          <StatCard label={t("database.stat_rows")} value={totalRows.toLocaleString()} />
          <StatCard label={t("database.stat_git")} value={t("database.git_excluded")} small />
        </div>

        {databases.length === 0 ? (
          <div className="mt-12 text-center py-16 rounded-xl border border-dashed border-outline-variant/35">
            <Database size={40} className="mx-auto text-on-surface-variant/25 mb-4" />
            <div className="text-sm font-medium text-on-surface-variant/50 mb-2">{t("database.empty_title")}</div>
            <div className="text-xs text-on-surface-variant/35 mb-4">{t("database.empty_hint")}</div>
            <button type="button" onClick={onCreateRequest} className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-on-primary hover:opacity-90">
              <Plus size={15} />{t("database.new_db")}
            </button>
          </div>
        ) : (
          <div className="mt-6 grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
            {databases.map((db) => (
              <div key={db.id} className="group relative pt-4">
                <div className="pointer-events-none absolute left-5 top-0 z-10 flex h-12 w-12 items-center justify-center rounded-xl border border-primary/20 bg-surface-container-lowest text-primary shadow-[0_8px_16px_rgba(26,28,27,0.13)] ring-4 ring-background">
                  <Database size={25} strokeWidth={1.7} />
                </div>
                <div
                  role="button"
                  tabIndex={0}
                  onClick={() => onOpen(db)}
                  onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") onOpen(db); }}
                  className="w-full cursor-pointer rounded-xl border border-outline-variant/20 bg-surface-container-lowest px-4 pb-4 pt-8 text-left transition-all hover:border-primary/35 hover:shadow-[0_12px_32px_rgba(26,28,27,0.06)]"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 text-lg font-semibold text-on-surface">
                        <span className="truncate">{db.name}</span>
                      </div>
                      <p className="mt-2 min-h-[40px] text-sm leading-relaxed text-on-surface-variant/65">
                        {db.description || t("database.no_description")}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={(e) => { e.stopPropagation(); onDelete(db); }}
                      className="opacity-0 group-hover:opacity-100 text-on-surface-variant/35 hover:text-error transition-opacity"
                      title={t("database.delete_db")}
                    >
                      <Trash2 size={15} />
                    </button>
                  </div>
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {db.tables.slice(0, 4).map((table) => (
                      <span key={table.name} className="rounded-full bg-surface-container px-2 py-1 text-xs text-on-surface-variant/70">{table.name}</span>
                    ))}
                    {db.tables.length > 4 && (
                      <span className="rounded-full bg-surface-container px-2 py-1 text-xs text-on-surface-variant/45">+{db.tables.length - 4}</span>
                    )}
                  </div>
                  <div className="mt-4 flex items-center justify-between border-t border-outline-variant/20 pt-3 text-xs text-on-surface-variant/50">
                    <span>{formatCount(db, t)}</span>
                    <span>{db.updatedAt ? new Date(db.updatedAt).toLocaleDateString() : ""}</span>
                  </div>
                  {db.template && (
                    <div className="mt-2 inline-flex items-center gap-1 rounded-full bg-primary/10 px-2 py-1 text-xs font-medium text-primary">
                      <Check size={12} />{t("database.template_badge")}
                    </div>
                  )}
                </div>
              </div>
            ))}
            <button type="button" onClick={onCreateRequest} className="rounded-xl border border-dashed border-outline-variant/35 bg-surface-container-lowest p-5 flex min-h-[145px] items-center justify-center text-center hover:border-primary/35 transition-colors">
              <div>
                <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-full bg-primary/10 text-primary"><Plus size={20} /></div>
                <div className="mt-3 text-sm font-semibold text-on-surface">{t("database.new_db")}</div>
                <div className="mt-1 text-xs text-on-surface-variant/55">{t("database.new_db_hint")}</div>
              </div>
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
