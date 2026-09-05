import { useState } from "react";
import { api } from "../../lib/tauri";
import { useFileStore } from "../../stores/fileStore";
import { useT } from "../../i18n";

export function ExternalFileCard() {
  const t = useT();
  const current = useFileStore((s) => s.current);
  const [error, setError] = useState<string | null>(null);
  if (!current) return null;

  const reason =
    current.fallbackReason === "too_large"
      ? t("workspace_fs.too_large")
      : current.fallbackReason === "not_utf8"
        ? t("workspace_fs.not_utf8")
        : null;

  return (
    <div className="h-full flex items-center justify-center p-8">
      <div className="max-w-md w-full rounded-xl border border-outline-variant/20 bg-surface-container-low p-6 space-y-3">
        <div className="text-base font-medium text-on-surface">{current.name}</div>
        <div className="text-sm text-on-surface-variant">{current.relativePath}</div>
        {current.size != null && (
          <div className="text-sm text-on-surface-variant">{current.size} bytes</div>
        )}
        {reason && <div className="text-sm text-on-surface-variant">{reason}</div>}
        <button
          type="button"
          className="px-3 py-2 rounded-lg bg-primary text-on-primary text-sm"
          onClick={async () => {
            setError(null);
            try {
              await api.openVaultResource(current.absolutePath || current.relativePath);
            } catch (e) {
              setError(String(e));
            }
          }}
        >
          {t("workspace_fs.open_external")}
        </button>
        {error && (
          <div className="text-sm text-error">
            {t("workspace_fs.open_external_failed", { error })}
          </div>
        )}
      </div>
    </div>
  );
}
