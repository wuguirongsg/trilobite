import { listen } from "@tauri-apps/api/event";
import { useCallback, useEffect, useRef, useState } from "react";
import { refreshConvIndex } from "../agent/convStorage";
import { VoiceLoop } from "../../lib/voice/loop";
import { VoiceDialogue } from "../../lib/voice/dialogue";
import { setRealtimeVoiceActive } from "../../lib/voice/controller";
import { isVoiceSessionActive, reduceVoiceSession, type VoiceSessionState } from "./voiceSession";

export interface CompanionVoiceMessage {
  role: "user" | "assistant";
  text: string;
}

export interface CompanionVoiceSession {
  state: VoiceSessionState;
  error: string;
  active: boolean;
  /**
   * 会话内的对话轮次（REQ-173）：气泡按它渲染，也可用来判断「机器人是否已经回过话」。
   * 只保留最近若干条——气泡只显示当下这几轮，不是长期记录。
   */
  messages: CompanionVoiceMessage[];
  /** 最近一次有新内容的时刻（新转写、新回复、用户打字），30 秒空闲计时以此为准。 */
  lastActivityAt: number;
  toggle(): void;
  /** 气泡输入框发一句话；会话尚未开始时静默忽略（提示由气泡自己给）。 */
  sendText(text: string): void;
  /** 用户正在输入：只刷新活动时间，让自动收起不要打断打字。 */
  touch(): void;
}

/** 会话里最多保留的轮次：气泡是当下对话的实时视图，滚太长的历史既没用也吃内存。 */
const MAX_MESSAGES = 40;

/** Window-owned media session. Compact/expanded workspace mounts cannot stop it. */
export function useCompanionVoiceSession(): CompanionVoiceSession {
  const [state, setState] = useState<VoiceSessionState>("idle");
  const [error, setError] = useState("");
  const [messages, setMessages] = useState<CompanionVoiceMessage[]>([]);
  const [lastActivityAt, setLastActivityAt] = useState(0);
  const session = useRef<{ loop?: VoiceLoop; dialogue?: VoiceDialogue } | null>(null);

  const appendMessage = useCallback((message: CompanionVoiceMessage) => {
    setMessages((prev) => [...prev.slice(-(MAX_MESSAGES - 1)), message]);
  }, []);

  const stop = useCallback(() => {
    const previous = session.current;
    session.current = null;
    previous?.dialogue?.stop();
    previous?.loop?.stop();
    setRealtimeVoiceActive(false);
    // 上一轮的错误不能留到下一次会话：错误提示会自动过期，残留值会让它永不消失。
    setError("");
    // 会话结束就清空气泡内容：再开一次是从零开始的一段对话，不是接着上次。
    setMessages([]);
    setLastActivityAt(0);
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
          onText: (text) => {
            if (!valid()) return;
            const trimmed = text.trim();
            if (trimmed) {
              appendMessage({ role: "user", text: trimmed });
              setLastActivityAt(Date.now());
            }
            void current.dialogue?.reply(text);
          },
          onError: (message) => { if (valid()) { stop(); setError(message); } },
        });
        current.loop = loop;
        await loop.start();
        if (!valid()) return;
        current.dialogue = new VoiceDialogue(loop.connection, loop.audioContext, {
          onState: (phase) => { if (valid()) setState(phase); },
          onPlaying: (playing) => loop.setPlaying(playing),
          onBUpdate: () => { if (valid()) void refreshConvIndex(); },
          // 空串表示这一轮开始（先占一条空消息），随后每次句子事件回传的都是累计全文。
          onText: (generated) => {
            if (!valid()) return;
            if (!generated) {
              appendMessage({ role: "assistant", text: "" });
              return;
            }
            setMessages((prev) => {
              const next = [...prev];
              for (let index = next.length - 1; index >= 0; index -= 1) {
                if (next[index].role === "assistant") {
                  next[index] = { role: "assistant", text: generated };
                  return next;
                }
              }
              return [...next.slice(-(MAX_MESSAGES - 1)), { role: "assistant", text: generated }];
            });
            setLastActivityAt(Date.now());
          },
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
  }, [appendMessage, stop]);

  const sendText = useCallback((text: string) => {
    const trimmed = text.trim();
    if (!trimmed) return;
    const dialogue = session.current?.dialogue;
    if (!dialogue) return;
    appendMessage({ role: "user", text: trimmed });
    setLastActivityAt(Date.now());
    void dialogue.reply(trimmed);
  }, [appendMessage]);

  const touch = useCallback(() => setLastActivityAt(Date.now()), []);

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

  return { state, error, active: isVoiceSessionActive(state), messages, lastActivityAt, toggle, sendText, touch };
}
