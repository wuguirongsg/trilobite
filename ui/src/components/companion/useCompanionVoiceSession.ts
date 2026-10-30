import { listen } from "@tauri-apps/api/event";
import { useCallback, useEffect, useRef, useState } from "react";
import { refreshConvIndex } from "../agent/convStorage";
import { VoiceLoop } from "../../lib/voice/loop";
import { VoiceDialogue } from "../../lib/voice/dialogue";
import { setRealtimeVoiceActive } from "../../lib/voice/controller";
import { isVoiceSessionActive, reduceVoiceSession, type VoiceSessionState } from "./voiceSession";

export interface CompanionVoiceSession {
  state: VoiceSessionState;
  error: string;
  active: boolean;
  toggle(): void;
}

/** Window-owned media session. Compact/expanded workspace mounts cannot stop it. */
export function useCompanionVoiceSession(): CompanionVoiceSession {
  const [state, setState] = useState<VoiceSessionState>("idle");
  const [error, setError] = useState("");
  const session = useRef<{ loop?: VoiceLoop; dialogue?: VoiceDialogue } | null>(null);

  const stop = useCallback(() => {
    const previous = session.current;
    session.current = null;
    previous?.dialogue?.stop();
    previous?.loop?.stop();
    setRealtimeVoiceActive(false);
    // 上一轮的错误不能留到下一次会话：错误提示会自动过期，残留值会让它永不消失。
    setError("");
    setState("idle");
  }, []);

  const toggle = useCallback(() => {
    if (session.current) { stop(); setError(""); return; }
    const current: { loop?: VoiceLoop; dialogue?: VoiceDialogue } = {};
    session.current = current;
    const valid = () => session.current === current;
    setError("");
    setState("connecting");
    setRealtimeVoiceActive(true);
    void (async () => {
      try {
        const loop = new VoiceLoop("voice:companion-control", {
          onSpeechStart: () => {
            if (!valid()) return;
            current.dialogue?.setUserSpeaking(true);
            current.dialogue?.interrupt();
            setError("");
            setState((state) => reduceVoiceSession(state, { type: "user_speech_start" }));
          },
          onSpeechEnd: () => {
            if (!valid()) return;
            current.dialogue?.setUserSpeaking(false);
            setState((state) => reduceVoiceSession(state, { type: "user_speech_end" }));
          },
          onState: (phase) => { if (valid() && phase === "listening") setState("listening"); },
          onText: (text) => { if (valid()) void current.dialogue?.reply(text); },
          onError: (message) => { if (valid()) { stop(); setError(message); } },
        });
        current.loop = loop;
        await loop.start();
        if (!valid()) return;
        current.dialogue = new VoiceDialogue(loop.connection, loop.audioContext, {
          onState: (phase) => { if (valid()) setState(phase); },
          onPlaying: (playing) => loop.setPlaying(playing),
          onBUpdate: () => { if (valid()) void refreshConvIndex(); },
          onText: () => undefined,
          // 回答失败必须连会话一起收掉：只记错误会让人停在「我在听」——屏幕一直画麦克风、
          // 麦克风也一直在采集，而链路其实已经断了，看上去就是卡死回不到表情。
          onError: (message) => { if (valid()) { stop(); setError(message); } },
        });
        current.dialogue.startNotifications();
      } catch (cause) {
        if (!valid()) return;
        stop();
        setError(cause instanceof DOMException && cause.name === "NotAllowedError"
          ? "麦克风权限被拒绝，请在系统设置中允许后重试"
          : cause instanceof Error ? cause.message : "无法开始语音对话");
      }
    })();
  }, [stop]);

  useEffect(() => {
    let disposed = false;
    const unlisteners: (() => void)[] = [];
    const register = async () => {
      const events = await Promise.all([
        listen<string>("voice-owner-changed", ({ payload }) => { if (payload !== "companion-control") stop(); }),
        listen("voice-config-changed", () => stop()),
        listen<string>("voice-window-hidden", ({ payload }) => { if (payload === "companion-control") stop(); }),
      ]);
      if (disposed) events.forEach((unlisten) => unlisten());
      else unlisteners.push(...events);
    };
    void register().catch(() => undefined);
    const onHide = () => { if (document.hidden) stop(); };
    window.addEventListener("pagehide", stop);
    document.addEventListener("visibilitychange", onHide);
    return () => {
      disposed = true;
      stop();
      unlisteners.forEach((unlisten) => unlisten());
      window.removeEventListener("pagehide", stop);
      document.removeEventListener("visibilitychange", onHide);
    };
  }, [stop]);

  return { state, error, active: isVoiceSessionActive(state), toggle };
}
