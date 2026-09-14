import { describe, expect, it } from "vitest";
import { ensureMessageIdentity, newMessageId } from "./messageIdentity";
import type { Message } from "./types";

describe("newMessageId", () => {
  it("returns unique ids", () => {
    expect(newMessageId()).not.toBe(newMessageId());
  });
});

describe("ensureMessageIdentity", () => {
  it("assigns an id to every message missing one", () => {
    const messages: Message[] = [
      { role: "user", content: "hi" },
      { role: "assistant", content: "hello" },
    ];
    const next = ensureMessageIdentity(messages);
    expect(next[0].messageId).toBeTruthy();
    expect(next[1].messageId).toBeTruthy();
    expect(next[0].messageId).not.toBe(next[1].messageId);
  });

  it("derives stable ids for legacy history across reloads", () => {
    const legacy: Message[] = [
      { role: "user", content: "hi" },
      { role: "assistant", content: "hello" },
    ];
    const first = ensureMessageIdentity(legacy);
    const reloaded = ensureMessageIdentity(first.map((message) => ({ ...message, messageId: undefined })));
    expect(reloaded[0].messageId).toBe(first[0].messageId);
    expect(reloaded[1].messageId).toBe(first[1].messageId);
  });

  it("keeps existing ids and returns the same array when nothing changes", () => {
    const messages: Message[] = [
      { role: "user", content: "hi", messageId: "u1" },
      { role: "assistant", content: "hello", messageId: "a1" },
    ];
    const next = ensureMessageIdentity(messages);
    expect(next).toBe(messages);
    expect(next[0].messageId).toBe("u1");
    expect(next[1].messageId).toBe("a1");
  });
});
