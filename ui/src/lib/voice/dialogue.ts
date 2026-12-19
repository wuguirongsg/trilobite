import { requestIdentity, voiceFetch, voiceDecideAuth, type VoiceConnection } from "./client";
import { useI18n } from "../../i18n";
import { PcmPlayer } from "./pcmPlayer";
import type { VoiceResultRef } from "./results";

export interface DialogueMessage { role: "user" | "assistant"; content: string }

/** 用户本轮附加的文件（REQ-COMP-ATTACH）：只带路径与身份，内容由后端自己读。 */
export interface VoiceAttachment {
  path: string;
  name: string;
  mimeType: string;
}

/** 请求体里的附件字段名由后端定（snake_case），这里只在发请求时转换。 */
interface DialogueAttachmentWire { path: string; name: string; mime_type: string }
export interface VoiceToolProgress {
  step_id: string;
  step: number;
  tool: string;
  action: string;
  label: string;
  status: "generating" | "running" | "waiting" | "completed" | "failed";
  elapsed_ms: number;
  remaining_ms?: number;
  receiving?: boolean;
}
export interface DialogueEvent {
  type: "sentence" | "audio" | "sentence_end" | "heartbeat" | "done" | "error" | "auth_required" | "result" | "result_revision" | "tool_progress" | "user_wait" | "emotion";
  wait_id?: string;
  phase?: "prompting" | "waiting" | "finished";
  wait_status?: "responded" | "timed_out" | "cancelled";
  remaining_ms?: number;
  recoverable?: boolean;
  step_id?: string;
  step?: number;
  action?: string;
  label?: string;
  status?: VoiceToolProgress["status"];
  result?: VoiceResultRef;
  display_id?: string;
  request_id: string;
  segment?: number;
  text?: string;
  pcm?: string;
  sample_rate?: number;
  message?: string;
  elapsed_ms?: number;
  model_first_token_ms?: number;
  tts_elapsed_ms?: number;
  session_id?: string;
  turn_revision?: number;
  kind?: "answer" | "status";
  /** 情绪快照（REQ-EMO-2）：只在 type === "emotion" 时出现。 */
  state?: VoiceEmotionState;
  /** emotion 的持续情绪语气，或 sentence 对应音频段的实际语气。 */
  tone?: string;
  public_text_ms?: number;
  playback_id?: string;
  skipped?: string;
  /** 授权请求（REQ-204）：与上面几项无关，只在这一类事件上出现。 */
  auth_id?: string;
  tool?: string;
  summary?: string;
  reason?: string;
  expires_in_ms?: number;
}

/** 一条等用户点按的授权请求（REQ-204）。 */
export interface VoiceAuthRequest {
  authId: string;
  tool: string;
  summary: string;
  reason: string;
  expiresInMs: number;
}

/**
 * 后端下发的情绪快照（REQ-EMO-2）。
 *
 * 四维与 `companionEmotion.ts` 的 `EmotionDims` 同一套语义，但**真源在后端**：
 * 语气、温度、眼型都从这一份值来。前端只在两个快照之间按时间外推衰减，
 * 不再自己累加刺激——否则「机器人在笑、声音在生气」这类分裂迟早出现。
 */
export interface VoiceEmotionState {
  energy: number;
  tension: number;
  warmth: number;
  focus: number;
}

/** Keep draining WebKit's HTTP reader while PCM playback applies backpressure.
 * Pausing network reads until audio plays can strand the final audio/end marker
 * in a still-open reply whose server is waiting for our playback receipt.
 */
