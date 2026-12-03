import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { listen } from "@tauri-apps/api/event";
import { Cloud, Download, Info, Mic, Power, RefreshCw, Save, Volume2, Waves, X } from "lucide-react";
import { api } from "../../lib/tauri";
import { applyVoiceConfig, getVoiceContext, setVoiceConfig, voiceConfigPending, voiceConnection, voiceDownloadModels, voiceFetch, voiceInstallEngine, voiceModels, voiceSpeakers, voiceStatus, type LocalVoiceModels, type VoiceConfig, type VoiceContext, type VoiceSpeaker, type VoiceStatus } from "../../lib/voice/client";
import { resumeVoice, stopVoice, testVoiceOutput, useVoiceStore, type VoiceTone } from "../../lib/voice/controller";
import { probeEcho } from "../../lib/voice/echoProbeRuntime";
import type { EchoProbePhase, EchoProbeResult } from "../../lib/voice/echoProbe";
import { VoiceControls } from "../agent/VoiceControls";
import { SettingsTabHeader, SettingsTabShell } from "./SettingsTabLayout";
import { useI18n, useT, type I18nKey } from "../../i18n";
import { LANGUAGE_LABEL_KEYS, previewLanguageCode, previewScript, speakerLanguages } from "../../lib/voice/preview";

// 实心主按钮沿用项目既有写法（SettingsGitTab / SettingsLlmTab 的 bg-primary text-on-primary）。
const btn = "inline-flex items-center justify-center gap-1.5 rounded-md border border-outline-variant/40 bg-surface px-3.5 py-2 text-xs text-on-surface transition-colors hover:border-outline-variant/60 hover:bg-surface-container disabled:cursor-not-allowed disabled:opacity-40";
const btnPrimary = "inline-flex items-center justify-center gap-1.5 rounded-md bg-primary px-3.5 py-2 text-xs font-medium text-on-primary shadow-sm transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40";
const inputCls = "w-full rounded-md border border-outline-variant/25 bg-surface-container-lowest px-3 py-2 text-xs text-on-surface outline-none transition-colors focus:border-primary/45 disabled:opacity-50";

/** 语气值是发给语音服务的协议字段（中文枚举），只翻译显示名，value 保持不变。 */
const TONE_KEYS: Record<VoiceTone, I18nKey> = {
  "自然": "settings.voice.tone_natural",
  "疑问": "settings.voice.tone_question",
  "惊喜": "settings.voice.tone_surprise",
  "轻松": "settings.voice.tone_relaxed",
  "认真": "settings.voice.tone_serious",
  // 情绪派生的三档（REQ-EMO-2）：只用于试听，正常对话里由后端按情绪选。
  "不悦": "settings.voice.tone_upset",
  "低落": "settings.voice.tone_low",
  "兴奋": "settings.voice.tone_excited",
};

