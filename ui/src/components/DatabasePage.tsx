import { ChevronLeft, Database, Loader2, Plus, Table2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../lib/tauri";
import type { ColumnDef, DatabaseMeta, TableMeta, ModifyColumnDef } from "../types";
import { CreateDatabaseModal } from "./database/CreateDatabaseModal";
import { CreateTableModal } from "./database/CreateTableModal";
import { DatabaseOverview } from "./database/DatabaseOverview";
import { ImportPreview } from "./database/ImportPreview";
import { SqlQueryPanel } from "./database/SqlQueryPanel";
import { TableEditor } from "./database/TableEditor";
import { EditTableModal } from "./database/EditTableModal";
import { DeleteDatabaseModal } from "./database/DeleteDatabaseModal";
import { cx, secondaryButton } from "./database/shared";

type DatabaseMode = "table" | "import" | "sql";

export default function DatabasePage() {
  const [databases, setDatabases] = useState<DatabaseMeta[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedDbId, setSelectedDbId] = useState<string | null>(null);
  const [selectedTableId, setSelectedTableId] = useState<string | null>(null);
  const [mode, setMode] = useState<DatabaseMode>("table");
  const [createTableOpen, setCreateTableOpen] = useState(false);
  const [createDbOpen, setCreateDbOpen] = useState(false);
  const [deleteDbTarget, setDeleteDbTarget] = useState<DatabaseMeta | null>(null);
  const [selectedRows, setSelectedRows] = useState<Set<string>>(new Set());
  const [tableCtxMenu, setTableCtxMenu] = useState<{
    x: number;
    y: number;
    tableName: string;
  } | null>(null);
  const [editTableTarget, setEditTableTarget] = useState<TableMeta | null>(null);
  const [deleteTableTarget, setDeleteTableTarget] = useState<string | null>(null);

  useEffect(() => {
    if (!tableCtxMenu) return;
    const closeMenu = () => setTableCtxMenu(null);
    document.addEventListener("click", closeMenu);
    return () => document.removeEventListener("click", closeMenu);
  }, [tableCtxMenu]);

  const loadDatabases = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const dbs = await api.listDatabases();
      setDatabases(dbs);
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { loadDatabases(); }, [loadDatabases]);

  const selectedDb = useMemo(() => databases.find((db) => db.id === selectedDbId) ?? null, [databases, selectedDbId]);
  const selectedTable: TableMeta | null = useMemo(() => {
    if (!selectedDb) return null;
    return selectedDb.tables.find((t) => t.name === selectedTableId) ?? selectedDb.tables[0] ?? null;
  }, [selectedDb, selectedTableId]);

  function openDatabase(db: DatabaseMeta) {
    setSelectedDbId(db.id);
    setSelectedTableId(db.tables[0]?.name ?? null);
    setMode("table");
    setSelectedRows(new Set());
  }

  async function handleCreateDatabase(name: string, description?: string) {
    if (!name.trim()) return;
    try {
      const db = await api.createDatabase(name.trim(), description?.trim());
      setDatabases((prev) => [...prev, db]);
      setCreateDbOpen(false);
      openDatabase(db);
    } catch (e) { alert(`创建失败: ${e}`); }
  }

  async function handleDeleteDatabase(dbId: string) {
    try {
      await api.deleteDatabase(dbId);
      if (selectedDbId === dbId) { setSelectedDbId(null); setSelectedTableId(null); }
      setDatabases((prev) => prev.filter((d) => d.id !== dbId));
    } catch (e) { alert(`删除失败: ${e}`); }
  }

  async function handleCreateTable(dbId: string, tableName: string, columns: ColumnDef[]) {
    try {
      const meta = await api.createTable(dbId, tableName, undefined, columns);
      await loadDatabases();
      setSelectedTableId(meta.name);
      setMode("table");
      setCreateTableOpen(false);
    } catch (e) { alert(`创建表失败: ${e}`); }
  }

  async function handleDropTable(dbId: string, tableName: string) {
    try {
      await api.dropTable(dbId, tableName);
      await loadDatabases();
      if (selectedTableId === tableName) {
        const db = databases.find((d) => d.id === dbId);
        setSelectedTableId(db?.tables[0]?.name ?? null);
      }
    } catch (e) { alert(`删除表失败: ${e}`); }
  }

  async function handleModifyTableSchema(newTableName: string, columns: ModifyColumnDef[]) {
    if (!selectedDbId || !selectedTable) return;
    try {
      await api.modifyTableSchema(selectedDbId, selectedTable.name, newTableName, columns);
      await loadDatabases();
      setSelectedTableId(newTableName);
      setMode("table");
    } catch (e) {
      alert(`修改表结构失败: ${e}`);
    }
  }

  async function handleAddRow() {
    if (!selectedDbId || !selectedTable) return;
    const row: Record<string, unknown> = {};
    for (const col of selectedTable.columns) row[col.name] = "";
    try {
      await api.insertRows(selectedDbId, selectedTable.name, [row]);
      await loadDatabases();
    } catch (e) { alert(`添加行失败: ${e}`); }
  }

  async function handleDeleteSelectedRows() {
    if (!selectedDbId || !selectedTable || selectedRows.size === 0) return;
    if (!confirm(`确定删除选中的 ${selectedRows.size} 行？`)) return;
    try {
      await api.deleteRows(selectedDbId, selectedTable.name, [...selectedRows]);
      setSelectedRows(new Set());
      await loadDatabases();
    } catch (e) { alert(`删除失败: ${e}`); }
  }

  async function handleUpdateCell(rowId: string, col: string, value: unknown) {
    if (!selectedDbId || !selectedTable) return;
    try { await api.updateRow(selectedDbId, selectedTable.name, rowId, { [col]: value }); } catch (e) { console.error("更新单元格失败:", e); }
  }

  if (loading) {
    return (
      <div className="h-full bg-background flex items-center justify-center">
        <div className="text-center text-on-surface-variant/60">
          <Loader2 size={32} className="mx-auto mb-3 animate-spin" />
          <div className="text-sm">加载数据库中...</div>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="h-full bg-background flex items-center justify-center">
        <div className="text-center text-on-surface-variant/60">
          <div className="text-sm text-error">加载失败: {error}</div>
          <button type="button" onClick={loadDatabases} className="mt-3 text-primary text-sm underline">重试</button>
        </div>
      </div>
    );
  }

  if (!selectedDb) {
    return (
      <>
        <DatabaseOverview databases={databases} onCreateRequest={() => setCreateDbOpen(true)} onDelete={(db) => setDeleteDbTarget(db)} onOpen={openDatabase} />
        {createDbOpen && <CreateDatabaseModal onClose={() => setCreateDbOpen(false)} onCreate={handleCreateDatabase} />}
        {deleteDbTarget && (
          <DeleteDatabaseModal
            db={deleteDbTarget}
            onClose={() => setDeleteDbTarget(null)}
            onConfirm={() => handleDeleteDatabase(deleteDbTarget.id)}
          />
        )}
      </>
    );
  }

  return (
    <div className="w-full bg-background flex flex-col">
      <div className="flex-1 px-6 py-5">
        <div className="rounded-xl border border-outline-variant/20 bg-surface-container-lowest flex">
          {/* Sidebar */}
          <aside className="w-[250px] shrink-0 border-r border-outline-variant/20 bg-surface-container-low px-3 py-4 flex flex-col">
            <button type="button" onClick={() => { setSelectedDbId(null); setSelectedTableId(null); }} className="mb-4 flex items-center gap-2 rounded-lg px-2 py-2 text-xs font-medium text-on-surface-variant/65 hover:bg-surface-container hover:text-on-surface">
              <ChevronLeft size={14} />返回数据库总览
            </button>
            <div className="px-2 pb-3">
              <div className="text-xs font-bold uppercase tracking-widest text-on-surface-variant/55">Database</div>
              <div className="mt-2 flex items-center gap-2 text-sm font-semibold text-on-surface">
                <Database size={15} className="text-primary" /><span className="truncate">{selectedDb.name}</span>
              </div>
              <div className="mt-1 text-xs text-on-surface-variant/55">{selectedDb.template ? "模板数据，可删除" : "用户数据库"}</div>
            </div>
            <div className="mt-2 flex items-center justify-between px-2">
              <span className="text-xs font-bold uppercase tracking-widest text-on-surface-variant/55">Tables</span>
              <button type="button" onClick={() => setCreateTableOpen(true)} className="rounded-md p-1 text-on-surface-variant/60 hover:bg-surface-container hover:text-primary" title="新建表"><Plus size={14} /></button>
            </div>
            <div className="mt-2 space-y-1">
              {selectedDb.tables.map((t) => (
                <button
                  key={t.name}
                  type="button"
                  onClick={() => { setSelectedTableId(t.name); setMode("table"); setSelectedRows(new Set()); }}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    setTableCtxMenu({ x: e.clientX, y: e.clientY, tableName: t.name });
                  }}
                  className={cx("w-full flex items-center gap-2 rounded-lg px-2 py-2 text-left text-sm transition-colors", selectedTable?.name === t.name ? "bg-primary/10 text-primary font-semibold" : "text-on-surface-variant/75 hover:bg-surface-container hover:text-on-surface")}
                >
                  <Table2 size={14} /><span className="truncate">{t.name}</span><span className="ml-auto text-[11px] text-on-surface-variant/40">{t.rowCount}</span>
                </button>
              ))}
            </div>
            <div className="mt-auto rounded-lg border border-outline-variant/20 bg-surface-container-lowest p-3 text-xs leading-relaxed text-on-surface-variant/60">
              Git 策略：默认排除。是否纳入版本管理在 Settings → Git & 同步中统一配置。
            </div>
          </aside>

          {/* Main area */}
          <main className="min-w-0 flex-1 flex flex-col">
            {!selectedTable ? (
              <div className="flex-1 flex items-center justify-center">
                <div className="text-center">
                  <Table2 size={40} className="mx-auto text-on-surface-variant/25 mb-4" />
                  <div className="text-sm font-medium text-on-surface-variant/50 mb-2">此数据库还没有表</div>
                  <div className="text-xs text-on-surface-variant/35 mb-4">创建第一个数据表来开始管理结构化数据</div>
                  <button type="button" onClick={() => setCreateTableOpen(true)} className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-on-primary hover:opacity-90">
                    <Plus size={15} />新建数据表
                  </button>
                </div>
              </div>
            ) : (
              <>
            <div className="border-b border-outline-variant/20 px-6 py-5 flex items-start justify-between gap-4">
              <div className="min-w-0">
                <div className="text-xs text-on-surface-variant/55">数据库 / {selectedDb.name}</div>
                <div className="mt-1 flex items-center gap-3">
                  <h1 className="text-2xl font-semibold tracking-tight text-on-surface">
                    {mode === "sql" ? "SQL 查询" : mode === "import" ? "导入 CSV" : selectedTable.name}
                  </h1>
                  {mode === "table" && <span className="rounded-full bg-surface-container px-2 py-1 text-xs text-on-surface-variant/65">{selectedTable.columns.length} 列 · {selectedTable.rowCount} 行</span>}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <button type="button" onClick={() => setMode("sql")} className={secondaryButton(mode === "sql")}>SQL 查询</button>
                <button type="button" onClick={() => setMode("table")} className={secondaryButton(mode === "table")}>表格</button>
                <button type="button" onClick={handleAddRow} className="h-10 rounded-lg bg-primary px-4 text-sm font-medium text-on-primary hover:opacity-90"><span className="inline-flex items-center gap-2"><Plus size={15} />添加行</span></button>
              </div>
            </div>

            {mode === "table" && <TableEditor key={selectedTable.name} dbId={selectedDb.id} table={selectedTable} selectedRows={selectedRows} setSelectedRows={setSelectedRows} onImport={() => setMode("import")} onDeleteRows={handleDeleteSelectedRows} onUpdateCell={handleUpdateCell} />}
            {mode === "import" && (
              <ImportPreview
                dbId={selectedDb.id}
                table={selectedTable}
                onSuccess={async (newTab) => {
                  await loadDatabases();
                  if (newTab) {
                    setSelectedTableId(newTab);
                  }
                  setMode("table");
                }}
                onCancel={() => setMode("table")}
              />
            )}
            {mode === "sql" && <SqlQueryPanel dbId={selectedDb.id} />}
              </>
            )}
          </main>
        </div>
      </div>
      {createTableOpen && <CreateTableModal dbId={selectedDb.id} dbName={selectedDb.name} onClose={() => setCreateTableOpen(false)} onCreate={handleCreateTable} />}
      {createDbOpen && <CreateDatabaseModal onClose={() => setCreateDbOpen(false)} onCreate={handleCreateDatabase} />}

      {tableCtxMenu && (
        <div
          className="fixed z-50 min-w-[120px] rounded-lg border border-outline-variant bg-surface-container-lowest py-1 shadow-lg"
          style={{ left: tableCtxMenu.x, top: tableCtxMenu.y }}
          onClick={(e) => e.stopPropagation()}
        >
          <button
            type="button"
            onClick={() => {
              const tbl = selectedDb.tables.find((t) => t.name === tableCtxMenu.tableName);
              if (tbl) setEditTableTarget(tbl);
              setTableCtxMenu(null);
            }}
            className="w-full px-3 py-1.5 text-left text-xs text-on-surface hover:bg-surface-container transition-colors"
          >
            编辑表结构
          </button>
          <button
            type="button"
            onClick={() => {
              setDeleteTableTarget(tableCtxMenu.tableName);
              setTableCtxMenu(null);
            }}
            className="w-full px-3 py-1.5 text-left text-xs text-error hover:bg-error/10 transition-colors"
          >
            删除表
          </button>
        </div>
      )}

      {editTableTarget && (
        <EditTableModal
          table={editTableTarget}
          onClose={() => setEditTableTarget(null)}
          onSave={handleModifyTableSchema}
        />
      )}

      {deleteTableTarget && (
        <DeleteTableModal
          tableName={deleteTableTarget}
          onClose={() => setDeleteTableTarget(null)}
          onConfirm={() => handleDropTable(selectedDb.id, deleteTableTarget)}
        />
      )}
    </div>
  );
}

