// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));
vi.mock("./sidecar", () => ({
  resolveSidecarPort: vi.fn(),
  getLlmCapabilities: vi.fn(),
}));
vi.mock("./tauri", () => ({
  api: {
    getLlmCatalog: vi.fn(),
    getActiveLlm: vi.fn(),
    setConvLlm: vi.fn(),
  },
}));

import { invoke } from "@tauri-apps/api/core";

import { useAgentStore } from "../stores/agentStore";
import {
  inheritGlobalModel,
  resetAgentEditorForTest,
  selectAgentConversation,
  setAgentEffort,
  setAgentModel,
} from "./agentEditor";
import { getLlmCapabilities, resolveSidecarPort } from "./sidecar";
import { api } from "./tauri";

const invokeMock = vi.mocked(invoke);
const setConvLlmMock = vi.mocked(api.setConvLlm);
const getLlmCatalogMock = vi.mocked(api.getLlmCatalog);
const resolvePortMock = vi.mocked(resolveSidecarPort);
const capabilitiesMock = vi.mocked(getLlmCapabilities);

/** 能力对象字段多，测试只关心 efforts / supported，其余用 never 抹平。 */
function caps(efforts: string[], supported = true) {
  return {
    provider: "openai",
    model: "gpt-4o",
    supported,
    efforts,
    default_effort: efforts[0],
    can_disable: false,
    mandatory: false,
    stream_visibility: "full",
  } as never;
}

const CONV = "conv-main";
const BOUND = { provider: "openai", model: "gpt-4o", updatedAt: 0 };

beforeEach(() => {
  vi.resetAllMocks();
  resetAgentEditorForTest();
  useAgentStore.getState().selectConversation(CONV);
  resolvePortMock.mockResolvedValue(1234);
  setConvLlmMock.mockResolvedValue(undefined as never);
});

describe("selectAgentConversation", () => {
  it("拒绝跨域会话，且不去查会话索引", async () => {
    const result = await selectAgentConversation("companion:b:1");
    expect(result.ok).toBe(false);
    expect(result.code).toBe("policy_denied");
    // 先判域再查索引：判域失败不应产生一次无意义的会话查询。
    expect(invokeMock).not.toHaveBeenCalled();
  });

  it("会话不在当前域时返回 not_found", async () => {
    invokeMock.mockResolvedValue([{ id: "conv-other" }]);
    const result = await selectAgentConversation("conv-missing");
    expect(result.code).toBe("not_found");
    expect(useAgentStore.getState().selectedConversationId).toBe(CONV);
  });

  it("切换成功后 store 的选中会话随之改变", async () => {
    invokeMock.mockResolvedValue([{ id: "conv-other", llmOverride: null }]);
    const result = await selectAgentConversation("conv-other");
    expect(result.ok).toBe(true);
    expect(useAgentStore.getState().selectedConversationId).toBe("conv-other");
  });

  it("重复选中同一会话不推进 selectionRevision", async () => {
    invokeMock.mockResolvedValue([{ id: "conv-other", llmOverride: null }]);
    const first = await selectAgentConversation("conv-other");
    const second = await selectAgentConversation("conv-other");
    expect(second.snapshot?.selectionRevision).toBe(first.snapshot?.selectionRevision);
  });
});