export async function* dialogueEvents(response: Response, signal: AbortSignal): AsyncGenerator<DialogueEvent> {
  if (!response.body) throw new Error("语音响应没有流式内容");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const events: { event: DialogueEvent; bytes: number }[] = [];
  const maxQueuedBytes = 8 * 1024 * 1024;
  let queuedBytes = 0;
  let pending = "";
  let ended = false;
  let stopped = false;
  let failed = false;
  let failure: unknown;
  let wake: (() => void) | undefined;
  const notify = () => { wake?.(); wake = undefined; };
  let cancellation: Promise<void> | undefined;
  const cancel = () => {
    notify();
    cancellation ??= reader.cancel().catch(() => undefined);
    return cancellation;
  };
  const parse = (value?: Uint8Array, done = false) => {
    pending += decoder.decode(value, { stream: !done });
    let lineEnd: number;
    while ((lineEnd = pending.indexOf("\n")) >= 0) {
      const line = pending.slice(0, lineEnd);
      pending = pending.slice(lineEnd + 1);
      const bytes = new TextEncoder().encode(line + "\n").byteLength;
      if (!line.trim()) { queuedBytes -= bytes; continue; }
      const event = JSON.parse(line) as DialogueEvent;
      if (event.type === "sentence_end") console.debug("[voice] sentence_end_received", {
        request_id: event.request_id, segment: event.segment, playback_id: event.playback_id,
        queued_bytes: queuedBytes,
      });
      // Heartbeats maintain transport liveness, never a playback receipt. Drop
      // them here so they cannot fill the queue while playback is suspended.
      if (event.type === "heartbeat") { queuedBytes -= bytes; continue; }
      events.push({ event, bytes });
    }
    if (pending.length > 2_000_000) throw new Error("语音响应过大");
    if (done && pending.trim()) throw new Error("语音响应未完整结束");
  };
  const pump = (async () => {
    try {
      while (!stopped && !signal.aborted) {
        const { value, done } = await reader.read();
        if (stopped || signal.aborted) break;
        queuedBytes += value?.byteLength ?? 0;
        if (queuedBytes > maxQueuedBytes) throw new Error("语音数据积压过多，已停止播放，请缩短讲解后重试");
        parse(value, done);
        notify();
        if (done) break;
      }
    } catch (error) {
      if (!stopped && !signal.aborted) { failed = true; failure = error; }
      void cancel();
    } finally { ended = true; notify(); }
  })();
  signal.addEventListener("abort", cancel, { once: true });
  try {
    while (!signal.aborted) {
      if (!events.length && !ended && !failed) await new Promise<void>((resolve) => { wake = resolve; });
      if (signal.aborted) break;
      if (failed) throw failure;
      const next = events.shift();
      if (next) {
        queuedBytes -= next.bytes;
        yield next.event;
      } else if (ended) break;
    }
  } finally {
    stopped = true;
    signal.removeEventListener("abort", cancel);
    await cancel();
    await pump;
    events.length = 0;
    reader.releaseLock();
  }
}

export interface DialogueHandlers {
  onState(state: "listening" | "thinking" | "speaking"): void;
  onPlaying(playing: boolean): void;
  onText(text: string): void;
  onError(message: string): void;
  onRecoverableError?(message: string): void;
  onBUpdate?(): void;
  onProgress?(progress: VoiceToolProgress | null): void;
  /** 需要用户点按的授权请求（REQ-204）；不接这个回调时后端按未批准处理。 */
  onAuthRequest?(request: VoiceAuthRequest): void;
  /** 后端情绪快照（REQ-EMO-2）：表情与语气都以它为准，前端只做时间外推。 */
  onEmotion?(state: VoiceEmotionState, tone: string): void;
  /** 跟随音频队列边界的本句语气；停止播放时清空。 */
  onSpeechTone?(tone: string | null): void;
  onResult?(result: VoiceResultRef, identity: { request_id: string; session_id: string; turn_revision: number; window_id: string }, current: () => boolean): Promise<boolean>;
  onResultRevision?(result: VoiceResultRef): void;
}

/** 会话段的接续参数（REQ-196）：由 /voice/thread/resume 给出。 */
export interface DialogueOptions {
  /** 该段最近的轮次，进来就能接着上次说。 */
  history?: readonly DialogueMessage[];
  /** 当前段 id；后端据此把轮次归到同一段，并在跨段时注入上一段的交接。 */
  threadId?: string;
}

interface Turn {
  id: string;
  controller: AbortController;
  heard: string[];
  hadAudio: boolean;
  recorded: boolean;
  revision: number;
  hadAnswerAudio: boolean;
  resetText?: boolean;
}

interface ResponseWait {
  id: string;
  playbackId: string;
  phase: "prompting" | "waiting";
  turn: Turn;
  inputId: string;
  hold?: Promise<unknown>;
  submitted?: boolean;
}

class ReplyError extends Error {
  constructor(message: string, readonly recoverable: boolean) { super(message); }
}

