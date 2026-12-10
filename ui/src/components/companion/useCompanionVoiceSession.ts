import { listen } from "@tauri-apps/api/event";
import { useCallback, useEffect, useRef, useState } from "react";
import { refreshConvIndex } from "../agent/convStorage";
import { VoiceLoop } from "../../lib/voice/loop";
import { VoiceDialogue, type VoiceAttachment, type VoiceAuthRequest, type VoiceEmotionState, type VoiceToolProgress } from "../../lib/voice/dialogue";
import { requestIdentity, voiceFetch, type VoiceConnection } from "../../lib/voice/client";
import { setRealtimeVoiceActive } from "../../lib/voice/controller";
import { judgeAddressee } from "../../lib/voice/addresseeJev";
import { isReplyGateEnabled } from "../../lib/voice/addresseeSettings";
import { INCOMPLETE_DEFER_MS, INCOMPLETE_TAIL_WAIT_MS, looksIncomplete } from "../../lib/voice/incomplete";
import { isVoiceSessionActive, reduceVoiceSession, type VoiceSessionState } from "./voiceSession";
import { mergeResultRefs, openVoiceResult, type VoiceResultRef } from "../../lib/voice/results";
import { inQuietHours, proactiveDelay } from "./companionProactive";
import { useT } from "../../i18n";

/** 接话判定结果（REQ-195），挂在用户那条消息上，界面据此标出「旁听 / 对你说」。 */
export interface VoiceJudgment {
  addressed: boolean;
  /** 命中的规则名或模型结论，判错时能直接指认到哪一条。 */
  reason: string;
  /** rule = 本地词表；jev = 判定模型。 */
  backend: string;
}

export interface CompanionVoiceMessage {
  role: "user" | "assistant";
  text: string;
  results?: VoiceResultRef[];
  /** 这一轮用户附带了哪些文件（REQ-COMP-ATTACH）：气泡只显示名单，内容在后端。 */
  attachments?: { name: string; mimeType: string }[];
  /** 只在接话开关打开时存在；关掉开关就没有标记，行为回到「每句都答」。 */
  judgment?: VoiceJudgment;
}

export interface CompanionVoiceSession {
  state: VoiceSessionState;
  error: string;
  active: boolean;
  toolProgress?: VoiceToolProgress | null;
  /**
   * 后端下发的情绪快照（REQ-EMO-2）。表情与语气都以它为准；没有语音对话时为空，
   * 此时机器人回到安静基线，不再靠本地事件攒情绪。
   */
  emotion?: VoiceEmotionState | null;
  speechTone?: string | null;
  /** 实际用户发言活动，单纯开麦等待时为 false。 */
  userSpeaking?: boolean;
  /**
   * 会话内的对话轮次（REQ-173）：气泡按它渲染，也可用来判断「机器人是否已经回过话」。
   * 只保留最近若干条——气泡只显示当下这几轮，不是长期记录。
   */
  messages: CompanionVoiceMessage[];
  /** 最近一次有新内容的时刻（新转写、新回复、用户打字），30 秒空闲计时以此为准。 */
  lastActivityAt: number;
  toggle(): void;
  /**
   * 开启会话（REQ-292）。auto = true 表示「打开即听」：用户手动关过之后不再生效，
   * 所以窗口显隐这种被动事件可以放心调用它。
   */
  start(auto?: boolean): void;
  /** 气泡输入框发一句话；会话尚未开始时静默忽略（提示由气泡自己给）。 */
  sendText(text: string, attachments?: readonly VoiceAttachment[]): void;
  /** 用户正在输入：只刷新活动时间，让自动收起不要打断打字。 */
  touch(): void;
  /**
   * 系统文件面板要打开的这段时间先别因为「窗口不可见」结束会话（REQ-COMP-ATTACH）。
   * 面板是独立的系统窗口，盖上来时 WebView 会把自己判成 hidden——照原样收，
   * 用户点一下加号就把这一轮聊没了。
   */
  beginFilePicker(): void;
  /** 面板关掉：若此刻窗口确实不可见（用户真的藏了窗口），再按原语义收会话。 */
  endFilePicker(): void;
  /** 是否还有更早的一段可以接着聊（REQ-196）。 */
  hasPrevious: boolean;
  /** 接着上一段说：把更早那段的最近轮次接回当前对话。 */
  resumePrevious(): void;
  /** 待用户点按的授权请求（REQ-204）；null 表示当前没有。 */
  pendingAuth: VoiceAuthRequest | null;
  /** 回传授权决定：批准只对当前这条请求生效，失效时给出错误提示。 */
  decideAuth(approved: boolean): Promise<void>;
}