describe("setAgentEffort", () => {
  it("档位不在模型能力列表内时拒绝并列出可选项，不写配置", async () => {
    invokeMock.mockResolvedValue([{ id: CONV, llmOverride: BOUND }]);
    capabilitiesMock.mockResolvedValue(caps(["low", "high"]));

    const result = await setAgentEffort("medium");
    expect(result.code).toBe("invalid_args");
    expect(result.summary).toContain("low");
    expect(result.summary).toContain("high");
    expect(setConvLlmMock).not.toHaveBeenCalled();
  });

  it("sidecar 未就绪时返回 not_ready，而不是当作没有档位", async () => {
    invokeMock.mockResolvedValue([{ id: CONV, llmOverride: BOUND }]);
    resolvePortMock.mockRejectedValue(new Error("no port"));

    const result = await setAgentEffort("high");
    expect(result.code).toBe("not_ready");
    expect(setConvLlmMock).not.toHaveBeenCalled();
  });

  it("模型不支持档位时返回 unsupported", async () => {
    invokeMock.mockResolvedValue([{ id: CONV, llmOverride: BOUND }]);
    capabilitiesMock.mockResolvedValue(caps([], false));

    const result = await setAgentEffort("high");
    expect(result.code).toBe("unsupported");
  });

  it("合法档位写入会话配置", async () => {
    invokeMock.mockResolvedValue([{ id: CONV, llmOverride: BOUND }]);
    capabilitiesMock.mockResolvedValue(caps(["low", "high"]));

    const result = await setAgentEffort("high");
    expect(result.ok).toBe(true);
    expect(setConvLlmMock).toHaveBeenCalledWith(
      CONV,
      expect.objectContaining({ reasoningEffort: "high", model: "gpt-4o" }),
      "main_agent",
    );
    expect(result.snapshot?.effort).toBe("high");
  });

  it("写入失败时返回 internal_error，不谎报成功", async () => {
    invokeMock.mockResolvedValue([{ id: CONV, llmOverride: BOUND }]);
    capabilitiesMock.mockResolvedValue(caps(["high"]));
    setConvLlmMock.mockRejectedValue(new Error("db locked"));

    const result = await setAgentEffort("high");
    expect(result.ok).toBe(false);
    expect(result.code).toBe("internal_error");
  });
});

describe("setAgentModel", () => {
  const catalog = [
    {
      provider: "openai",
      profiles: {
        "gpt-4o": {
          model: "gpt-4o",
          base_url: "https://api.example/v1",
          reasoning_effort: "high",
          max_output_tokens: 4096,
          temperature: 0.2,
          context_window_tokens: 128000,
        },
      },
      models: ["gpt-4o"],
      apiKeyConfigured: true,
      isLocal: false,
    },
  ];

  it("未知 provider 被拒绝并列出可用值", async () => {
    invokeMock.mockResolvedValue([{ id: CONV, llmOverride: null }]);
    getLlmCatalogMock.mockResolvedValue(catalog as never);

    const result = await setAgentModel("anthropic", "claude-3");
    expect(result.code).toBe("invalid_args");
    expect(result.summary).toContain("openai");
  });

  it("provider 下没有该模型时被拒绝", async () => {
    invokeMock.mockResolvedValue([{ id: CONV, llmOverride: null }]);
    getLlmCatalogMock.mockResolvedValue(catalog as never);

    const result = await setAgentModel("openai", "gpt-5");
    expect(result.code).toBe("invalid_args");
    expect(result.summary).toContain("gpt-4o");
  });

  it("合法模型按该模型的 profile 写入地址与参数", async () => {
    invokeMock.mockResolvedValue([{ id: CONV, llmOverride: null }]);
    getLlmCatalogMock.mockResolvedValue(catalog as never);
    capabilitiesMock.mockResolvedValue(caps(["high"]));

    const result = await setAgentModel("openai", "gpt-4o");
    expect(result.ok).toBe(true);
    expect(setConvLlmMock).toHaveBeenCalledWith(
      CONV,
      expect.objectContaining({
        provider: "openai",
        model: "gpt-4o",
        baseUrl: "https://api.example/v1",
      }),
      "main_agent",
    );
  });
});

describe("inheritGlobalModel", () => {
  it("显式解除绑定用 null，而不是留空表示不修改", async () => {
    invokeMock.mockResolvedValue([{ id: CONV, llmOverride: BOUND }]);
    vi.mocked(api.getActiveLlm).mockResolvedValue({
      provider: "openai",
      model: "gpt-4o",
      reasoning_effort: "high",
    } as never);

    const result = await inheritGlobalModel();
    expect(result.ok).toBe(true);
    expect(setConvLlmMock).toHaveBeenCalledWith(CONV, null, "main_agent");
  });
});