export function SettingsVoiceTab() {
  const t = useT();
  const locale = useI18n((state) => state.locale);
  const [context, setContext] = useState<VoiceContext | null>(null);
  const [config, setConfig] = useState<VoiceConfig | null>(null);
  const [runtime, setRuntime] = useState<VoiceStatus | null>(null);
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [draft, setDraft] = useState("");
  const [testTone, setTestTone] = useState<VoiceTone>("自然");
  const [echo, setEcho] = useState<EchoProbeResult | null>(null);
  const [echoBusy, setEchoBusy] = useState(false);
  const [echoPhase, setEchoPhase] = useState<EchoProbePhase | null>(null);
  const [models, setModels] = useState<LocalVoiceModels | null>(null);
  // 音色候选（REQ-313）：拉不到就留空数组，控件退化成普通文本框，不挡保存。
  const [speakers, setSpeakers] = useState<VoiceSpeaker[]>([]);
  const [testOpen, setTestOpen] = useState(false);
  // null = 跟随当前实际在用的后端；用户点过页签后固定。
  const [tabOverride, setTabOverride] = useState<"doubao" | "local" | null>(null);
  const speech = useVoiceStore();
  async function refresh() {
    const saved = await getVoiceContext();
    setContext(saved); setConfig(saved.config);
    setRuntime(await voiceStatus().catch(() => null));
    setModels(await voiceModels().catch(() => null));
    setSpeakers((await voiceSpeakers().catch(() => null))?.speakers ?? []);
  }
  useEffect(() => {
    let disposed = false;
    const subscription = listen("voice-config-changed", () => { if (!disposed) void refresh().catch(() => undefined); });
    void refresh().catch((error) => {
      if (disposed) return;
      const reason = typeof error === "string" ? error : error instanceof Error ? error.message : "";
      setMessage(reason === "untrusted voice UI"
        ? t("settings.voice.load_failed_untrusted")
        : t("settings.voice.load_failed"));
    });
    return () => { disposed = true; void subscription.then((unlisten) => unlisten()); stopVoice("voice-settings-test"); };
  }, []);
  // 下载或安装期间轮询进度；结束后自动停止。
  const polling = Boolean(models?.download.running || models?.engine_install.running);
  useEffect(() => {
    if (!polling) return;
    const timer = window.setInterval(() => {
      void voiceModels().then(setModels).catch(() => undefined);
    }, 800);
    return () => window.clearInterval(timer);
  }, [polling]);

  async function action(work: () => Promise<void>) {
    setBusy(true); setMessage("");
    try { await work(); await refresh(); }
    catch (error) { setMessage(typeof error === "string" ? error : error instanceof Error ? error.message : t("settings.voice.action_failed")); }
    finally { setBusy(false); }
  }
  if (!config || !context) return <p className="text-sm text-on-surface-variant" role="status">{message || t("settings.voice.loading")}</p>;
  // 只比较"需要重启才生效"的字段，且逐字段比。不能用全量 JSON.stringify：
  // 后端 model_dump() 可能带前端没有的字段（如 doubao.fallback_speaker），
  // 那样两边永远不相等，pending 恒为真、测试按钮永远点不了。
  const configStale = !runtime || voiceConfigPending(config, runtime);
  const switchStale = !runtime || config.enabled !== runtime.enabled;
  const pending = configStale || switchStale || (!!runtime && config.narration_enabled !== runtime.narration_enabled);
  const tested = (value?: string) => value === "verified" ? t("settings.voice.test_verified") : value === "failed" ? t("settings.voice.test_failed") : t("settings.voice.test_untested");
  const usesDoubao = config.asr_provider === "doubao" || config.tts_provider === "doubao";
  // 测试只要求服务能接请求；旁白开关差异不该锁住测试。
  const ready = context.allowed && !configStale && !!runtime?.enabled && (!usesDoubao || runtime.key_loaded);
  // 只用本地引擎时不该被豆包的 Key 卡住。
  const saveBlocked = busy || !context.allowed || (usesDoubao && !context.key_saved);
  // 测试区按钮共用一个 ready 门控；灰掉时必须说清是哪一条没满足，否则用户只能猜。
  const blocked = !context.allowed ? t("settings.voice.candidate_blocked")
    : !runtime ? t("settings.voice.blocked_not_ready")
    : !config.enabled ? t("settings.voice.blocked_disabled")
    : configStale ? t("settings.voice.blocked_stale")
    : !runtime.enabled ? t("settings.voice.blocked_not_applied")
    : usesDoubao && !runtime.key_loaded ? t("settings.voice.blocked_key")
    : "";
  // 试听语言：跟音色能读的语种走，界面语言只在交集里优先。两者不同时弹层会说明原因，
  // 否则「选了英语音色却听到中文」看起来像 bug。
  // 本地 Kokoro 只读中英，台词按引擎能力选；豆包按音色语种选——拿读不了的语言试听会被换成备用音色。
  const auditionLanguages = config.tts_provider === "local"
    ? ["zh", "en_us"]
    : speakerLanguages(config.doubao.speaker, speakers);
  const uiLanguage = previewLanguageCode([], locale);
  const previewLanguage = previewLanguageCode(auditionLanguages, locale);
  // Tab 默认停在当前实际在用的那一侧：输入输出都用本地就落在本地引擎。
  const tab = tabOverride ?? (config.asr_provider === "local" && config.tts_provider === "local" ? "local" : "doubao");
  async function toggle(field: "enabled" | "narration_enabled", enabled: boolean) {
    if (!config) return;
    const next = { ...config, [field]: enabled };
    await setVoiceConfig(next);
    // Closing takes effect immediately, even while a changed Key/resource awaits restart.
    if (!enabled) {
      stopVoice();
      const connection = await voiceConnection();
      const active: VoiceStatus = await (await voiceFetch(connection, "/status")).json();
      await voiceFetch(connection, "/control", {
        enabled: field === "enabled" ? false : active.enabled,
        narration_enabled: field === "narration_enabled" ? false : active.narration_enabled,
      });
    }
  }
  function closeTest() {
    stopVoice("voice-settings-test");
    setTestOpen(false);
  }
  return <SettingsTabShell>
    <SettingsTabHeader
      title={t("settings.voice.title")}
      description={t("settings.voice.subtitle")}
      actions={<>
        <Pill tone={runtime ? "ok" : "warn"} label={runtime ? t("settings.voice.status_online") : t("settings.voice.status_offline")} />
        <Pill tone={runtime?.key_loaded ? "ok" : "idle"} label={runtime?.key_loaded ? t("settings.voice.key_loaded") : t("settings.voice.key_not_loaded")} />
        <Pill tone={pending ? "warn" : "ok"} label={pending ? t("settings.voice.config_pending") : t("settings.voice.config_applied")} />
      </>}
    />

    <Card icon={<Power size={14} />} title={t("settings.voice.behavior_title")}>
      <div className="space-y-2">
        <Switch label={t("settings.voice.enable_switch")} checked={config.enabled} disabled={busy || !context.allowed}
          onChange={(next) => void action(() => toggle("enabled", next))} />
        <Switch label={t("settings.voice.narration_switch")} checked={config.narration_enabled} disabled={busy || !context.allowed}
          onChange={(next) => void action(() => toggle("narration_enabled", next))} />
      </div>
      <Hint>{t("settings.voice.behavior_hint")}</Hint>
    </Card>

    <Card icon={<Waves size={14} />} title={t("settings.voice.source_title")}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t("settings.voice.input_label")}>
          <select className={inputCls} value={config.asr_provider} disabled={busy || !context.allowed}
            onChange={(event) => setConfig({ ...config, asr_provider: event.target.value as VoiceConfig["asr_provider"] })}>
            <option value="doubao">{t("settings.voice.asr_doubao")}</option>
            <option value="local">{t("settings.voice.asr_local")}</option>
          </select>
        </Field>
        <Field label={t("settings.voice.output_label")}>
          <select className={inputCls} value={config.tts_provider} disabled={busy || !context.allowed}
            onChange={(event) => setConfig({ ...config, tts_provider: event.target.value as VoiceConfig["tts_provider"] })}>
            <option value="doubao">{t("settings.voice.tts_doubao")}</option>
            <option value="local">{t("settings.voice.tts_local")}</option>
          </select>
        </Field>
      </div>
      <Hint>{t("settings.voice.source_hint")}</Hint>
      {!context.allowed && <p role="status" className="rounded-md border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-2xs text-amber-600">{t("settings.voice.candidate_blocked")}</p>}
    </Card>

    {/* 「来源」决定用哪个后端，Tab 只承载被选中那一侧的详细配置，避免两处入口管同一件事。 */}
    <div className="relative">
      {/* tabs-lift：tab 行整体下移 1px 压在面板上边缘，选中项去掉底边框并与面板同底色，
          那 1px 边框就被盖住，视觉上 tab 与内容共用一个轮廓。 */}
      <div role="tablist" aria-label={t("settings.voice.tabs_aria")} className="relative z-10 -mb-px flex flex-wrap items-end gap-1">
        <TabButton active={tab === "doubao"} icon={<Cloud size={13} />} label={t("settings.voice.tab_doubao")}
          meta={<Pill tone={context.key_saved ? "ok" : "idle"} label={context.key_saved ? t("settings.voice.key_saved") : t("settings.voice.key_unsaved")} />}
          onClick={() => setTabOverride("doubao")} />
        <TabButton active={tab === "local"} icon={<Download size={13} />} label={t("settings.voice.tab_local")}
          meta={<Pill tone={models?.engine_ready ? "ok" : "warn"} label={models?.engine_ready ? t("settings.voice.engine_ready") : t("settings.voice.engine_missing")} />}
          onClick={() => setTabOverride("local")} />
      </div>
      <div className="space-y-3.5 rounded-xl border border-outline-variant/25 bg-surface px-4 py-4">
        {tab === "doubao" ? <>
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <h4 className="text-sm font-semibold text-on-surface">{t("settings.voice.credentials_title")}</h4>
            <span className="text-2xs text-on-surface-variant/45">{context.key_saved ? t("settings.voice.credentials_saved") : t("settings.voice.credentials_unsaved")} · {runtime?.key_loaded ? t("settings.voice.credentials_loaded") : t("settings.voice.credentials_not_loaded")}</span>
          </div>
          <Field label={t("settings.voice.api_key")} hint={t("settings.voice.api_key_hint")}>
            <input type="password" autoComplete="off" aria-label={t("settings.voice.api_key_aria")} className={inputCls}
              value={key} onChange={(event) => setKey(event.target.value)} />
          </Field>
          <div className="flex flex-wrap gap-2">
            <button className={btnPrimary} disabled={busy || !key.trim() || !context.allowed} onClick={() => void action(async () => { await api.setApiKey("voice_doubao", key.trim()); setKey(""); stopVoice(); })}>{t("settings.voice.save_key")}</button>
            <button className={btn} disabled={busy || !context.key_saved || !context.allowed} onClick={() => void action(async () => {
              stopVoice();
              const connection = await voiceConnection().catch(() => null);
              if (connection) await voiceFetch(connection, "/control", { enabled: false, narration_enabled: false });
              await api.deleteApiKey("voice_doubao"); setKey("");
            })}>{t("settings.voice.delete_key")}</button>
          </div>

          <div className="h-px bg-outline-variant/15" />

          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("settings.voice.asr_model")} hint={t("settings.voice.asr_model_hint")}>
              <select className={inputCls} value={config.doubao.asr_resource_id}
                onChange={(event) => setConfig({ ...config, doubao: { ...config.doubao, asr_resource_id: event.target.value } })}>
                <option value="volc.seedasr.sauc.duration">{t("settings.voice.asr_resource_duration")}</option>
                <option value="volc.seedasr.sauc.concurrent">{t("settings.voice.asr_resource_concurrent")}</option>
              </select>
            </Field>
            <Field label={t("settings.voice.tts_model")} hint={t("settings.voice.tts_model_hint")}>
              <div className="flex h-[34px] items-center rounded-md border border-outline-variant/20 bg-surface-container/40 px-3 font-mono text-xs text-on-surface-variant/70">seed-tts-2.0</div>
            </Field>
          </div>
          <SpeakerPicker label={t("settings.voice.speaker")} hint={t("settings.voice.speaker_hint")}
            value={config.doubao.speaker} speakers={speakers} disabled={busy || !context.allowed}
            onChange={(next) => setConfig({ ...config, doubao: { ...config.doubao, speaker: next } })} />
          <Hint>{t("settings.voice.speaker_note")}</Hint>
        </> : <>
          <div className="space-y-1 text-2xs text-on-surface-variant/50">
            <p>{t("settings.voice.interpreter", { state: models?.engine_ready ? t("settings.voice.interpreter_ready") : t("settings.voice.interpreter_missing") })}</p>
            <p className="break-all">{t("settings.voice.models_root", { path: models?.models_root ?? "…" })}</p>
          </div>
          {models ? <div className="divide-y divide-outline-variant/10 overflow-hidden rounded-lg border border-outline-variant/15">
            {Object.values(models.models).map((model) => (
              <div key={model.key} className="flex items-center justify-between gap-3 px-3 py-2 text-xs">
                <span className="min-w-0 truncate">{model.display_name}</span>
                <span className={`shrink-0 text-2xs ${model.ready ? "text-emerald-600" : "text-amber-600"}`}>
                  {model.ready
                    ? t("settings.voice.model_ready", { mb: (model.total_bytes / 1048576).toFixed(0) })
                    : t("settings.voice.model_missing", { count: model.missing.length })}
                </span>
              </div>
            ))}
          </div> : <p className="text-2xs text-on-surface-variant/50">{t("settings.voice.models_unavailable")}</p>}
          {models?.download.running && <div className="space-y-1">
            <p className="text-2xs">{t("settings.voice.downloading", { model: models.download.model || "…", file: models.download.file })}</p>
            <div className="h-1.5 w-full overflow-hidden rounded bg-surface-container">
              <div className="h-full bg-primary transition-all"
                style={{ width: `${models.download.total > 0 ? Math.min(100, (models.download.downloaded / models.download.total) * 100) : 0}%` }} />
            </div>
            <p className="text-2xs text-on-surface-variant/50">
              {(models.download.downloaded / 1048576).toFixed(1)} / {(models.download.total / 1048576).toFixed(0)} MB
            </p>
          </div>}
          {models?.download.phase === "failed" && <p role="alert" className="text-2xs text-red-500">{t("settings.voice.download_failed", { error: models.download.error })}</p>}
          {models?.download.phase === "done" && !models.download.running && <p role="status" className="text-2xs text-emerald-600">{t("settings.voice.models_done")}</p>}
          {models && !models.engine_ready && <p role="status" className="text-2xs text-amber-600">{t("settings.voice.engine_not_installed")}</p>}
          {models?.engine_install.running && <p role="status" className="text-2xs text-on-surface-variant/50">
            {models.engine_install.message || t("settings.voice.engine_preparing")}
          </p>}
          {models?.engine_install.phase === "failed" && <p role="alert" className="text-2xs text-red-500">{t("settings.voice.engine_failed", { error: models.engine_install.error })}</p>}
          <div className="flex flex-wrap gap-2">
            <button className={btn} disabled={busy || !context.allowed || Boolean(models?.engine_install.running)}
              onClick={() => void action(async () => { await voiceInstallEngine(); setModels(await voiceModels()); })}>
              {models?.engine_ready ? t("settings.voice.engine_recheck") : t("settings.voice.engine_install")}
            </button>
            <button className={btn} disabled={busy || !context.allowed || Boolean(models?.download.running)}
              onClick={() => void action(async () => { await voiceDownloadModels(); setModels(await voiceModels()); })}>
              {models?.download.running ? t("settings.voice.downloading_short") : t("settings.voice.download_models")}
            </button>
            <button className={btn} onClick={() => void voiceModels().then(setModels).catch(() => setMessage(t("settings.voice.models_unavailable")))}>
              <RefreshCw size={11} />{t("settings.voice.refresh_models")}
            </button>
          </div>
          <Hint>{t("settings.voice.models_hint")}</Hint>
        </>}
      </div>
    </div>

    {/* 保存是全局动作（作用于整个语音配置），所以不放进任一 Tab，单独做一条显眼的主操作区。 */}
    <div className="rounded-xl border border-primary/30 bg-surface p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-on-surface">{pending ? t("settings.voice.pending_title") : t("settings.voice.applied_title")}</p>
          <p className="mt-1 text-2xs leading-relaxed text-on-surface-variant/55">
            {pending ? t("settings.voice.pending_body") : t("settings.voice.applied_body")}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <button className={`${btn} h-10 px-4 text-sm`}
            disabled={busy || !context.allowed || (usesDoubao && !config.doubao.speaker.trim())}
            onClick={() => void action(async () => { await setVoiceConfig(config); setMessage(t("settings.voice.saved_message")); })}>{t("settings.voice.save_only")}</button>
          <button className={`${btnPrimary} h-10 px-5 text-sm font-semibold`} disabled={saveBlocked}
            onClick={() => void action(async () => { await setVoiceConfig(config); stopVoice(); await applyVoiceConfig(); setMessage(t("settings.voice.applied_message")); })}>
            <Save size={15} />{t("settings.voice.save_apply")}
          </button>
        </div>
      </div>
    </div>

    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-outline-variant/20 bg-surface-container/20 px-4 py-3">
      <div className="min-w-0">
        <p className="text-xs font-medium text-on-surface">{t("settings.voice.test_title")}</p>
        <p className="mt-0.5 text-2xs leading-relaxed text-on-surface-variant/50">{t("settings.voice.test_body")}</p>
      </div>
      <button className={btnPrimary} onClick={() => setTestOpen(true)}><Mic size={11} />{t("settings.voice.test_open")}</button>
    </div>

    {message && <p role="status" className="rounded-lg border border-primary/20 bg-primary/5 px-3 py-2 text-xs text-primary">{message}</p>}

    {testOpen && <div className="fixed inset-0 z-[400] flex items-center justify-center bg-black/25 p-6 backdrop-blur-[2px]"
      role="dialog" aria-modal="true" aria-label={t("settings.voice.test_title")} onClick={closeTest}>
      <div className="max-h-[85vh] w-full max-w-lg overflow-y-auto rounded-xl border border-outline-variant/20 bg-surface p-5 shadow-2xl"
        onClick={(event) => event.stopPropagation()}>
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Mic size={15} className="text-primary" />
            <h3 className="text-sm font-semibold text-on-surface">{t("settings.voice.test_title")}</h3>
          </div>
          <button aria-label={t("settings.voice.test_close")} onClick={closeTest}
            className="rounded-md p-1 text-on-surface-variant/50 transition-colors hover:bg-surface-container hover:text-on-surface">
            <X size={15} />
          </button>
        </div>
        <div className="mt-3 space-y-3">
          <div className="flex flex-wrap items-center gap-1.5">
            <Pill tone={runtime?.asr === "verified" ? "ok" : "idle"} label={t("settings.voice.test_input_pill", { state: tested(runtime?.asr) })} />
            <Pill tone={runtime?.tts === "verified" ? "ok" : "idle"} label={t("settings.voice.test_output_pill", { state: tested(runtime?.tts) })} />
          </div>
          {blocked && <p role="status" className="rounded-md border border-amber-500/25 bg-amber-500/5 px-3 py-2 text-2xs leading-relaxed text-amber-600">{blocked}</p>}
          <p className="text-2xs leading-relaxed text-on-surface-variant/50">{t("settings.voice.test_hint")}</p>
          <VoiceControls test conversationId="voice-settings-test" draft={draft}
            onDraft={(text) => {
              setDraft(text);
              // 服务端在 /asr 成功时就置了 verified，但这里不重新拉取的话，
              // 「输入」会一直停在「尚未测试」，看起来像没测通。
              void voiceStatus().then(setRuntime).catch(() => undefined);
            }} disabled={!ready || busy} />
          {draft && <p className="rounded-md bg-surface-container px-3 py-2 text-xs whitespace-pre-wrap">{draft}</p>}
          <Field label={t("settings.voice.tone_label")} hint={t("settings.voice.tone_hint")}>
            <select aria-label={t("settings.voice.tone_aria")} className={inputCls} value={testTone}
              disabled={!ready || busy} onChange={(event) => setTestTone(event.target.value as VoiceTone)}>
              {(["自然", "疑问", "惊喜", "轻松", "认真"] as const).map((tone) => <option key={tone} value={tone}>{t(TONE_KEYS[tone])}</option>)}
            </select>
          </Field>
          <Hint>{t("settings.voice.tone_note")}</Hint>
          {previewLanguage !== uiLanguage && (
            <p className="text-2xs leading-relaxed text-on-surface-variant/50">
              {t("settings.voice.test_language", { language: t(LANGUAGE_LABEL_KEYS[previewLanguage]) })}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <button className={btnPrimary} disabled={!ready || busy || ["connecting", "recording", "transcribing"].includes(speech.phase)}
              onClick={() => void testVoiceOutput(testTone, previewScript(auditionLanguages, locale))
                .then(() => void voiceStatus().then(setRuntime).catch(() => undefined))}><Volume2 size={11} />{t("settings.voice.test_speaker")}</button>
            <button className={btn} disabled={!ready || busy || echoBusy}
              onClick={() => {
                setEchoBusy(true); setEcho(null); setMessage("");
                void probeEcho(new AbortController().signal, setEchoPhase).then(setEcho)
                  .catch((error) => setMessage(error instanceof Error ? error.message : t("settings.voice.echo_failed")))
                  .finally(() => { setEchoBusy(false); setEchoPhase(null); });
              }}><Waves size={11} />{echoBusy ? t("settings.voice.echo_busy") : t("settings.voice.echo_probe")}</button>
            <button className={btn} onClick={() => { stopVoice(); void voiceStatus().then(setRuntime).catch(() => undefined); }}>{t("settings.voice.stop_playback")}</button>
            {speech.phase === "ready" && <button className={btn} onClick={resumeVoice}>{t("settings.voice.resume_playback")}</button>}
            <button className={btn} onClick={() => void voiceStatus().then(setRuntime).catch(() => setMessage(t("settings.voice.service_unavailable")))}>{t("settings.voice.refresh_status")}</button>
          </div>
          {echoPhase === "echo" && <p role="status" className="text-2xs text-on-surface-variant/50">{t("settings.voice.echo_measuring")}</p>}
          {echoPhase === "speak" && <p role="status" className="text-2xs text-amber-600">{t("settings.voice.echo_speak")}</p>}
          {echo && <p role="status" className={`text-2xs leading-relaxed ${echo.verdict === "leak" || echo.verdict === "muted" ? "text-amber-600" : "text-on-surface-variant/50"}`}>
            {t("settings.voice.echo_line", {
              verdict: echo.verdict === "ok" ? t("settings.voice.echo_ok")
                : echo.verdict === "leak" ? t("settings.voice.echo_leak")
                : echo.verdict === "muted" ? t("settings.voice.echo_muted")
                : t("settings.voice.echo_unknown"),
              ratio: Number.isFinite(echo.ratio) ? echo.ratio.toFixed(1) : "∞",
              voice: echo.voiceRatio === null ? "" : t("settings.voice.echo_voice", { ratio: Number.isFinite(echo.voiceRatio) ? echo.voiceRatio.toFixed(1) : "∞" }),
              tail: echo.completed ? "" : t("settings.voice.echo_incomplete"),
            })}
          </p>}
          {speech.speechText && <p className="text-2xs text-on-surface-variant/60">{speech.speechText}</p>}
          {speech.error && <p role="alert" className="text-2xs text-red-500">{speech.error}</p>}
        </div>
      </div>
    </div>}
  </SettingsTabShell>;
}

function Card({ icon, title, meta, children }: { icon: ReactNode; title: string; meta?: ReactNode; children: ReactNode }) {
  return (
    <div className="overflow-hidden rounded-xl border border-outline-variant/20 bg-surface-container/20">
      <div className="flex items-center gap-2 border-b border-outline-variant/15 px-4 py-2.5">
        <span className="shrink-0 text-on-surface-variant/50">{icon}</span>
        <h3 className="text-sm font-semibold text-on-surface">{title}</h3>
        {meta ? <div className="ml-auto flex shrink-0 items-center gap-1.5">{meta}</div> : null}
      </div>
      <div className="space-y-3.5 px-4 py-4">{children}</div>
    </div>
  );
}

function TabButton({ active, icon, label, meta, onClick }: {
  active: boolean; icon: ReactNode; label: string; meta?: ReactNode; onClick: () => void;
}) {
  return (
    <button type="button" role="tab" aria-selected={active} onClick={onClick}
      className={`flex items-center gap-2 rounded-t-lg border text-xs font-medium transition-colors ${active
        ? "-mb-px border-outline-variant/25 border-b-0 bg-surface px-3.5 pt-2.5 pb-2 text-on-surface"
        : "border-transparent px-3.5 py-2 text-on-surface-variant/60 hover:bg-surface-container/60 hover:text-on-surface"}`}>
      <span className={active ? "text-primary" : "text-on-surface-variant/40"}>{icon}</span>
      {label}
      {meta}
    </button>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block min-w-0">
      <span className="mb-1.5 flex items-baseline justify-between gap-3">
        <span className="text-xs font-medium text-on-surface">{label}</span>
        {hint ? <span className="truncate text-2xs text-on-surface-variant/40">{hint}</span> : null}
      </span>
      {children}
    </label>
  );
}

/** 音色的语种标签：目录给了语种码就按界面语言翻译，旧数据只有中文串时原样显示。 */
function languageLabel(item: VoiceSpeaker, t: (key: I18nKey) => string): string {
  const labels = (item.languages ?? []).map((code) => (LANGUAGE_LABEL_KEYS[code] ? t(LANGUAGE_LABEL_KEYS[code]) : code));
  return labels.length ? labels.join(" · ") : item.language;
}

/**
 * 音色选择（REQ-313）：可筛选下拉 + 仍可手打任意 voice_type。
 *
 * 手打能力必须保留——后端与 Host 都不做白名单，账号里开通的复刻音色、官方表外
 * 的音色都只能靠输入。所以这里是「带候选的输入框」，不是只读下拉。
 */
function SpeakerPicker({ label, hint, value, speakers, disabled, onChange }: {
  label: string; hint?: string; value: string; speakers: VoiceSpeaker[]; disabled: boolean;
  onChange: (next: string) => void;
}) {
  const t = useT();
  const box = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  // 过滤只看「用户刚打的这段」：输入框本身显示当前值，拿它当过滤词会在选中后只剩一条。
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const keyword = query.trim().toLowerCase();
  const rows = keyword
    ? speakers.filter((item) => item.voice_type.toLowerCase().includes(keyword) || item.name.toLowerCase().includes(keyword))
    : speakers;
  const groups = [
    { key: "verified", title: t("settings.voice.speaker_group_verified") },
    { key: "zh", title: t("settings.voice.speaker_group_zh") },
    { key: "foreign", title: t("settings.voice.speaker_group_foreign") },
  ] as const;
  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => {
      if (!box.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);
  function choose(item: VoiceSpeaker) {
    onChange(item.voice_type);
    setQuery(""); setOpen(false);
  }
  function keydown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault(); setOpen(true);
      setActive((index) => Math.min(index + 1, Math.max(rows.length - 1, 0)));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((index) => Math.max(index - 1, 0));
    } else if (event.key === "Enter") {
      const picked = rows[active];
      if (open && picked) { event.preventDefault(); choose(picked); }
    } else if (event.key === "Escape") {
      setOpen(false);
    }
  }
  return (
    <div ref={box} className="relative min-w-0">
      <div className="mb-1.5 flex items-baseline justify-between gap-3">
        <span className="text-xs font-medium text-on-surface">{label}</span>
        {hint ? <span className="truncate text-2xs text-on-surface-variant/40">{hint}</span> : null}
      </div>
      <input className={inputCls} value={value} maxLength={128} disabled={disabled}
        role="combobox" aria-expanded={open} aria-autocomplete="list" aria-label={label}
        onFocus={() => { setQuery(""); setActive(0); setOpen(true); }}
        onChange={(event) => { onChange(event.target.value); setQuery(event.target.value); setActive(0); setOpen(true); }}
        onKeyDown={keydown} />
      {open && rows.length > 0 && <div role="listbox" aria-label={label}
        className="absolute z-40 mt-1 max-h-64 w-full overflow-y-auto rounded-md border border-outline-variant/30 bg-surface py-1 shadow-lg">
        {groups.map((group) => {
          const items = rows.filter((item) => item.group === group.key);
          if (!items.length) return null;
          return <div key={group.key}>
            <p className="px-3 py-1 text-2xs font-medium tracking-wide text-on-surface-variant/45">{group.title}</p>
            {items.map((item) => {
              const index = rows.indexOf(item);
              return <button key={item.voice_type} type="button" role="option" aria-selected={item.voice_type === value}
                onMouseDown={(event) => event.preventDefault()}
                onMouseEnter={() => setActive(index)} onClick={() => choose(item)}
                className={`flex w-full items-baseline gap-2 px-3 py-1.5 text-left text-xs transition-colors ${index === active ? "bg-primary/10" : "hover:bg-surface-container"}`}>
                <span className="shrink-0 text-on-surface">{item.name}</span>
                <span className="shrink-0 text-2xs text-on-surface-variant/45">{languageLabel(item, t)}</span>
                <span className="ml-auto truncate font-mono text-2xs text-on-surface-variant/35">{item.voice_type}</span>
              </button>;
            })}
          </div>;
        })}
      </div>}
      {/* 清单外的值照样保存，只是没实测过；说清楚比让用户猜「是不是填错了」好。 */}
      {value.trim() && !speakers.some((item) => item.voice_type === value) && (
        <p className="mt-1 text-2xs text-on-surface-variant/45">{t("settings.voice.speaker_custom")}</p>
      )}
    </div>
  );
}

