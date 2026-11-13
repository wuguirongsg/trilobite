import { useState } from "react";
import { useT } from "../../i18n";
import { secondaryButton } from "./shared";

export function CreateDatabaseModal({
  onClose,
  onCreate,
}: {
  onClose: () => void;
  onCreate: (name: string, description: string) => void;
}) {
  const t = useT();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit() {
    if (!name.trim()) return;
    setSubmitting(true);
    try {
      await onCreate(name.trim(), description.trim());
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="fixed inset-0 z-[300] flex items-center justify-center bg-black/20 p-6">
      <div className="w-full max-w-md overflow-hidden rounded-xl border border-outline-variant/20 bg-surface shadow-2xl">
        <div className="flex items-start justify-between border-b border-outline-variant/20 px-6 py-5">
          <div className="text-xl font-semibold text-on-surface">{t("database.create_modal_title")}</div>
          <button type="button" onClick={onClose} className="rounded-lg p-2 text-on-surface-variant/60 hover:bg-surface-container">×</button>
        </div>
        <div className="space-y-4 px-6 py-5">
          <label className="block">
            <span className="text-xs font-semibold text-on-surface-variant/70">{t("database.name_label")}</span>
            <input
              autoFocus
              value={name}
              onChange={(e) => setName(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}
              className="mt-2 h-10 w-full rounded-lg border border-outline bg-surface px-3 text-sm text-on-surface outline-none focus:border-primary"
              placeholder={t("database.name_placeholder")}
            />
          </label>
          <label className="block">
            <span className="text-xs font-semibold text-on-surface-variant/70">{t("database.desc_label")}</span>
            <textarea
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="mt-2 h-20 w-full rounded-lg border border-outline bg-surface px-3 py-2 text-sm text-on-surface outline-none focus:border-primary resize-none"
              placeholder={t("database.desc_placeholder")}
            />
          </label>
        </div>
        <div className="flex items-center justify-end gap-2 border-t border-outline-variant/20 px-6 py-4">
          <button type="button" onClick={onClose} className={secondaryButton()}>{t("database.cancel")}</button>
          <button type="button" onClick={handleSubmit} disabled={submitting || !name.trim()} className="h-10 rounded-lg bg-primary px-4 text-sm font-medium text-on-primary hover:opacity-90 disabled:opacity-50">
            {submitting ? t("database.creating") : t("database.create")}
          </button>
        </div>
      </div>
    </div>
  );
}
