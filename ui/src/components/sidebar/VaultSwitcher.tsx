import { ChevronDown, Folder, FolderKanban, Plus } from "lucide-react";
import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { useEffect, useState } from "react";
import { api } from "../../lib/tauri";
import { useNoteStore } from "../../stores/noteStore";
import { useFileStore } from "../../stores/fileStore";
import { useT } from "../../i18n";
import type { VaultInfo } from "../../types";

export function VaultSwitcher({ placement = "down" }: { placement?: "down" | "up" }) {
  const t = useT();
  const [vaults, setVaults] = useState<VaultInfo[]>([]);
  const [active, setActive] = useState<VaultInfo | null>(null);
  const [open, setOpen] = useState(false);
  const [addMode, setAddMode] = useState(false);
  const [addPath, setAddPath] = useState("");
  const [addName, setAddName] = useState("");
  const [addError, setAddError] = useState("");
  const { resetVault } = useNoteStore();
  const resetFileVault = useFileStore((s) => s.resetVault);
  const loadDir = useFileStore((s) => s.loadDir);
  const confirmLeave = useFileStore((s) => s.confirmLeave);

  useEffect(() => {
    api.listVaults().then(setVaults).catch(() => {});
    api.getActiveVault().then(setActive).catch(() => {});
  }, []);

  const handleSwitch = async (id: string) => {
    if (vaults.find((v) => v.id === id)?.active) { setOpen(false); return; }
    const canLeave = await confirmLeave();
    if (!canLeave) return;
    try {
      const info = await api.switchVault(id);
      setActive(info);
      setVaults((vs) => vs.map((v) => ({ ...v, active: v.id === id })));
      setOpen(false);
      resetVault();
      resetFileVault();
      void loadDir("");
      window.dispatchEvent(new Event("inknote:vault-changed"));
    } catch (e) {
      setAddError(t("settings.vault.switch_failed", { error: String(e) }));
    }
  };

  const handleAddSubmit = async () => {
    if (!addPath.trim()) {
      setAddError(t("settings.vault.path_required"));
      return;
    }
    const name = addName.trim() || addPath.trim().split("/").pop() || "New Vault";
    try {
      const info = await api.addVault(name, addPath.trim());
      setVaults((vs) => [...vs.filter((v) => v.id !== info.id), info]);
      setAddMode(false);
      setAddPath("");
      setAddName("");
      setAddError("");
    } catch (e) {
      setAddError(t("settings.vault.add_failed", { error: String(e) }));
    }
  };

  const handlePickDirectory = async () => {
    try {
      const selected = await openDialog({
        directory: true,
        multiple: false,
        title: t("settings.vault.add_title"),
      });
      if (typeof selected === "string") {
        setAddPath(selected);
        setAddName((name) => name || selected.split("/").filter(Boolean).pop() || "New Vault");
        setAddError("");
      }
    } catch (e) {
      setAddError(t("settings.vault.add_failed", { error: String(e) }));
    }
  };

  return (
    <div className="relative">
      <button
        onClick={() => { setOpen(!open); setAddMode(false); setAddError(""); }}
        className="flex items-center gap-2 w-full px-3 py-1.5 hover:bg-surface-container-low rounded-lg transition-colors text-left"
        title={t("sidebar.switch_vault")}
      >
        <FolderKanban size={13} className="text-on-surface-variant/50 flex-shrink-0" />
        <span className="text-xs text-on-surface-variant/70 truncate flex-1">
          {active?.name ?? t("sidebar.loading_vault")}
        </span>
        <ChevronDown size={11} className={`text-on-surface-variant/40 flex-shrink-0 transition-transform ${open ? "" : "-rotate-90"}`} />
      </button>

      {open && (
        <div
          className={`absolute left-0 right-0 z-50 bg-surface border border-outline-variant/20 rounded-xl shadow-lg overflow-hidden ${
            placement === "up" ? "bottom-full mb-1" : "top-full mt-1"
          }`}
        >
          {/* vault 列表 */}
          {!addMode && vaults.map((v) => (
            <button
              key={v.id}
              onClick={() => handleSwitch(v.id)}
              className={`flex items-center gap-2 w-full px-3 py-2 text-left text-sm hover:bg-surface-container transition-colors ${
                v.active ? "text-primary font-medium" : "text-on-surface"
              }`}
            >
              <Folder size={13} className={v.active ? "text-primary" : "text-on-surface-variant/50"} />
              <div className="flex-1 min-w-0">
                <div className="truncate">{v.name}</div>
                <div className="text-2xs text-on-surface-variant/50 truncate">{v.path}</div>
              </div>
              {v.active && <span className="text-2xs text-primary">✓</span>}
            </button>
          ))}

          {/* 添加 vault 表单 */}
          {addMode ? (
            <div className="p-3 space-y-2">
              <p className="text-xs font-semibold text-on-surface">{t("settings.vault.add_title")}</p>
              <div className="flex gap-2">
                <input
                  autoFocus
                  value={addPath}
                  onChange={(e) => setAddPath(e.target.value)}
                  placeholder="/Users/xxx/my-notes"
                  className="min-w-0 flex-1 text-xs px-2 py-1.5 rounded-lg border border-outline-variant/30 bg-surface-container focus:outline-none focus:border-primary/50"
                />
                <button
                  onClick={handlePickDirectory}
                  className="px-2 py-1.5 rounded-lg bg-surface-container text-xs text-on-surface-variant hover:bg-outline-variant/20"
                >
                  {t("settings.vault.pick_directory")}
                </button>
              </div>
              <input
                value={addName}
                onChange={(e) => setAddName(e.target.value)}
                placeholder={t("settings.vault.name_placeholder")}
                className="w-full text-xs px-2 py-1.5 rounded-lg border border-outline-variant/30 bg-surface-container focus:outline-none focus:border-primary/50"
              />
              {addError && <p className="text-2xs text-red-500">{addError}</p>}
              <div className="flex gap-2">
                <button
                  onClick={handleAddSubmit}
                  className="flex-1 py-1.5 rounded-lg bg-primary text-on-primary text-xs font-medium hover:opacity-90"
                >
                  {t("common.add")}
                </button>
                <button
                  onClick={() => { setAddMode(false); setAddError(""); }}
                  className="flex-1 py-1.5 rounded-lg bg-surface-container text-on-surface-variant text-xs hover:bg-outline-variant/20"
                >
                  {t("common.cancel")}
                </button>
              </div>
            </div>
          ) : (
            <button
              onClick={() => { setAddMode(true); setAddError(""); }}
              className="flex items-center gap-2 w-full px-3 py-2 text-sm text-on-surface-variant hover:bg-surface-container transition-colors border-t border-outline-variant/10"
            >
              <Plus size={13} />
              {t("sidebar.add_vault_short")}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
