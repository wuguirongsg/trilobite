import { Mic, MicOff, Square, Volume2, VolumeX, Play } from "lucide-react";
import { useEffect, useState } from "react";
import { useT } from "../../i18n";
import { mergeTranscript } from "../../lib/voice/client";
import { beginCapture, finishCapture, initializeVoice, resumeVoice, setVoiceMuted, stopVoice, useVoiceStore } from "../../lib/voice/controller";

export function VoiceControls({ conversationId, draft, onDraft, disabled = false, test = false, inline = false }: {
  conversationId: string; draft: string; onDraft: (text: string) => void; disabled?: boolean; test?: boolean; inline?: boolean;
}) {
  const t = useT();
  const state = useVoiceStore();
  const [preview, setPreview] = useState<string | null>(null);
  const [seconds, setSeconds] = useState(0);
  const owns = state.conversationId === conversationId;
  const recording = owns && state.phase === "recording";
  const capturing = owns && ["connecting", "recording", "transcribing"].includes(state.phase);
  useEffect(() => { void initializeVoice(); return () => stopVoice(conversationId); }, [conversationId]);
  useEffect(() => { setPreview(null); }, [conversationId]);
  useEffect(() => {
    setSeconds(0);
    if (!recording) return;
    const timer = setInterval(() => setSeconds((n) => Math.min(n + 1, 30)), 1000);
    return () => clearInterval(timer);
  }, [recording]);
  const button = "rounded-md p-1.5 text-on-surface-variant hover:bg-surface-container hover:text-primary disabled:opacity-40";

  const buttons = <>
    <button type="button" className={button} title={recording ? t("agent.voice_ctl.stop_and_transcribe") : t("agent.voice_ctl.voice_input")}
      aria-label={recording ? t("agent.voice_ctl.stop_and_transcribe") : t("agent.voice_ctl.voice_input")} disabled={disabled || (capturing && !recording)}
      onClick={() => recording ? finishCapture() : void beginCapture(conversationId, setPreview)}>
      {recording ? <Square size={15} className="text-red-500" /> : <Mic size={15} />}
    </button>
    {capturing && <><span role="status">{recording ? t("agent.voice_ctl.recording", { seconds }) : state.phase === "connecting" ? t("agent.voice_ctl.connecting") : t("agent.voice_ctl.transcribing")}</span>
      <button type="button" className={button} onClick={() => stopVoice(conversationId)} aria-label={t("agent.voice_ctl.cancel")}><MicOff size={15} /></button></>}
    {!test && <button type="button" className={button} aria-label={state.muted ? t("agent.voice_ctl.unmute") : t("agent.voice_ctl.mute")}
      aria-pressed={state.muted} onClick={() => setVoiceMuted(!state.muted)}>{state.muted ? <VolumeX size={15} /> : <Volume2 size={15} />}</button>}
    {["generating", "playing", "ready"].includes(state.phase) && <button type="button" className={button} onClick={() => stopVoice()} aria-label={t("agent.voice_ctl.stop_speech")}><Square size={15} /></button>}
    {state.phase === "ready" && <button type="button" className={button} onClick={resumeVoice} aria-label={t("agent.voice_ctl.play")}><Play size={15} /></button>}
    {owns && state.error && <span role="alert" className="text-red-500">{state.error}</span>}
  </>;

  const speechText = owns && state.speechText
    ? <p role="status" className="mt-1 text-on-surface-variant">{state.speechText}</p>
    : null;

  // 内联使用时解说文字不在操作行里渲染：改由 NarrationSubtitle 以电影字幕形式浮在输入框上方。
  const inlineSpeech = inline ? null : speechText;

  const previewBox = preview !== null ? <div className="mt-2 rounded-md border border-primary/20 p-2 space-y-2">
    <label className="block">{t("agent.voice_ctl.preview_label")}<textarea aria-label={t("agent.voice_ctl.preview_aria")} value={preview}
      className="mt-1 w-full rounded bg-surface-container p-2 text-on-surface focus:outline-primary" rows={2}
      onChange={(event) => setPreview(event.target.value)} /></label>
    <div className="flex gap-3">
      <button type="button" className="text-primary disabled:opacity-40" disabled={disabled || !preview.trim()}
        onClick={() => { onDraft(mergeTranscript(draft, preview, false)); setPreview(null); }}>{t("agent.voice_ctl.append_draft")}</button>
      <button type="button" className="text-primary disabled:opacity-40" disabled={disabled || !preview.trim()}
        onClick={() => { onDraft(mergeTranscript(draft, preview, true)); setPreview(null); }}>{t("agent.voice_ctl.replace_draft")}</button>
      <button type="button" onClick={() => setPreview(null)}>{t("agent.voice_ctl.discard")}</button>
    </div>
  </div> : null;

  if (inline) {
    return <>
      <div className="flex items-center gap-1">{buttons}</div>
      {previewBox && (
        <div className="absolute left-2 right-2 bottom-full z-20 mb-1 rounded-md bg-surface-container-lowest p-2 shadow-lg ring-1 ring-outline-variant/30">
          {previewBox}
        </div>
      )}
    </>;
  }

  return <div className="px-4 pb-2 text-xs">
    <div className="flex flex-wrap items-center gap-1">{buttons}</div>
    {inlineSpeech}
    {previewBox}
  </div>;
}
