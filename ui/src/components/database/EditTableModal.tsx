import { useState } from "react";
import type { ModifyColumnDef, TableMeta } from "../../types";
import { secondaryButton } from "./shared";

interface EditableColumn {
  name: string;
  type: string;
  comment: string;
  optionsString: string;
  originalName?: string;
}

export function EditTableModal({
  table,
  onClose,
  onSave,
}: {
  table: TableMeta;
  onClose: () => void;
  onSave: (newTableName: string, columns: ModifyColumnDef[]) => Promise<void>;
}) {
  const [tableName, setTableName] = useState(table.name);
  const [columns, setColumns] = useState<EditableColumn[]>(() =>
    table.columns.map((c) => ({
      name: c.name,
      type: c.type,
      comment: c.comment ?? "",
      optionsString: (c.options || []).join(", "),
      originalName: c.name,
    }))
  );
  const [submitting, setSubmitting] = useState(false);

  function addColumn() {
    setColumns((prev) => [...prev, { name: "", type: "文本", comment: "", optionsString: "" }]);
  }

  function removeColumn(index: number) {
    setColumns((prev) => prev.filter((_, i) => i !== index));
  }

  function updateColumn(index: number, field: "name" | "type" | "comment" | "optionsString", value: string) {
    setColumns((prev) => prev.map((c, i) => (i === index ? { ...c, [field]: value } : c)));
  }

  async function handleSave() {
    if (!tableName.trim()) return;
    const validCols = columns.filter((c) => c.name.trim());
    if (validCols.length === 0) return;
    setSubmitting(true);
    try {
      const colDefs: ModifyColumnDef[] = validCols.map((c) => ({
        name: c.name.trim(),
        type: c.type,
        options: c.type === "单选" && c.optionsString
          ? c.optionsString.split(/[,，]/).map(o => o.trim()).filter(Boolean)
          : [],
        comment: c.comment.trim(),
        originalName: c.originalName,
      }));
      await onSave(tableName.trim(), colDefs);
      onClose();
    } catch (e) {
      alert(`保存修改失败: ${e}`);
    } finally {
      setSubmitting(false);
    }
  }

  const COL_TYPES = ["文本", "数字", "整数", "日期", "布尔", "单选"];

  return (
    <div className="fixed inset-0 z-[300] flex items-center justify-center bg-black/20 p-6">
      <div className="w-full max-w-4xl overflow-hidden rounded-xl border border-outline-variant/20 bg-surface shadow-2xl">
        <div className="flex items-start justify-between border-b border-outline-variant/20 px-6 py-5">
          <div>
            <div className="text-xl font-semibold text-on-surface">编辑数据表结构</div>
            <div className="mt-1 text-sm text-on-surface-variant/60">
              修改表名和字段结构。系统会自动维护 _rowid、_created_at、_updated_at 列。
            </div>
          </div>
          <button type="button" onClick={onClose} className="rounded-lg p-2 text-on-surface-variant/60 hover:bg-surface-container">×</button>
        </div>
        <div className="space-y-4 px-6 py-5">
          <label className="block">
            <span className="text-xs font-semibold text-on-surface-variant/70">表名</span>
            <input
              autoFocus
              value={tableName}
              onChange={(e) => setTableName(e.target.value)}
              className="mt-2 h-10 w-full rounded-lg border border-outline bg-surface px-3 text-sm text-on-surface outline-none focus:border-primary"
              placeholder="例如：literature_review"
            />
          </label>
          <div className="overflow-hidden rounded-xl border border-outline-variant/20">
            <div className="grid grid-cols-[1fr_100px_1fr_36px] gap-2 bg-surface-container-low px-3 py-2 text-xs font-semibold text-on-surface-variant/65">
              <div>列名</div><div>类型</div><div>注释（可选）</div><div />
            </div>
            <div className="max-h-[300px] overflow-y-auto">
              {columns.map((col, i) => (
                <div key={i} className="border-t border-outline-variant/20 px-3 py-2 flex flex-col gap-1.5">
                  <div className="grid grid-cols-[1fr_100px_1fr_36px] gap-2">
                    <input
                      value={col.name}
                      onChange={(e) => updateColumn(i, "name", e.target.value)}
                      placeholder="列名"
                      className="rounded-lg border border-outline bg-surface px-3 py-2 text-sm text-on-surface outline-none focus:border-primary"
                    />
                    <select
                      value={col.type}
                      onChange={(e) => updateColumn(i, "type", e.target.value)}
                      className="rounded-lg border border-outline bg-surface px-2 py-2 text-sm text-on-surface outline-none focus:border-primary"
                    >
                      {COL_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
                    </select>
                    <input
                      value={col.comment}
                      onChange={(e) => updateColumn(i, "comment", e.target.value)}
                      placeholder="字段说明"
                      className="rounded-lg border border-outline bg-surface px-3 py-2 text-sm text-on-surface outline-none focus:border-primary"
                    />
                    <button type="button" onClick={() => removeColumn(i)} disabled={columns.length <= 1} className="text-on-surface-variant/45 hover:text-error disabled:opacity-20">×</button>
                  </div>
                  {col.type === "单选" && (
                    <div className="flex items-center gap-2 pl-2">
                      <span className="text-[11px] text-on-surface-variant/65 shrink-0">单选项列表:</span>
                      <input
                        value={col.optionsString || ""}
                        onChange={(e) => updateColumn(i, "optionsString", e.target.value)}
                        placeholder="用逗号分隔多个选项，如：红色,黄色,蓝色"
                        className="flex-1 rounded border border-outline bg-surface px-2 py-1 text-xs text-on-surface outline-none focus:border-primary"
                      />
                    </div>
                  )}
                </div>
              ))}
            </div>
            <button type="button" onClick={addColumn} className="w-full border-t border-outline-variant/20 px-3 py-3 text-left text-sm font-medium text-primary hover:bg-surface-container/50">＋ 添加列</button>
          </div>
          <div className="rounded-lg border border-outline-variant/20 bg-surface-container-lowest px-3 py-2 text-sm text-on-surface-variant/65">
            修改已有列的名称会导致对应字段重命名；删除列将导致该列已有数据永久丢失，请谨慎操作。
          </div>
        </div>
        <div className="flex items-center justify-between border-t border-outline-variant/20 px-6 py-4">
          <div className="text-xs text-on-surface-variant/45">{columns.filter((c) => c.name.trim()).length} 个用户定义列</div>
          <div className="flex gap-2">
            <button type="button" onClick={onClose} className={secondaryButton()}>取消</button>
            <button type="button" onClick={handleSave} disabled={submitting || !tableName.trim() || columns.every((c) => !c.name.trim())} className="h-10 rounded-lg bg-primary px-4 text-sm font-medium text-on-primary hover:opacity-90 disabled:opacity-50">
              {submitting ? "保存中..." : "保存修改"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