/** 会话里最多保留的轮次：气泡是当下对话的实时视图，滚太长的历史既没用也吃内存。 */
const MAX_MESSAGES = 40;

/** 恢复时回填的轮次：够让人看见上次聊到哪，又不把气泡塞满。 */
const RESTORED_MESSAGES = 6;

/**
 * 关闭系统文件面板后等多久再判「窗口是不是真的不可见」。
 * 面板收起与 WebView 恢复可见不是同一瞬间，立刻判会把正常回来的窗口误当成藏起来的。
 */
const FILE_PICKER_HIDE_GRACE_MS = 1200;

/** /voice/thread/resume 与 /voice/thread/previous 的应答（REQ-196）。 */
interface VoiceThreadPayload {
  thread_id: string;
  resumed: boolean;
  recent: { role: "user" | "assistant"; content: string }[];
  has_previous: boolean;
}

async function fetchVoiceThread(connection: VoiceConnection, path: string): Promise<VoiceThreadPayload> {
  const response = await voiceFetch(connection, path, { ...requestIdentity(connection, crypto.randomUUID()) });
  return await response.json() as VoiceThreadPayload;
}

/**
 * 同一轮回答最多续说几次（REQ-194）。用户定的规则是「连续 3 次被打断就暂停」，
 * 即第 1、2 次打断后接着话题说，第 3 次就停下——所以这里的上限是 2。
 */
const MAX_CONTINUE = 2;

/** 第 3 次被打断后的静默说明：留在气泡里可回溯，但不朗读。文案见 companion.voice_session.continue_stop_note。 */

