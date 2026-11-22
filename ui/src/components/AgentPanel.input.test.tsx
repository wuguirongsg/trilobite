// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Simulate } from "react-dom/test-utils";
import AgentPanel from "./AgentPanel";
import { useAgentStore, emptyBucket } from "../stores/agentStore";

const mocks = vi.hoisted(() => ({
  ping: vi.fn(), keyed: vi.fn(), capabilities: vi.fn(), send: vi.fn(),
  active: vi.fn(async () => ({ provider: "opencode", model: "test", reasoning_effort: "provider_default" })),
}));
vi.mock("../stores/themeStore", () => ({ useThemeStore: { getState: () => ({ a2uiSubmit: false }) } }));
vi.mock("../lib/tauri", () => ({ api: {
  getActiveLlm: mocks.active, pingSidecar: mocks.ping, hasApiKey: mocks.keyed,
  getConfig: vi.fn(async () => ({})),
} }));
vi.mock("../lib/sidecar", () => ({ resolveSidecarPort: vi.fn(async () => 1234), getLlmCapabilities: mocks.capabilities }));
vi.mock("../lib/skill/registry", () => ({ fetchSkills: vi.fn(), getEnabledSkillIds: () => [] }));
vi.mock("../lib/visibleBrowser", () => ({ visibleBrowserStatus: vi.fn(async () => null), visibleBrowserControl: vi.fn() }));
vi.mock("../lib/projectConversation", () => ({ ensureGlobalAgentDefaultUnbound: vi.fn() }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({ onDragDropEvent: async () => () => {} }) }));
vi.mock("./agent/chatRunClient", () => ({ startChatRun: mocks.send, stopConversationRun: vi.fn(), restoreChatRuns: vi.fn() }));
vi.mock("./agent/convStorage", () => ({ getConvIndexSync: () => [], makeWelcomeMsg: () => ({ role: "assistant", content: "welcome" }) }));
vi.mock("./agent/conversationActions", () => ({ startNewConversation: vi.fn() }));
vi.mock("./agent/AuthAttentionQueue", () => ({ AuthAttentionQueue: () => null }));
vi.mock("./agent/AttachmentChip", () => ({ AttachmentChip: () => null }));
vi.mock("./agent/PendingSendList", () => ({ PendingSendList: () => null }));
vi.mock("./agent/ComposerToolMenu", () => ({ ComposerToolMenu: () => null }));
vi.mock("./agent/SessionAppsBar", () => ({ SessionAppsBar: () => null }));
vi.mock("./agent/MessageBubble", () => ({ MessageBubble: () => null }));
vi.mock("./agent/FileMentionPicker", () => ({ FileMentionPicker: () => null }));
vi.mock("./agent/ProjectAgentPicker", () => ({ ProjectAgentPicker: () => null, ProjectCapabilityHint: () => null }));
vi.mock("./agent/VoiceControls", () => ({ VoiceControls: () => null }));
vi.mock("./agent/NarrationSubtitle", () => ({ NarrationSubtitle: () => null }));
vi.mock("./agent/ContextUsageMeter", () => ({ ContextUsageMeter: () => null }));
vi.mock("./agent/ConversationNote", () => ({ ConversationNote: () => null }));
vi.mock("./agent/ConversationLlmSelector", () => ({ ConversationLlmSelector: () => null }));
vi.mock("./agent/ConversationApprovalSelector", () => ({ ConversationApprovalSelector: () => null }));
vi.mock("./agent/ReasoningSelector", () => ({ ReasoningSelector: () => null }));

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root;
let host: HTMLDivElement;

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  HTMLElement.prototype.scrollTo = vi.fn();
  vi.clearAllMocks();
  mocks.ping.mockResolvedValue(false);
  mocks.keyed.mockResolvedValue(true);
  mocks.capabilities.mockResolvedValue({ efforts: [] });
  mocks.send.mockResolvedValue(undefined);
  useAgentStore.setState({ selectedConversationId: "test", conversationsById: { test: emptyBucket() },
    activeRunByConversation: {}, runsById: {}, pendingAuthByRun: {}, pendingSendsByConversation: {} });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  const calls = mocks.ping.mock.calls.length;
  await act(async () => vi.advanceTimersByTimeAsync(10000));
  expect(mocks.ping).toHaveBeenCalledTimes(calls);
  vi.clearAllTimers();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});
