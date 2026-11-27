import { describe, expect, it } from "vitest";
import { looksLikeOwnSpeech } from "./selfEcho";

describe("looksLikeOwnSpeech", () => {
  const heard = "little pause—localStorage mock 那事我先不动，";

  it("recognizes a misheard echo of its own sentence", () => {
    // 实测样本：机器人说的 little pause 被 ASR 听成 Little port。
    expect(looksLikeOwnSpeech(heard, "Little port")).toBe(true);
  });

  it("recognizes a verbatim echo", () => {
    expect(looksLikeOwnSpeech(heard, "那事我先不动")).toBe(true);
  });

  it("passes a genuine interruption through", () => {
    expect(looksLikeOwnSpeech(heard, "等一下")).toBe(false);
    expect(looksLikeOwnSpeech(heard, "叫我先把门")).toBe(false);
  });

  it("ignores recognized text much longer than the original", () => {
    expect(looksLikeOwnSpeech("好", "好我想问一下那个本地存储的事情怎么弄")).toBe(false);
  });
});
