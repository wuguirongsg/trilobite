import { open } from "@tauri-apps/plugin-dialog";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { Loader2, UploadCloud } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { TableMeta } from "../../types";
import { api } from "../../lib/tauri";
import { cx, secondaryButton } from "./shared";

export function ImportPreview({
  dbId,
  table,
  onSuccess,
  onCancel,
}: {
  dbId: string;
  table: TableMeta;
  onSuccess: (newTableName?: string) => void;
  onCancel: () => void;
}) {
  const [mode, setMode] = useState<"append" | "new">("append");
  const [newTableName, setNewTableName] = useState(table.name + "_import");
  const [isDragOver, setIsDragOver] = useState(false);
  const [importing, setImporting] = useState(false);

  // Use refs to prevent concurrent import calls and state closure issues in events
  const isImportingRef = useRef(false);
  const stateRef = useRef({ mode, newTableName });

  useEffect(() => {
    stateRef.current = { mode, newTableName };
  }, [mode, newTableName]);

  async function doImport(filePath: string) {
    if (isImportingRef.current) return;
    const currentMode = stateRef.current.mode;
    const currentTableName = stateRef.current.newTableName;

    const isNew = currentMode === "new";
    const targetName = isNew ? currentTableName.trim() : table.name;
    if (isNew && !targetName) {
      alert("请输入新表名");
      return;
    }

    isImportingRef.current = true;
    setImporting(true);
    try {
      const result = await api.importCsv(dbId, targetName, filePath, isNew);
      alert(`导入成功！共导入了 ${result.rowsImported} 行数据。`);
      onSuccess(isNew ? targetName : undefined);
    } catch (e) {
      alert(`导入失败: ${e}`);
    } finally {
      isImportingRef.current = false;
      setImporting(false);
    }
  }

  async function handleSelectFile() {
    if (isImportingRef.current) return;
    try {
      const selected = await open({
        multiple: false,
        filters: [
          {
            name: "CSV",
            extensions: ["csv"],
          },
        ],
      });
      if (selected && typeof selected === "string") {
        await doImport(selected);
      }
    } catch (e) {
      alert(`选择文件失败: ${e}`);
    }
  }

  // Register native drag-and-drop listener exactly once on mount
  useEffect(() => {
    let unlistenFn: (() => void) | null = null;
    let active = true;

    getCurrentWindow()
      .onDragDropEvent((event) => {
        const type = event.payload.type;
        if (type === "enter") {
          setIsDragOver(true);
        } else if (type === "drop") {
          setIsDragOver(false);
          
          if (isImportingRef.current) return;

          const paths: string[] = (event.payload as { paths?: string[] }).paths ?? [];
          const csvPath = paths.find((p) => p.endsWith(".csv"));
          if (csvPath) {
            void doImport(csvPath);
          } else if (paths.length > 0) {
            alert("仅支持 CSV 格式的文件进行导入");
          }
        } else if (type === "leave") {
          setIsDragOver(false);
        }
      })
      .then((fn) => {
        if (active) {
          unlistenFn = fn;
        } else {
          fn();
        }
      })
      .catch(() => {});

    return () => {
      active = false;
      if (unlistenFn) unlistenFn();
    };
  }, []);

  return (
    <div className="min-h-0 flex-1 overflow-auto p-5">
      <div className="mb-5 flex items-start justify-between gap-4">
        <div>
          <div className="text-xs font-bold uppercase tracking-widest text-on-surface-variant/55">导入目标</div>
          <div className="mt-2 flex gap-2">
            <button
              type="button"
              disabled={importing}
              onClick={() => setMode("append")}
              className={cx(
                "rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                mode === "append" ? "bg-primary/10 text-primary" : "border border-outline-variant/25 text-on-surface-variant",
                importing && "opacity-50"
              )}
            >
              追加到 {table.name}
            </button>
            <button
              type="button"
              disabled={importing}
              onClick={() => setMode("new")}
              className={cx(
                "rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                mode === "new" ? "bg-primary/10 text-primary" : "border border-outline-variant/25 text-on-surface-variant",
                importing && "opacity-50"
              )}
            >
              创建新表
            </button>
          </div>
          {mode === "new" && (
            <div className="mt-3">
              <input
                disabled={importing}
                value={newTableName}
                onChange={(e) => setNewTableName(e.target.value)}
                placeholder="新表名称"
                className="h-10 w-64 rounded-lg border border-outline bg-surface px-3 text-sm text-on-surface outline-none focus:border-primary disabled:opacity-50"
              />
            </div>
          )}
        </div>
        <button
          type="button"
          onClick={onCancel}
          disabled={importing}
          className={secondaryButton()}
        >
          返回表格
        </button>
      </div>

      <button
        type="button"
        disabled={importing}
        onClick={handleSelectFile}
        className={cx(
          "w-full rounded-xl border-2 border-dashed p-12 text-center transition-all duration-200 block",
          isDragOver
            ? "border-primary bg-primary/10 text-primary scale-[0.99] shadow-sm"
            : "border-outline-variant/60 hover:border-primary/50 bg-surface-container-lowest/50 text-on-surface-variant hover:text-primary",
          importing && "opacity-50 cursor-not-allowed"
        )}
      >
        {importing ? (
          <div className="flex flex-col items-center justify-center gap-2">
            <Loader2 className="animate-spin text-primary" size={30} />
            <div className="text-sm font-semibold text-primary">正在导入 CSV 数据...</div>
          </div>
        ) : (
          <>
            <UploadCloud className="mx-auto" size={30} />
            <div className="mt-3 text-sm font-semibold">
              {isDragOver ? "释放文件以导入" : "拖拽 CSV 文件至此，或点击此处选择文件"}
            </div>
            <div className="mt-1 text-xs opacity-60">
              首行将识别为列名，自动推断列类型
            </div>
          </>
        )}
      </button>

      <div className="mt-4 rounded-lg border border-outline-variant/20 bg-surface-container-lowest p-3 text-sm text-on-surface-variant/65">
        CSV 导入支持大文件增量插入，新表模式下会自动分析表头字段类型并动态建表。
      </div>
    </div>
  );
}
