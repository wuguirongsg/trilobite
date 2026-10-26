/**
 * 伙伴窗口的语音会话：轻点机器人开始听，说完一句话自动交给 B。
 *
 * 这里刻意不把转写塞进输入框：语音会话的意义就是「说完它就去做了」。
 * 要改字、要重发，用展开后的文字界面，那是另一条路。
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { COMPANION_HOME_ID, ensureCompanionBHome, submitCompanionUserMessage } from "./companionMessagesClient";
import { useCompanionRunTrace } from "./CompanionRunTrace";
import { reduceVoiceSession, type VoiceSessionState } from "./voiceSession";
import { interruptVoicePlayback } from "../../lib/voice/controller";
import { VoiceLoop } from "../../lib/voice/loop";

/** 运行已结束的状态：B 停了，麦克风该交还给用户。 */
const SETTLED = new Set(["completed", "failed", "cancelled", "interrupted", "timeout"]);

/**
 * 取出真实失败原因。
 *
 * Tauri 的命令失败抛出的是字符串而不是 Error，用 `instanceof Error` 判断会把它
 * 恰好丢掉——用户就只能看到一句「请稍后重试」，完全无从下手。
 */
function reasonOf(cause: unknown): string {
  if (typeof cause === "string" && cause.trim()) return cause;
  if (cause instanceof Error && cause.message) return cause.message;
  return "发送失败，请稍后重试";
}

export interface CompanionVoiceSession {
  state: VoiceSessionState;
  error: string;
  active: boolean;
  toggle(): void;
}

export function useCompanionVoiceSession(conversationId: string = COMPANION_HOME_ID): CompanionVoiceSession {
  const [state, setState] = useState<VoiceSessionState>("idle");
  const [error, setError] = useState("");
  const loop = useRef<VoiceLoop | null>(null);
  // 会话没开时不必轮询：挂件长期开着，空转的代价是实打实的。
  const trace = useCompanionRunTrace(state === "idle" ? null : conversationId, "b");

  const deliver = useCallback(async (text: string) => {
    try {
      // 挂件模式下用户可能从没展开过工作台，home 会话就不存在。
      // 这里兜一次：幂等，已存在时几乎不花时间。
      await ensureCompanionBHome();
      await submitCompanionUserMessage({ conversationId, content: text, requestId: crypto.randomUUID() });
    } catch (failure) {
      setError(reasonOf(failure));
      setState((current) => reduceVoiceSession(current, { type: "reply_end" }));
    }
  }, [conversationId]);

  const toggle = useCallback(() => {
    if (loop.current) {
      loop.current.stop();
      loop.current = null;
      setState("idle");
      setError("");
      return;
    }
    setError("");
    setState("listening");
    void (async () => {
      try {
        // 先确保会话存在再开麦：否则第一句话会以「发送失败」收场，
        // 而用户根本无从知道原因是伙伴会话还没建出来。
        await ensureCompanionBHome();
      } catch (cause) {
        setError(reasonOf(cause));
        setState("idle");
        return;
      }
      const instance = new VoiceLoop(conversationId, {
        onSpeechStart: (interrupting) => {
          // 用户开口优先于任何播报：先把播报停掉，再进入听。
          if (interrupting) interruptVoicePlayback();
          setState((current) => reduceVoiceSession(current, { type: "user_speech_start" }));
        },
        onSpeechEnd: () => setState((current) => reduceVoiceSession(current, { type: "user_speech_end" })),
        onState: () => undefined,
        onText: (text) => { void deliver(text); },
        onError: (message) => setError(message),
      });
      loop.current = instance;
      try {
        await instance.start();
      } catch (cause) {
        instance.stop();
        if (loop.current === instance) loop.current = null;
        setError(reasonOf(cause));
        setState("idle");
      }
    })();
  }, [conversationId, deliver]);

  useEffect(() => {
    if (state === "idle") return;
    const run = trace.runs[0];
    if (!run) return;
    setState((current) => reduceVoiceSession(current, SETTLED.has(run.status)
      ? { type: "task_finished" }
      : { type: "task_started" }));
  }, [trace.runs, state]);

  useEffect(() => () => { loop.current?.stop(); loop.current = null; }, []);

  return { state, error, active: state !== "idle", toggle };
}
