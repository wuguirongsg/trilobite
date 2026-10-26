/**
 * 伙伴窗口的语音会话：轻点机器人开始听，说完一句话自动交给 B。
 *
 * 这里刻意不把转写塞进输入框：语音会话的意义就是「说完它就去做了」。
 * 要改字、要重发，用展开后的文字界面，那是另一条路。
 */
import { useCallback, useEffect, useRef, useState } from "react";
import {
  COMPANION_HOME_ID,
  createCompanionBConversation,
  ensureCompanionBHome,
  isBConversation,
  submitCompanionUserMessage,
} from "./companionMessagesClient";
import { getConvIndexSync, refreshConvIndex } from "../agent/convStorage";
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

/**
 * 语音要落在一条**可写**的 B 会话里。
 *
 * home（companion:b:home）是 B 的自主对话，后端对发往它的用户消息直接回
 * 409 legacy_home_readonly——语音往那里发必然失败。所以取最近一条普通 B 会话，
 * 一条都没有时新建一条。复用最近那条是为了让语音和文字接着同一个上下文聊。
 */
async function resolveVoiceConversation(): Promise<string> {
  await ensureCompanionBHome();
  await refreshConvIndex();
  const writable = getConvIndexSync()
    .filter((meta) => isBConversation(meta) && meta.id !== COMPANION_HOME_ID);
  return writable[0]?.id ?? (await createCompanionBConversation()).id;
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
  const [target, setTarget] = useState(conversationId);
  const loop = useRef<VoiceLoop | null>(null);
  // 目标会话要等解析后才确定，而转写回调是异步的：用 ref 让回调始终读到最新值。
  const targetRef = useRef(conversationId);
  // 会话没开时不必轮询：挂件长期开着，空转的代价是实打实的。
  const trace = useCompanionRunTrace(state === "idle" ? null : target, "b");

  const deliver = useCallback(async (text: string) => {
    try {
      await submitCompanionUserMessage({
        conversationId: targetRef.current,
        content: text,
        requestId: crypto.randomUUID(),
      });
    } catch (failure) {
      setError(reasonOf(failure));
      setState((current) => reduceVoiceSession(current, { type: "reply_end" }));
    }
  }, []);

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
      let writable: string;
      try {
        // 先定好落到哪条会话再开麦：否则第一句话会以 409 收场，
        // 而用户根本无从知道原因是「home 只读」。
        writable = await resolveVoiceConversation();
      } catch (cause) {
        setError(reasonOf(cause));
        setState("idle");
        return;
      }
      targetRef.current = writable;
      setTarget(writable);
      const instance = new VoiceLoop(writable, {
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
  }, [deliver]);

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
