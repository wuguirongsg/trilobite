import { describe, expect, it } from "vitest";
import { actorIdForRole, ensureMessageIdentity, legacyMessageId, newMessageId } from "./messageIdentity";
import type { Message } from "./types";

describe("newMessageId", () => {
  it("returns unique ids", () => {
    expect(newMessageId()).not.toBe(newMessageId());
  });
});

describe("legacyMessageId", () => {
  it("is deterministic for same conversation/ordinal/content", () => {
    expect(legacyMessageId("c1", 0, "hi")).toBe(legacyMessageId("c1", 0, "hi"));
  });

  it("differs across conversation, ordinal or content", () => {
    const base = legacyMessageId("c1", 0, "hi");
    expect(legacyMessageId("c2", 0, "hi")).not.toBe(base);
    expect(legacyMessageId("c1", 1, "hi")).not.toBe(base);
    expect(legacyMessageId("c1", 0, "hi!")).not.toBe(base);
  });
});

describe("actorIdForRole", () => {
  it("maps roles to actor ids", () => {
    expect(actorIdForRole("user")).toBe("user");
    expect(actorIdForRole("assistant")).toBe("assistant");
    expect(actorIdForRole("plan")).toBe("plan");
  });
});

describe("ensureMessageIdentity", () => {
  it("assigns an id to every message missing one", () => {
    const messages: Message[] = [
      { role: "user", content: "hi" },
      { role: "assistant", content: "hello" },
    ];
    const next = ensureMessageIdentity(messages, "c1");
    expect(next[0].messageId).toBeTruthy();
    expect(next[1].messageId).toBeTruthy();
    expect(next[0].messageId).not.toBe(next[1].messageId);
  });

  it("fills actorId from role", () => {
    const next = ensureMessageIdentity([{ role: "user", content: "hi" }], "c1");
    expect(next[0].actorId).toBe("user");
  });

  it("derives deterministic legacy ids stable across reloads", () => {
    const legacy: Message[] = [
      { role: "user", content: "hi" },
      { role: "assistant", content: "hello" },
    ];
    const first = ensureMessageIdentity(legacy, "c1");
    const reloaded = ensureMessageIdentity(
      first.map((message) => ({ ...message, messageId: undefined })),
      "c1",
    );
    expect(reloaded[0].messageId).toBe(first[0].messageId);
    expect(reloaded[1].messageId).toBe(first[1].messageId);
    // 确定性 ID 与手工计算一致
    expect(first[0].messageId).toBe(legacyMessageId("c1", 0, "hi"));
  });

  it("derives different legacy ids for different conversations", () => {
    const legacy: Message[] = [{ role: "user", content: "hi" }];
    expect(ensureMessageIdentity(legacy, "c1")[0].messageId).not.toBe(
      ensureMessageIdentity(legacy, "c2")[0].messageId,
    );
  });

  it("keeps existing ids and returns the same array when nothing changes", () => {
    const messages: Message[] = [
      { role: "user", content: "hi", messageId: "u1", actorId: "user" },
      { role: "assistant", content: "hello", messageId: "a1", actorId: "assistant" },
    ];
    const next = ensureMessageIdentity(messages, "c1");
    expect(next).toBe(messages);
    expect(next[0].messageId).toBe("u1");
    expect(next[1].messageId).toBe("a1");
  });
});
