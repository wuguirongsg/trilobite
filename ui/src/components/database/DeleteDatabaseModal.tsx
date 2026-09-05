import { useState } from "react";
import type { DatabaseMeta } from "../../types";

export function DeleteDatabaseModal({
  db,
  onClose,
  onConfirm,
}: {
  db: DatabaseMeta;
  onClose: () => void;
  onConfirm: () => void;
}) {
  const [code] = useState(() => Math.floor(100 + Math.random() * 900).toString());
  const [inputVal, setInputVal] = useState("");

  const totalRows = db.tables.reduce((sum, t) => sum + t.rowCount, 0);

  return (
    <div className="fixed inset-0 z-[300] flex items-center justify-center bg-black/20 p-6" onClick={onClose}>
      <div className="w-full max-w-md overflow-hidden rounded-xl border border-outline-variant bg-surface p-6 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <h3 className="text-lg font-semibold text-on-surface mb-2">警告：删除数据库</h3>
        
        <p className="text-sm text-error font-semibold mb-3 leading-relaxed">
          ⚠️ 此操作不可逆！删除数据库「{db.name}」（包含 {db.tables.length} 张数据表，共 {totalRows.toLocaleString()} 行数据）将永久丢失所有相关数据及结构，且无法恢复。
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
