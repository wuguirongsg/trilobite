import { createReactBlockSpec } from "@blocknote/react";
import { Loader2, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import type { DatabaseMeta, QueryResult } from "../../types";
import { useInViewport } from "../hooks/useInViewport";
import { api } from "../tauri";
import { withBlockError } from "./BlockErrorBoundary";

export const SQL_QUERY_BLOCK_TYPE = "sqlQuery" as const;
export const SQL_QUERY_FENCE_LANG = "sql-query";
export const SQL_QUERY_SNAPSHOT_ROW_LIMIT = 200;
const CELL_SOFT_LIMIT = 2048;

export interface SqlQuerySnapshot {
  columns: string[];
  rows: string[][];
  rowCount: number;
  truncated: boolean;
  capturedAt: string;
  elapsedMs: number;
}

export interface SqlQueryPayload {
  dbId: string;
  sql: string;
  snapshot: SqlQuerySnapshot | null;
}

function truncateCell(value: unknown): string {
  const text = String(value ?? "");
  if (text.length <= CELL_SOFT_LIMIT) return text;
  return `${text.slice(0, CELL_SOFT_LIMIT)}…`;
}

export function buildSqlQuerySnapshot(result: QueryResult): SqlQuerySnapshot {
  const truncated = result.rows.length > SQL_QUERY_SNAPSHOT_ROW_LIMIT;
  const rows = result.rows
    .slice(0, SQL_QUERY_SNAPSHOT_ROW_LIMIT)
    .map((row) => row.map(truncateCell));
  return {
    columns: result.columns.map((c) => String(c)),
    rows,
    rowCount: result.rowCount,
    truncated: truncated || result.rowCount > rows.length,
    capturedAt: new Date().toISOString(),
    elapsedMs: result.elapsedMs,
  };
}

export function parseSqlQuerySnapshot(raw: string): SqlQuerySnapshot | null {
  if (!raw.trim()) return null;
  try {
    const data = JSON.parse(raw) as Partial<SqlQuerySnapshot>;
    if (!Array.isArray(data.columns) || !Array.isArray(data.rows)) return null;
    return {
      columns: data.columns.map(String),
      rows: data.rows.map((row) =>
        Array.isArray(row) ? row.map(truncateCell) : [],
      ),
      rowCount: Number(data.rowCount) || data.rows.length,
      truncated: Boolean(data.truncated),
      capturedAt: typeof data.capturedAt === "string" ? data.capturedAt : "",
      elapsedMs: Number(data.elapsedMs) || 0,
    };
  } catch {
    return null;
  }
}

export function parseSqlQueryFenceContent(content: string): SqlQueryPayload {
  try {
    const data = JSON.parse(content) as {
      dbId?: unknown;
      sql?: unknown;
      snapshot?: unknown;
    };
    const snapshot =
      data.snapshot && typeof data.snapshot === "object"
        ? parseSqlQuerySnapshot(JSON.stringify(data.snapshot))
        : typeof data.snapshot === "string"
          ? parseSqlQuerySnapshot(data.snapshot)
          : null;
    return {
      dbId: typeof data.dbId === "string" ? data.dbId : "",
      sql: typeof data.sql === "string" ? data.sql : "",
      snapshot,
    };
  } catch {
    return { dbId: "", sql: content.trim(), snapshot: null };
  }
}

export function serializeSqlQueryMarkdown(props: {
  dbId?: string;
  sql?: string;
  snapshot?: string;
}): string {
  const snapshot = parseSqlQuerySnapshot(props.snapshot ?? "");
  const payload: Record<string, unknown> = {
    dbId: props.dbId ?? "",
    sql: props.sql ?? "",
  };
  if (snapshot) payload.snapshot = snapshot;
  return `\`\`\`${SQL_QUERY_FENCE_LANG}\n${JSON.stringify(payload, null, 2)}\n\`\`\``;
}

function escapeMarkdownCell(value: string): string {
  return value.replace(/\|/g, "\\|").replace(/\r?\n/g, " ");
}

export function snapshotToGfmTable(snapshot: SqlQuerySnapshot): string {
  if (snapshot.columns.length === 0) {
    return "_（查询结果为空）_";
  }
  const header = `| ${snapshot.columns.map(escapeMarkdownCell).join(" | ")} |`;
  const sep = `| ${snapshot.columns.map(() => "---").join(" | ")} |`;
  const body = snapshot.rows
    .map((row) => {
      const cells = snapshot.columns.map((_, i) =>
        escapeMarkdownCell(row[i] ?? ""),
      );
      return `| ${cells.join(" | ")} |`;
    })
    .join("\n");
  const note = snapshot.truncated
    ? `\n\n_（共 ${snapshot.rowCount} 行，快照保留前 ${snapshot.rows.length} 行）_`
    : "";
  return `${header}\n${sep}\n${body}${note}`;
}

export function sqlQueryFenceToExportMarkdown(fenceBody: string): string {
  const payload = parseSqlQueryFenceContent(fenceBody);
  if (payload.snapshot && payload.snapshot.columns.length > 0) {
    return snapshotToGfmTable(payload.snapshot);
  }
  if (payload.sql.trim()) {
    return `\`\`\`sql\n${payload.sql.trim()}\n\`\`\``;
  }
  return "_（数据查询块尚无结果）_";
}

function formatCapturedAt(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString();
}

function SqlQueryTable({
  snapshot,
  maxRows = SQL_QUERY_SNAPSHOT_ROW_LIMIT,
}: {
  snapshot: SqlQuerySnapshot;
  maxRows?: number;
}) {
  const rows = snapshot.rows.slice(0, maxRows);
  return (
    <div className="max-h-[420px] overflow-auto">
      <table className="w-full border-collapse text-sm">
        <thead className="sticky top-0 bg-surface-container-low">
          <tr>
            {snapshot.columns.map((col) => (
              <th
                key={col}
                className="border-b border-r border-outline-variant/20 px-3 py-2 text-left text-xs font-medium text-on-surface-variant/70"
              >
                {col}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {snapshot.columns.map((_, j) => (
                <td
                  key={j}
                  className="max-w-[240px] truncate border-b border-r border-outline-variant/15 px-3 py-2 text-on-surface"
                  title={row[j] ?? ""}
                >
                  {row[j] ?? ""}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export const SqlQueryBlock = createReactBlockSpec(
  {
    type: SQL_QUERY_BLOCK_TYPE,
    propSchema: {
      dbId: { default: "" },
      sql: { default: "" },
      snapshot: { default: "" },
    },
    content: "none",
  },
  {
    render: withBlockError(({ block, editor }) => {
      const savedSnapshot = parseSqlQuerySnapshot(block.props.snapshot);
      const isEmpty = !block.props.sql.trim() && !savedSnapshot;
      const [mode, setMode] = useState<"edit" | "preview">(
        isEmpty ? "edit" : "preview",
      );
      const [dbId, setDbId] = useState(block.props.dbId);
      const [sql, setSql] = useState(block.props.sql);
      const [databases, setDatabases] = useState<DatabaseMeta[]>([]);
      const [liveSnapshot, setLiveSnapshot] = useState<SqlQuerySnapshot | null>(
        null,
      );
      const [stale, setStale] = useState(false);
      const [error, setError] = useState<string | null>(null);
      const [running, setRunning] = useState(false);
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const editable = (editor as any).isEditable !== false;
      const { ref: containerRef, inViewport } = useInViewport();
      const autoRefreshedKey = useRef("");

      useEffect(() => {
        let dead = false;
        api
          .listDatabases()
          .then((list) => {
            if (!dead) setDatabases(list);
          })
          .catch(() => {
            if (!dead) setDatabases([]);
          });
        return () => {
          dead = true;
        };
      }, []);

      useEffect(() => {
        setDbId(block.props.dbId);
        setSql(block.props.sql);
      }, [block.props.dbId, block.props.sql]);

      const displaySnapshot = liveSnapshot ?? savedSnapshot;
      const dbLabel =
        databases.find((d) => d.id === (dbId || block.props.dbId))?.name ??
        (block.props.dbId
          ? `${block.props.dbId.slice(0, 8)}…`
          : "未选择数据库");

      const persist = useCallback(
        (next: { dbId: string; sql: string; snapshot?: SqlQuerySnapshot | null }) => {
          const snapshotJson =
            next.snapshot === undefined
              ? block.props.snapshot
              : next.snapshot
                ? JSON.stringify(next.snapshot)
                : "";
          editor.updateBlock(block, {
            props: {
              dbId: next.dbId,
              sql: next.sql,
              snapshot: snapshotJson,
            },
          });
        },
        [block, editor],
      );

      const runQuery = useCallback(
        async (opts?: { silent?: boolean }) => {
          const nextDbId = dbId || block.props.dbId;
          const nextSql = (sql || block.props.sql).trim();
          if (!nextDbId || !nextSql) {
            if (!opts?.silent) {
              setError("请选择数据库并输入 SELECT 语句");
            }
            return false;
          }
          setRunning(true);
          if (!opts?.silent) setError(null);
          try {
            const result = await api.queryRaw(nextDbId, nextSql);
            const snapshot = buildSqlQuerySnapshot(result);
            setLiveSnapshot(snapshot);
            setStale(false);
            setError(null);
            persist({ dbId: nextDbId, sql: nextSql, snapshot });
            return true;
          } catch (e) {
            setStale(Boolean(savedSnapshot || liveSnapshot));
            if (!opts?.silent) {
              setError(String(e));
            }
            return false;
          } finally {
            setRunning(false);
          }
        },
        [
          block.props.dbId,
          block.props.sql,
          dbId,
          liveSnapshot,
          persist,
          savedSnapshot,
          sql,
        ],
      );

      useEffect(() => {
        if (mode !== "preview" || !inViewport) return;
        const key = `${block.props.dbId}\n${block.props.sql}`;
        if (!block.props.dbId || !block.props.sql.trim()) return;
        if (autoRefreshedKey.current === key) return;
        autoRefreshedKey.current = key;
        void runQuery({ silent: true });
      }, [
        block.props.dbId,
        block.props.sql,
        inViewport,
        mode,
        runQuery,
      ]);

      const handleRun = async () => {
        const ok = await runQuery();
        if (ok) setMode("preview");
      };

      if (mode === "edit" && editable) {
        return (
          <div className="my-1 overflow-hidden rounded-lg border border-outline-variant/30 bg-surface-container/40">
            <div className="flex flex-wrap items-center gap-2 border-b border-outline-variant/20 bg-surface-container/60 px-3 py-1.5">
              <span className="select-none font-mono text-[11px] text-on-surface-variant/50">
                sql-query
              </span>
              <span className="rounded border border-outline-variant/25 px-1.5 py-0.5 text-[10px] text-on-surface-variant/60">
                只读 SELECT
              </span>
              <div className="ml-auto flex items-center gap-1.5">
                {displaySnapshot && (
                  <button
                    type="button"
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => setMode("preview")}
                    className="rounded border border-outline-variant/40 px-2 py-0.5 text-[11px] text-on-surface-variant hover:bg-surface-container"
                  >
                    预览
                  </button>
                )}
                <button
                  type="button"
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => void handleRun()}
                  disabled={running}
                  className="rounded bg-primary px-2 py-0.5 text-[11px] font-medium text-on-primary hover:opacity-90 disabled:opacity-50"
                >
                  {running ? (
                    <Loader2 size={12} className="inline animate-spin" />
                  ) : (
                    "运行"
                  )}
                </button>
              </div>
            </div>

            <div className="space-y-2 p-3">
              <label className="block text-[11px] text-on-surface-variant/60">
                数据库
                <select
                  value={dbId}
                  onChange={(e) => setDbId(e.target.value)}
                  className="mt-1 block w-full rounded-md border border-outline-variant/30 bg-surface-container-lowest px-2 py-1.5 text-sm text-on-surface outline-none"
                >
                  <option value="">选择数据库…</option>
                  {databases.map((db) => (
                    <option key={db.id} value={db.id}>
                      {db.name}
                    </option>
                  ))}
                </select>
              </label>

              <textarea
                value={sql}
                onChange={(e) => setSql(e.target.value)}
                onKeyDown={(e) => {
                  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                    e.preventDefault();
                    void handleRun();
                  }
                }}
                spellCheck={false}
                placeholder={'SELECT * FROM "table_name" LIMIT 20;'}
                className="min-h-[120px] w-full resize-y rounded-md border border-outline-variant/25 bg-[#1f2422] p-3 font-mono text-sm text-[#dfe7e3] outline-none"
              />

              {error && (
                <div className="rounded-md border border-error/30 bg-error/5 px-3 py-2 text-xs text-error">
                  {error}
                </div>
              )}

              <div className="text-[10px] text-on-surface-variant/45">
                Cmd/Ctrl+Enter 运行 · 快照最多保存 {SQL_QUERY_SNAPSHOT_ROW_LIMIT}{" "}
                行
              </div>
            </div>
          </div>
        );
      }

      return (
        <div
          ref={containerRef}
          className="my-1 overflow-hidden rounded-lg border border-outline-variant/20"
          onDoubleClick={() => {
            if (editable) {
              setDbId(block.props.dbId);
              setSql(block.props.sql);
              setMode("edit");
            }
          }}
        >
          <div className="flex flex-wrap items-center gap-2 border-b border-outline-variant/20 bg-surface-container/60 px-3 py-1.5">
            <span className="select-none font-mono text-[11px] text-on-surface-variant/50">
              sql-query
            </span>
            <span className="truncate text-[11px] text-on-surface-variant/70">
              {dbLabel}
            </span>
            {stale && (
              <span className="rounded border border-amber-500/40 bg-amber-500/10 px-1.5 py-0.5 text-[10px] text-amber-700 dark:text-amber-300">
                陈旧
              </span>
            )}
            <div className="ml-auto flex items-center gap-1.5">
              {editable && (
                <>
                  <button
                    type="button"
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => void runQuery()}
                    disabled={running}
                    className="inline-flex items-center gap-1 rounded border border-outline-variant/40 px-2 py-0.5 text-[11px] text-on-surface-variant hover:bg-surface-container disabled:opacity-50"
                    title="刷新"
                  >
                    <RefreshCw
                      size={11}
                      className={running ? "animate-spin" : undefined}
                    />
                    刷新
                  </button>
                  <button
                    type="button"
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => {
                      setDbId(block.props.dbId);
                      setSql(block.props.sql);
                      setMode("edit");
                    }}
                    className="rounded border border-outline-variant/40 px-2 py-0.5 text-[11px] text-on-surface-variant hover:bg-surface-container"
                  >
                    编辑
                  </button>
                </>
              )}
            </div>
          </div>

          {!displaySnapshot ? (
            <div className="px-3 py-6 text-center text-sm text-on-surface-variant/45 select-none">
              {running
                ? "查询中…"
                : "尚未运行 — 选择数据库并输入 SELECT 后点击运行"}
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2 border-b border-outline-variant/15 px-3 py-1.5 text-[11px] text-on-surface-variant/60">
                <span>
                  {displaySnapshot.rowCount} 行
                  {displaySnapshot.truncated
                    ? ` · 显示前 ${displaySnapshot.rows.length}`
                    : ""}
                </span>
                {displaySnapshot.capturedAt && (
                  <span>· {formatCapturedAt(displaySnapshot.capturedAt)}</span>
                )}
                {error && !stale && (
                  <span className="text-error">{error}</span>
                )}
              </div>
              <SqlQueryTable snapshot={displaySnapshot} />
              {block.props.sql.trim() && (
                <details className="border-t border-outline-variant/15 px-3 py-2">
                  <summary className="cursor-pointer select-none text-[11px] text-on-surface-variant/50">
                    SQL
                  </summary>
                  <pre className="mt-1 overflow-x-auto whitespace-pre-wrap font-mono text-[11px] text-on-surface-variant/70">
                    {block.props.sql}
                  </pre>
                </details>
              )}
            </>
          )}
        </div>
      );
    }, "sqlQuery", (p) => p.block.props.sql),
  },
)();