/** One foreground response, session-local history, no B task side effects. */
export class VoiceDialogue {
  private readonly player: PcmPlayer;
  private readonly history: DialogueMessage[] = [];
  private threadId?: string;
  private turn?: Turn;
  private stopped = false;
  private revision = 0;
  private notificationTimer?: ReturnType<typeof setInterval>;
  private polling = false;
  private notificationRequest?: AbortController;
  private notificationBackoffUntil = 0;
  private userSpeaking = false;
  private lastActivity = Date.now();
  private pendingAck?: string;
  private bDirectoryRevision = 0;
  private cancellation: Promise<unknown> = Promise.resolve();
  private responseWait?: ResponseWait;
  private responseInput?: ResponseWait;
  private speechTone: string | null = null;

  constructor(private readonly connection: VoiceConnection, context: AudioContext,
    private readonly handlers: DialogueHandlers, options: DialogueOptions = {}) {
    this.player = new PcmPlayer(context, (playing) => {
      console.debug("[voice] playback_state", { request_id: this.turn?.id, playing, context: context.state });
      handlers.onPlaying(playing);
      handlers.onSpeechTone?.(playing ? this.speechTone : null);
      if (!this.stopped) handlers.onState(playing ? "speaking" : this.turn ? "thinking" : "listening");
    });
    if (options.threadId) this.threadId = options.threadId;
    if (options.history?.length) this.replaceHistory(options.history);
  }

  /**
   * 换到另一段历史（REQ-196）：打开语音时恢复上次那段，或用户点「接着上一段说」。
   *
   * 只带最近 20 轮：上下文要接得上话头，不必把整段都塞给模型，也不该让首字延迟
   * 随历史长度一起涨。
   */
  switchThread(threadId: string, history: readonly DialogueMessage[]) {
    this.interrupt();
    this.threadId = threadId || undefined;
    this.replaceHistory(history);
    this.lastActivity = Date.now();
  }

  private replaceHistory(history: readonly DialogueMessage[]) {
    this.history.splice(0, this.history.length, ...history.slice(-20).map((m) => ({ ...m })));
  }

  setUserSpeaking(speaking: boolean) {
    this.userSpeaking = speaking;
    this.lastActivity = Date.now();
  }

  get responseWaitId(): string | undefined {
    return this.responseInput?.id ?? (this.responseWait?.phase === "waiting" ? this.responseWait.id : undefined);
  }

  /** A reply during an explicit wait belongs to this tool call, not a new turn. */
  beginUserSpeech(): boolean {
    const wait = this.responseWait;
    if (!wait || wait.submitted || wait.phase !== "waiting" || this.stopped || this.turn !== wait.turn) return false;
    this.responseInput = wait;
    wait.hold ??= this.waitInput(wait, "speech_start").catch(() => {
      if (this.turn !== wait.turn || this.stopped) return;
      this.interrupt();
      this.handlers.onRecoverableError?.("回应暂时无法送达，请再说一次。");
    });
    return true;
  }

  async respondToWait(text: string, waitId: string, addressed = true): Promise<void> {
    const wait = this.responseInput?.id === waitId ? this.responseInput : this.responseWait;
    if (!wait || wait.submitted || wait.id !== waitId || this.turn !== wait.turn || this.stopped) return;
    wait.submitted = true;
    if (addressed && /^(?:请|你先|先)?(?:停|停止|暂停|别继续|不要继续|stop|pause)[吧一下讲解。！!\s]*$/i.test(text.trim())) {
      this.interrupt();
      return;
    }
    if (addressed) {
      const heard = wait.turn.heard.splice(0).join("");
      if (heard) this.history.push({ role: "assistant", content: this.heardHistory(heard) });
      this.history.push({ role: "user", content: text.slice(0, 2000) });
      wait.turn.resetText = true;
      this.handlers.onText("");
    }
    try {
      await wait.hold;
      if (this.turn !== wait.turn) return;
      await this.waitInput(wait, addressed ? "reply" : "ignore", text);
      if (this.responseInput === wait) this.responseInput = undefined;
      if (addressed && this.responseWait === wait) this.responseWait = undefined;
      if (!addressed) { wait.inputId = crypto.randomUUID(); wait.hold = undefined; wait.submitted = false; }
    } catch {
      if (this.turn !== wait.turn) return;
      this.interrupt();
      this.handlers.onRecoverableError?.("回应暂时无法送达，请再说一次。");
    }
  }

