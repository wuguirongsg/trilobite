import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  DOCUMENT_CAPABILITIES,
  getDocumentState,
  getPresentationState,
  goToPage,
  registerDocumentHandle,
  resetDocumentControlForTest,
  resetPresentationRequestsForTest,
  resetPresentationState,
  requestPresentation,
  resolvePresentationStep,
  setPresentationState,
  subscribePresentationRequests,
  unregisterDocumentHandle,
  updateDocumentViewState,
  isPresentationPath,
  readPageText,
  type DocumentHandle,
  type PresentationRequest,
  type ViewerLikeState,
} from "./documentControl";

function makeHandle(initialPage = 1, pageCount = 5) {
  let page = initialPage;
  const listeners: Array<(state: ViewerLikeState) => void> = [];
  return {
    handle: {
      getViewState: () => ({ page, pageCount }),
      applyViewState: vi.fn(async (next: { page?: number }) => {
        page = next.page ?? page;
        return { page, pageCount };
      }),
      subscribe: (listener: (state: ViewerLikeState) => void) => {
        listeners.push(listener);
        return () => {
          const index = listeners.indexOf(listener);
          if (index >= 0) listeners.splice(index, 1);
        };
      },
    },
    emit(nextPage: number) {
      page = nextPage;
      for (const listener of listeners) {
        listener({ ready: true, viewState: { page: nextPage, pageCount } });
      }
    },
  };
}

describe("documentControl", () => {
  beforeEach(() => {
    resetDocumentControlForTest();
  });

  it("注册后暴露当前页与页数", () => {
    const { handle } = makeHandle(2, 8);
    registerDocumentHandle({ documentId: "doc-1", path: "a.pptx", handle });

    const state = getDocumentState();
    expect(state?.documentId).toBe("doc-1");
    expect(state?.page).toBe(2);
    expect(state?.pageCount).toBe(8);
    expect(state?.revision).toBe(0);
  });

  it("用户翻页递增 revision，同页重复回调不递增", () => {
    const { handle, emit } = makeHandle(1, 5);
    registerDocumentHandle({ documentId: "doc-1", path: "a.pptx", handle });

    emit(3);
    expect(getDocumentState()?.revision).toBe(1);
    expect(getDocumentState()?.page).toBe(3);

    emit(3);
    expect(getDocumentState()?.revision).toBe(1);
  });

  it("到页以 applyViewState 的返回值为准", async () => {
    const { handle } = makeHandle(1, 5);
    registerDocumentHandle({ documentId: "doc-1", path: "a.pptx", handle });

    const result = await goToPage(4);
    expect(result.ok).toBe(true);
    expect(result.page).toBe(4);
    expect(handle.applyViewState).toHaveBeenCalledWith({ page: 4 });
    expect(getDocumentState()?.page).toBe(4);
  });

  it("渲染器没有确认到目标页时不报成功", async () => {
    const { handle } = makeHandle(1, 5);
    handle.applyViewState = vi.fn(async () => ({ page: 1, pageCount: 5 }));
    registerDocumentHandle({ documentId: "doc-1", path: "a.pptx", handle });

    const result = await goToPage(4);
    expect(result.ok).toBe(false);
    expect(result.code).toBe("not_ready");
  });

  it("revision 不匹配时拒绝执行，提示重新读取", async () => {
    const { handle, emit } = makeHandle(1, 5);
    registerDocumentHandle({ documentId: "doc-1", path: "a.pptx", handle });
    emit(2);

    const result = await goToPage(4, 0);
    expect(result.ok).toBe(false);
    expect(result.code).toBe("revision_conflict");
    expect(handle.applyViewState).not.toHaveBeenCalled();
  });

  it("超出页数范围直接拒绝", async () => {
    const { handle } = makeHandle(1, 3);
    registerDocumentHandle({ documentId: "doc-1", path: "a.pptx", handle });

    const result = await goToPage(9);
    expect(result.ok).toBe(false);
    expect(result.code).toBe("page_out_of_range");
    expect(result.pageCount).toBe(3);
  });

  it("没有挂载文档时返回 not_ready", async () => {
    const result = await goToPage(1);
    expect(result.ok).toBe(false);
    expect(result.code).toBe("not_ready");
  });

  it("注销后不再接受更新", () => {
    const { handle, emit } = makeHandle(1, 5);
    registerDocumentHandle({ documentId: "doc-1", path: "a.pptx", handle });
    unregisterDocumentHandle("doc-1");
    emit(4);

    expect(getDocumentState()).toBeNull();
  });

  it("onStateChange 通道也能更新页号", () => {
    const { handle } = makeHandle(1, 5);
    registerDocumentHandle({ documentId: "doc-1", path: "a.pptx", handle });

    updateDocumentViewState("doc-1", { ready: true, viewState: { page: 3, pageCount: 5 } });
    expect(getDocumentState()?.page).toBe(3);
    expect(getDocumentState()?.revision).toBe(1);
  });

  it("能力常量锁定当前结论：只有翻页可用", () => {
    expect(DOCUMENT_CAPABILITIES.page).toBe(true);
    expect(DOCUMENT_CAPABILITIES.sheet).toBe(false);
    // 放映由应用自建视图实现（公开契约拼装），不是渲染器命令。
    expect(DOCUMENT_CAPABILITIES.presentation).toBe(true);
  });
});