async function render(fullPage: boolean, existing = false) {
  if (existing) useAgentStore.getState().setMessages("test", [{ role: "user", content: "prior" }]);
  await act(async () => root.render(<AgentPanel fullPage={fullPage} />));
  return host.querySelector("textarea")!;
}
async function draft(textarea: HTMLTextAreaElement, text = "offline draft") {
  act(() => textarea.focus());
  expect(document.activeElement).toBe(textarea);
  await act(async () => { textarea.value = text; Simulate.change(textarea); });
  expect(textarea.value).toBe(text);
  expect(useAgentStore.getState().conversationsById.test.draft.text).toBe(text);
}

describe("Agent draft availability", () => {
  it.each([[true, false], [true, true], [false, true]])(
    "keeps focus and typing available offline (fullPage=%s, existing=%s), without submitting",
    async (fullPage, existing) => {
      const textarea = await render(fullPage, existing);
      expect(textarea.disabled).toBe(false);
      await draft(textarea);
      await act(async () => Simulate.keyDown(textarea, { key: "Enter" }));
      expect(mocks.send).not.toHaveBeenCalled();
      expect(textarea.value).toBe("offline draft");
    },
  );
  it("allows drafting without credentials and still blocks sending", async () => {
    mocks.ping.mockResolvedValue(true);
    mocks.keyed.mockResolvedValue(false);
    const textarea = await render(true);
    await draft(textarea);
    await act(async () => Simulate.keyDown(textarea, { key: "Enter" }));
    expect(mocks.send).not.toHaveBeenCalled();
  });
  it("recovers send readiness after startup without a focus/config event, preserving the draft", async () => {
    const textarea = await render(true);
    await draft(textarea);
    mocks.ping.mockResolvedValue(true);
    await act(async () => vi.advanceTimersByTimeAsync(3000));
    expect(textarea.value).toBe("offline draft");
    await act(async () => Simulate.keyDown(textarea, { key: "Enter" }));
    expect(mocks.send).toHaveBeenCalledTimes(1);
    expect(mocks.send.mock.calls[0][0].userMessage.content).toBe("offline draft");
  });
  it("ignores an older failed status response after a newer successful refresh", async () => {
    let oldPing!: (online: boolean) => void;
    mocks.ping.mockImplementationOnce(() => new Promise<boolean>((resolve) => { oldPing = resolve; }));
    const textarea = await render(true);
    await draft(textarea);
    mocks.ping.mockResolvedValue(true);
    await act(async () => window.dispatchEvent(new Event("tlb:llm-config-changed")));
    await act(async () => oldPing(false));
    await act(async () => Simulate.keyDown(textarea, { key: "Enter" }));
    expect(mocks.send).toHaveBeenCalledTimes(1);
  });
  it("allows sending with a local provider that never stores an API key", async () => {
    // llamacpp / ollama 等本地 provider 不写 Keychain，has_api_key 恒为 false。
    mocks.active.mockResolvedValue({ provider: "llamacpp", model: "local-model", reasoning_effort: "provider_default" });
    mocks.ping.mockResolvedValue(true);
    mocks.keyed.mockResolvedValue(false);
    const textarea = await render(true);
    await draft(textarea);
    await act(async () => Simulate.keyDown(textarea, { key: "Enter" }));
    expect(mocks.keyed).not.toHaveBeenCalled();
    expect(mocks.send).toHaveBeenCalledTimes(1);
  });
  it("does not wait for optional model capabilities before enabling send", async () => {
    mocks.ping.mockResolvedValue(true);
    mocks.capabilities.mockReturnValue(new Promise(() => {}));
    const textarea = await render(true);
    await draft(textarea);
    await act(async () => Simulate.keyDown(textarea, { key: "Enter" }));
    expect(mocks.send).toHaveBeenCalledTimes(1);
  });
});
