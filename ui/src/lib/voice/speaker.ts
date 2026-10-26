/**
 * 分段播报器（REQ-VOICE-FD-1 第一步）。
 *
 * 后端 `/tts` 单次上限 120 字，正好是一两句口语。与其在后端加一层流式响应，
 * 不如在客户端做流水线：按句切分、提前取下一句、逐句播放。这样
 *   1. 首句合成完就开播，不用等整段音频；
 *   2. 任何时候 stop() 都能立刻停住，并把剩余句子整体丢弃——"可抢占"是
 *      全双工会话循环的前提，比首音延迟更要紧；
 *   3. 后端契约完全不变，出问题只需回退这一个文件。
 *
 * 取音频与播放被抽成依赖注入，调度逻辑因此可以脱离 AudioContext 单测。
 */

/** 单句长度上限，与后端 TtsRequest.text 的 max_length 保持一致。 */
export const SPEECH_LIMIT = 120;

/** 提前生成但尚未播放的句子数。1 表示只预取下一句，足够掩盖句间停顿。 */
const PREFETCH_AHEAD = 1;

const SENTENCE = /[^。！？；!?;\n]+[。！？；!?;\n]?/g;
const SOFT_BREAK = /[，、,:：]/;

/** 在单句超长时退到逗号，仍超长才硬切。返回片段都不超过 limit。 */
export function hardSplit(text: string, limit: number = SPEECH_LIMIT): string[] {
  const out: string[] = [];
  let rest = text.trim();
  while (rest.length > limit) {
    let cut = -1;
    for (let index = limit; index > 0; index -= 1) {
      if (SOFT_BREAK.test(rest[index - 1])) {
        cut = index;
        break;
      }
    }
    if (cut < 0) cut = limit;
    const head = rest.slice(0, cut).trim();
    if (head) out.push(head);
    rest = rest.slice(cut).trim();
  }
  if (rest) out.push(rest);
  return out;
}

/**
 * 把一段解说切成可逐句合成的片段。
 *
 * 优先在句末标点断开，短句会合并到接近 limit 再切，避免一句话被拆成两次请求；
 * 单句本身超长时按逗号退让，最后才硬切。
 */
export function splitForSpeech(text: string, limit: number = SPEECH_LIMIT): string[] {
  const clean = text.replace(/\s+/g, " ").trim();
  if (!clean) return [];
  const sentences = clean.match(SENTENCE) ?? [clean];
  const out: string[] = [];
  let pending = "";
  for (const raw of sentences) {
    const sentence = raw.trim();
    if (!sentence) continue;
    if (sentence.length > limit) {
      if (pending) {
        out.push(pending);
        pending = "";
      }
      out.push(...hardSplit(sentence, limit));
      continue;
    }
    if (pending.length + sentence.length > limit) {
      out.push(pending);
      pending = sentence;
    } else {
      pending += sentence;
    }
  }
  if (pending) out.push(pending);
  return out;
}

export interface SpeechDeps {
  /** 合成一句音频。signal 中止时应尽快 reject。 */
  fetchAudio: (text: string, tone: string, signal: AbortSignal) => Promise<ArrayBuffer>;
  /** 播放一段音频，播完才 resolve。signal 中止时应立刻停下并 reject/resolve。 */
  play: (audio: ArrayBuffer, signal: AbortSignal) => Promise<void>;
}

export interface SpeechHandle {
  /** 已说完（含被 stop 打断）。永不 reject：播报失败不该影响会话主循环。 */
  done: Promise<void>;
  /** 是否被主动打断。 */
  interrupted: () => boolean;
  /** 立即停止当前播放并丢弃剩余句子。 */
  stop: () => void;
}

/**
 * 逐句播放一段文本，返回可抢占的句柄。
 *
 * 播报失败（网络、鉴权、音频解码）不会向外抛错：语音是辅助通道，它坏掉不应该
 * 让主任务跟着失败。失败信息通过 onError 交给调用方决定是否提示。
 */
export function speak(
  text: string,
  tone: string,
  deps: SpeechDeps,
  onError?: (error: unknown) => void,
): SpeechHandle {
  const pieces = splitForSpeech(text);
  const controller = new AbortController();
  const signal = controller.signal;
  let stopped = false;

  const done = (async () => {
    if (!pieces.length) return;
    const pending = new Map<number, Promise<ArrayBuffer>>();
    const fetchAt = (index: number) => {
      if (index >= pieces.length || pending.has(index) || stopped) return;
      const request = deps.fetchAudio(pieces[index], tone, signal);
      // 预取句可能永远不会被 await（前面失败或被 stop 打断），先挂一个处理函数，
      // 否则它的 rejection 会变成 unhandled。错误统一由下面的外层 catch 上报。
      request.catch(() => undefined);
      pending.set(index, request);
    };

    for (let index = 0; index < pieces.length; index += 1) {
      if (stopped) break;
      fetchAt(index);
      for (let ahead = 1; ahead <= PREFETCH_AHEAD; ahead += 1) fetchAt(index + ahead);
      try {
        const audio = await pending.get(index)!;
        if (stopped) break;
        await deps.play(audio, signal);
      } catch (error) {
        if (stopped) break;
        // 单句失败就放弃剩余部分：继续说半句反而更难听。
        onError?.(error);
        break;
      } finally {
        pending.delete(index);
      }
    }
  })();

  return {
    done,
    interrupted: () => stopped,
    stop: () => {
      if (stopped) return;
      stopped = true;
      controller.abort();
    },
  };
}
