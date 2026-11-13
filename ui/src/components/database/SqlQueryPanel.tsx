import { Loader2 } from "lucide-react";
import { useState } from "react";
import { useT } from "../../i18n";
import { api } from "../../lib/tauri";
import type { QueryResult } from "../../types";

export function SqlQueryPanel({ dbId }: { dbId: string }) {
  const t = useT();
  const [sql, setSql] = useState(`SELECT * FROM "" LIMIT 10;`);
  const [result, setResult] = useState<QueryResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);

  async function execute() {
    if (!sql.trim()) return;
    setRunning(true);
    setError(null);
    setResult(null);
    try {
      const r = await api.queryRaw(dbId, sql);
      setResult(r);
    } catch (e) {
      setError(String(e));
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="min-h-0 flex-1 overflow-auto p-5">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div className="flex gap-2">
          <span className="rounded-lg border border-outline-variant/25 px-3 py-2 text-sm font-medium text-on-surface-variant">{t("database.sql_readonly")}</span>
          <span className="rounded-lg border border-outline-variant/25 px-3 py-2 text-sm font-medium text-on-surface-variant">{t("database.sql_limit")}</span>
        </div>
        <button type="button" onClick={execute} disabled={running} className="h-10 rounded-lg bg-primary px-4 text-sm font-medium text-on-primary hover:opacity-90 disabled:opacity-50">
          {running ? <Loader2 size={14} className="inline animate-spin mr-1" /> : null}{t("database.sql_run")}
        </button>
      </div>

      <div className="overflow-hidden rounded-xl border border-outline-variant/20 bg-[#1f2422] font-mono text-sm">
        <div className="flex h-10 items-center justify-between border-b border-white/10 bg-[#242b28] px-4 text-xs text-[#9ca9a3]">
          <span>{t("database.sql_editor")}</span>
          <span>{t("database.sql_shortcut")}</span>
        </div>
        <textarea
          value={sql}
          onChange={(e) => setSql(e.target.value)}
          onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); execute(); } }}
          className="w-full min-h-[180px] resize-y bg-transparent p-4 text-[#dfe7e3] font-mono text-sm outline-none"
          placeholder="SELECT * FROM table_name LIMIT 10;"
          spellCheck={false}
        />
      </div>

      {error && (
        <div className="mt-4 rounded-lg border border-error/30 bg-error/5 px-4 py-3 text-sm text-error">{error}</div>
      )}

      {result && (
        <>
          <div className="mt-4 rounded-lg border border-outline-variant/20 bg-surface-container-lowest px-3 py-2 text-sm text-on-surface-variant/65">
            {t("database.sql_result", { rows: result.rowCount, ms: result.elapsedMs })}
          </div>
          <div className="mt-4 overflow-hidden rounded-xl border border-outline-variant/20">
            <table className="w-full border-collapse text-sm">
              <thead className="bg-surface-container-low">
                <tr>
                  {result.columns.map((head: string) => (
                    <th key={head} className="border-r border-outline-variant/20 px-3 py-3 text-left text-xs text-on-surface-variant/70">{head}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {result.rows.map((row: unknown[], i: number) => (
                  <tr key={i}>
                    {row.map((cell: unknown, j: number) => (
                      <td key={j} className="border-t border-r border-outline-variant/20 px-3 py-4 text-on-surface">{String(cell ?? "")}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