  private async waitInput(wait: ResponseWait, action: "speech_start" | "reply" | "ignore", text = "") {
    const controller = new AbortController();
    const abort = () => controller.abort();
    const signal = wait.turn.controller.signal;
    signal.addEventListener("abort", abort, { once: true });
    const timer = setTimeout(abort, 3000);
    try {
      const response = await voiceFetch(this.connection, "/response-wait/input", {
        ...requestIdentity(this.connection, wait.turn.id), session_id: this.connection.session_id,
        turn_revision: wait.turn.revision, wait_id: wait.id, input_id: wait.inputId, action, text,
      }, controller.signal);
      if ((await response.json()).accepted !== true) throw new Error("response_not_accepted");
    } finally {
      clearTimeout(timer);
      signal.removeEventListener("abort", abort);
    }
  }

  startNotifications() {
    if (!this.connection.session_id || this.notificationTimer || this.stopped) return;
    this.notificationTimer = setInterval(() => { void this.pollNotifications(); }, 2000);
  }

  private async pollNotifications() {
    if (this.stopped || this.turn || this.userSpeaking || this.polling || Date.now() < this.notificationBackoffUntil
      || Date.now() - this.lastActivity < 1200) return;
    this.polling = true;
    const activity = this.lastActivity;
    const controller = new AbortController();
    this.notificationRequest = controller;
    const timer = setTimeout(() => controller.abort(), 5000);
    try {
      if (this.pendingAck) {
        await this.ackNotification(this.pendingAck);
        this.pendingAck = undefined;
      }
      const response = await voiceFetch(this.connection, "/b/notifications", {
        ...requestIdentity(this.connection, crypto.randomUUID()), session_id: this.connection.session_id,
      }, controller.signal);
      const data = await response.json() as { notifications: { notification_id: string }[]; directory_revision?: number };
      if (this.stopped) return;
      if (data.directory_revision && data.directory_revision !== this.bDirectoryRevision) {
        this.bDirectoryRevision = data.directory_revision;
        this.handlers.onBUpdate?.();
      }
      if (this.stopped || this.turn || this.userSpeaking || activity !== this.lastActivity) return;
      const notice = data.notifications[0];
      if (notice) await this.reply("", notice.notification_id);
    } catch {
      // A temporary polling failure must not tear down a working microphone.
      console.debug("[voice] b_notification_unavailable");
    } finally {
      clearTimeout(timer);
      if (this.notificationRequest === controller) this.notificationRequest = undefined;
      this.polling = false;
    }
  }

  private async ackNotification(id: string) {
    await voiceFetch(this.connection, "/b/notifications/ack", {
      ...requestIdentity(this.connection, crypto.randomUUID()), session_id: this.connection.session_id,
      notification_id: id,
    }, AbortSignal.timeout(3000));
  }

  interrupt() {
    const turn = this.turn;
    this.turn = undefined;
    this.responseWait = this.responseInput = undefined;
    this.handlers.onProgress?.(null);
    this.speechTone = null;
    this.player.stop();
    if (turn) {
      const revision = ++this.revision;
      console.debug("[voice] reply_cancelled", { request_id: turn.id, had_audio: turn.hadAudio, stopping: this.stopped });
      turn.controller.abort();
      this.record(turn, true);
      // Cancellation reaches LLM/TTS; the next answer waits for lease release.
      this.cancellation = Promise.allSettled([this.cancellation,
        voiceFetch(this.connection, this.connection.session_id ? "/interrupt" : "/cancel", {
          ...requestIdentity(this.connection, turn.id),
          ...(this.connection.session_id ? { session_id: this.connection.session_id, turn_revision: revision } : {}),
        })]);
    }
    if (!this.stopped) this.handlers.onState("listening");
  }

  stop() {
    if (this.stopped) return;
    this.stopped = true;
    this.notificationRequest?.abort();
    clearInterval(this.notificationTimer);
    this.notificationTimer = undefined;
    this.interrupt();
    if (this.connection.session_id) {
      void voiceFetch(this.connection, "/session/close", {
        ...requestIdentity(this.connection, crypto.randomUUID()), session_id: this.connection.session_id,
      }).catch(() => console.debug("[voice] session_close_unavailable", { session_id: this.connection.session_id }));
    }
  }

  /**
   * 记一句「旁听」的话：只进上下文，不触发回复（REQ-195）。
   *
   * 用户跟别人说话的内容对后续对话有价值（谁在场、在做什么），但不需要助手出声。
   * 因此把它作为普通 user 轮次写进 history，不发起 /dialogue 请求。
   */
  recordSideTalk(text: string) {
    const trimmed = text.trim();
    if (!trimmed || this.stopped) return;
    this.history.push({ role: "user", content: `（旁听这句，未回应）${trimmed.slice(0, 500)}` });
    this.lastActivity = Date.now();
  }

