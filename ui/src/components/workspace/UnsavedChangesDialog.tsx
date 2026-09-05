import { useFileStore } from "../../stores/fileStore";
import { useT } from "../../i18n";

export function UnsavedChangesDialog() {
  const t = useT();
  const pendingLeave = useFileStore((s) => s.pendingLeave);
  const resolveLeave = useFileStore((s) => s.resolveLeave);
  if (!pendingLeave) return null;
  return (
    <div className="fixed inset-0 z-[400] flex items-center justify-center bg-black/30">
      <div className="w-[360px] rounded-xl bg-surface border border-outline-variant/20 p-5 space-y-4">
        <div className="text-base font-medium">{t("workspace_fs.unsaved_title")}</div>
        <div className="text-sm text-on-surface-variant">{t("workspace_fs.unsaved_body")}</div>
        <div className="flex justify-end gap-2">
          <button type="button" className="px-3 py-1.5 text-sm" onClick={() => void resolveLeave("cancel")}>
            {t("workspace_fs.cancel")}
          </button>
          <button type="button" className="px-3 py-1.5 text-sm" onClick={() => void resolveLeave("discard")}>
            {t("workspace_fs.discard")}
          </button>
          <button
            type="button"
            className="px-3 py-1.5 text-sm rounded-lg bg-primary text-on-primary"
            onClick={() => void resolveLeave("save")}
          >
            {t("workspace_fs.save")}
          </button>
        </div>
      </div>
    </div>
  );
}
