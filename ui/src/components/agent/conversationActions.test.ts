import { beforeEach, describe, expect, it, vi } from "vitest";
import { emptyBucket, useAgentStore } from "../../stores/agentStore";
import type { Message } from "./types";

const mocks = vi.hoisted(() => ({
  saveConv: vi.fn(),
  loadConvMessages: vi.fn(),
  hydrate: vi.fn(),
}));

vi.mock("./convStorage", () => ({
  saveConv: mocks.saveConv,
  loadConvMessages: mocks.loadConvMessages,
  genId: () => "new",
  makeWelcomeMsg: () => ({ role: "assistant", content: "welcome" }),
}));
vi.mock("../../lib/projectConversation", () => ({
  bindNewConversationIfNavigatingProject: vi.fn(),
  hydrateScopeForConversation: mocks.hydrate,
}));
vi.mock("../../stores/uiStore", () => ({
  useUiStore: { getState: () => ({ view: "agent" }) },
}));

import { openConversation } from "./conversationActions";

const t = ((key: string) => key) as never;
const old: Message[] = [{ role: "user", messageId: "u", content: "task" }];
const latest: Message[] = [...old, { role: "assistant", messageId: "a", content: "latest reply" }];

beforeEach(() => {
  vi.resetAllMocks();
  useAgentStore.setState({
    selectedConversationId: "other",
    conversationsById: { other: emptyBucket() },
    runsById: {}, activeRunByConversation: {}, pendingAuthByRun: {},
  });
});

describe("openConversation", () => {
  it("selects cached replies without reloading an older disk snapshot", async () => {
    useAgentStore.getState().setMessages("target", latest);
    await openConversation(t, "target", old);
    expect(mocks.loadConvMessages).not.toHaveBeenCalled();
    expect(useAgentStore.getState().conversationsById.target.messages).toBe(latest);
    expect(mocks.hydrate).toHaveBeenCalledWith("target");
  });

  it("keeps messages updated while loading an uncached conversation", async () => {
    let finish!: (messages: Message[]) => void;
    mocks.loadConvMessages.mockReturnValue(new Promise<Message[]>((resolve) => { finish = resolve; }));
    const opening = openConversation(t, "target");
    await vi.waitFor(() => expect(mocks.loadConvMessages).toHaveBeenCalledWith("target"));
    // A reconnect/stream creates the live bucket while the disk read is pending.
    useAgentStore.getState().setMessages("target", latest);
    finish(old);
    await opening;
    expect(useAgentStore.getState().selectedConversationId).toBe("target");
    expect(useAgentStore.getState().conversationsById.target.messages).toBe(latest);
  });

  it("loads messages from disk when the target has no local messages", async () => {
    mocks.loadConvMessages.mockResolvedValue(old);
    await openConversation(t, "target");
    expect(mocks.loadConvMessages).toHaveBeenCalledWith("target");
    expect(useAgentStore.getState().conversationsById.target.messages).toBe(old);
  });
});
