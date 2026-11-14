/**
 * 文档控制面：把 `@file-viewer/react` 的 handle 收敛成应用级状态。
 *
 * 目的有两个：
 * 1. 副作用前能校验文档实例与 revision，避免"用户已经翻走了，动作还在按旧页号执行"；
 * 2. 副作用后用 `applyViewState` 的返回值确认「真的到页了」，而不是发完就算成功。
 *
 * 能力结论（2026-11-14 核对本地安装的 3.1.2 包声明，非猜测）：
 *
 * - **翻页：可用**。`ViewerControllerHandle.getViewState/applyViewState` 存在，
 *   `FileViewerViewState` 有 `page/pageCount`，且 `applyViewState` 返回应用后的状态。
 * - **工作表：无公开控制面**。`FileViewerViewState` 只有
 *   page/pageCount/scale/zoom/rotation/scroll/navigation/extra，没有 sheet 字段；
 *   `@file-viewer/renderer-spreadsheet` 只导出渲染函数与表格辅助函数，没有选表命令。
 *   `extra` 是渲染器私有通道，实测渲染器并未写入 sheet 信息。因此 S2 保持 blocked。
 * - **放映：无公开控制面**。`@file-viewer/renderer-pptx` 只导出渲染函数与
 *   `presentationRendererDefinition`；`presentation.slideshow.start/exit` 只是渲染器
 *   内置按钮的文案 key，模型无法触达。因此 S1 的"应用内放映"保持 blocked，
 *   同切片的"指定页讲解"不受影响。
 *
 * 上面的结论若被上游更新推翻，只需改 `DOCUMENT_CAPABILITIES` 并补一条测试，
 * 不要在别处散落判断。
 */

export interface DocumentCapabilities {
  page: boolean;
  sheet: boolean;
  presentation: boolean;
}

export const DOCUMENT_CAPABILITIES: DocumentCapabilities = {
  page: true,
  sheet: false,
  presentation: false,
};

export interface DocumentState {
  documentId: string;
  path: string;
  ready: boolean;
  page: number | null;
  pageCount: number | null;
  /** 视图版本：页/页数变化才递增，供动作做 stale 校验。 */
  revision: number;
}

export interface ViewerLikeState {
  ready?: boolean;
  viewState?: { page?: number; pageCount?: number } | null;
}

export interface DocumentHandle {
  getViewState?: () => { page?: number; pageCount?: number } | null;
  applyViewState?: (state: { page?: number }) => Promise<{ page?: number } | null>;
  subscribe?: (listener: (state: ViewerLikeState) => void) => () => void;
}

export interface GoToPageResult {
  ok: boolean;
  code: "ok" | "not_ready" | "revision_conflict" | "page_out_of_range";
  page?: number;
  pageCount?: number;
  revision?: number;
  summary?: string;
}

interface RegisteredDocument {
  state: DocumentState;
  handle: DocumentHandle;
  unsubscribe?: () => void;
}

let current: RegisteredDocument | null = null;

function readViewer(handle: DocumentHandle): { page: number | null; pageCount: number | null } {
  const viewState = handle.getViewState?.();
  return {
    page: typeof viewState?.page === "number" ? viewState.page : null,
    pageCount: typeof viewState?.pageCount === "number" ? viewState.pageCount : null,
  };
}

function applyState(documentId: string, next: { ready?: boolean; page: number | null; pageCount: number | null }): void {
  if (!current || current.state.documentId !== documentId) return;
  const state = current.state;
  const pageChanged =
    state.page !== next.page || state.pageCount !== next.pageCount;
  state.ready = next.ready ?? state.ready;
  state.page = next.page;
  state.pageCount = next.pageCount;
  // 只在视图真的变化时递增：频闪式回调不该把用户的 revision 冲掉。
  if (pageChanged) state.revision += 1;
}

export function registerDocumentHandle(input: {
  documentId: string;
  path: string;
  handle: DocumentHandle;
}): void {
  unregisterDocumentHandle();
  const initial = readViewer(input.handle);
  current = {
    state: {
      documentId: input.documentId,
      path: input.path,
      ready: Boolean(initial.pageCount),
      page: initial.page,
      pageCount: initial.pageCount,
      revision: 0,
    },
    handle: input.handle,
  };
  // 用户手动翻页、缩放等也会走这里；这是 revision 的唯一来源。
  current.unsubscribe = input.handle.subscribe?.((viewerState) => {
    const viewState = viewerState?.viewState ?? null;
    applyState(input.documentId, {
      ready: Boolean(viewerState?.ready ?? true),
      page: typeof viewState?.page === "number" ? viewState.page : current?.state.page ?? null,
      pageCount:
        typeof viewState?.pageCount === "number"
          ? viewState.pageCount
          : current?.state.pageCount ?? null,
    });
  });
}

export function unregisterDocumentHandle(documentId?: string): void {
  if (!current) return;
  if (documentId && current.state.documentId !== documentId) return;
  current.unsubscribe?.();
  current = null;
}

export function updateDocumentViewState(documentId: string, viewerState: ViewerLikeState): void {
  const viewState = viewerState?.viewState ?? null;
  applyState(documentId, {
    ready: Boolean(viewerState?.ready ?? true),
    page: typeof viewState?.page === "number" ? viewState.page : current?.state.page ?? null,
    pageCount:
      typeof viewState?.pageCount === "number"
        ? viewState.pageCount
        : current?.state.pageCount ?? null,
  });
}

export function getDocumentState(): DocumentState | null {
  return current ? { ...current.state } : null;
}

export function resetDocumentControlForTest(): void {
  current = null;
}

/**
 * 跳到指定页并确认结果。
 *
 * 用 `applyViewState` 的返回值判断到页，比"等一个渲染器就绪事件"可靠——后者未必存在。
 */
export async function goToPage(page: number, expectedRevision?: number): Promise<GoToPageResult> {
  if (!current) {
    return { ok: false, code: "not_ready", summary: "当前没有挂载中的文档" };
  }
  const state = current.state;
  if (expectedRevision !== undefined && expectedRevision !== state.revision) {
    return {
      ok: false,
      code: "revision_conflict",
      revision: state.revision,
      summary: "文档视图已变化，请重新读取当前页再做决定",
    };
  }
  if (!Number.isInteger(page) || page < 1) {
    return { ok: false, code: "page_out_of_range", summary: "页码必须是 ≥1 的整数" };
  }
  if (state.pageCount !== null && page > state.pageCount) {
    return {
      ok: false,
      code: "page_out_of_range",
      pageCount: state.pageCount,
      summary: `文档只有 ${state.pageCount} 页`,
    };
  }
  if (!DOCUMENT_CAPABILITIES.page || !current.handle.applyViewState) {
    return { ok: false, code: "not_ready", summary: "当前预览器未提供翻页控制" };
  }
  const applied = await current.handle.applyViewState({ page });
  if (!applied || applied.page !== page) {
    return {
      ok: false,
      code: "not_ready",
      summary: "渲染器未确认到达目标页，不能当作已翻页",
    };
  }
  applyState(state.documentId, { page, pageCount: state.pageCount });
  return {
    ok: true,
    code: "ok",
    page,
    pageCount: state.pageCount ?? undefined,
    revision: state.revision,
  };
}
