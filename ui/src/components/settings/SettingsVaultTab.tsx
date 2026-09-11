import { useEffect, useState } from "react";
import { Database, Plus, Trash2, X } from "lucide-react";
import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { api } from "../../lib/tauri";
import { useT } from "../../i18n";
import { useFileStore } from "../../stores/fileStore";
import type { VaultInfo } from "../../types";

export function SettingsVaultTab() {
  const t = useT();
  const [vaults, setVaults] = useState<VaultInfo[]>([]);
  const [active, setActive] = useState<VaultInfo | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [addPath, setAddPath] = useState("");
  const [addName, setAddName] = useState("");
  const [addError, setAddError] = useState("");
  const [removeTarget, setRemoveTarget] = useState<VaultInfo | null>(null);
  const [removeError, setRemoveError] = useState("");

  useEffect(() => {
    api.listVaults().then(setVaults).catch(() => {});
    api.getActiveVault().then(setActive).catch(() => {});
  }, []);

  async function handleSwitch(id: string) {
    if (vaults.find((v) => v.id === id)?.active) return;
    try {
      const info = await api.switchVault(id);
      setActive(info);
      setVaults((vs) => vs.map((v) => ({ ...v, active: v.id === id })));
      useFileStore.getState().resetVault();
      void useFileStore.getState().loadDir("");
      window.dispatchEvent(new Event("inknote:vault-changed"));
    } catch (e) {
      console.error("switch failed", e);
    }
  }

  async function handleAddSubmit() {
    if (!addPath.trim()) {
      setAddError(t("settings.vault.path_required"));
      return;
    }
    const name = addName.trim() || addPath.trim().split("/").pop() || "New Vault";
    try {
      const info = await api.addVault(name, addPath.trim());
      setVaults((vs) => [...vs.filter((v) => v.id !== info.id), info]);
      setAddOpen(false);
      setAddPath("");
      setAddName("");
      setAddError("");
    } catch (e) {
      setAddError(t("settings.vault.add_failed", { error: String(e) }));
    }
  }

  async function handlePickDirectory() {
    try {
      const selected = await openDialog({
        directory: true,
        multiple: false,
        title: t("settings.vault.add_title"),
      });
      if (typeof selected === "string") {
        setAddPath(selected);
        setAddName(
          (name) => name || selected.split("/").filter(Boolean).pop() || "New Vault"
        );
        setAddError("");
      }
    } catch (e) {
      setAddError(t("settings.vault.add_failed", { error: String(e) }));
    }
  }

  async function handleConfirmRemove() {
    if (!removeTarget) return;
    setRemoveError("");
    try {
      await api.removeVault(removeTarget.id);
      setVaults((vs) => vs.filter((v) => v.id !== removeTarget.id));
      setRemoveTarget(null);
    } catch (e) {
      const msg = String(e);
      if (msg.includes("不能") || msg.includes("active")) {
        setRemoveError(t("settings.vault.cannot_remove_active"));
      } else {
        setRemoveError(t("settings.vault.add_failed", { error: msg }));
      }
    }
  }

  return (
    <section className="space-y-6">
      <div>
        <h3 className="text-xs font-bold uppercase tracking-widest text-on-surface-variant/50 border-b border-outline-variant/20 pb-3">
          {t("settings.vault.section_title")}
        </h3>
      </div>

      {active && (
        <div className="flex items-center gap-3 px-4 py-3 bg-primary/5 border border-primary/20 rounded-xl">
          <Database size={14} className="text-primary flex-shrink-0" />
          <div className="text-xs text-on-surface min-w-0 flex-1">
            <span className="text-on-surface-variant/50">
              {t("settings.vault.active_label")}：
            </span>
            <span className="font-semibold ml-1">{active.name}</span>
            <span className="font-mono text-on-surface-variant/70 ml-2 truncate">
              {active.path}
            </span>
          </div>
        </div>
      )}

      <div className="space-y-2">
        {vaults.length === 0 && !addOpen && (
          <p className="text-xs text-on-surface-variant/50 text-center py-8">
            —
          </p>
        )}
        {vaults.map((v) => (
          <div
            key={v.id}
            className={`flex items-center gap-3 px-4 py-3 rounded-xl border transition-colors ${
              v.active
                ? "bg-primary/5 border-primary/30"
                : "bg-surface-container-lowest border-outline-variant/20 hover:border-outline-variant/40"
            }`}
          >
            <Database
              size={14}
              className={v.active ? "text-primary" : "text-on-surface-variant/50"}
            />
            <div className="flex-1 min-w-0">
              <div className="text-sm font-medium text-on-surface truncate">{v.name}</div>
              <div className="text-2xs text-on-surface-variant/50 truncate font-mono">
                {v.path}
              </div>
            </div>
            {v.active && (
              <span className="text-2xs text-primary font-semibold">✓</span>
            )}
            {!v.active && (
              <>
                <button
                  onClick={() => handleSwitch(v.id)}
                  className="px-2.5 py-1 rounded text-2xs font-medium text-on-surface-variant hover:bg-surface-container transition-colors"
                >
                  {t("common.confirm")}
                </button>
                <button
                  onClick={() => setRemoveTarget(v)}
                  className="p-1.5 rounded text-on-surface-variant/40 hover:text-error hover:bg-error/10 transition-colors"
                  title={t("common.delete")}
                >
                  <Trash2 size={12} />
                </button>
              </>
            )}
          </div>
        ))}
      </div>

      {!addOpen ? (
        <button
          onClick={() => setAddOpen(true)}
          className="w-full py-2.5 rounded-xl border border-dashed border-outline-variant/30 text-xs text-on-surface-variant/60 hover:text-on-surface hover:border-outline-variant/60 hover:bg-surface-container-lowest transition-colors flex items-center justify-center gap-2"
        >
          <Plus size={13} />
          {t("settings.vault.add_button")}
        </button>
      ) : (
        <div className="p-4 rounded-xl border border-outline-variant/20 bg-surface-container-lowest space-y-3">
          <div className="flex items-center justify-between">
            <p className="text-sm font-semibold text-on-surface">
              {t("settings.vault.add_title")}
            </p>
            <button
              onClick={() => {
                setAddOpen(false);
                setAddError("");
              }}
              className="p-1 text-on-surface-variant/40 hover:text-on-surface"
            >
              <X size={14} />
            </button>
          </div>
          <div className="flex gap-2">
            <input
              autoFocus
              value={addPath}
              onChange={(e) => setAddPath(e.target.value)}
              placeholder={t("settings.vault.path_placeholder")}
              className="min-w-0 flex-1 text-xs px-3 py-2 rounded-lg border border-outline-variant/30 bg-surface-container focus:outline-none focus:border-primary/50"
            />
            <button
              onClick={handlePickDirectory}
              className="px-3 py-2 rounded-lg bg-surface-container text-xs text-on-surface-variant hover:bg-outline-variant/20"
            >
              {t("settings.vault.pick_directory")}
            </button>
          </div>
          <input
            value={addName}
            onChange={(e) => setAddName(e.target.value)}
            placeholder={t("settings.vault.name_placeholder")}
            className="w-full text-xs px-3 py-2 rounded-lg border border-outline-variant/30 bg-surface-container focus:outline-none focus:border-primary/50"
          />
          {addError && <p className="text-2xs text-error">{addError}</p>}
          <div className="flex gap-2">
            <button
              onClick={() => {
                setAddOpen(false);
                setAddError("");
              }}
              className="flex-1 py-2 rounded-lg text-xs font-medium text-on-surface-variant hover:bg-surface-container"
            >
              {t("common.cancel")}
            </button>
            <button
              onClick={handleAddSubmit}
              className="flex-1 py-2 rounded-lg text-xs font-medium bg-primary text-on-primary hover:opacity-90"
            >
              {t("common.add")}
            </button>
          </div>
        </div>
      )}

      {removeTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
          <div className="bg-surface rounded-xl border border-outline-variant/20 p-5 max-w-sm w-full mx-4 space-y-3 shadow-lg">
            <p className="text-sm font-semibold text-on-surface">
              {t("settings.vault.remove_confirm_title")}
            </p>
            <p className="text-xs text-on-surface-variant/70">
              {t("settings.vault.remove_confirm_body", { path: removeTarget.path })}
            </p>
            {removeError && <p className="text-2xs text-error">{removeError}</p>}
            <div className="flex gap-2 pt-1">
              <button
                onClick={() => {
                  setRemoveTarget(null);
                  setRemoveError("");
                }}
                className="flex-1 py-2 rounded-lg text-xs font-medium text-on-surface-variant hover:bg-surface-container"
              >
                {t("common.cancel")}
              </button>
              <button
                onClick={handleConfirmRemove}
                className="flex-1 py-2 rounded-lg text-xs font-medium bg-error text-on-primary hover:opacity-90"
              >
                {t("common.delete")}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