  /**
   * 本轮请求的轮次：把附件挂到最后一条用户消息上（REQ-COMP-ATTACH）。
   *
   * 只挂最后一条：历史里的附件早处理过了，再带上就是让后端把旧图重读一遍。
   * 发出去的是副本——history 只保存文本，附件不留在会话记录里。
   */
  private turnsWithAttachments(
    attachments: readonly VoiceAttachment[],
    tail?: DialogueMessage,
  ): (DialogueMessage & { attachments?: DialogueAttachmentWire[] })[] {
    // 后端 DialogueRequest.messages 上限 20 条，tail 要占一格；带 tail 时历史只能取 19 条，
    // 否则满 20 条历史 + 1 条 tail = 21 条会被 422 打回，整轮语音对话直接断掉。
    const historyBudget = tail ? 19 : 20;
    const turns: (DialogueMessage & { attachments?: DialogueAttachmentWire[] })[] =
      this.history.slice(-historyBudget).map((message) => ({ role: message.role, content: message.content }));
    // 主动开口的占位只活在这一次请求里：后端要求消息以用户轮结尾，但它不是用户
    // 说过的话，写进 history 会让下一轮模型看到一串「用户：……」。
    if (tail) turns.push({ role: tail.role, content: tail.content });
    if (attachments.length === 0) return turns;
    const last = turns[turns.length - 1];
    if (!last || last.role !== "user") return turns;
    const wire: DialogueAttachmentWire[] = attachments.map((item) => ({
      path: item.path,
      name: item.name,
      mime_type: item.mimeType,
    }));
    return [...turns.slice(0, -1), { ...last, attachments: wire }];
  }

