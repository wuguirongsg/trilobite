import { describe, expect, it } from "vitest";
import { hardSplit, speak, splitForSpeech, SPEECH_LIMIT, type SpeechDeps } from "./speaker";

const encoder = new TextEncoder();
const decoder = new TextDecoder();

/** 生成足够长的解说，确保被切成多片——短文本本来就只有一片，测不出调度。 */
function longText(count: number): string {
  return Array.from({ length: count }, (_, index) => `第${index + 1}句大概十个字左右。`).join("");
}

function recordingDeps(played: string[], fetched: string[]): SpeechDeps {
  return {
    fetchAudio: async (text) => {
      fetched.push(text);
      return encoder.encode(text).buffer as ArrayBuffer;
    },
    play: async (audio) => {
      played.push(decoder.decode(audio));
    },
  };
}

describe("splitForSpeech", () => {
  it("returns nothing for blank text", () => {
    expect(splitForSpeech("   ")).toEqual([]);
    expect(splitForSpeech("")).toEqual([]);
  });

  it("keeps a short line intact as a single piece", () => {
    expect(splitForSpeech("我看一下这个文件。")).toEqual(["我看一下这个文件。"]);
    // 120 字以内不拆分：多切只会多花一次合成都换不来更早的首音。
    expect(splitForSpeech("甲。乙。丙。")).toEqual(["甲。乙。丙。"]);
  });

  it("splits long narration and never exceeds the backend limit", () => {
    const text = longText(12);
    const pieces = splitForSpeech(text);
    expect(pieces.length).toBeGreaterThan(1);
    for (const piece of pieces) expect(piece.length).toBeLessThanOrEqual(SPEECH_LIMIT);
    expect(pieces.join("")).toBe(text);
  });

  it("falls back to commas for a single over-long sentence", () => {
    const pieces = hardSplit("这一小句大概二十来个字左右，".repeat(12));
    expect(pieces.length).toBeGreaterThan(1);
    for (const piece of pieces) expect(piece.length).toBeLessThanOrEqual(SPEECH_LIMIT);
  });

  it("hard-cuts text with no punctuation at all", () => {
    const pieces = hardSplit("字".repeat(SPEECH_LIMIT * 2 + 7));
    expect(pieces).toHaveLength(3);
    expect(pieces.every((piece) => piece.length <= SPEECH_LIMIT)).toBe(true);
  });
});

describe("speak", () => {
  it("plays every piece in order and resolves when done", async () => {
    const played: string[] = [];
    const fetched: string[] = [];
    const text = longText(12);
    const handle = speak(text, "自然", recordingDeps(played, fetched));
    await handle.done;
    const pieces = splitForSpeech(text);
    expect(played).toEqual(pieces);
    expect(handle.interrupted()).toBe(false);
  });

  it("starts fetching the next piece before the current one finishes playing", async () => {
    const fetched: string[] = [];
    const gate: { resolve: () => void } = { resolve: () => undefined };
    const playing = new Promise<void>((resolve) => {
      gate.resolve = resolve;
    });
    const deps: SpeechDeps = {
      fetchAudio: async (text) => {
        fetched.push(text);
        return encoder.encode(text).buffer as ArrayBuffer;
      },
      play: async () => {
        await playing;
      },
    };
    const handle = speak(longText(30), "自然", deps);
    const pieces = splitForSpeech(longText(30));
    // 预取是同步发起的：第一句还没播完，后两片已经在路上。
    expect(fetched).toEqual(pieces.slice(0, 2));
    expect(pieces.length).toBeGreaterThan(2);
    gate.resolve();
    handle.stop();
    await handle.done;
  });

  it("stops after the current piece and drops the rest", async () => {
    const played: string[] = [];
    const fetched: string[] = [];
    const inner = recordingDeps(played, fetched);
    let handle: ReturnType<typeof speak> | undefined;
    const deps: SpeechDeps = {
      fetchAudio: inner.fetchAudio,
      play: async (audio) => {
        played.push(decoder.decode(audio));
        handle?.stop();
      },
    };
    handle = speak(longText(12), "自然", deps);
    await handle.done;
    expect(played).toHaveLength(1);
    expect(handle.interrupted()).toBe(true);
  });

  it("stops without playing anything when called before the first frame", async () => {
    const played: string[] = [];
    const fetched: string[] = [];
    const handle = speak(longText(12), "自然", recordingDeps(played, fetched));
    handle.stop();
    await handle.done;
    expect(played).toEqual([]);
  });

  it("reports a synthesis failure once and resolves instead of rejecting", async () => {
    const errors: unknown[] = [];
    const deps: SpeechDeps = {
      fetchAudio: async () => {
        throw new Error("provider down");
      },
      play: async () => undefined,
    };
    const handle = speak(longText(12), "自然", deps, (error) => errors.push(error));
    await expect(handle.done).resolves.toBeUndefined();
    // 预取句的失败不该被重复上报，也不该让 done reject。
    expect(errors).toHaveLength(1);
    expect(String(errors[0])).toContain("provider down");
  });

  it("aborts in-flight synthesis when stopped", async () => {
    const signals: AbortSignal[] = [];
    const deps: SpeechDeps = {
      fetchAudio: (_text, _tone, signal) => {
        signals.push(signal);
        return new Promise<ArrayBuffer>((_resolve, reject) => {
          signal.addEventListener("abort", () => reject(new Error("aborted")));
        });
      },
      play: async () => undefined,
    };
    const handle = speak(longText(12), "自然", deps);
    await Promise.resolve();
    handle.stop();
    await handle.done;
    expect(signals.length).toBeGreaterThan(0);
    expect(signals.every((signal) => signal.aborted)).toBe(true);
  });
});
