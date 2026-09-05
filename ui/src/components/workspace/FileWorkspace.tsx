import { useFileStore } from "../../stores/fileStore";
import { useT } from "../../i18n";
import { FileEditor } from "./FileEditor";
import { ImagePreview } from "./ImagePreview";
import { ExternalFileCard } from "./ExternalFileCard";
import { UnsavedChangesDialog } from "./UnsavedChangesDialog";

export function FileWorkspace() {
  const t = useT();
  const current = useFileStore((s) => s.current);
  const openError = useFileStore((s) => s.openError);
  const saveError = useFileStore((s) => s.saveError);
  const save = useFileStore((s) => s.save);

  return (
    <div className="relative h-full w-full bg-code-matrix bg-surface">
      {openError && (
        <div className="absolute top-3 left-3 z-10 text-sm text-error">{openError}</div>
      )}
      {saveError && (
        <button
          type="button"
          className="absolute top-3 right-3 z-10 text-sm text-error underline"
          onClick={() => void save()}
        >
          {t("workspace_fs.save_failed")}
        </button>
      )}
      {!current && !openError && (
        <div className="h-full flex items-center justify-center text-sm text-on-surface-variant">
          {t("workspace_fs.empty")}
        </div>
      )}
      {current?.kind === "text" && <FileEditor />}
      {current?.kind === "image" && <ImagePreview />}
      {current?.kind === "external" && <ExternalFileCard />}
      <UnsavedChangesDialog />
    </div>
  );
}