  async reply(text: string, notificationId?: string, continuation = false, attachments: readonly VoiceAttachment[] = [],
              proactive = false, proactiveAttempt = 0) {
    if (this.stopped || (!text.trim() && !notificationId)) return;
    this.lastActivity = Date.now();
    this.interrupt();
    const turn: Turn = { id: crypto.randomUUID(), revision: ++this.revision,
      controller: new AbortController(), heard: [], hadAudio: false, hadAnswerAudio: false, recorded: false };
    this.turn = turn;
    if (!notificationId && !proactive) {
      // 续说不是「用户提了新问题」，而是「刚才那句闲聊不是对你说的，接着上面说」。
      // 旁听内容不进历史，只把一条续说指令放进上下文，模型才不会再回答一遍闲聊。
      // 主动开口同理：占位省略号不是用户说的话，只进本次请求，不进 history。
      this.history.push({
        role: "user",
        content: continuation
          ? `（刚才那句「${text.slice(0, 200)}」是旁人在跟别人说话，不是对你说的。开头先用一句很短的话自然承接（例如「好，我接着说」），然后接着你上一段的意思继续往下说；不要重复已经说过的内容，也不要评论那句闲聊。）`
          : text.slice(0, 2000),
      });
    }
    this.handlers.onText("");
    this.handlers.onState("thinking");
    const signal = turn.controller.signal;
    const started = performance.now();
    let stage = "cancellation";
    console.debug("[voice] reply_started", { request_id: turn.id, chars: text.length });
    const slowTimer = setInterval(() => console.debug("[voice] reply_pending", {
      request_id: turn.id, stage, elapsed_ms: Math.round(performance.now() - started), had_audio: turn.hadAudio,
    }), 10000);
    const current = () => !signal.aborted && this.turn === turn && !this.stopped;
    try {
      await this.cancellation;
      if (!current()) return;
      stage = "request";
      const response = await voiceFetch(this.connection, "/dialogue", {
        ...requestIdentity(this.connection, turn.id),
        // 界面语言（REQ-299）：用户还没说过话时，回答语言靠它兜底。
        // 只决定「说什么语言」，不改变界面自身的渲染语言。
        locale: useI18n.getState().locale,
        messages: notificationId
          ? this.turnsWithAttachments([], { role: "user", content: "（后台事件到达，请结合当前对话回应）" })
          : this.turnsWithAttachments(attachments, proactive ? { role: "user", content: text.slice(0, 2000) } : undefined),
        ...(proactive ? { proactive: true, proactive_attempt: proactiveAttempt } : {}),
        ...(notificationId ? { notification_id: notificationId } : {}),
        ...(this.threadId ? { thread_id: this.threadId } : {}),
        ...(this.connection.session_id ? { session_id: this.connection.session_id, turn_revision: turn.revision } : {}),
      }, signal);
      stage = "model_stream";
      console.debug("[voice] reply_headers", { request_id: turn.id, status: response.status });
      const sentences = new Map<number, string>();
      const sentenceTones = new Map<number, string>();
      const tonedSegments = new Set<number>();
      const audioSegments = new Set<number>();
      const statusSegments = new Set<number>();
      const acknowledgedSpeech = new Set<string>();
      let done = false;
      let generated = "";
      for await (const event of dialogueEvents(response, signal)) {
        if (!current()) return;
        if (event.request_id !== turn.id) throw new Error("语音回答身份不匹配");
        if (this.connection.session_id && (event.session_id !== this.connection.session_id || event.turn_revision !== turn.revision)) {
          throw new Error("语音回答轮次已失效");
        }
        if (event.type === "error") throw new ReplyError(event.message ?? "语音回答失败", event.recoverable === true);
        if (event.type === "user_wait") {
          if (!event.wait_id || !event.playback_id) throw new Error("等待回应的身份不完整");
          if (event.phase === "prompting") {
            this.responseWait = { id: event.wait_id, playbackId: event.playback_id, phase: "prompting", turn,
              inputId: crypto.randomUUID() };
          } else if (this.responseWait?.id === event.wait_id) {
            if (event.phase === "finished") {
              if (event.wait_status === "timed_out" && this.responseInput?.id === event.wait_id) {
                // Local VAD saw a reply, but its hold request may have lost the
                // race with the server deadline. Never play the next step over it.
                this.interrupt();
                return;
              }
              this.responseWait = undefined;
              if (this.responseInput?.id === event.wait_id) this.responseInput = undefined;
              if (event.reason === "response_incomplete") {
                this.handlers.onRecoverableError?.("没有收到完整回应，讲解已暂停，请再说一次。");
              }
              this.handlers.onState(this.userSpeaking ? "listening" : "thinking");
            }
            else if (event.phase === "waiting") {
              this.responseWait.phase = "waiting";
              const english = typeof document !== "undefined" && document.documentElement.lang.startsWith("en");
              this.handlers.onProgress?.({ step_id: event.wait_id, step: event.step ?? 1, tool: "wait_for_user_response", action: "",
                label: event.label?.slice(0, 80) ?? (english ? "Waiting for your reply" : "等待你的回应"), status: "waiting", elapsed_ms: 0,
                remaining_ms: Math.max(0, event.remaining_ms ?? 0), receiving: this.userSpeaking || !!this.responseInput });
              this.handlers.onState("listening");
            }
          }
          stage = "user_response";
          continue;
        }
        if (event.type === "tool_progress") {
          if (typeof event.label === "string" && typeof event.step_id === "string" && Number.isSafeInteger(event.step)
              && event.step! > 0 && ["generating", "running", "waiting", "completed", "failed"].includes(event.status ?? "")) {
            this.handlers.onProgress?.({ step_id: event.step_id, step: event.step!, tool: event.tool ?? "", action: event.action ?? "",
              label: event.label.slice(0, 80), status: event.status!, elapsed_ms: Math.max(0, event.elapsed_ms ?? 0) });
          }
          continue;
        }
        if (event.type === "result_revision") {
          if (event.result) this.handlers.onResultRevision?.(event.result);
          continue;
        }
        if (event.type === "result") {
          if (!event.result || !event.display_id) continue;
          const identity = { request_id: turn.id, session_id: this.connection.session_id!,
            turn_revision: turn.revision, window_id: this.connection.window_id };
          let shown = false;
          try { shown = await this.handlers.onResult?.(event.result, identity, current) ?? false; }
          catch { /* Document is already durable; a UI failure must not stop the microphone. */ }
          if (!current()) return;
          try {
            await voiceFetch(this.connection, "/results/ack", { ...identity, result_id: event.result.result_id,
              revision: event.result.revision, display_id: event.display_id, shown }, signal);
          } catch {
            // A presentation receipt is not a speech dependency. The backend
            // will report unconfirmed display after its bounded wait; do not
            // tear down the microphone for a document-window transport error.
            console.debug("[voice] result_display_ack_unconfirmed", { request_id: turn.id });
          }
          continue;
        }
        if (event.type === "auth_required") {
          // 请求先于对应工具执行到达：这里只转给界面，决策由 decideAuth 回传。
          // 不 continue 的话会掉进下面的 sentence 分支，把空文本当成一句话。
          if (event.auth_id) this.handlers.onAuthRequest?.({
            authId: event.auth_id, tool: event.tool ?? "", summary: event.summary ?? "",
            reason: event.reason ?? "", expiresInMs: event.expires_in_ms ?? 0,
          });
          continue;
        }
        if (event.type === "emotion") {
          // 情绪快照先于语音到达：它不改文本、不改播放，只更新表情与后续语气。
          if (event.state) this.handlers.onEmotion?.(event.state, event.tone ?? "自然");
          continue;
        }
        if (event.type === "sentence") {
          if (turn.resetText) { generated = ""; turn.resetText = false; }
          sentences.set(event.segment!, event.text ?? "");
          sentenceTones.set(event.segment!, event.tone ?? "自然");
          if (event.kind === "status") statusSegments.add(event.segment!);
          else {
            generated += event.text ?? "";
            this.handlers.onText(generated);
          }
          stage = "tts_stream";
          console.debug("[voice] sentence", { request_id: turn.id, segment: event.segment, kind: event.kind,
            elapsed_ms: event.elapsed_ms, model_first_token_ms: event.model_first_token_ms, public_text_ms: event.public_text_ms });
        } else if (event.type === "audio") {
          if (event.sample_rate !== 24000 || !event.pcm) throw new Error("语音音频格式无效");
          if (!turn.hadAudio) console.debug("[voice] first_audio", { request_id: turn.id, kind: event.kind, reply_ms: Math.round(performance.now() - started), tts_ms: event.tts_elapsed_ms });
          if (event.kind !== "status" && !turn.hadAnswerAudio) {
            turn.hadAnswerAudio = true;
            console.debug("[voice] first_answer_audio", { request_id: turn.id, reply_ms: Math.round(performance.now() - started) });
          }
          turn.hadAudio = true;
          const pcm = Uint8Array.from(atob(event.pcm), (char) => char.charCodeAt(0));
          if (pcm.byteLength % 2) throw new Error("语音音频分包无效");
          if (pcm.byteLength && !tonedSegments.has(event.segment!) && this.handlers.onSpeechTone) {
            tonedSegments.add(event.segment!);
            const tone = sentenceTones.get(event.segment!) ?? "自然";
            // 网络可能提前送来下一句。等前面已排程的声音结束，才让脸跟着换语气。
            this.player.markSentence(() => {
              if (!current()) return;
              this.speechTone = tone;
              this.handlers.onSpeechTone?.(tone);
            });
          }
          stage = "audio_playback";
          await this.player.append(pcm, signal);
          stage = "tts_stream";
          if (current() && pcm.byteLength) audioSegments.add(event.segment!);
        } else if (event.type === "sentence_end") {
          const sentence = sentences.get(event.segment!);
          console.debug("[voice] sentence_end", { request_id: turn.id, segment: event.segment,
            playback_id: event.playback_id, has_audio: audioSegments.has(event.segment!), skipped: event.skipped });
          if (sentence && !event.skipped && audioSegments.has(event.segment!)) {
            if (event.playback_id) {
              if (!acknowledgedSpeech.has(event.playback_id)) {
                stage = "speech_playback";
                await this.confirmSpeech(turn, event.playback_id, sentence, !statusSegments.has(event.segment!));
                acknowledgedSpeech.add(event.playback_id);
                stage = "model_stream";
              }
            } else if (!statusSegments.has(event.segment!)) this.player.markSentence(() => { if (current()) turn.heard.push(sentence); });
          }
        } else if (event.type === "done") done = true;
      }
      if (!current()) return;
      if (!done) throw new Error("语音回答连接提前结束，请重试");
      stage = "playback_drain";
      console.debug("[voice] reply_stream_done", { request_id: turn.id, had_audio: turn.hadAudio });
      await this.player.drain(signal);
      if (!current()) return;
      this.record(turn, false);
      if (notificationId) {
        // Only fully played notifications are acknowledged. Keep a failed ack
        // locally so polling retries the ack, never the already heard audio.
        this.pendingAck = notificationId;
        try { await this.ackNotification(notificationId); this.pendingAck = undefined; }
        catch { console.debug("[voice] b_notification_ack_pending"); }
      }
      if (!current()) return;
      console.debug("[voice] reply_completed", { request_id: turn.id, elapsed_ms: Math.round(performance.now() - started) });
      this.turn = undefined;
      this.responseWait = this.responseInput = undefined;
      this.handlers.onProgress?.(null);
      this.handlers.onState("listening");
    } catch (error) {
      if (!current()) return;
      console.warn("[voice] reply_error", { request_id: turn.id, stage,
        error_type: error instanceof Error ? error.name : "unknown", elapsed_ms: Math.round(performance.now() - started) });
      this.interrupt();
      if (notificationId) {
        this.notificationBackoffUntil = Date.now() + 10000;
        console.debug("[voice] b_notification_playback_deferred");
      } else if (error instanceof ReplyError && error.recoverable) {
        this.handlers.onRecoverableError?.(error.message);
      } else this.handlers.onError(error instanceof Error ? error.message : "语音回答失败");
    } finally {
      clearInterval(slowTimer);
    }
  }