function DeleteTableModal({
  tableName,
  onClose,
  onConfirm,
}: {
  tableName: string;
  onClose: () => void;
  onConfirm: () => void;
}) {
  const [code] = useState(() => Math.floor(100 + Math.random() * 900).toString());
  const [inputVal, setInputVal] = useState("");

  return (
    <div className="fixed inset-0 z-[300] flex items-center justify-center bg-black/20 p-6" onClick={onClose}>
      <div className="w-full max-w-md overflow-hidden rounded-xl border border-outline-variant bg-surface p-6 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <h3 className="text-lg font-semibold text-on-surface mb-2">警告：删除数据表</h3>
        
        <p className="text-sm text-error font-semibold mb-4 leading-relaxed">
          ⚠️ 此操作不可逆！删除表「{tableName}」将永久丢失该表中的所有数据及结构，且无法恢复。
        </p>

        <p className="text-xs text-on-surface-variant/85 mb-2">
          请输入验证码 <span className="font-bold text-primary select-none bg-primary/10 px-2 py-0.5 rounded">{code}</span> 以确认删除：
        </p>

        <input
          autoFocus
          value={inputVal}
          onChange={(e) => setInputVal(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && inputVal === code) {
              onConfirm();
              onClose();
            }
          }}
          placeholder="输入3位验证码确认"
          className="h-10 w-full rounded-lg border border-outline bg-surface px-3 text-sm text-on-surface outline-none focus:border-primary"
        />

        <div className="mt-6 flex justify-end gap-2 text-xs font-semibold">
          <button type="button" onClick={onClose} className="rounded-lg px-3 py-2 text-on-surface-variant hover:bg-surface-container">
            取消
          </button>
          <button
            type="button"
            disabled={inputVal !== code}
            onClick={() => {
              onConfirm();
              onClose();
            }}
            className="rounded-lg bg-error px-4 py-2 text-on-error hover:opacity-90 disabled:opacity-40"
          >
            确认删除
          </button>
        </div>
      </div>
    </div>
  );
}
