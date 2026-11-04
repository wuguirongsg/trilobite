import { useEffect, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import { api } from "../../lib/tauri";
import { applyVoiceConfig, getVoiceContext, setVoiceConfig, voiceConnection, voiceDownloadModels, voiceFetch, voiceInstallEngine, voiceModels, voiceStatus, type LocalVoiceModels, type VoiceConfig, type VoiceContext, type VoiceStatus } from "../../lib/voice/client";
import { resumeVoice, stopVoice, testVoiceOutput, useVoiceStore, type VoiceTone } from "../../lib/voice/controller";
import { probeEcho } from "../../lib/voice/echoProbeRuntime";
import type { EchoProbePhase, EchoProbeResult } from "../../lib/voice/echoProbe";
import { VoiceControls } from "../agent/VoiceControls";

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
  const pending = !runtime || JSON.stringify(config) !== JSON.stringify(runtime.config)
    || config.enabled !== runtime.enabled || config.narration_enabled !== runtime.narration_enabled;
  const tested = (value?: string) => value === "verified" ? "服务调用成功" : value === "failed" ? "最近调用失败" : "尚未测试";
  const button = "rounded-md border border-outline-variant/40 px-3 py-1.5 text-xs hover:bg-surface-container disabled:opacity-40";
  const input = "w-full rounded-md border border-outline-variant/40 bg-surface-container-lowest px-3 py-2 text-sm text-on-surface";
  const usesDoubao = config.asr_provider === "doubao" || config.tts_provider === "doubao";
  const ready = context.allowed && !pending && runtime?.enabled && (!usesDoubao || runtime.key_loaded);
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
  return <section className="space-y-5 max-w-2xl text-on-surface">
    <div><h2 className="text-base font-semibold">语音</h2><p className="mt-1 text-xs text-on-surface-variant">输入与输出可分别选择云端豆包或本地 SenseVoice + Kokoro。详细内容保留在文字里。</p></div>
    <div className="rounded-lg border border-outline-variant/30 p-4 space-y-3">
      <h3 className="text-sm font-medium">语音来源</h3>
      <label className="block text-xs">输入（识别）
        <select className={`${input} mt-1`} value={config.asr_provider} disabled={busy || !context.allowed}
          onChange={(event) => setConfig({ ...config, asr_provider: event.target.value as VoiceConfig["asr_provider"] })}>
          <option value="doubao">豆包云端（流式，支持连续对话）</option>
          <option value="local">本地 SenseVoice（整段识别）</option>
        </select></label>
      <label className="block text-xs">输出（合成）
        <select className={`${input} mt-1`} value={config.tts_provider} disabled={busy || !context.allowed}
          onChange={(event) => setConfig({ ...config, tts_provider: event.target.value as VoiceConfig["tts_provider"] })}>
          <option value="doubao">豆包云端</option>
          <option value="local">本地 Kokoro</option>
        </select></label>
      <p className="text-xs text-on-surface-variant">本地输入不支持连续对话，会按单段录音处理；选择本地后需先下载模型。</p>
    </div>
    {!context.allowed && <p role="status" className="text-xs text-amber-600">候选实例未开放语音，请在主实例配置和测试。</p>}
    <div className="space-y-2">
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={config.enabled} disabled={busy || !context.allowed}
        onChange={(event) => void action(() => toggle("enabled", event.target.checked))} />启用语音输入和输出</label>
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={config.narration_enabled} disabled={busy || !context.allowed}
        onChange={(event) => void action(() => toggle("narration_enabled", event.target.checked))} />智能体短解说（执行旁白、结束、需要确认时）</label>
      <p className="text-xs text-on-surface-variant">开启需要应用配置；关闭会立即停止语音。录音优先于播放，默认不会自动发送转写内容。</p>
    </div>
    <div className="rounded-lg border border-outline-variant/30 p-4 space-y-3">
      <h3 className="text-sm font-medium">豆包语音凭据</h3>
      <p className="text-xs text-on-surface-variant">{context.key_saved ? "Key 已保存到系统凭据库" : "尚未保存 Key"} · {runtime?.key_loaded ? "服务已载入 Key" : "服务尚未载入 Key"}</p>
      <label className="block text-xs">API Key（语音服务控制台）<input type="password" autoComplete="off" aria-label="豆包语音 API Key"
        className={`${input} mt-1`} value={key} onChange={(event) => setKey(event.target.value)} /></label>
      <div className="flex gap-2">
        <button className={button} disabled={busy || !key.trim() || !context.allowed} onClick={() => void action(async () => { await api.setApiKey("voice_doubao", key.trim()); setKey(""); stopVoice(); })}>保存 Key</button>
        <button className={button} disabled={busy || !context.key_saved || !context.allowed} onClick={() => void action(async () => {
          stopVoice();
          const connection = await voiceConnection().catch(() => null);
          if (connection) await voiceFetch(connection, "/control", { enabled: false, narration_enabled: false });
          await api.deleteApiKey("voice_doubao"); setKey("");
        })}>删除 Key</button>
      </div>
    </div>
    <div className="space-y-3">
      <label className="block text-xs">识别模型：豆包 ASR 2.0<select className={`${input} mt-1`} value={config.doubao.asr_resource_id}
        onChange={(event) => setConfig({ ...config, doubao: { ...config.doubao, asr_resource_id: event.target.value } })}>
        <option value="volc.seedasr.sauc.duration">小时版（volc.seedasr.sauc.duration）</option><option value="volc.seedasr.sauc.concurrent">并发版（volc.seedasr.sauc.concurrent）</option>
      </select></label>
      <p className="text-xs">合成模型：豆包 TTS 2.0 · seed-tts-2.0</p>
      <label className="block text-xs">音色 ID<input className={`${input} mt-1`} value={config.doubao.speaker} maxLength={128}
        onChange={(event) => setConfig({ ...config, doubao: { ...config.doubao, speaker: event.target.value } })} /></label>
      <p className="text-xs text-on-surface-variant">默认使用 vv 2.0 音色；其他音色需在账号中开通并与 TTS 2.0 匹配。</p>
      <div className="flex items-center gap-3"><button className={button} disabled={busy || !context.allowed || !config.doubao.speaker.trim()}
        onClick={() => void action(async () => { await setVoiceConfig(config); setMessage("配置已保存，请应用后测试"); })}>保存配置</button>
        <button className={button} disabled={busy || !context.allowed || !context.key_saved}
          onClick={() => void action(async () => { await setVoiceConfig(config); stopVoice(); await applyVoiceConfig(); setMessage("配置已应用，可开始测试"); })}>应用配置并重启服务</button></div>
      <p role="status" className="text-xs text-on-surface-variant">{pending ? "有待应用配置；请在任务结束后应用" : "配置已应用"}</p>
    </div>
    <div className="rounded-lg border border-outline-variant/30 p-4 space-y-3">
      <h3 className="text-sm font-medium">本地语音引擎</h3>
      <p className="text-xs text-on-surface-variant">
        解释器：{models?.engine_ready ? "已就绪" : "未安装"} · 模型目录：<span className="break-all">{models?.models_root ?? "…"}</span>
      </p>
      {models ? Object.values(models.models).map((model) => (
        <div key={model.key} className="flex items-center justify-between gap-3 text-xs">
          <span>{model.display_name}</span>
          <span className={model.ready ? "text-emerald-600" : "text-amber-600"}>
            {model.ready ? `已就绪 ${(model.total_bytes / 1048576).toFixed(0)} MB` : `缺少 ${model.missing.length} 个文件`}
          </span>
        </div>
      )) : <p className="text-xs text-on-surface-variant">模型状态不可用</p>}
      {models?.download.running && <div className="space-y-1">
        <p className="text-xs">正在下载 {models.download.model || "模型"} · {models.download.file}</p>
        <div className="h-1.5 w-full overflow-hidden rounded bg-surface-container">
          <div className="h-full bg-primary transition-all"
            style={{ width: `${models.download.total > 0 ? Math.min(100, (models.download.downloaded / models.download.total) * 100) : 0}%` }} />
        </div>
        <p className="text-xs text-on-surface-variant">
          {(models.download.downloaded / 1048576).toFixed(1)} / {(models.download.total / 1048576).toFixed(0)} MB
        </p>
      </div>}
      {models?.download.phase === "failed" && <p role="alert" className="text-xs text-red-500">下载失败：{models.download.error}</p>}
      {models?.download.phase === "done" && !models.download.running && <p role="status" className="text-xs text-emerald-600">模型已就绪</p>}
      {models && !models.engine_ready && <p role="status" className="text-xs text-amber-600">语音解释器尚未安装；模型下载完成后仍需准备独立 Python 环境。</p>}
      {models?.engine_install.running && <p role="status" className="text-xs text-on-surface-variant">
        {models.engine_install.message || "正在准备语音解释器…"}
      </p>}
      {models?.engine_install.phase === "failed" && <p role="alert" className="text-xs text-red-500">解释器安装失败：{models.engine_install.error}</p>}
      <div className="flex flex-wrap gap-2">
        <button className={button} disabled={busy || !context.allowed || Boolean(models?.engine_install.running)}
          onClick={() => void action(async () => { await voiceInstallEngine(); setModels(await voiceModels()); })}>
          {models?.engine_ready ? "重新检查解释器" : "安装语音解释器"}
        </button>
        <button className={button} disabled={busy || !context.allowed || Boolean(models?.download.running)}
          onClick={() => void action(async () => { await voiceDownloadModels(); setModels(await voiceModels()); })}>
          {models?.download.running ? "下载中…" : "下载 / 补齐模型"}
        </button>
        <button className={button} onClick={() => void voiceModels().then(setModels).catch(() => setMessage("模型状态不可用"))}>刷新模型状态</button>
      </div>
      <p className="text-xs text-on-surface-variant">首次需联网，共约 592 MB（识别 228 MB + 合成 364 MB）；下载完成后断网可用。</p>
    </div>

    <div className="rounded-lg border border-outline-variant/30 p-4 space-y-3">
      <h3 className="text-sm font-medium">测试语音</h3>
      <p className="text-xs text-on-surface-variant">输入：{tested(runtime?.asr)} · 输出：{tested(runtime?.tts)}</p>
      <p className="text-xs text-on-surface-variant">点击麦克风，说一句话后结束录音。录音会发送到豆包，不保存在应用中。</p>
      <VoiceControls test conversationId="voice-settings-test" draft={draft}
        onDraft={(text) => {
          setDraft(text);
          // 服务端在 /asr 成功时就置了 verified，但这里不重新拉取的话，
          // 「输入」会一直停在「尚未测试」，看起来像没测通。
          void voiceStatus().then(setRuntime).catch(() => undefined);
        }} disabled={!ready || busy} />
      {draft && <p className="rounded-md bg-surface-container p-2 text-sm whitespace-pre-wrap">{draft}</p>}
      <label className="block text-xs">试听语气<select aria-label="试听语气" className={`${input} mt-1`} value={testTone}
        disabled={!ready || busy} onChange={(event) => setTestTone(event.target.value as VoiceTone)}>
        {(["自然", "疑问", "惊喜", "轻松", "认真"] as const).map((tone) => <option key={tone} value={tone}>{tone}</option>)}
      </select></label>
      <p className="text-xs text-on-surface-variant">用同一句话比较当前音色的不同语气。只影响本次试听，任务旁白由模型选择。</p>
      <div className="flex flex-wrap gap-2"><button className={button} disabled={!ready || busy || ["connecting", "recording", "transcribing"].includes(speech.phase)}
        onClick={() => void testVoiceOutput(testTone).then(() => void voiceStatus().then(setRuntime).catch(() => undefined))}>试听音色</button>
        <button className={button} disabled={!ready || busy || echoBusy}
          onClick={() => {
            setEchoBusy(true); setEcho(null); setMessage("");
            void probeEcho(new AbortController().signal, setEchoPhase).then(setEcho)
              .catch((error) => setMessage(error instanceof Error ? error.message : "回声自检失败"))
              .finally(() => { setEchoBusy(false); setEchoPhase(null); });
          }}>{echoBusy ? "自检中…" : "回声自检"}</button>
        <button className={button} onClick={() => { stopVoice(); void voiceStatus().then(setRuntime).catch(() => undefined); }}>停止播放</button>
        {speech.phase === "ready" && <button className={button} onClick={resumeVoice}>播放语音</button>}
        <button className={button} onClick={() => void voiceStatus().then(setRuntime).catch(() => setMessage("服务不可用"))}>刷新测试状态</button></div>
      {echoPhase === "echo" && <p role="status" className="text-xs text-on-surface-variant">保持安静，正在测播放时的回声…</p>}
      {echoPhase === "speak" && <p role="status" className="text-xs text-amber-600">现在请随便说一句话，我需要确认你的声音能被我听见。</p>}
      {echo && <p role="status" className={`text-xs ${echo.verdict === "leak" || echo.verdict === "muted" ? "text-amber-600" : "text-on-surface-variant"}`}>
        回声自检：{echo.verdict === "ok" ? "通过，播报时你说话仍然能被听见"
          : echo.verdict === "leak" ? "检测到漏音，播报时麦克风收到了自己的声音"
          : echo.verdict === "muted" ? "播放期间麦克风被压制了，你说话它也听不见"
          : "无法判断，请在有正常环境音的房间重测，并在第二段真的开口说话"}
        （播放期约底噪的 {Number.isFinite(echo.ratio) ? echo.ratio.toFixed(1) : "∞"} 倍
        {echo.voiceRatio === null ? "" : `，人声约播放期的 ${Number.isFinite(echo.voiceRatio) ? echo.voiceRatio.toFixed(1) : "∞"} 倍`}
        {echo.completed ? "" : "；探针未完整跑完"}）
      </p>}
      {speech.speechText && <p className="text-xs">{speech.speechText}</p>}
      {speech.error && <p role="alert" className="text-xs text-red-500">{speech.error}</p>}
    </div>
    {message && <p role="status" className="text-xs text-primary">{message}</p>}
  </section>;
}
