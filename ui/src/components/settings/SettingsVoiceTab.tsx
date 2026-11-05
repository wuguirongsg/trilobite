import { useEffect, useState, type ReactNode } from "react";
import { listen } from "@tauri-apps/api/event";
import { Cloud, Download, Info, Mic, Power, RefreshCw, Save, Volume2, Waves, X } from "lucide-react";
import { api } from "../../lib/tauri";
import { applyVoiceConfig, getVoiceContext, setVoiceConfig, voiceConfigPending, voiceConnection, voiceDownloadModels, voiceFetch, voiceInstallEngine, voiceModels, voiceStatus, type LocalVoiceModels, type VoiceConfig, type VoiceContext, type VoiceStatus } from "../../lib/voice/client";
import { resumeVoice, stopVoice, testVoiceOutput, useVoiceStore, type VoiceTone } from "../../lib/voice/controller";
import { probeEcho } from "../../lib/voice/echoProbeRuntime";
import type { EchoProbePhase, EchoProbeResult } from "../../lib/voice/echoProbe";
import { VoiceControls } from "../agent/VoiceControls";

// 实心主按钮沿用项目既有写法（SettingsGitTab / SettingsLlmTab 的 bg-primary text-on-primary）。
const btn = "inline-flex items-center justify-center gap-1.5 rounded-md border border-outline-variant/40 bg-surface px-3.5 py-2 text-xs text-on-surface transition-colors hover:border-outline-variant/60 hover:bg-surface-container disabled:cursor-not-allowed disabled:opacity-40";
const btnPrimary = "inline-flex items-center justify-center gap-1.5 rounded-md bg-primary px-3.5 py-2 text-xs font-medium text-on-primary shadow-sm transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40";
const inputCls = "w-full rounded-md border border-outline-variant/25 bg-surface-container-lowest px-3 py-2 text-xs text-on-surface outline-none transition-colors focus:border-primary/45 disabled:opacity-50";

