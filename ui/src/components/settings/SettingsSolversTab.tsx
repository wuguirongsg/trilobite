import { useCallback, useEffect, useRef, useState } from "react";
import { BrainCircuit, Download, Loader2, RefreshCw } from "lucide-react";
import { useT } from "../../i18n";
import { api } from "../../lib/tauri";
import { getSolverStatus, installSolverPackages } from "../../lib/solvers";
import { SidecarNotReadyError } from "../../lib/sidecar";
import { SettingsTabHeader, SettingsTabShell } from "./SettingsTabLayout";

type InstallStatus = "idle" | "checking" | "installing" | "done" | "error";

export function SettingsSolversTab() {
  const t = useT();
  const [enabled, setEnabled] = useState(false);
  const [loading, setLoading] = useState(true);
  const [installStatus, setInstallStatus] = useState<InstallStatus>("idle");
  const [installMsg, setInstallMsg] = useState("");
  const [pkgStatus, setPkgStatus] = useState<Record<string, string>>({});
  const [restarting, setRestarting] = useState(false);
  const mountedRef = useRef(true);
  const solverPackages = ["z3-solver", "ortools", "open-spiel"];
  const allInstalled = solverPackages.every((pkg) => pkgStatus[pkg] === "installed");

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  useEffect(() => {
    async function load() {
      try {
        const v = await api.getSolversConfig();
        if (mountedRef.current) setEnabled(v);
      } catch {
      } finally {
        if (mountedRef.current) setLoading(false);
      }
    }
    void load();
  }, []);

  const handleToggle = useCallback(async (value: boolean) => {
    setEnabled(value);
    try {
      await api.setSolversConfig(value);
    } catch {
      setEnabled(!value);
    }
  }, []);

  const checkInstalled = useCallback(async () => {
    setInstallStatus("checking");
    setInstallMsg("");
    try {
      const resp = await getSolverStatus();
      if (mountedRef.current) {
        const found: Record<string, string> = {};
        for (const [pkg, isInstalled] of Object.entries(resp.packages)) {
          found[pkg] = isInstalled ? "installed" : "not_installed";
        }
        setPkgStatus(found);
        setInstallStatus("idle");
      }
    } catch (e) {
      if (!mountedRef.current) return;
      if (e instanceof SidecarNotReadyError) {
        setInstallMsg(t("settings.solvers.sidecar_not_ready"));
      } else {
        setInstallMsg(String(e));
      }
      setInstallStatus("error");
    }
  }, [t]);

  useEffect(() => {
    if (!loading) {
      void checkInstalled();
    }
  }, [loading, checkInstalled]);

  const handleInstall = useCallback(async () => {
    if (allInstalled) {
      setInstallStatus("done");
      setInstallMsg(t("settings.solvers.already_installed"));
      return;
    }
    setInstallStatus("installing");
    setInstallMsg("");
    try {
      const resp = await installSolverPackages();
      if (resp.success) {
        const found: Record<string, string> = {};
        for (const pkg of resp.packages) {
          found[pkg] = "installed";
        }
        setPkgStatus(found);
        setInstallStatus("done");
        setInstallMsg(resp.message);
      } else {
        setInstallStatus("error");
        setInstallMsg(resp.message);
      }
    } catch (e) {
      if (!mountedRef.current) return;
      if (e instanceof SidecarNotReadyError) {
        setInstallMsg(t("settings.solvers.sidecar_not_ready"));
      } else {
        setInstallMsg(String(e));
      }
      setInstallStatus("error");
    }
  }, [allInstalled, t]);

  const handleRestartSidecar = useCallback(async () => {
    setRestarting(true);
    try {
      await api.restartSidecar();
      setInstallMsg(t("settings.solvers.restarted"));
    } catch (e) {
      setInstallMsg(t("settings.solvers.restart_failed", { error: String(e) }));
    } finally {
      if (mountedRef.current) setRestarting(false);
    }
  }, [t]);

  if (loading) {
    return (
      <SettingsTabShell>
        <SettingsTabHeader title={t("settings.solvers.title")} description={t("settings.solvers.subtitle")} />
        <div className="flex items-center gap-2 py-8 text-xs text-on-surface-variant/60">
          <Loader2 size={14} className="animate-spin" />
          {t("settings.solvers.loading")}
        </div>
      </SettingsTabShell>
    );
  }

  return (
    <SettingsTabShell>
      <SettingsTabHeader
        title={t("settings.solvers.title")}
        description={t("settings.solvers.subtitle")}
      />

      {/* Toggle */}
      <label className="flex items-center justify-between gap-4 rounded-xl border border-outline-variant/20 bg-surface-container/40 px-4 py-3 cursor-pointer">
        <div>
          <p className="text-xs font-medium text-on-surface">
            {t("settings.solvers.enable_label")}
          </p>
          <p className="text-2xs text-on-surface-variant/50 mt-0.5">
            {t("settings.solvers.enable_hint")}
          </p>
        </div>
        <button
          role="switch"
          aria-checked={enabled}
          onClick={() => handleToggle(!enabled)}
          className={`relative shrink-0 h-5 w-9 rounded-full transition-colors ${
            enabled ? "bg-primary" : "bg-outline-variant/40"
          }`}
        >
          <span
            className={`absolute top-0.5 left-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${
              enabled ? "translate-x-4" : "translate-x-0"
            }`}
          />
        </button>
      </label>

      {/* Package Status */}
      <div className="rounded-xl border border-outline-variant/20 bg-surface-container/20 px-4 py-3">
        <div className="flex items-center gap-2 mb-3">
          <BrainCircuit size={14} className="text-primary/70" />
          <span className="text-sm font-semibold text-on-surface">
            {t("settings.solvers.packages_title")}
          </span>
        </div>
        <div className="space-y-1.5">
          {solverPackages.map((pkg) => {
            const status = pkgStatus[pkg];
            const isInstalled = status === "installed";
            return (
              <div key={pkg} className="flex items-center justify-between text-xs">
                <span className="font-mono text-on-surface-variant">{pkg}</span>
                <span className={isInstalled ? "text-green-600" : "text-on-surface-variant/35"}>
                  {isInstalled
                    ? t("settings.solvers.pkg_installed")
                    : t("settings.solvers.pkg_not_installed")}
                </span>
              </div>
            );
          })}
        </div>

        {/* Install button */}
        <div className="mt-3 flex items-center gap-2">
          <button
            onClick={handleInstall}
            disabled={installStatus === "installing" || installStatus === "checking" || allInstalled}
            className="flex items-center gap-1.5 rounded-lg bg-primary/10 hover:bg-primary/20 disabled:opacity-40 px-3 py-1.5 text-xs font-medium text-primary transition-colors"
          >
            {installStatus === "installing" || installStatus === "checking" ? (
              <Loader2 size={12} className="animate-spin" />
            ) : (
              <Download size={12} />
            )}
            {allInstalled
              ? t("settings.solvers.already_installed")
              : installStatus === "installing"
              ? t("settings.solvers.installing")
              : t("settings.solvers.install_btn")}
          </button>
          <button
            onClick={checkInstalled}
            disabled={installStatus === "installing" || installStatus === "checking"}
            className="flex items-center gap-1 rounded-lg bg-surface-container hover:bg-surface-container/60 disabled:opacity-40 px-3 py-1.5 text-xs text-on-surface-variant transition-colors"
          >
            {t("settings.solvers.check_btn")}
          </button>
        </div>
      </div>

      {/* Status message */}
      {installMsg && (
        <div
          className={`rounded-lg px-3 py-2 text-xs ${
            installStatus === "error"
              ? "bg-red-50 text-red-700 border border-red-200"
              : installStatus === "done"
                ? "bg-green-50 text-green-700 border border-green-200"
                : "bg-blue-50 text-blue-700 border border-blue-200"
          }`}
        >
          {installMsg}
        </div>
      )}

      {/* Restart note */}
      <div className="rounded-lg bg-amber-50 border border-amber-200 px-3 py-2 text-xs text-amber-700">
        {t("settings.solvers.restart_note")}
        <button
          onClick={handleRestartSidecar}
          disabled={restarting}
          className="ml-2 inline-flex items-center gap-1 text-amber-800 underline hover:no-underline disabled:opacity-40"
        >
          {restarting ? (
            <Loader2 size={10} className="animate-spin" />
          ) : (
            <RefreshCw size={10} />
          )}
          {t("settings.solvers.restart_btn")}
        </button>
      </div>
    </SettingsTabShell>
  );
}
