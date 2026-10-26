/**
 * 伙伴窗口的语音会话：轻点机器人开始听，说完一句话自动交给 B。
 *
 * 这里刻意不把转写塞进输入框：语音会话的意义就是「说完它就去做了」。
 * 要改字、要重发，用展开后的文字界面，那是另一条路。
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { COMPANION_HOME_ID, submitCompanionUserMessage } from "./companionMessagesClient";
import { useCompanionRunTrace } from "./CompanionRunTrace";
import { reduceVoiceSession, type VoiceSessionState } from "./voiceSession";
import { interruptVoicePlayback } from "../../lib/voice/controller";
import { VoiceLoop } from "../../lib/voice/loop";

/** 运行已结束的状态：B 停了，麦克风该交还给用户。 */
const SETTLED = new Set(["completed", "failed", "cancelled", "interrupted", "timeout"]);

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
      await submitCompanionUserMessage({ conversationId, content: text, requestId: crypto.randomUUID() });
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "发送失败，请稍后重试");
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
    loop.current = new VoiceLoop(conversationId, {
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
    void loop.current.start();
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