export function SettingsVoiceTab() {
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
  const [testOpen, setTestOpen] = useState(false);
  // null = 跟随当前实际在用的后端；用户点过页签后固定。
  const [tabOverride, setTabOverride] = useState<"doubao" | "local" | null>(null);
  const speech = useVoiceStore();
  async function refresh() {
    const saved = await getVoiceContext();
    setContext(saved); setConfig(saved.config);
    setRuntime(await voiceStatus().catch(() => null));
    setModels(await voiceModels().catch(() => null));
  }
  useEffect(() => {
    let disposed = false;
    const subscription = listen("voice-config-changed", () => { if (!disposed) void refresh().catch(() => undefined); });
    void refresh().catch((error) => {
      if (disposed) return;
      const reason = typeof error === "string" ? error : error instanceof Error ? error.message : "";
      setMessage(reason === "untrusted voice UI"
        ? "当前窗口未通过语音访问校验，请重新启动更新后的桌面程序"
        : "语音设置暂不可用，请确认桌面服务已启动");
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
    catch (error) { setMessage(typeof error === "string" ? error : error instanceof Error ? error.message : "操作失败，请重试"); }
    finally { setBusy(false); }
  }
  if (!config || !context) return <p className="text-sm text-on-surface-variant" role="status">{message || "加载语音设置…"}</p>;
  // 只比较"需要重启才生效"的字段，且逐字段比。不能用全量 JSON.stringify：
  // 后端 model_dump() 可能带前端没有的字段（如 doubao.fallback_speaker），
  // 那样两边永远不相等，pending 恒为真、测试按钮永远点不了。
  const configStale = !runtime || voiceConfigPending(config, runtime);
  const switchStale = !runtime || config.enabled !== runtime.enabled;
  const pending = configStale || switchStale || (!!runtime && config.narration_enabled !== runtime.narration_enabled);
  const tested = (value?: string) => value === "verified" ? "服务调用成功" : value === "failed" ? "最近调用失败" : "尚未测试";
  const usesDoubao = config.asr_provider === "doubao" || config.tts_provider === "doubao";
  // 测试只要求服务能接请求；旁白开关差异不该锁住测试。
  const ready = context.allowed && !configStale && !!runtime?.enabled && (!usesDoubao || runtime.key_loaded);
  // 只用本地引擎时不该被豆包的 Key 卡住。
  const saveBlocked = busy || !context.allowed || (usesDoubao && !context.key_saved);
  // 测试区按钮共用一个 ready 门控；灰掉时必须说清是哪一条没满足，否则用户只能猜。
  const blocked = !context.allowed ? "候选实例未开放语音，请在主实例配置和测试。"
    : !runtime ? "语音服务未就绪：等服务启动后点「刷新测试状态」。"
    : !config.enabled ? "语音输入和输出未启用：打开上方「启用语音输入和输出」并应用配置。"
    : configStale ? "配置待应用：先点下方「保存并重启服务」，测试才会解锁。"
    : !runtime.enabled ? "启用开关已打开但服务尚未生效：点下方「保存并重启服务」。"
    : usesDoubao && !runtime.key_loaded ? "豆包 Key 还没被服务载入：保存 Key 后点下方「保存并重启服务」。"
    : "";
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
  return <section className="mx-auto w-full max-w-3xl space-y-4 pb-6 text-on-surface">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h2 className="text-base font-semibold">语音</h2>
        <p className="mt-1 max-w-prose text-xs leading-relaxed text-on-surface-variant/60">输入与输出可分别选择云端豆包或本地 SenseVoice + Kokoro。详细内容保留在文字里。</p>
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-1.5">
        <Pill tone={runtime ? "ok" : "warn"} label={runtime ? "服务在线" : "服务离线"} />
        <Pill tone={runtime?.key_loaded ? "ok" : "idle"} label={runtime?.key_loaded ? "Key 已载入" : "Key 未载入"} />
        <Pill tone={pending ? "warn" : "ok"} label={pending ? "配置待应用" : "配置已应用"} />
      </div>
    </header>

    <Card icon={<Power size={14} />} title="启用与行为">
      <div className="space-y-2">
        <Switch label="启用语音输入和输出" checked={config.enabled} disabled={busy || !context.allowed}
          onChange={(next) => void action(() => toggle("enabled", next))} />
        <Switch label="智能体短解说（执行旁白、结束、需要确认时）" checked={config.narration_enabled} disabled={busy || !context.allowed}
          onChange={(next) => void action(() => toggle("narration_enabled", next))} />
      </div>
      <Hint>开启需要应用配置；关闭会立即停止语音。录音优先于播放，默认不会自动发送转写内容。</Hint>
    </Card>

    <Card icon={<Waves size={14} />} title="语音来源">
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="输入（识别）">
          <select className={inputCls} value={config.asr_provider} disabled={busy || !context.allowed}
            onChange={(event) => setConfig({ ...config, asr_provider: event.target.value as VoiceConfig["asr_provider"] })}>
            <option value="doubao">豆包云端（流式，支持连续对话）</option>
            <option value="local">本地 SenseVoice（整段识别）</option>
          </select>
        </Field>
        <Field label="输出（合成）">
          <select className={inputCls} value={config.tts_provider} disabled={busy || !context.allowed}
            onChange={(event) => setConfig({ ...config, tts_provider: event.target.value as VoiceConfig["tts_provider"] })}>
            <option value="doubao">豆包云端</option>
            <option value="local">本地 Kokoro</option>
          </select>
        </Field>
      </div>
      <Hint>本地输入不支持连续对话，会按单段录音处理；选择本地后需先下载模型。本地合成只支持中文与英文（Kokoro v1.1-zh 的训练语言），其他语言请选豆包云端。</Hint>
      {!context.allowed && <p role="status" className="rounded-md border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-2xs text-amber-600">候选实例未开放语音，请在主实例配置和测试。</p>}
    </Card>

    {/* 「来源」决定用哪个后端，Tab 只承载被选中那一侧的详细配置，避免两处入口管同一件事。 */}
    <div className="relative">
      {/* tabs-lift：tab 行整体下移 1px 压在面板上边缘，选中项去掉底边框并与面板同底色，
          那 1px 边框就被盖住，视觉上 tab 与内容共用一个轮廓。 */}
      <div role="tablist" aria-label="语音后端配置" className="relative z-10 -mb-px flex flex-wrap items-end gap-1">
        <TabButton active={tab === "doubao"} icon={<Cloud size={13} />} label="豆包云端"
          meta={<Pill tone={context.key_saved ? "ok" : "idle"} label={context.key_saved ? "Key 已保存" : "未保存 Key"} />}
          onClick={() => setTabOverride("doubao")} />
        <TabButton active={tab === "local"} icon={<Download size={13} />} label="本地语音引擎"
          meta={<Pill tone={models?.engine_ready ? "ok" : "warn"} label={models?.engine_ready ? "解释器已就绪" : "解释器未安装"} />}
          onClick={() => setTabOverride("local")} />
      </div>
      <div className="space-y-3.5 rounded-xl border border-outline-variant/25 bg-surface px-4 py-4">
        {tab === "doubao" ? <>
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <h4 className="text-xs font-medium text-on-surface">豆包语音凭据</h4>
            <span className="text-2xs text-on-surface-variant/45">{context.key_saved ? "Key 已保存到系统凭据库" : "尚未保存 Key"} · {runtime?.key_loaded ? "服务已载入 Key" : "服务尚未载入 Key"}</span>
          </div>
          <Field label="API Key" hint="语音服务控制台">
            <input type="password" autoComplete="off" aria-label="豆包语音 API Key" className={inputCls}
              value={key} onChange={(event) => setKey(event.target.value)} />
          </Field>
          <div className="flex flex-wrap gap-2">
            <button className={btnPrimary} disabled={busy || !key.trim() || !context.allowed} onClick={() => void action(async () => { await api.setApiKey("voice_doubao", key.trim()); setKey(""); stopVoice(); })}>保存 Key</button>
            <button className={btn} disabled={busy || !context.key_saved || !context.allowed} onClick={() => void action(async () => {
              stopVoice();
              const connection = await voiceConnection().catch(() => null);
              if (connection) await voiceFetch(connection, "/control", { enabled: false, narration_enabled: false });
              await api.deleteApiKey("voice_doubao"); setKey("");
            })}>删除 Key</button>
          </div>

          <div className="h-px bg-outline-variant/15" />

          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="识别模型" hint="豆包 ASR 2.0">
              <select className={inputCls} value={config.doubao.asr_resource_id}
                onChange={(event) => setConfig({ ...config, doubao: { ...config.doubao, asr_resource_id: event.target.value } })}>
                <option value="volc.seedasr.sauc.duration">小时版（volc.seedasr.sauc.duration）</option>
                <option value="volc.seedasr.sauc.concurrent">并发版（volc.seedasr.sauc.concurrent）</option>
              </select>
            </Field>
            <Field label="合成模型" hint="豆包 TTS 2.0">
              <div className="flex h-[34px] items-center rounded-md border border-outline-variant/20 bg-surface-container/40 px-3 font-mono text-xs text-on-surface-variant/70">seed-tts-2.0</div>
            </Field>
          </div>
          <Field label="音色 ID" hint="默认 zh_female_vv_uranus_bigtts">
            <input className={inputCls} value={config.doubao.speaker} maxLength={128}
              onChange={(event) => setConfig({ ...config, doubao: { ...config.doubao, speaker: event.target.value } })} />
          </Field>
          <Hint>默认使用 vv 2.0 音色；其他音色需在账号中开通并与 TTS 2.0 匹配。</Hint>
        </> : <>
          <div className="space-y-1 text-2xs text-on-surface-variant/50">
            <p>解释器：{models?.engine_ready ? "已就绪" : "未安装"}</p>
            <p className="break-all">模型目录：{models?.models_root ?? "…"}</p>
          </div>
          {models ? <div className="divide-y divide-outline-variant/10 overflow-hidden rounded-lg border border-outline-variant/15">
            {Object.values(models.models).map((model) => (
              <div key={model.key} className="flex items-center justify-between gap-3 px-3 py-2 text-xs">
                <span className="min-w-0 truncate">{model.display_name}</span>
                <span className={`shrink-0 text-2xs ${model.ready ? "text-emerald-600" : "text-amber-600"}`}>
                  {model.ready ? `已就绪 ${(model.total_bytes / 1048576).toFixed(0)} MB` : `缺少 ${model.missing.length} 个文件`}
                </span>
              </div>
            ))}
          </div> : <p className="text-2xs text-on-surface-variant/50">模型状态不可用</p>}
          {models?.download.running && <div className="space-y-1">
            <p className="text-2xs">正在下载 {models.download.model || "模型"} · {models.download.file}</p>
            <div className="h-1.5 w-full overflow-hidden rounded bg-surface-container">
              <div className="h-full bg-primary transition-all"
                style={{ width: `${models.download.total > 0 ? Math.min(100, (models.download.downloaded / models.download.total) * 100) : 0}%` }} />
            </div>
            <p className="text-2xs text-on-surface-variant/50">
              {(models.download.downloaded / 1048576).toFixed(1)} / {(models.download.total / 1048576).toFixed(0)} MB
            </p>
          </div>}
          {models?.download.phase === "failed" && <p role="alert" className="text-2xs text-red-500">下载失败：{models.download.error}</p>}
          {models?.download.phase === "done" && !models.download.running && <p role="status" className="text-2xs text-emerald-600">模型已就绪</p>}
          {models && !models.engine_ready && <p role="status" className="text-2xs text-amber-600">语音解释器尚未安装；模型下载完成后仍需准备独立 Python 环境。</p>}
          {models?.engine_install.running && <p role="status" className="text-2xs text-on-surface-variant/50">
            {models.engine_install.message || "正在准备语音解释器…"}
          </p>}
          {models?.engine_install.phase === "failed" && <p role="alert" className="text-2xs text-red-500">解释器安装失败：{models.engine_install.error}</p>}
          <div className="flex flex-wrap gap-2">
            <button className={btn} disabled={busy || !context.allowed || Boolean(models?.engine_install.running)}
              onClick={() => void action(async () => { await voiceInstallEngine(); setModels(await voiceModels()); })}>
              {models?.engine_ready ? "重新检查解释器" : "安装语音解释器"}
            </button>
            <button className={btn} disabled={busy || !context.allowed || Boolean(models?.download.running)}
              onClick={() => void action(async () => { await voiceDownloadModels(); setModels(await voiceModels()); })}>
              {models?.download.running ? "下载中…" : "下载 / 补齐模型"}
            </button>
            <button className={btn} onClick={() => void voiceModels().then(setModels).catch(() => setMessage("模型状态不可用"))}>
              <RefreshCw size={11} />刷新模型状态
            </button>
          </div>
          <Hint>首次需联网，共约 592 MB（识别 228 MB + 合成 364 MB）；下载完成后断网可用。</Hint>
        </>}
      </div>
    </div>

    {/* 保存是全局动作（作用于整个语音配置），所以不放进任一 Tab，单独做一条显眼的主操作区。 */}
    <div className="rounded-xl border border-primary/30 bg-surface p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-on-surface">{pending ? "有待应用配置" : "配置已应用"}</p>
          <p className="mt-1 text-2xs leading-relaxed text-on-surface-variant/55">
            {pending ? "改动需保存并重启服务后才生效。" : "当前配置已在运行中的服务生效。"}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <button className={`${btn} h-10 px-4 text-sm`}
            disabled={busy || !context.allowed || (usesDoubao && !config.doubao.speaker.trim())}
            onClick={() => void action(async () => { await setVoiceConfig(config); setMessage("配置已保存，请应用后测试"); })}>仅保存配置</button>
          <button className={`${btnPrimary} h-10 px-5 text-sm font-semibold`} disabled={saveBlocked}
            onClick={() => void action(async () => { await setVoiceConfig(config); stopVoice(); await applyVoiceConfig(); setMessage("配置已应用，可开始测试"); })}>
            <Save size={15} />保存并重启服务
          </button>
        </div>
      </div>
    </div>

    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-outline-variant/20 bg-surface-container/20 px-4 py-3">
      <div className="min-w-0">
        <p className="text-xs font-medium text-on-surface">语音测试</p>
        <p className="mt-0.5 text-2xs leading-relaxed text-on-surface-variant/50">录音试听、音色试听与回声自检都在弹层里，不占用配置区。</p>
      </div>
      <button className={btnPrimary} onClick={() => setTestOpen(true)}><Mic size={11} />语音测试</button>
    </div>

    {message && <p role="status" className="rounded-lg border border-primary/20 bg-primary/5 px-3 py-2 text-xs text-primary">{message}</p>}

    {testOpen && <div className="fixed inset-0 z-[400] flex items-center justify-center bg-black/25 p-6 backdrop-blur-[2px]"
      role="dialog" aria-modal="true" aria-label="语音测试" onClick={closeTest}>
      <div className="max-h-[85vh] w-full max-w-lg overflow-y-auto rounded-xl border border-outline-variant/20 bg-surface p-5 shadow-2xl"
        onClick={(event) => event.stopPropagation()}>
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Mic size={15} className="text-primary" />
            <h3 className="text-sm font-semibold text-on-surface">语音测试</h3>
          </div>
          <button aria-label="关闭语音测试" onClick={closeTest}
            className="rounded-md p-1 text-on-surface-variant/50 transition-colors hover:bg-surface-container hover:text-on-surface">
            <X size={15} />
          </button>
        </div>
        <div className="mt-3 space-y-3">
          <div className="flex flex-wrap items-center gap-1.5">
            <Pill tone={runtime?.asr === "verified" ? "ok" : "idle"} label={`输入：${tested(runtime?.asr)}`} />
            <Pill tone={runtime?.tts === "verified" ? "ok" : "idle"} label={`输出：${tested(runtime?.tts)}`} />
          </div>
          {blocked && <p role="status" className="rounded-md border border-amber-500/25 bg-amber-500/5 px-3 py-2 text-2xs leading-relaxed text-amber-600">{blocked}</p>}
          <p className="text-2xs leading-relaxed text-on-surface-variant/50">点击麦克风，说一句话后结束录音。录音会发送到豆包，不保存在应用中。</p>
          <VoiceControls test conversationId="voice-settings-test" draft={draft}
            onDraft={(text) => {
              setDraft(text);
              // 服务端在 /asr 成功时就置了 verified，但这里不重新拉取的话，
              // 「输入」会一直停在「尚未测试」，看起来像没测通。
              void voiceStatus().then(setRuntime).catch(() => undefined);
            }} disabled={!ready || busy} />
          {draft && <p className="rounded-md bg-surface-container px-3 py-2 text-xs whitespace-pre-wrap">{draft}</p>}
          <Field label="试听语气" hint="只影响本次试听">
            <select aria-label="试听语气" className={inputCls} value={testTone}
              disabled={!ready || busy} onChange={(event) => setTestTone(event.target.value as VoiceTone)}>
              {(["自然", "疑问", "惊喜", "轻松", "认真"] as const).map((tone) => <option key={tone} value={tone}>{tone}</option>)}
            </select>
          </Field>
          <Hint>用同一句话比较当前音色的不同语气。只影响本次试听，任务旁白由模型选择。</Hint>
          <div className="flex flex-wrap gap-2">
            <button className={btnPrimary} disabled={!ready || busy || ["connecting", "recording", "transcribing"].includes(speech.phase)}
              onClick={() => void testVoiceOutput(testTone).then(() => void voiceStatus().then(setRuntime).catch(() => undefined))}><Volume2 size={11} />试听音色</button>
            <button className={btn} disabled={!ready || busy || echoBusy}
              onClick={() => {
                setEchoBusy(true); setEcho(null); setMessage("");
                void probeEcho(new AbortController().signal, setEchoPhase).then(setEcho)
                  .catch((error) => setMessage(error instanceof Error ? error.message : "回声自检失败"))
                  .finally(() => { setEchoBusy(false); setEchoPhase(null); });
              }}><Waves size={11} />{echoBusy ? "自检中…" : "回声自检"}</button>
            <button className={btn} onClick={() => { stopVoice(); void voiceStatus().then(setRuntime).catch(() => undefined); }}>停止播放</button>
            {speech.phase === "ready" && <button className={btn} onClick={resumeVoice}>播放语音</button>}
            <button className={btn} onClick={() => void voiceStatus().then(setRuntime).catch(() => setMessage("服务不可用"))}>刷新测试状态</button>
          </div>
          {echoPhase === "echo" && <p role="status" className="text-2xs text-on-surface-variant/50">保持安静，正在测播放时的回声…</p>}
          {echoPhase === "speak" && <p role="status" className="text-2xs text-amber-600">现在请随便说一句话，我需要确认你的声音能被我听见。</p>}
          {echo && <p role="status" className={`text-2xs leading-relaxed ${echo.verdict === "leak" || echo.verdict === "muted" ? "text-amber-600" : "text-on-surface-variant/50"}`}>
            回声自检：{echo.verdict === "ok" ? "通过，播报时你说话仍然能被听见"
              : echo.verdict === "leak" ? "检测到漏音，播报时麦克风收到了自己的声音"
              : echo.verdict === "muted" ? "播放期间麦克风被压制了，你说话它也听不见"
              : "无法判断，请在有正常环境音的房间重测，并在第二段真的开口说话"}
            （播放期约底噪的 {Number.isFinite(echo.ratio) ? echo.ratio.toFixed(1) : "∞"} 倍
            {echo.voiceRatio === null ? "" : `，人声约播放期的 ${Number.isFinite(echo.voiceRatio) ? echo.voiceRatio.toFixed(1) : "∞"} 倍`}
            {echo.completed ? "" : "；探针未完整跑完"}）
          </p>}
          {speech.speechText && <p className="text-2xs text-on-surface-variant/60">{speech.speechText}</p>}
          {speech.error && <p role="alert" className="text-2xs text-red-500">{speech.error}</p>}
        </div>
      </div>
    </div>}
  </section>;
}

function Card({ icon, title, meta, children }: { icon: ReactNode; title: string; meta?: ReactNode; children: ReactNode }) {
  return (
    <div className="overflow-hidden rounded-xl border border-outline-variant/20 bg-surface-container/20">
      <div className="flex items-center gap-2 border-b border-outline-variant/15 px-4 py-2.5">
        <span className="shrink-0 text-on-surface-variant/50">{icon}</span>
        <h3 className="text-xs font-semibold text-on-surface">{title}</h3>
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
