import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  DOCUMENT_CAPABILITIES,
  getDocumentState,
  goToPage,
  registerDocumentHandle,
  resetDocumentControlForTest,
  unregisterDocumentHandle,
  updateDocumentViewState,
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
    expect(DOCUMENT_CAPABILITIES.presentation).toBe(false);
  });
});
