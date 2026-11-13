import { useState } from "react";
import { useT } from "../../i18n";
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
  const t = useT();
  const [code] = useState(() => Math.floor(100 + Math.random() * 900).toString());
  const [inputVal, setInputVal] = useState("");

  const totalRows = db.tables.reduce((sum, tb) => sum + tb.rowCount, 0);

  return (
    <div className="fixed inset-0 z-[300] flex items-center justify-center bg-black/20 p-6" onClick={onClose}>
      <div className="w-full max-w-md overflow-hidden rounded-xl border border-outline-variant bg-surface p-6 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <h3 className="text-lg font-semibold text-on-surface mb-2">{t("database.delete_db_title")}</h3>
        
        <p className="text-sm text-error font-semibold mb-3 leading-relaxed">
          {t("database.delete_db_warning", {
            name: db.name,
            tables: db.tables.length,
            rows: totalRows.toLocaleString(),
          })}
        </p>

        <p className="text-xs text-on-surface-variant/85 mb-2">
          {t("database.confirm_code_prefix")}{" "}
          <span className="font-bold text-primary select-none bg-primary/10 px-2 py-0.5 rounded">{code}</span>{" "}
          {t("database.confirm_code_suffix")}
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
          placeholder={t("database.confirm_code_placeholder")}
          className="h-10 w-full rounded-lg border border-outline bg-surface px-3 text-sm text-on-surface outline-none focus:border-primary"
        />

        <div className="mt-6 flex justify-end gap-2 text-xs font-semibold">
          <button type="button" onClick={onClose} className="rounded-lg px-3 py-2 text-on-surface-variant hover:bg-surface-container">
            {t("database.cancel")}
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
            {t("database.confirm_delete")}
          </button>
        </div>
      </div>
    </div>
  );
}
