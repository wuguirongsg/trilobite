import { beforeEach, describe, expect, it } from "vitest";
import { emptyBucket, useAgentStore } from "./agentStore";
import type { Message } from "../components/agent/types";

function resetStore() {
  useAgentStore.setState({
    selectedConversationId: "c1",
    conversationsById: { c1: emptyBucket(), c2: emptyBucket() },
    runsById: {},
    activeRunByConversation: {},
    pendingAuthByRun: {},
    pendingSendsByConversation: {},
  });
}

beforeEach(resetStore);

describe("conversation buckets", () => {
  it("hydrates an empty bucket but never replaces loaded messages on selection", () => {
    const stored: Message[] = [{ role: "user", messageId: "u1", content: "task" }];
    const store = useAgentStore.getState();
    store.selectConversation("c1", stored);
    const completed: Message[] = [...stored, {
      role: "assistant", messageId: "a1", content: "complete reply", streaming: false,
    }];
    store.setMessages("c1", completed);
    store.selectConversation("c2");
    // A late read can arrive after the run has already completed; checking
    // activeRunByConversation alone would still lose this completed reply.
    store.selectConversation("c1", stored);
    expect(useAgentStore.getState().conversationsById.c1.messages).toBe(completed);
    expect(useAgentStore.getState().selectedConversationId).toBe("c1");
  });

  it("keeps messages isolated per conversation", () => {
    const user: Message = { role: "user", messageId: "m1", content: "hello" };
    useAgentStore.getState().setMessages("c1", [user]);

    useAgentStore.getState().selectConversation("c2");
    expect(useAgentStore.getState().conversationsById.c2.messages).toEqual([]);
    expect(useAgentStore.getState().conversationsById.c1.messages).toEqual([user]);
  });

  it("preserves drafts per conversation", () => {
    useAgentStore.getState().setDraft("c1", { text: "draft a" });
    useAgentStore.getState().selectConversation("c2");
    useAgentStore.getState().setDraft("c2", { text: "draft b" });

    useAgentStore.getState().selectConversation("c1");
    expect(useAgentStore.getState().conversationsById.c1.draft.text).toBe("draft a");
    expect(useAgentStore.getState().conversationsById.c2.draft.text).toBe("draft b");
  });

  it("resetDraft only clears the target conversation", () => {
    useAgentStore.getState().setDraft("c1", { text: "a" });
    useAgentStore.getState().setDraft("c2", { text: "b" });
    useAgentStore.getState().resetDraft("c1");
    expect(useAgentStore.getState().conversationsById.c1.draft.text).toBe("");
    expect(useAgentStore.getState().conversationsById.c2.draft.text).toBe("b");
  });
});

describe("run tracking", () => {
  it("marks only the running conversation active", () => {
    useAgentStore.getState().startRun({
      runId: "r1",
      conversationId: "c1",
      targetMessageId: "m1",
      status: "running",
    });
    expect(useAgentStore.getState().activeRunByConversation.c1).toBe("r1");
    expect(useAgentStore.getState().activeRunByConversation.c2).toBeUndefined();
  });

  it("finishRun clears the conversation and pending auth without touching others", () => {
    const store = useAgentStore.getState();
    store.startRun({ runId: "r1", conversationId: "c1", targetMessageId: "m1", status: "running" });
    store.startRun({ runId: "r2", conversationId: "c2", targetMessageId: "m2", status: "running" });
    store.pushPendingAuth("r1", { requestId: "a1", name: "write_file", detail: "x" });

    useAgentStore.getState().finishRun("r1");
    const state = useAgentStore.getState();
    expect(state.activeRunByConversation.c1).toBeUndefined();
    expect(state.activeRunByConversation.c2).toBe("r2");
    expect(state.pendingAuthByRun.r1).toBeUndefined();
    expect(state.runsById.r1).toBeUndefined();
    expect(state.runsById.r2).toBeDefined();
  });

  it("resolves one auth request without dropping siblings", () => {
    const store = useAgentStore.getState();
    store.startRun({ runId: "r1", conversationId: "c1", targetMessageId: "m1", status: "running" });
    store.pushPendingAuth("r1", { requestId: "a1", name: "t1", detail: "1" });
    store.pushPendingAuth("r1", { requestId: "a2", name: "t2", detail: "2" });

    useAgentStore.getState().resolvePendingAuth("r1", "a1");
    expect(useAgentStore.getState().pendingAuthByRun.r1).toEqual([
      { requestId: "a2", name: "t2", detail: "2" },
    ]);

    useAgentStore.getState().resolvePendingAuth("r1", "a2");
    expect(useAgentStore.getState().pendingAuthByRun.r1).toBeUndefined();
  });
});

describe("pending sends", () => {
  it("queues per conversation and drops the cancelled item only", () => {
    const store = useAgentStore.getState();
    store.enqueuePendingSend("c1", { id: "p1", text: "first", mentions: [], attachments: [], createdAt: 1 });
    store.enqueuePendingSend("c1", { id: "p2", text: "second", mentions: [], attachments: [], createdAt: 2 });
    store.enqueuePendingSend("c2", { id: "p3", text: "other", mentions: [], attachments: [], createdAt: 3 });

    expect(useAgentStore.getState().pendingSendsByConversation.c1.map((i) => i.id)).toEqual(["p1", "p2"]);
    expect(useAgentStore.getState().pendingSendsByConversation.c2.map((i) => i.id)).toEqual(["p3"]);

    useAgentStore.getState().removePendingSend("c1", "p1");
    expect(useAgentStore.getState().pendingSendsByConversation.c1.map((i) => i.id)).toEqual(["p2"]);

    useAgentStore.getState().removePendingSend("c1", "p2");
    expect(useAgentStore.getState().pendingSendsByConversation.c1).toBeUndefined();
    expect(useAgentStore.getState().pendingSendsByConversation.c2).toHaveLength(1);
  });

  it("keeps the newest items when a conversation queue exceeds the cap", () => {
    for (let i = 0; i < 25; i += 1) {
      useAgentStore.getState().enqueuePendingSend("c1", {
        id: `p${i}`, text: `m${i}`, mentions: [], attachments: [], createdAt: i,
      });
    }
    const items = useAgentStore.getState().pendingSendsByConversation.c1;
    expect(items).toHaveLength(20);
    expect(items[0].id).toBe("p5");
    expect(items[19].id).toBe("p24");
  });

  it("clearPendingSends leaves other conversations untouched", () => {
    const store = useAgentStore.getState();
    store.enqueuePendingSend("c1", { id: "p1", text: "a", mentions: [], attachments: [], createdAt: 1 });
    store.enqueuePendingSend("c2", { id: "p2", text: "b", mentions: [], attachments: [], createdAt: 2 });

    useAgentStore.getState().clearPendingSends("c1");
    expect(useAgentStore.getState().pendingSendsByConversation.c1).toBeUndefined();
    expect(useAgentStore.getState().pendingSendsByConversation.c2).toHaveLength(1);
  });

  it("finishing a run leaves the queue intact for the next turn", () => {
    const store = useAgentStore.getState();
    store.startRun({ runId: "r1", conversationId: "c1", targetMessageId: "m1", status: "running" });
    store.enqueuePendingSend("c1", { id: "p1", text: "next", mentions: [], attachments: [], createdAt: 1 });

    useAgentStore.getState().finishRun("r1");
    expect(useAgentStore.getState().pendingSendsByConversation.c1).toHaveLength(1);
  });
});
