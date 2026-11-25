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
    workspaceFileMeta: vi.fn(),
  },
}));

import { invoke } from "@tauri-apps/api/core";

import { useAgentStore } from "../stores/agentStore";
import {
  addAgentAttachment,
  appendAgentDraftText,
  draftRevisionOf,
  inheritGlobalModel,
  removeAgentAttachment,
  replaceAgentDraftText,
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


describe("附件增删", () => {
  const metaMock = () => vi.mocked(api.workspaceFileMeta);
  const draftAttachments = () =>
    useAgentStore.getState().conversationsById[CONV]?.draft.attachments ?? [];

  beforeEach(() => {
    useAgentStore.getState().setDraft(CONV, { attachments: [] });
  });

  it("拒绝绝对路径，且不去问 Host", async () => {
    const result = await addAgentAttachment("/Users/me/secret.pdf");
    expect(result.ok).toBe(false);
    expect(result.code).toBe("policy_denied");
    // 判域在解析之前：绝对路径不该触发一次真实的路径查询。
    expect(metaMock()).not.toHaveBeenCalled();
  });

  it("拒绝 URL 与 file:// 前缀", async () => {
    expect((await addAgentAttachment("https://example.com/a.pdf")).code).toBe("policy_denied");
    expect((await addAgentAttachment("file:///tmp/a.pdf")).code).toBe("policy_denied");
  });

  it("Host 判定不是文件时原样转述它的错误", async () => {
    metaMock().mockRejectedValue("is a directory");
    const result = await addAgentAttachment("docs");
    expect(result.ok).toBe(false);
    expect(result.code).toBe("not_found");
    // 转述 Host 原文：前端猜的措辞会把「是目录」说成「不存在」。
    expect(result.summary).toBe("is a directory");
  });

  it("超过大小上限时拒绝，并说明实际体积", async () => {
    metaMock().mockResolvedValue({
      absolute_path: "/ws/big.pdf",
      name: "big.pdf",
      size: 40 * 1024 * 1024,
    });
    const result = await addAgentAttachment("big.pdf");
    expect(result.code).toBe("invalid_args");
    expect(result.summary).toContain("40.0 MB");
  });

  it("添加成功：写入草稿，回执只带身份不带正文", async () => {
    metaMock().mockResolvedValue({
      absolute_path: "/ws/docs/report.pdf",
      name: "report.pdf",
      size: 2048,
    });
    const result = await addAgentAttachment("docs/report.pdf");
    expect(result.ok).toBe(true);
    expect(result.attachment).toEqual({
      path: "/ws/docs/report.pdf",
      name: "report.pdf",
      mimeType: "application/pdf",
      size: 2048,
    });
    expect(Object.keys(result)).not.toContain("content");
    expect(draftAttachments()).toHaveLength(1);
    expect(draftAttachments()[0].name).toBe("report.pdf");
  });

  it("同一文件重复添加是幂等的，不会变成两份", async () => {
    metaMock().mockResolvedValue({
      absolute_path: "/ws/docs/report.pdf",
      name: "report.pdf",
      size: 2048,
    });
    await addAgentAttachment("docs/report.pdf");
    const again = await addAgentAttachment("docs/report.pdf");
    expect(again.ok).toBe(true);
    expect(again.summary).toContain("已在附件里");
    expect(draftAttachments()).toHaveLength(1);
  });

  it("达到数量上限后拒绝新附件", async () => {
    useAgentStore.getState().setDraft(CONV, {
      attachments: Array.from({ length: 10 }, (_, index) => ({
        path: `/ws/f${index}.txt`,
        name: `f${index}.txt`,
        mimeType: "text/plain",
      })),
    });
    metaMock().mockResolvedValue({ absolute_path: "/ws/new.txt", name: "new.txt", size: 10 });
    const result = await addAgentAttachment("new.txt");
    expect(result.code).toBe("invalid_args");
    expect(result.summary).toContain("10");
    expect(draftAttachments()).toHaveLength(10);
  });

  it("按名称移除；同名多个时要求完整路径", async () => {
    useAgentStore.getState().setDraft(CONV, {
      attachments: [
        { path: "/ws/a/note.md", name: "note.md", mimeType: "text/markdown" },
        { path: "/ws/b/note.md", name: "note.md", mimeType: "text/markdown" },
      ],
    });
    const ambiguous = await removeAgentAttachment("note.md");
    expect(ambiguous.code).toBe("invalid_args");
    expect(draftAttachments()).toHaveLength(2);

    const removed = await removeAgentAttachment("/ws/a/note.md");
    expect(removed.ok).toBe(true);
    expect(draftAttachments()).toHaveLength(1);
    expect(draftAttachments()[0].path).toBe("/ws/b/note.md");
  });

  it("移除不存在的附件返回 not_found 而不是静默成功", async () => {
    const result = await removeAgentAttachment("nothing.md");
    expect(result.code).toBe("not_found");
  });
});


describe("草稿文本", () => {
  const draftText = () => useAgentStore.getState().conversationsById[CONV]?.draft.text ?? "";

  beforeEach(() => {
    useAgentStore.getState().setDraft(CONV, { text: "" });
  });

  it("追加不覆盖已有内容，并补一个换行", async () => {
    useAgentStore.getState().setDraft(CONV, { text: "第一句" });
    const result = await appendAgentDraftText("第二句");
    expect(result.ok).toBe(true);
    expect(draftText()).toBe("第一句\n第二句");
    // 追加不是发送：消息列表不应出现新消息。
    expect(useAgentStore.getState().conversationsById[CONV]?.messages ?? []).toHaveLength(0);
  });

  it("空白文本追加被拒绝", async () => {
    const result = await appendAgentDraftText("   ");
    expect(result.code).toBe("invalid_args");
  });

  it("revision 不匹配时拒绝替换，且不改动内容", async () => {
    useAgentStore.getState().setDraft(CONV, { text: "用户写的" });
    const stale = draftRevisionOf("别的内容");
    const result = await replaceAgentDraftText("模型写的", stale);
    expect(result.code).toBe("revision_conflict");
    expect(draftText()).toBe("用户写的");
  });

  it("revision 匹配时可以替换，也允许清空", async () => {
    useAgentStore.getState().setDraft(CONV, { text: "旧内容" });
    const replaced = await replaceAgentDraftText("新内容", draftRevisionOf("旧内容"));
    expect(replaced.ok).toBe(true);
    expect(draftText()).toBe("新内容");

    const cleared = await replaceAgentDraftText("", draftRevisionOf("新内容"));
    expect(cleared.ok).toBe(true);
    expect(draftText()).toBe("");
  });

  it("用户手动改过之后旧 revision 失效", async () => {
    useAgentStore.getState().setDraft(CONV, { text: "A" });
    const revision = draftRevisionOf("A");
    // 模拟用户继续打字：不经过 agentEditor。
    useAgentStore.getState().setDraft(CONV, { text: "A 用户补充" });
    const result = await replaceAgentDraftText("B", revision);
    expect(result.code).toBe("revision_conflict");
    expect(draftText()).toBe("A 用户补充");
  });

  it("缺少 expectedRevision 时拒绝，不做无锚点替换", async () => {
    const result = await replaceAgentDraftText("x", "");
    expect(result.code).toBe("invalid_args");
  });
});