describe("presentation", () => {
  it("能力声明：放映可用（应用自建视图）、工作表仍不可用", () => {
    expect(DOCUMENT_CAPABILITIES.presentation).toBe(true);
    expect(DOCUMENT_CAPABILITIES.sheet).toBe(false);
  });

  it("翻页夹在首尾之间，到头不再前进", () => {
    expect(resolvePresentationStep(1, 5, -1)).toEqual({ page: 1, changed: false });
    expect(resolvePresentationStep(1, 5, 1)).toEqual({ page: 2, changed: true });
    expect(resolvePresentationStep(5, 5, 1)).toEqual({ page: 5, changed: false });
  });

  it("页数未知时允许前进，但不会退到第 0 页", () => {
    expect(resolvePresentationStep(3, null, 1)).toEqual({ page: 4, changed: true });
    expect(resolvePresentationStep(1, null, -1)).toEqual({ page: 1, changed: false });
  });

  it("放映状态独立于主文档，退出后归零", () => {
    resetPresentationState();
    setPresentationState({ active: true, page: 3, pageCount: 9 });
    expect(getPresentationState()).toEqual({ active: true, page: 3, pageCount: 9 });
    resetPresentationState();
    expect(getPresentationState()).toEqual({ active: false, page: 1, pageCount: null });
  });

  it("重置控制面时连排放映状态，避免测试间串味", () => {
    setPresentationState({ active: true, page: 2, pageCount: 4 });
    resetDocumentControlForTest();
    expect(getPresentationState().active).toBe(false);
  });
});


describe("presentation requests", () => {
  beforeEach(() => {
    resetPresentationRequestsForTest();
  });

  it("订阅者收到请求，退订后不再收到", () => {
    const seen: PresentationRequest[] = [];
    const unsubscribe = subscribePresentationRequests((request) => seen.push(request));
    requestPresentation({ type: "present", page: 3 });
    unsubscribe();
    requestPresentation({ type: "exit" });
    expect(seen).toEqual([{ type: "present", page: 3 }]);
  });

  it("单个订阅者抛错不影响其它订阅者", () => {
    const seen: string[] = [];
    subscribePresentationRequests(() => {
      throw new Error("boom");
    });
    subscribePresentationRequests((request) => seen.push(request.type));
    requestPresentation({ type: "step", delta: 1 });
    expect(seen).toEqual(["step"]);
  });
});


describe("readPageText", () => {
  beforeEach(() => {
    resetDocumentControlForTest();
  });

  it("按 anchor.page 过滤出该页文本", async () => {
    const handle: DocumentHandle = {
      getViewState: () => ({ page: 1, pageCount: 3 }),
      getDocumentTextChunks: () => [
        { text: "第一页内容", anchor: { page: 1 } },
        { text: "第二页内容", anchor: { page: 2 } },
        { text: "第三页内容", anchor: { page: 3 } },
      ],
    };
    registerDocumentHandle({ documentId: "d1", path: "a.pdf", handle });
    expect(await readPageText(2)).toEqual({ ok: true, text: "第二页内容" });
  });

  it("超长文本截断并标记", async () => {
    const handle: DocumentHandle = {
      getViewState: () => ({ page: 1, pageCount: 1 }),
      getDocumentTextChunks: () => [{ text: "0123456789", anchor: { page: 1 } }],
    };
    registerDocumentHandle({ documentId: "d2", path: "a.pdf", handle });
    expect(await readPageText(1, 5)).toEqual({
      ok: true,
      text: "01234",
      truncated: true,
    });
  });

  it("文本块不带页号时退到页锚点", async () => {
    const handle: DocumentHandle = {
      getViewState: () => ({ page: 1, pageCount: 2 }),
      getDocumentTextChunks: () => [{ text: "整篇文本", anchor: {} }],
      collectDocumentAnchors: async () => [{ type: "page", page: 2, text: "锚点文本" }],
    };
    registerDocumentHandle({ documentId: "d3", path: "a.pptx", handle });
    expect(await readPageText(2)).toEqual({ ok: true, text: "锚点文本" });
  });

  it("该页确实没有文本时返回 empty，而不是空字符串", async () => {
    const handle: DocumentHandle = {
      getViewState: () => ({ page: 1, pageCount: 3 }),
      getDocumentTextChunks: () => [
        { text: "第一页", anchor: { page: 1 } },
        { text: "第三页", anchor: { page: 3 } },
      ],
    };
    registerDocumentHandle({ documentId: "d4", path: "a.pptx", handle });
    const result = await readPageText(2);
    expect(result.ok).toBe(false);
    expect(result.code).toBe("empty");
  });

  it("渲染器完全不提供文本时返回 unsupported", async () => {
    const handle: DocumentHandle = { getViewState: () => ({ page: 1, pageCount: 1 }) };
    registerDocumentHandle({ documentId: "d5", path: "a.xlsx", handle });
    const result = await readPageText(1);
    expect(result.ok).toBe(false);
    expect(result.code).toBe("unsupported");
  });

  it("没有挂载文档时返回 not_ready", async () => {
    const result = await readPageText(1);
    expect(result.code).toBe("not_ready");
  });
});

describe("isPresentationPath", () => {
  it("只认演示文稿后缀", () => {
    expect(isPresentationPath("deck.pptx")).toBe(true);
    expect(isPresentationPath("deck.PPT")).toBe(true);
    expect(isPresentationPath("deck.odp")).toBe(true);
    expect(isPresentationPath("doc.pdf")).toBe(false);
    expect(isPresentationPath("sheet.xlsx")).toBe(false);
    expect(isPresentationPath(undefined)).toBe(false);
  });
});
