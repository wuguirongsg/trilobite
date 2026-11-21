import { useCallback, useEffect, useMemo, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import {
  CheckCircle2,
  Download,
  Loader2,
  RefreshCw,
  Pause,
  Plus,
  RotateCcw,
  ShieldCheck,
  Trash2,
  XCircle,
  Play,
  Square,
} from "lucide-react";
import { type TFunction, useT } from "../../i18n";
import { api, type LocalAiStatus, type RuntimeArtifactStatus } from "../../lib/tauri";
import { SettingsTabHeader, SettingsTabShell, settingsHeaderActionClass } from "./SettingsTabLayout";

type DownloadPhase = "queued" | "downloading" | "verifying" | "completed" | "paused" | "failed";

interface DownloadState {
  phase: DownloadPhase;
  downloaded_bytes: number;
  total_bytes: number;
  error?: string;
}

interface RuntimeDownloadEvent extends DownloadState {
  artifact_id: string;
  resumed: boolean;
}

interface RuntimeArtifactVerificationEvent {
  artifact_id: string;
  installed: boolean;
  error?: string;
}

function bytes(value: number): string {
  if (value < 1024) return `${value} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let amount = value / 1024;
  let unit = 0;
  while (amount >= 1024 && unit < units.length - 1) {
    amount /= 1024;
    unit += 1;
  }
  return `${amount.toFixed(amount >= 100 ? 0 : 1)} ${units[unit]}`;
}

function artifactLabel(id: string, t: TFunction): string {
  if (id.startsWith("sidecar")) return t("settings.runtime.artifacts.ai_engine");
  if (id.startsWith("llama-cpp")) return t("settings.runtime.artifacts.local_ai_runner");
  if (id.startsWith("chromium")) return t("settings.runtime.artifacts.browser_support");
  return id;
}

function artifactDescription(id: string, t: TFunction): string | undefined {
  if (id.startsWith("sidecar")) return t("settings.runtime.artifact_descriptions.ai_engine");
  if (id.startsWith("llama-cpp")) return t("settings.runtime.artifact_descriptions.local_ai_runner");
  if (id.startsWith("chromium")) return t("settings.runtime.artifact_descriptions.browser_support");
  return undefined;
}

export function SettingsRuntimeTab() {
  const t = useT();
  const [artifacts, setArtifacts] = useState<RuntimeArtifactStatus[]>([]);
  const [states, setStates] = useState<Record<string, DownloadState>>({});
  const [loading, setLoading] = useState(true);
  const [catalogError, setCatalogError] = useState("");
  const [localAiStatus, setLocalAiStatus] = useState<LocalAiStatus | null>(null);
  const [localAiBusy, setLocalAiBusy] = useState(false);
  const [localAiError, setLocalAiError] = useState("");
  const [contextByModel, setContextByModel] = useState<Record<string, number>>({});
  const [addOpen, setAddOpen] = useState(false);
  const [addUrl, setAddUrl] = useState("");
  const [addName, setAddName] = useState("");
  const [addBusy, setAddBusy] = useState(false);
  const [addError, setAddError] = useState("");
  const [pendingModel, setPendingModel] = useState<{ id: string; label: string } | null>(null);

  const load = useCallback(async (refreshManifest = false) => {
    setLoading(true);
    setCatalogError("");
    try {
      setArtifacts(refreshManifest
        ? await api.refreshRuntimeManifest()
        : await api.listRuntimeArtifacts());
    } catch (error) {
      setArtifacts([]);
      setCatalogError(String(error));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    void api.getLocalAiStatus().then(setLocalAiStatus).catch((error) => setLocalAiError(String(error)));
  }, [load]);

  useEffect(() => {
    let unlisten: (() => void) | undefined;
    void listen<RuntimeArtifactVerificationEvent>("runtime-artifact-verification", ({ payload }) => {
      if (payload.installed) {
        void load();
      } else if (payload.error) {
        setArtifacts((previous) => previous.map((artifact) => artifact.id === payload.artifact_id
          ? { ...artifact, verification_pending: false }
          : artifact));
        setStates((previous) => ({
          ...previous,
          [payload.artifact_id]: { phase: "failed", downloaded_bytes: 0, total_bytes: 0, error: payload.error },
        }));
      }
    }).then((dispose) => { unlisten = dispose; });
    return () => unlisten?.();
  }, [load]);

  useEffect(() => {
    let unlisten: (() => void) | undefined;
    void listen<LocalAiStatus>("local-ai-status", ({ payload }) => {
      setLocalAiStatus(payload);
      setLocalAiError("");
    }).then((dispose) => { unlisten = dispose; });
    return () => unlisten?.();
  }, []);

  useEffect(() => {
    if (localAiStatus?.state !== "starting") return undefined;
    const timer = window.setInterval(() => {
      void api.getLocalAiStatus().then(setLocalAiStatus).catch((error) => setLocalAiError(String(error)));
    }, 800);
    return () => window.clearInterval(timer);
  }, [localAiStatus?.state]);

  useEffect(() => {
    let unlisten: (() => void) | undefined;
    void listen<RuntimeDownloadEvent>("runtime-download-progress", ({ payload }) => {
      setStates((previous) => ({
        ...previous,
        [payload.artifact_id]: {
          phase: payload.phase,
          downloaded_bytes: payload.downloaded_bytes,
          total_bytes: payload.total_bytes,
          error: payload.error,
        },
      }));
      // 用户添加的模型在下载开始前还不在列表里：用进度事件里的真实 id 补上。
      setPendingModel((previous) => {
        if (!previous) return previous;
        if (payload.phase === "completed") return null;
        return previous.id === payload.artifact_id
          ? previous
          : { ...previous, id: payload.artifact_id };
      });
    }).then((dispose) => { unlisten = dispose; });
    return () => unlisten?.();
  }, [load]);

  const install = useCallback(async (artifact: RuntimeArtifactStatus) => {
    const licenseKey = `tlb.runtime-license.${artifact.id}.${artifact.version}`;
    let licenseAccepted = localStorage.getItem(licenseKey) === "accepted";
    if (artifact.license_acceptance_required && !licenseAccepted) {
      licenseAccepted = window.confirm(`下载 ${artifact.model?.display_name ?? artifact.id} 前，请确认你已阅读并同意其使用条款。\n\n${artifact.license_url}`);
      if (!licenseAccepted) return;
      localStorage.setItem(licenseKey, "accepted");
    }
    setStates((previous) => ({
      ...previous,
      [artifact.id]: { phase: "queued", downloaded_bytes: 0, total_bytes: 0 },
    }));
    try {
      const installed = await api.installRuntimeArtifact(artifact.id, undefined, licenseAccepted);
      setArtifacts((previous) => previous.map((item) => item.id === installed.id ? installed : item));
    } catch (error) {
      setStates((previous) => ({
        ...previous,
        [artifact.id]: { ...previous[artifact.id], phase: "failed", error: String(error) },
      }));
    }
  }, []);

  const pause = useCallback(async (artifactId: string) => {
    try {
      await api.cancelRuntimeArtifactDownload(artifactId);
    } catch (error) {
      setStates((previous) => ({
        ...previous,
        [artifactId]: { ...previous[artifactId], phase: "failed", error: String(error) },
      }));
    }
  }, []);

  const startLocalAi = useCallback(async (modelId: string, contextTokens?: number) => {
    setLocalAiBusy(true);
    setLocalAiError("");
    try {
      setLocalAiStatus(await api.startLocalAi(modelId, contextTokens));
    } catch (error) {
      setLocalAiError(String(error));
      void api.getLocalAiStatus().then(setLocalAiStatus).catch(() => undefined);
    } finally {
      setLocalAiBusy(false);
    }
  }, []);

  const stopLocalAi = useCallback(async () => {
    setLocalAiBusy(true);
    setLocalAiError("");
    try {
      setLocalAiStatus(await api.stopLocalAi());
    } catch (error) {
      setLocalAiError(String(error));
    } finally {
      setLocalAiBusy(false);
    }
  }, []);

  const addUserModel = useCallback(async () => {
    const url = addUrl.trim();
    if (!url) {
      setAddError(t("settings.runtime.add_model_url_required"));
      return;
    }
    const label = addName.trim() || url.split("/").filter(Boolean).pop() || url;
    setAddBusy(true);
    setAddError("");
    setPendingModel({ id: "pending", label });
    try {
      await api.installUserModel(url, addName.trim() || undefined);
      setAddUrl("");
      setAddName("");
      setAddOpen(false);
      await load();
    } catch (error) {
      setAddError(String(error));
    } finally {
      setAddBusy(false);
      setPendingModel(null);
    }
  }, [addName, addUrl, load, t]);

  const removeUserModel = useCallback(async (artifact: RuntimeArtifactStatus) => {
    const name = artifact.model?.display_name ?? artifact.id;
    if (!window.confirm(t("settings.runtime.remove_model_confirm", { name }))) return;
    try {
      await api.removeUserModel(artifact.id);
      await load();
    } catch (error) {
      setLocalAiError(String(error));
    }
  }, [load, t]);

  const installedCount = useMemo(() => artifacts.filter((artifact) => artifact.installed).length, [artifacts]);
  const runnerInstalled = useMemo(() => artifacts.some((artifact) => artifact.kind === "llama_cpp" && artifact.installed), [artifacts]);
  const runningModelId = localAiStatus?.state === "ready" ? localAiStatus.model_id : undefined;

  return (
    <SettingsTabShell>
      <SettingsTabHeader
        title={t("settings.runtime.title")}
        description={t("settings.runtime.subtitle")}
        actions={
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => { setAddOpen((previous) => !previous); setAddError(""); }}
              className={settingsHeaderActionClass}
            >
              <Plus size={12} />
              {t("settings.runtime.add_model")}
            </button>
            <button
              type="button"
              onClick={() => { void load(true); void api.getLocalAiStatus().then(setLocalAiStatus).catch((error) => setLocalAiError(String(error))); }}
              disabled={loading}
              className={settingsHeaderActionClass}
            >
              <RefreshCw size={12} className={loading ? "animate-spin" : ""} />
              {t("settings.runtime.refresh")}
            </button>
          </div>
        }
      />

      <div className="flex items-center gap-2 rounded-xl border border-primary/15 bg-primary/5 px-4 py-3 text-xs text-on-surface-variant">
        <ShieldCheck size={16} className="shrink-0 text-primary" />
        {t("settings.runtime.trust_note")}
      </div>

      {addOpen && (
        <div className="rounded-xl border border-outline-variant/30 bg-surface-container/40 p-4">
          <p className="text-xs font-medium text-on-surface">{t("settings.runtime.add_model")}</p>
          <p className="mt-1 text-2xs text-on-surface-variant/70">{t("settings.runtime.add_model_hint")}</p>
          <div className="mt-3 flex flex-col gap-2 sm:flex-row">
            <input
              value={addUrl}
              onChange={(event) => setAddUrl(event.target.value)}
              placeholder={t("settings.runtime.add_model_url")}
              disabled={addBusy}
              spellCheck={false}
              className="min-w-0 flex-1 rounded-lg border border-outline-variant/35 bg-surface px-3 py-2 text-xs text-on-surface disabled:opacity-60"
            />
            <input
              value={addName}
              onChange={(event) => setAddName(event.target.value)}
              placeholder={t("settings.runtime.add_model_name")}
              disabled={addBusy}
              className="w-full rounded-lg border border-outline-variant/35 bg-surface px-3 py-2 text-xs text-on-surface disabled:opacity-60 sm:w-48"
            />
          </div>
          {addError && <p className="mt-2 break-words text-2xs text-error">{addError}</p>}
          <div className="mt-3 flex items-center gap-2">
            <button
              type="button"
              onClick={() => void addUserModel()}
              disabled={addBusy}
              className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-on-primary hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {addBusy ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
              {t("settings.runtime.add_model_submit")}
            </button>
            <button
              type="button"
              onClick={() => { setAddOpen(false); setAddError(""); }}
              disabled={addBusy}
              className="rounded-lg border border-outline-variant/35 px-3 py-1.5 text-xs font-medium text-on-surface hover:bg-surface-container disabled:opacity-60"
            >
              {t("settings.runtime.add_model_cancel")}
            </button>
          </div>
        </div>
      )}

      {(runningModelId || localAiStatus?.state === "starting" || localAiError || localAiStatus?.state === "failed" || localAiStatus?.state === "crashed") && (
        <div className="rounded-xl border border-outline-variant/25 bg-surface-container/30 px-4 py-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className={localAiError || localAiStatus?.error ? "text-error" : "text-on-surface-variant"}>
              {runningModelId
                ? t("settings.runtime.local_ai_running", { model: localAiStatus?.alias ?? runningModelId })
                : localAiStatus?.state === "starting"
                  ? t("settings.runtime.local_ai_starting", { model: localAiStatus.alias ?? localAiStatus.model_id ?? "" })
                  : localAiError || localAiStatus?.error}
            </div>
            {(runningModelId || localAiStatus?.state === "starting") && <button type="button" disabled={localAiBusy} onClick={() => void stopLocalAi()} className="inline-flex items-center gap-1.5 rounded-lg border border-outline-variant/35 px-3 py-1.5 text-xs font-medium text-on-surface hover:bg-surface-container disabled:opacity-50"><Square size={14} />{t("settings.runtime.stop_local_ai")}</button>}
          </div>
          {!!localAiStatus?.recent_logs.length && <details className="mt-2 text-2xs text-on-surface-variant" open={localAiStatus.state === "starting"}>
            <summary className="cursor-pointer select-none">{t("settings.runtime.startup_logs")}</summary>
            <pre className="mt-1 max-h-36 overflow-auto whitespace-pre-wrap break-words rounded bg-surface-container-high p-2 font-mono text-2xs">{localAiStatus.recent_logs.join("\n")}</pre>
          </details>}
        </div>
      )}

      {loading ? (
        <div className="flex items-center gap-2 py-8 text-xs text-on-surface-variant/60"><Loader2 size={15} className="animate-spin" />{t("settings.runtime.loading")}</div>
      ) : catalogError ? (
        <div className="rounded-xl border border-error/25 bg-error/5 p-4 text-xs text-error">
          <p className="font-medium">{t("settings.runtime.catalog_unavailable")}</p>
          <p className="mt-1 break-words opacity-80">{catalogError}</p>
        </div>
      ) : (
        <section className="space-y-3">
          <div className="text-xs text-on-surface-variant/60">{t("settings.runtime.summary", { installed: installedCount, total: artifacts.length })}</div>
          {pendingModel && (() => {
            const state = states[pendingModel.id];
            const percent = state?.total_bytes ? Math.min(100, Math.round(state.downloaded_bytes / state.total_bytes * 100)) : 0;
            return (
              <article className="rounded-xl border border-primary/25 bg-surface-container/40 p-4">
                <div className="flex items-start gap-3">
                  <div className="mt-0.5 text-primary"><Download size={17} /></div>
                  <div className="min-w-0 flex-1">
                    <h3 className="text-sm font-semibold text-on-surface">{t("settings.runtime.add_model_downloading", { name: pendingModel.label })}</h3>
                    <div className="mt-3" aria-live="polite">
                      <div className="mb-1 flex justify-between text-2xs text-on-surface-variant">
                        <span>{t("settings.runtime.downloading")}</span>
                        <span>{state?.total_bytes ? `${bytes(state.downloaded_bytes)} / ${bytes(state.total_bytes)} (${percent}%)` : bytes(state?.downloaded_bytes ?? 0)}</span>
                      </div>
                      <div className="h-1.5 overflow-hidden rounded-full bg-outline-variant/20" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}><div className="h-full rounded-full bg-primary transition-[width]" style={{ width: `${percent}%` }} /></div>
                    </div>
                  </div>
                </div>
              </article>
            );
          })()}
          {artifacts.map((artifact) => {
            const state = states[artifact.id];
            const busy = state?.phase === "queued" || state?.phase === "downloading" || state?.phase === "verifying";
            const percent = state?.total_bytes ? Math.min(100, Math.round(state.downloaded_bytes / state.total_bytes * 100)) : 0;
            const status = artifact.installed ? "installed" : state?.phase ?? "not_installed";
            const label = artifact.model?.display_name ?? artifactLabel(artifact.id, t);
            const description = artifactDescription(artifact.id, t);
            const isModel = artifact.kind === "model";
            const isRunningThisModel = runningModelId === artifact.id;
            const isStartingThisModel = localAiStatus?.state === "starting" && localAiStatus.model_id === artifact.id;
            const maxContext = artifact.model?.max_context_tokens ?? 8192;
            const selectedContext = contextByModel[artifact.id] ?? 0;
            const contextOptions = [8192, 16384, 32768, 65536, 131072, 262144].filter((value) => value <= maxContext);
            return (
              <article key={artifact.id} className="rounded-xl border border-outline-variant/25 bg-surface-container/30 p-4">
                <div className="flex items-start gap-3">
                  <div className="mt-0.5 text-primary"><Download size={17} /></div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <h3 className="text-sm font-semibold text-on-surface">{label}</h3>
                      {artifact.user_defined && <span className="rounded-full bg-surface-container-high px-2 py-0.5 text-2xs text-on-surface-variant">{t("settings.runtime.user_model")}</span>}
                    </div>
                    {description && <p className="mt-1 text-2xs text-on-surface-variant/60">{description}</p>}
                    {artifact.recommendation && <p className={artifact.recommendation.level === "not_recommended" ? "mt-1 text-2xs text-error" : "mt-1 text-2xs text-on-surface-variant/60"}>{artifact.recommendation.reasons.join("；")}</p>}
                    {busy && (
                      <div className="mt-3" aria-live="polite">
                        <div className="mb-1 flex justify-between text-2xs text-on-surface-variant"><span>{state.phase === "queued" ? t("settings.runtime.queued") : state.phase === "verifying" ? t("settings.runtime.verifying") : t("settings.runtime.downloading")}</span><span>{state.total_bytes ? `${bytes(state.downloaded_bytes)} / ${bytes(state.total_bytes)} (${percent}%)` : t("settings.runtime.waiting")}</span></div>
                        <div className="h-1.5 overflow-hidden rounded-full bg-outline-variant/20" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}><div className="h-full rounded-full bg-primary transition-[width]" style={{ width: `${percent}%` }} /></div>
                      </div>
                    )}
                    {status === "paused" && <p className="mt-2 text-2xs text-on-surface-variant/70">{t("settings.runtime.paused")}</p>}
                    {artifact.kind !== "model" && artifact.verification_pending && <p className="mt-2 text-2xs text-on-surface-variant/70">{t("settings.runtime.verifying_background")}</p>}
                    {status === "failed" && (
                      <div className="mt-2 text-2xs text-error">
                        <p className="flex items-start gap-1.5"><XCircle size={13} className="mt-0.5 shrink-0" />{t("settings.runtime.failed")}</p>
                        {import.meta.env.DEV && state?.error && (
                          <details className="mt-2 text-on-surface-variant">
                            <summary className="cursor-pointer select-none text-2xs">{t("settings.runtime.diagnostic_details")}</summary>
                            <pre className="mt-1 max-h-32 overflow-auto whitespace-pre-wrap break-words rounded bg-surface-container-high p-2 font-mono text-2xs">{state.error}</pre>
                          </details>
                        )}
                      </div>
                    )}
                  </div>
                  <div className="shrink-0">
                    {artifact.installed && isModel ? (
                      <div className="flex items-center gap-2">
                        <span className="inline-flex items-center gap-1 text-xs text-emerald-600"><CheckCircle2 size={15} />{t("settings.runtime.installed")}</span>
                        {artifact.user_defined && !isRunningThisModel && (
                          <button type="button" disabled={localAiBusy} onClick={() => void removeUserModel(artifact)} title={t("settings.runtime.remove_model")} aria-label={t("settings.runtime.remove_model")} className="rounded-lg border border-outline-variant/35 p-1.5 text-on-surface-variant hover:bg-error/10 hover:text-error disabled:opacity-50"><Trash2 size={14} /></button>
                        )}
                        {isRunningThisModel ? <button type="button" disabled={localAiBusy} onClick={() => void stopLocalAi()} className="inline-flex items-center gap-1.5 rounded-lg border border-outline-variant/35 px-3 py-1.5 text-xs font-medium text-on-surface hover:bg-surface-container disabled:opacity-50"><Square size={14} />{t("settings.runtime.stop_local_ai")}</button> : <><select value={selectedContext} onChange={(event) => setContextByModel((previous) => ({ ...previous, [artifact.id]: Number(event.target.value) }))} className="rounded-lg border border-outline-variant/35 bg-surface px-2 py-1.5 text-xs text-on-surface" aria-label="本地模型上下文长度"><option value={0}>自动（推荐）</option>{contextOptions.map((value) => <option key={value} value={value}>{value / 1024}K</option>)}</select><button type="button" disabled={localAiBusy || isStartingThisModel || !runnerInstalled} onClick={() => void startLocalAi(artifact.id, selectedContext || undefined)} title={!runnerInstalled ? t("settings.runtime.runner_required") : undefined} className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-on-primary hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-50">{localAiBusy || isStartingThisModel ? <Loader2 size={14} className="animate-spin" /> : <Play size={14} />}{isStartingThisModel ? t("settings.runtime.starting") : t("settings.runtime.start_local_ai")}</button></>}
                      </div>
                    ) : artifact.installed ? <span className="inline-flex items-center gap-1 text-xs text-emerald-600"><CheckCircle2 size={15} />{t("settings.runtime.installed")}</span> : artifact.verification_pending ? <span className="inline-flex items-center gap-1 text-xs text-on-surface-variant"><Loader2 size={15} className="animate-spin" />{t("settings.runtime.verifying")}</span> : (
                      <div className="flex items-center gap-2">
                        {busy && <button type="button" onClick={() => void pause(artifact.id)} className="inline-flex items-center gap-1.5 rounded-lg border border-outline-variant/35 px-3 py-1.5 text-xs font-medium text-on-surface hover:bg-surface-container"><Pause size={14} />{t("settings.runtime.pause")}</button>}
                        {!busy && <button type="button" onClick={() => void install(artifact)} className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-on-primary hover:bg-primary/90">
                          {status === "failed" || status === "paused" ? <RotateCcw size={14} /> : <Download size={14} />}
                          {status === "paused" ? t("settings.runtime.resume") : status === "failed" ? t("settings.runtime.retry") : t("settings.runtime.install")}
                        </button>}
                      </div>
                    )}
                  </div>
                </div>
              </article>
            );
          })}
        </section>
      )}
    </SettingsTabShell>
  );
}
