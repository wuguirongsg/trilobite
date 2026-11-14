import { describe, expect, it } from "vitest";
import {
  INITIAL_TURNS,
  PAGE_TURNS,
  WINDOW_MIN_TURNS,
  countTurns,
  defaultWindowStart,
  earlierWindowStart,
  windowStartIndex,
} from "./messageWindow";
import type { Message } from "./types";

/** n 轮对话：每轮一条提问 + 一条回答，messageId 可预测。 */
function conversation(turns: number): Message[] {
  const messages: Message[] = [];
  for (let i = 0; i < turns; i += 1) {
    messages.push({ role: "user", content: `q${i}`, messageId: `u${i}` });
    messages.push({ role: "assistant", content: `a${i}`, messageId: `a${i}` });
  }
  return messages;
}

describe("messageWindow", () => {
  it("counts turns by user messages only", () => {
    expect(countTurns(conversation(3))).toBe(3);
    expect(countTurns([{ role: "assistant", content: "hi" }])).toBe(0);
    expect(countTurns([])).toBe(0);
  });

  it("keeps the last N turns without splitting a question from its answer", () => {
    const messages = conversation(21);
    const start = defaultWindowStart(messages, INITIAL_TURNS);
    expect(start).toBe((21 - INITIAL_TURNS) * 2);
    expect(messages[start]!.role).toBe("user");
    expect(messages[start]!.messageId).toBe(`u${21 - INITIAL_TURNS}`);
  });

  it("returns 0 when there are fewer turns than requested", () => {
    expect(defaultWindowStart(conversation(3), INITIAL_TURNS)).toBe(0);
    expect(defaultWindowStart([], INITIAL_TURNS)).toBe(0);
  });

  it("leaves short conversations untruncated", () => {
    expect(windowStartIndex(conversation(WINDOW_MIN_TURNS))).toBe(0);
    expect(windowStartIndex(conversation(WINDOW_MIN_TURNS + 1))).toBeGreaterThan(0);
  });

  it("honours a live anchor and falls back when the anchor is gone", () => {
    const messages = conversation(21);
    expect(windowStartIndex(messages, "u2")).toBe(4);
    expect(windowStartIndex(messages, "missing-id")).toBe(
      defaultWindowStart(messages, INITIAL_TURNS),
    );
  });

  it("steps back by PAGE_TURNS and stops at the top", () => {
    const messages = conversation(31); // 62 条
    const start = windowStartIndex(messages);
    const expanded = earlierWindowStart(messages, start, PAGE_TURNS);
    expect(expanded).toBe(start - PAGE_TURNS * 2);
    expect(earlierWindowStart(messages, expanded, PAGE_TURNS)).toBe(2);
    expect(earlierWindowStart(messages, 2, PAGE_TURNS)).toBe(0);
    expect(earlierWindowStart(messages, 0, PAGE_TURNS)).toBe(0);
  });

  it("keeps the window start fixed when newer messages are appended", () => {
    const messages = conversation(21);
    const anchor = messages[2]!.messageId!;
    const appended = [
      ...messages,
      ...conversation(2).map((message, i) => ({
        ...message,
        messageId: `late-${i}`,
      })),
    ];
    expect(windowStartIndex(messages, anchor)).toBe(2);
    expect(windowStartIndex(appended, anchor)).toBe(2);
  });
});
