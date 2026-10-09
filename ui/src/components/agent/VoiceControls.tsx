import { Mic, MicOff, Square, Volume2, VolumeX, Play } from "lucide-react";
import { useEffect, useState } from "react";
import { useUiStore } from "../../stores/uiStore";
import { mergeTranscript } from "../../lib/voice/client";
import { beginCapture, finishCapture, initializeVoice, resumeVoice, setVoiceMuted, stopVoice, useVoiceStore } from "../../lib/voice/controller";

export function openVoiceSettings() {
  if (window.location.pathname.includes("companion")) window.dispatchEvent(new Event("voice-open-settings"));
  else { useUiStore.getState().setSettingsTab("voice"); void useUiStore.getState().setView("settings"); }
}

export function VoiceControls({ conversationId, draft, onDraft, disabled = false, test = false, inline = false }: {
  conversationId: string; draft: string; onDraft: (text: string) => void; disabled?: boolean; test?: boolean; inline?: boolean;
}) {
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
    <button type="button" className={button} title={recording ? "结束录音并转写" : "语音输入"}
      aria-label={recording ? "结束录音并转写" : "语音输入"} disabled={disabled || (capturing && !recording)}
      onClick={() => recording ? finishCapture() : void beginCapture(conversationId, setPreview)}>
      {recording ? <Square size={15} className="text-red-500" /> : <Mic size={15} />}
    </button>
    {capturing && <><span role="status">{recording ? `录音 ${seconds}/30 秒` : state.phase === "connecting" ? "连接语音…" : "转写中…"}</span>
      <button type="button" className={button} onClick={() => stopVoice(conversationId)} aria-label="取消录音"><MicOff size={15} /></button></>}
    {!test && <button type="button" className={button} aria-label={state.muted ? "开启语音解说" : "静音语音解说"}
      aria-pressed={state.muted} onClick={() => setVoiceMuted(!state.muted)}>{state.muted ? <VolumeX size={15} /> : <Volume2 size={15} />}</button>}
    {["generating", "playing", "ready"].includes(state.phase) && <button type="button" className={button} onClick={() => stopVoice()} aria-label="停止语音"><Square size={15} /></button>}
    {state.phase === "ready" && <button type="button" className={button} onClick={resumeVoice} aria-label="播放语音"><Play size={15} /></button>}
    {owns && state.error && <span role="alert" className="text-red-500">{state.error}</span>}
  </>;

  const speechText = owns && state.speechText
    ? <p role="status" className="mt-1 text-on-surface-variant">{state.speechText}</p>
    : null;

  const previewBox = preview !== null ? <div className="mt-2 rounded-md border border-primary/20 p-2 space-y-2">
    <label className="block">转写预览（确认后再发送）<textarea aria-label="转写预览" value={preview}
      className="mt-1 w-full rounded bg-surface-container p-2 text-on-surface focus:outline-primary" rows={2}
      onChange={(event) => setPreview(event.target.value)} /></label>
    <div className="flex gap-3">
      <button type="button" className="text-primary disabled:opacity-40" disabled={disabled || !preview.trim()}
        onClick={() => { onDraft(mergeTranscript(draft, preview, false)); setPreview(null); }}>追加到输入框</button>
      <button type="button" className="text-primary disabled:opacity-40" disabled={disabled || !preview.trim()}
        onClick={() => { onDraft(mergeTranscript(draft, preview, true)); setPreview(null); }}>替换输入框</button>
      <button type="button" onClick={() => setPreview(null)}>丢弃</button>
    </div>
  </div> : null;

  if (inline) {
    return <>
      <div className="flex items-center gap-1">{buttons}</div>
      {(speechText || previewBox) && (
        <div className="absolute left-2 right-2 bottom-full z-20 mb-1 rounded-md bg-surface-container-lowest p-2 shadow-lg ring-1 ring-outline-variant/30">
          {speechText}
          {previewBox}
        </div>
      )}
    </>;
  }

  return <div className="px-4 pb-2 text-xs">
    <div className="flex flex-wrap items-center gap-1">{buttons}</div>
    {speechText}
    {previewBox}
  </div>;
}