function Hint({ children }: { children: ReactNode }) {
  return (
    <p className="flex gap-1.5 text-2xs leading-relaxed text-on-surface-variant/50">
      <Info size={11} className="mt-0.5 shrink-0 opacity-60" />
      <span>{children}</span>
    </p>
  );
}

function Pill({ tone, label }: { tone: "ok" | "warn" | "idle"; label: string }) {
  const toneClass = tone === "ok"
    ? "border-primary/20 bg-primary/5 text-primary"
    : tone === "warn"
      ? "border-amber-500/30 bg-amber-500/5 text-amber-600"
      : "border-outline-variant/25 bg-surface-container/40 text-on-surface-variant/50";
  return <span className={`inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-2xs ${toneClass}`}>{label}</span>;
}

function Switch({ label, checked, disabled, onChange }: {
  label: string; checked: boolean; disabled: boolean; onChange: (next: boolean) => void;
}) {
  return (
    <button type="button" role="switch" aria-checked={checked} disabled={disabled} onClick={() => onChange(!checked)}
      className="flex w-full items-center justify-between gap-4 rounded-lg border border-outline-variant/15 bg-surface-container-lowest/40 px-3 py-2.5 text-left transition-colors hover:border-outline-variant/35 disabled:cursor-not-allowed disabled:opacity-50">
      <span className="min-w-0 text-xs font-medium text-on-surface">{label}</span>
      <span aria-hidden="true" className={`relative h-5 w-9 shrink-0 rounded-full transition-colors ${checked ? "bg-primary" : "bg-outline-variant/40"}`}>
        <span className={`absolute top-0.5 left-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${checked ? "translate-x-4" : "translate-x-0"}`} />
      </span>
    </button>
  );
}