/** Window-owned media session. Compact/expanded workspace mounts cannot stop it. */
export function useCompanionVoiceSession(): CompanionVoiceSession {
  const t = useT();
  const [state, setState] = useState<VoiceSessionState>("idle");
  const [error, setError] = useState("");
  const [messages, setMessages] = useState<CompanionVoiceMessage[]>([]);
  const [lastActivityAt, setLastActivityAt] = useState(0);
  const [toolProgress, setToolProgress] = useState<VoiceToolProgress | null>(null);
  /** 后端情绪快照（REQ-EMO-2）：唯一真源，前端只做时间外推。 */
  const [emotion, setEmotion] = useState<VoiceEmotionState | null>(null);
  const [speechTone, setSpeechTone] = useState<string | null>(null);
  const [userSpeaking, setUserSpeaking] = useState(false);
  /** 是否还有更早的一段可以接着聊（REQ-196）；决定空态要不要给那个入口。 */
  const [hasPrevious, setHasPrevious] = useState(false);
  /** 待点按的授权请求（REQ-204）：同时只会有一条，后到的覆盖前一条。 */
  const [pendingAuth, setPendingAuth] = useState<VoiceAuthRequest | null>(null);
  const pendingAuthRef = useRef<VoiceAuthRequest | null>(null);
  pendingAuthRef.current = pendingAuth;
  const session = useRef<{ loop?: VoiceLoop; dialogue?: VoiceDialogue } | null>(null);
  /**
   * 用户是否手动关过麦（REQ-292）。关过就不再自动开启——否则用户按下关闭，
   * 下一次窗口显隐又自动打开，「关闭」这个操作等于没生效。
   */
  const userClosed = useRef(false);
  /** 本段会话已经主动开口几次（REQ-292）；用户一说话就归零。 */
  const proactiveAttempt = useRef(0);
  /**
   * 当前有几个系统文件面板开着（REQ-COMP-ATTACH）。打开期间「窗口不可见」不算用户离开：
   * macOS 的 NSOpenPanel 一盖上来，WebView 就把自己报成 hidden。
   */
  const filePickerDepth = useRef(0);
  /** 面板期间是否真的观察到「窗口被判不可见」：没有就不需要在关闭后补判，减少误收。 */
  const filePickerSawHidden = useRef(false);
  /** 面板关闭后那次补判的句柄；期间重新开面板要取消它，否则会误收新的一轮。 */
  const filePickerTimer = useRef<number | undefined>(undefined);
  /** 连续被打断且判为旁听的次数（REQ-194）；一轮播完、针对本人插话或叫名字时归零。 */
  const continueCount = useRef(0);
  /** 当前是否在播报——只有播报期间被打断才可能需要续说。 */
  const playingRef = useRef(false);
  /** 用户是否正在说话：用于区分「自然播完」和「被打断」。 */
  const speakingRef = useRef(false);
  /** 本段用户语音开始前是否正在播报：为真才进入续说判定。 */
  const interruptedRef = useRef(false);
  /**
   * 最近几句的对话快照（REQ-195），作为「前几句」交给接话判定。
   *
   * 没有这一列，判定只能看到孤立的一句：实测「那我们下午几点出发」单句被判成
   * 在跟家人说（0.31），明明是在接着聊出行安排。只留最近 8 条，旧话题快速过期。
   */
  const recentTurns = useRef<string[]>([]);
  /**
   * 助手这一轮已经说出去的话（REQ-195）。onText 回传的是**累计全文**，
   * 所以只能替换不能追加，否则同一句会重复进上文。
   * 等用户下一句进来时才定稿落进 recentTurns，天然按轮成对。
   */
  const assistantDraft = useRef("");
  /**
   * 上一句用户语音送判的时刻（REQ-195）。用来判断「这句是不是紧接自己上一句的续说」：
   * 人不会在一两秒内换个说话对象，所以这期间的「旁听」结论不可靠。
   */
  const lastUserTurnAt = useRef(0);
  /**
   * 正在等后半句的段落（REQ-195）。前半段以「然后」这类词收尾时挂在这里，
   * 后半句一到就合并再判，避免前半被抢答、后半被判成旁听。
   */
  const tailWaiter = useRef<{ text: string; timer: number; resolve: (merged: string) => void } | null>(null);

  /**
   * 等后半句（REQ-195）。返回合并后的文本。
   *
   * 超时没等到就返回原文——宁可照常回答一句没说完的话，也绝不把它吞掉。
   */
  const waitForTail = (text: string, capMs: number = INCOMPLETE_DEFER_MS) => new Promise<string>((resolve) => {
    const timer = window.setTimeout(() => {
      if (tailWaiter.current?.resolve === resolve) tailWaiter.current = null;
      resolve(text);
    }, capMs);
    tailWaiter.current = { text, timer, resolve };
  });

  const appendMessage = useCallback((message: CompanionVoiceMessage) => {
    setMessages((prev) => [...prev.slice(-(MAX_MESSAGES - 1)), message]);
  }, []);

  /**
   * 把迟到的那半句并进上一条用户气泡（REQ-198）。
   *
   * 合并的含义是「一句话被切成了两段」，不是「用户问了两句」——分成两条气泡，
   * 看起来就是两次独立提问，历史里也留下两条记录，和实际发生的对不上。
   */
  const mergeUserTail = useCallback((suffix: string) => {
    setMessages((prev) => {
      const next = [...prev];
      for (let index = next.length - 1; index >= 0; index -= 1) {
        if (next[index].role === "user") {
          next[index] = { ...next[index], text: `${next[index].text}${suffix}` };
          return next;
        }
      }
      // 找不到前一条（极端情况：挂起期间气泡被清过）就退化成新增，绝不吞字。
      return [...prev.slice(-(MAX_MESSAGES - 1)), { role: "user" as const, text: suffix }];
    });
  }, []);

  const stop = useCallback(() => {
    const previous = session.current;
    session.current = null;
    continueCount.current = 0;
    // 主动开口的次数按段算：这一段结束了，下一段重新从 10 秒起算。
    proactiveAttempt.current = 0;
    interruptedRef.current = false;
    playingRef.current = false;
    speakingRef.current = false;
    setUserSpeaking(false);
    // 会话结束清空上文：下一次是从零开始的一段对话，不能带着上次的语境判接话。
    recentTurns.current = [];
    assistantDraft.current = "";
    lastUserTurnAt.current = 0;
    // 挂着的「等后半句」必须解开：会话都结束了，不能让那句永远悬在 await 上。
    if (tailWaiter.current) {
      window.clearTimeout(tailWaiter.current.timer);
      tailWaiter.current.resolve(tailWaiter.current.text);
      tailWaiter.current = null;
    }
    // 面板补判也不能留到会话结束之后：那时 stop 一遍就够了，别再触发一次。
    if (filePickerTimer.current) {
      window.clearTimeout(filePickerTimer.current);
      filePickerTimer.current = undefined;
    }
    filePickerDepth.current = 0;
    filePickerSawHidden.current = false;
    previous?.dialogue?.stop();
    previous?.loop?.stop();
    setRealtimeVoiceActive(false);
    // 上一轮的错误不能留到下一次会话：错误提示会自动过期，残留值会让它永不消失。
    setError("");
    // 会话结束就清空气泡内容：再开一次是从零开始的一段对话，不是接着上次。
    setMessages([]);
    setHasPrevious(false);
    // 会话结束，卡在授权上的那条立刻作废：界面不再留一个点不动的按钮。
    setPendingAuth(null);
    setToolProgress(null);
    setSpeechTone(null);
    setLastActivityAt(0);
    setState("idle");
  }, []);

  const beginFilePicker = useCallback(() => {
    filePickerDepth.current += 1;
    // 又开了一个面板：上一次关闭时挂的补判作废，否则它会在面板开着时把会话收掉。
    if (filePickerTimer.current) {
      window.clearTimeout(filePickerTimer.current);
      filePickerTimer.current = undefined;
    }
  }, []);

  const endFilePicker = useCallback(() => {
    filePickerDepth.current = Math.max(0, filePickerDepth.current - 1);
    if (filePickerDepth.current > 0) return;
    // 面板期间窗口一直没被判过不可见：这台机器上就不存在这个误伤，什么都不用补。
    if (!filePickerSawHidden.current) return;
    filePickerSawHidden.current = false;
    console.debug("[voice] file_picker_closed", { hidden: document.hidden });
    filePickerTimer.current = window.setTimeout(() => {
      filePickerTimer.current = undefined;
      // 面板这次造成的 hidden 不该陪葬这一轮；真的把窗口藏了才照原语义收。
      if (filePickerDepth.current === 0 && document.hidden) stop();
    }, FILE_PICKER_HIDE_GRACE_MS);
  }, [stop]);

  /**
   * 开启语音会话（REQ-292）。auto = 「打开即听」的自动开启：
   * 这种情况下只有麦克风权限被拒值得打断用户，配置缺失就安静留在关闭态——
   * 屏幕右上角的「麦克风带叉」已经说明它没在听。
   */
  const start = useCallback((auto = false) => {
    if (session.current) return;
    // 用户手动关过就不再自动开；手动点击（auto=false）当然照开。
    if (auto && userClosed.current) return;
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
            speakingRef.current = true;
            setUserSpeaking(true);
            // 只有「正在播报时被插话」才可能需要续说；安静状态下开口从来不算。
            interruptedRef.current = playingRef.current;
            current.dialogue?.setUserSpeaking(true);
            if (current.dialogue?.beginUserSpeech()) interruptedRef.current = false;
            else current.dialogue?.interrupt();
            setError("");
            setState((state) => reduceVoiceSession(state, { type: "user_speech_start" }));
          },
          onSpeechEnd: () => {
            if (!valid()) return;
            speakingRef.current = false;
            setUserSpeaking(false);
            current.dialogue?.setUserSpeaking(false);
            setState((state) => reduceVoiceSession(state, { type: "user_speech_end" }));
          },
          onState: (phase) => { if (valid() && phase === "listening") setState("listening"); },
          onText: (text) => {
            if (!valid()) return;
            const trimmed = text.trim();
            // 后半句到货（REQ-195）：接在前半段后面一起判，这一次不再单独判定。
            // 气泡也并进上一条（REQ-198）：用户说的是一句话，分成两条会被读成两次提问。
            if (trimmed && tailWaiter.current) {
              const waiter = tailWaiter.current;
              tailWaiter.current = null;
              window.clearTimeout(waiter.timer);
              mergeUserTail(trimmed);
              setLastActivityAt(Date.now());
              waiter.resolve(`${waiter.text}${trimmed}`);
              return;
            }
            const interrupted = interruptedRef.current;
            interruptedRef.current = false;
            const responseWaitId = current.dialogue?.responseWaitId;
            if (trimmed) {
              // 用户回来了：主动开口的次数与服务端的「安静」判断都从头算。
              proactiveAttempt.current = 0;
              appendMessage({ role: "user", text: trimmed });
              setLastActivityAt(Date.now());
            }
            // 接话判断（REQ-195）：开关打开时才判这句是否对它说的；关闭则一律回应。
            if (trimmed && isReplyGateEnabled()) {
              void (async () => {
                // 助手上一轮说完的话先落进上文：省略主语的接话（「念吧」「接着」）
                // 单看这一句永远判不出来，得让它知道自己刚说过什么。
                if (assistantDraft.current) {
                  recentTurns.current = [...recentTurns.current, `助手：${assistantDraft.current}`].slice(-8);
                  assistantDraft.current = "";
                }
                // 先取上文再补本句，否则这句会出现在自己的上下文里。
                const recent = recentTurns.current.slice(-6);
                // 判一次同时拿到两件事：是不是在跟我说、这句说完没有。
                let verdict = await judgeAddressee(trimmed, { useJev: true, recent });
                if (!valid()) return;
                // 未完成句合并（REQ-195）：规则看出话尾悬着，或判定模型读下来觉得没落地，
                // 就先挂起等后半句。等到之后必须重判一次——半句上算出的接话结论
                // 不能直接套到整句上。
                let mergedText = trimmed;
                const modelSaysIncomplete = verdict.complete === false;
                if (!interrupted && (modelSaysIncomplete || looksIncomplete(trimmed))) {
                  const tail = await waitForTail(
                    trimmed,
                    modelSaysIncomplete ? INCOMPLETE_TAIL_WAIT_MS : INCOMPLETE_DEFER_MS,
                  );
                  if (!valid()) return;
                  if (tail !== trimmed) {
                    mergedText = tail;
                    verdict = await judgeAddressee(mergedText, { useJev: true, recent });
                    if (!valid()) return;
                  }
                }
                // 距离自己上一句多久：一两秒内不可能已经换了个说话对象。
                const continuity = Date.now() - lastUserTurnAt.current < 3000;
                lastUserTurnAt.current = Date.now();
                recentTurns.current = [...recentTurns.current, `用户：${mergedText}`].slice(-8);
                // 连续性豁免（REQ-195）：分句把一句完整的话切成两半时，后半句常被判「旁听」
                // 直接丢掉——截图上「点击提交就已经停保了」就是这么消失的。紧接自己上一句、
                // 又只有模型给的低分时，不让它一票否决；本地规则判出的旁听（叫了别人名字）仍然算数。
                if (!verdict.addressed && continuity && verdict.backend === "jev") {
                  verdict = { ...verdict, addressed: true, reason: `${verdict.reason}+continuation_guard` };
                }
                if (!valid()) return;
                // 判定结果回填到这条用户消息上，界面据此标出旁听/应答（REQ-195）。
                // 判错时用户可以直接指着这一行说「这句标错了」，不必靠猜它为什么没出声。
                setMessages((prev) => {
                  const next = [...prev];
                  for (let index = next.length - 1; index >= 0; index -= 1) {
                    if (next[index].role === "user") {
                      next[index] = {
                        ...next[index],
                        judgment: {
                          addressed: verdict.addressed,
                          reason: verdict.reason,
                          backend: verdict.backend,
                        },
                      };
                      return next;
                    }
                  }
                  return prev;
                });
                if (!verdict.addressed) {
                  if (responseWaitId) {
                    void current.dialogue?.respondToWait(mergedText, responseWaitId, false);
                    return;
                  }
                  if (interrupted) {
                    // 被打断，且这句是跟别人说的 → 接着上一话题继续说（REQ-194）。
                    const attempt = continueCount.current + 1;
                    if (attempt > MAX_CONTINUE) {
                      // 连续第 3 次：不再续说，留一行可回溯的说明，不占用播报。
                      continueCount.current = attempt;
                      appendMessage({ role: "assistant", text: t("companion.voice_session.continue_stop_note") });
                      setState("listening");
                      return;
                    }
                    continueCount.current = attempt;
                    console.debug("[voice] continue_after_interruption", { reason: verdict.reason, attempt });
                    void current.dialogue?.reply(mergedText, undefined, true);
                    return;
                  }
                  // 没被打断，只是旁听 → 记进上下文，不出声。
                  current.dialogue?.recordSideTalk(mergedText);
                  console.debug("[voice] reply_gate_silent", {
                    backend: verdict.backend,
                    reason: verdict.reason,
                  });
                  return;
                }
                continueCount.current = 0;
                // 提交合并后的全文（REQ-198）：前面若挂起等过半句，text 只是最后那一段，
                // 用它提交等于让模型只看见后半句，「最好是」落的那个空就补不上了。
                if (responseWaitId) void current.dialogue?.respondToWait(mergedText, responseWaitId);
                else void current.dialogue?.reply(mergedText);
              })();
              return;
            }
            // 开关关闭 → 完全回到旧行为：每句话都回应，被打断也照常回答。
            continueCount.current = 0;
            if (responseWaitId) void current.dialogue?.respondToWait(text, responseWaitId);
            else void current.dialogue?.reply(text);
          },
          onError: (message) => { if (valid()) { stop(); setError(message); } },
        });
        current.loop = loop;
        await loop.start();
        if (!valid()) return;
        // 接着上一段说（REQ-196）：先问一次「这一轮该接哪段」。取不到就当新段
        // 从零开始——历史恢复失败不该让人开不了口。
        const resumed = await fetchVoiceThread(loop.connection, "/thread/resume").catch(() => null);
        if (!valid()) return;
        setHasPrevious(Boolean(resumed?.has_previous));
        if (resumed?.recent.length) {
          setMessages(resumed.recent.slice(-RESTORED_MESSAGES)
            .map((turn) => ({ role: turn.role, text: turn.content })));
        }
        const recordResult = (result: VoiceResultRef) => {
          setMessages(previous => {
            const next = [...previous];
            let index = next.length - 1;
            while (index >= 0 && next[index].role !== "assistant") index--;
            if (index >= 0) next[index] = { ...next[index], results: mergeResultRefs(next[index].results ?? [], result) };
            else next.push({ role: "assistant", text: "", results: [result] });
            return next;
          });
        };
        current.dialogue = new VoiceDialogue(loop.connection, loop.audioContext, {
          onRecoverableError: (message) => { if (valid()) { setError(message); setState("listening"); } },
          onProgress: (progress) => { if (valid()) setToolProgress(progress); },
          onEmotion: (state) => { if (valid()) setEmotion(state); },
          onSpeechTone: (tone) => { if (valid()) setSpeechTone(tone); },
          onState: (phase) => { if (valid()) setState(phase); },
          onPlaying: (playing) => {
            loop.setPlaying(playing);
            playingRef.current = playing;
            // 一轮自然播完（用户没在说话）→ 连续打断计数归零。
            if (!playing && !speakingRef.current) continueCount.current = 0;
          },
          onBUpdate: () => { if (valid()) void refreshConvIndex(); },
          onResultRevision: (result) => {
            if (valid()) recordResult(result);
          },
          onResult: async (result, identity, currentTurn) => {
            if (!valid() || !currentTurn()) return false;
            recordResult(result);
            setLastActivityAt(Date.now());
            try {
              if (!currentTurn()) return false;
              return await openVoiceResult({ result_id: result.result_id, revision: result.revision, automatic: true, ...identity });
            } catch (cause) {
              if (valid() && currentTurn()) setError(t("companion.voice_session.error_open_result", { error: String(cause) }));
              return false;
            }
          },
          // 授权请求（REQ-204）：先亮出卡片再等点按。不接这个回调的话后端会按
          // 未批准处理，所以这里的 setState 不是「顺便刷新界面」而是链路的一环。
          onAuthRequest: (request) => {
            if (!valid()) return;
            setPendingAuth(request);
            setLastActivityAt(Date.now());
          },
          // 空串表示这一轮开始（先占一条空消息），随后每次句子事件回传的都是累计全文。
          onText: (generated) => {
            if (!valid()) return;
            if (!generated) {
              assistantDraft.current = "";
              appendMessage({ role: "assistant", text: "" });
              return;
            }
            // 只把这一轮新增的句子记进自拾取参照（REQ-292）：外放回声被 ASR
            // 转写回来时，要拿它跟原文比，重合就丢掉，不能当成用户刚说的话。
            if (generated.length > assistantDraft.current.length) {
              loop.notePlayedText(generated.slice(assistantDraft.current.length));
            }
            // 累计全文，替换而不是追加。
            assistantDraft.current = generated;
            setMessages((prev) => {
              const next = [...prev];
              for (let index = next.length - 1; index >= 0; index -= 1) {
                if (next[index].role === "assistant") {
                  next[index] = { ...next[index], text: generated };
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
        }, { history: resumed?.recent ?? [], threadId: resumed?.thread_id });
        current.dialogue.startNotifications();
      } catch (cause) {
        if (!valid()) return;
        stop();
        const denied = cause instanceof DOMException && cause.name === "NotAllowedError";
        // 自动开启时只有权限被拒值得报出来：未启用、未配置这类情况用户没点过麦克风，
        // 弹一条红字只会像故障；留在关闭态、让叉号图标说明现状即可。
        if (auto && !denied) {
          console.debug("[voice] auto_start_failed", { error: String(cause) });
          return;
        }
        setError(denied
          ? t("companion.voice_session.error_mic_denied")
          : cause instanceof Error ? cause.message : t("companion.voice_session.error_start"));
      }
    })();
  }, [appendMessage, mergeUserTail, stop, t]);

  /** 用户手动开关麦克风：关掉之后本次运行内不再自动重开。 */
  const toggle = useCallback(() => {
    if (session.current) {
      userClosed.current = true;
      stop();
      setError("");
      return;
    }
    userClosed.current = false;
    start();
  }, [start, stop]);

  const sendText = useCallback((text: string, attachments: readonly VoiceAttachment[] = []) => {
    const trimmed = text.trim();
    // 只发附件、不写字是常见用法：给一句占位的正文，历史里才看得出这轮发了什么。
    const body = trimmed || (attachments.length > 0 ? t("companion.bubble.attachment_only") : "");
    if (!body) return;
    const dialogue = session.current?.dialogue;
    if (!dialogue) return;
    appendMessage({
      role: "user",
      text: body,
      ...(attachments.length > 0
        ? { attachments: attachments.map((item) => ({ name: item.name, mimeType: item.mimeType })) }
        : {}),
    });
    proactiveAttempt.current = 0;
    setLastActivityAt(Date.now());
    const waitId = attachments.length > 0 ? undefined : dialogue.responseWaitId;
    // 带附件时不走「回应等待中的一步」：那条通道只送一句话，附件会静默丢掉。
    // 用户这时发文件，本来也等于换了话题，按新的一轮处理。
    if (waitId) void dialogue.respondToWait(body, waitId);
    else void dialogue.reply(body, undefined, false, attachments);
  }, [appendMessage, t]);

  const touch = useCallback(() => setLastActivityAt(Date.now()), []);

  /**
   * 主动开口（REQ-292）：让后端接着说一句，回答按正常轮次播放。
   *
   * 走 replyProactive 而不是另接一条播报链路：TTS、打断与播放态基线都只有一套，
   * 分叉出去就会出现「机器人说话时把自己当用户语音」的老问题；顺带也保证了
   * 它不占语音工具额度——这条通道本来就不走工具。
   */
  const speakUp = useCallback(() => {
    const dialogue = session.current?.dialogue;
    if (!dialogue) return;
    const attempt = proactiveAttempt.current;
    if (proactiveDelay(attempt) === null) return;
    proactiveAttempt.current = attempt + 1;
    // 说什么是后端的事：这里只告诉它「用户这轮没说话」，素材由后端取最近几轮
    // 真实对话。前端拼提示词会变成一条用户消息，也让回答变成「回一条指令」。
    void dialogue.replyProactive(attempt).catch(() => {
      // 主动开口失败不弹错误：用户没请求过这一句，界面回到聆听态即可。
      console.debug("[voice] proactive_failed");
    });
  }, []);

  /**
   * 静默主动开口的计时（REQ-292）。
   *
   * 只在「听着」时挂表：思考与播报期间不该再叠一句。用户任何新活动（说话、打字、
   * 工具进度）都会刷新 lastActivityAt，计时随之从头开始——所以每次的间隔是从
   * 上一次互动算起，而不是从会话开始算。
   */
  useEffect(() => {
    if (state !== "listening" || !session.current) return;
    if (inQuietHours(new Date().getHours())) return;
    const delay = proactiveDelay(proactiveAttempt.current);
    if (delay === null) return;
    const timer = window.setTimeout(() => speakUp(), delay);
    return () => window.clearTimeout(timer);
  }, [state, lastActivityAt, messages.length, speakUp]);

  /**
   * 回传一次授权决定（REQ-204）。
   *
   * 先清掉卡片再发请求：重复点按不会发出第二次决策，也避免界面停在一个
   * 已经处理过的按钮上。后端说失效时（409）用错误提示如实告知。
   */
  const decideAuth = useCallback(async (approved: boolean) => {
    const request = pendingAuthRef.current;
    const dialogue = session.current?.dialogue;
    if (!request || !dialogue) return;
    setPendingAuth(null);
    try {
      await dialogue.decideAuth(request.authId, approved);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("companion.voice_session.error_auth_expired"));
    }
  }, []);

  /**
   * 接着上一段说（REQ-196）：把更早那一段的最近轮次接回当前对话。
   *
   * 只在用户明说时切：自动猜「你其实想聊昨天那件事」会打断当下的语境，
   * 而真正需要的时刻用户自己最清楚。
   */
  const resumePrevious = useCallback(() => {
    // 先把引用取成常量：await 之后 session.current 可能已被 stop() 换掉，
    // 这里要保证切换的是「点下去时那一个」对话实例。
    const sessionNow = session.current;
    const dialogue = sessionNow?.dialogue;
    const loop = sessionNow?.loop;
    if (!dialogue || !loop) return;
    void (async () => {
      try {
        const previous = await fetchVoiceThread(loop.connection, "/thread/previous");
        if (!previous.thread_id || session.current?.dialogue !== dialogue) return;
        dialogue.switchThread(previous.thread_id, previous.recent);
        setHasPrevious(previous.has_previous);
        setMessages(previous.recent.slice(-RESTORED_MESSAGES)
          .map((turn) => ({ role: turn.role, text: turn.content })));
        setLastActivityAt(Date.now());
      } catch {
        // 没有更早的段：保持当前会话不动，用户接着说什么就是什么。
        setHasPrevious(false);
      }
    })();
  }, []);

  useEffect(() => {
    let disposed = false;
    const unlisteners: (() => void)[] = [];
    const register = async () => {
      const events = await Promise.all([
        listen<string>("voice-owner-changed", ({ payload }) => {
          if (payload === "companion-control") return;
          console.debug("[voice] session_stop", { reason: "owner_changed", payload });
          stop();
        }),
        listen("voice-config-changed", () => { console.debug("[voice] session_stop", { reason: "config_changed" }); stop(); }),
        listen<string>("voice-window-hidden", ({ payload }) => {
          if (payload !== "companion-control") return;
          console.debug("[voice] session_stop", { reason: "window_hidden_command" });
          stop();
        }),
      ]);
      if (disposed) events.forEach((unlisten) => unlisten());
      else unlisteners.push(...events);
    };
    void register().catch(() => undefined);
    const onHide = () => {
      if (!document.hidden) return;
      // 文件面板盖上来也算一次 hidden（REQ-COMP-ATTACH）：那时收会话，用户点个加号就白聊一轮。
      if (filePickerDepth.current > 0) {
        filePickerSawHidden.current = true;
        console.debug("[voice] session_stop_skipped", { reason: "file_picker_open" });
        return;
      }
      console.debug("[voice] session_stop", { reason: "window_hidden" });
      stop();
    };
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

  return { state, error, active: isVoiceSessionActive(state), toolProgress, emotion, speechTone, userSpeaking, messages, lastActivityAt, toggle, start, sendText, touch,
    beginFilePicker, endFilePicker,
    hasPrevious, resumePrevious, pendingAuth, decideAuth };
}