  /**
   * 回传一次授权决定（REQ-204）。
   *
   * 批准只对这一个 auth_id 生效：请求已超时、已取消或会话已换时后端返回 409，
   * 这里如实抛出，让界面显示「点了但没生效」而不是假装成功。
   */
  /**
   * 主动开口（REQ-292）。
   *
   * 用户轮只放一个省略号，真正的意图走 proactive 字段：塞长提示会被后端当成
   * 用户发言落库，下次回到这段历史就显示一条用户没说过的话，模型也会把它当成
   * 「回答一条消息」。该说什么由后端结合最近几轮真实对话决定；attempt 告诉它
   * 这是第几次主动开口，第二次起只许收尾、不许追问。
   */
  async replyProactive(attempt = 0): Promise<void> {
    await this.reply("……", undefined, false, [], true, attempt);
  }

  async decideAuth(authId: string, approved: boolean): Promise<void> {
    await voiceDecideAuth(this.connection, authId, authId, approved);
  }

  private async confirmSpeech(turn: Turn, playbackId: string, sentence: string, record = true) {
    const signal = turn.controller.signal;
    const current = () => !signal.aborted && this.turn === turn && !this.stopped;
    await new Promise<void>((resolve, reject) => {
      let settled = false;
      const finish = (error?: Error) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        signal.removeEventListener("abort", abort);
        if (error) reject(error); else resolve();
      };
      const abort = () => finish();
      const timer = setTimeout(() => finish(new Error("等待讲解播放结束超时，已停止后续操作")), 120_000);
      signal.addEventListener("abort", abort, { once: true });
      console.debug("[voice] playback_marker_registered", { request_id: turn.id, playback_id: playbackId });
      this.player.markSentence(() => {
        if (settled) return;
        console.debug("[voice] playback_marker_completed", { request_id: turn.id, playback_id: playbackId });
        if (current() && record) turn.heard.push(sentence);
        finish();
      });
      if (signal.aborted) finish();
    });
    if (!current()) return;
    if (this.responseWait?.playbackId === playbackId) {
      this.responseWait.phase = "waiting";
    }
    const controller = new AbortController();
    const abort = () => controller.abort();
    signal.addEventListener("abort", abort, { once: true });
    const timer = setTimeout(abort, 3000);
    try {
      const response = await voiceFetch(this.connection, "/playback/ack", {
        ...requestIdentity(this.connection, turn.id), session_id: this.connection.session_id,
        turn_revision: turn.revision, playback_id: playbackId, playback_completed: true,
      }, controller.signal);
      if ((await response.json()).playback_completed !== true) throw new Error("讲解播放结果未确认，已停止后续操作");
      console.debug("[voice] speech_ack", { request_id: turn.id, playback_id: playbackId, playback_completed: true });
    } finally {
      clearTimeout(timer);
      signal.removeEventListener("abort", abort);
    }
  }

  private record(turn: Turn, interrupted: boolean) {
    if (turn.recorded) return;
    turn.recorded = true;
    const marker = interrupted && turn.hadAudio
      ? "（语音被打断，后续及未完整播放的句子不视为已告知用户。）" : "";
    const content = this.heardHistory(turn.heard.join(""), marker);
    if (content) this.history.push({ role: "assistant", content });
    if (this.history.length > 20) this.history.splice(0, this.history.length - 20);
  }

  private heardHistory(text: string, marker = ""): string {
    const budget = 2000 - marker.length;
    const prefix = "（较早口播省略，以下为最近已播内容。）";
    return (text.length <= budget ? text : prefix + text.slice(-(budget - prefix.length))) + marker;
  }
}
