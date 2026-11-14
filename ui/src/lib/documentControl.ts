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
 * - **放映：可用，但走应用自建视图**。渲染器没有 `enterSlideshow()` 命令
 *   （`@file-viewer/renderer-pptx` 只导出渲染函数与 `presentationRendererDefinition`，
 *   `presentation.slideshow.start/exit` 只是内置按钮的文案 key）。但放映所需的零件
 *   全在公开契约里：`fitToView({mode:'contain'})` 让一页填满、`applyViewState({page})`
 *   精确到页并返回应用后状态、`toolbar:false` 只隐藏工具栏按钮。
 *   后者已核对实现：`normalizeFileViewerToolbar` 在 `toolbar === false` 时仅把
 *   download/print/exportHtml/zoom/search/theme 归一化为 false，硬阻断只走
 *   `toolbar.permissions`，所以关工具栏不影响 controller API。
 *   因此放映做成应用自己的全屏视图（PresentOverlay），不改渲染器、不碰私有 DOM；
 *   与渲染器原生放映的差别只在过渡动效。
 *
 * 上面的结论若被上游更新推翻，只需改 `DOCUMENT_CAPABILITIES` 并补一条测试，
 * 不要在别处散落判断。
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
  // 放映由应用自建视图提供（见头注释），不是渲染器命令。
  presentation: true,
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

/** 渲染器给出的文本块。`anchor.page` 是唯一带页归属的字段，不一定所有渲染器都填。 */
export interface ViewerTextChunk {
  text?: string;
  anchor?: { page?: number; type?: string; text?: string };
}

export interface ViewerPageAnchor {
  type?: string;
  page?: number;
  text?: string;
  label?: string;
}

export interface DocumentHandle {
  getViewState?: () => { page?: number; pageCount?: number } | null;
  applyViewState?: (state: { page?: number }) => Promise<{ page?: number } | null>;
  subscribe?: (listener: (state: ViewerLikeState) => void) => () => void;
  getDocumentTextChunks?: (options?: unknown) => ViewerTextChunk[];
  collectDocumentAnchors?: () => Promise<ViewerPageAnchor[]>;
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
  resetPresentationState();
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


/**
 * 放映状态。
 *
 * 放映用**独立的 FileViewer 实例**（全屏 overlay），不注册成 current：
 * 注册会顶掉主文档的 handle，退出后 documentControl 就指向一个已卸载的实例。
 * 所以放映状态单独维护，主文档状态保持不变。
 */
export interface PresentationState {
  active: boolean;
  page: number;
  pageCount: number | null;
}

let presentation: PresentationState = { active: false, page: 1, pageCount: null };

export function getPresentationState(): PresentationState {
  return { ...presentation };
}

export function setPresentationState(next: Partial<PresentationState>): PresentationState {
  presentation = { ...presentation, ...next };
  return { ...presentation };
}

export function resetPresentationState(): void {
  presentation = { active: false, page: 1, pageCount: null };
}

/**
 * 计算翻页目标并夹在有效区间内。
 *
 * 抽成纯函数：它决定「到头了要不要停」，边界最容易在组件里写错；而组件本身在
 * jsdom 里渲染不了（渲染器依赖 worker 与 canvas），只能这样测。
 */
export function resolvePresentationStep(
  page: number,
  pageCount: number | null,
  delta: number,
): { page: number; changed: boolean } {
  const upper = pageCount !== null && pageCount > 0 ? pageCount : null;
  let target = page + delta;
  if (target < 1) target = 1;
  if (upper !== null && target > upper) target = upper;
  return { page: target, changed: target !== page };
}


/**
 * 放映/翻页请求通道。
 *
 * 动作处理（appActions）与放映视图（PresentationOverlay）不在同一棵 React 树里：
 * 前者是全局 bridge，后者挂在 DocumentPreview 下。用极小订阅通道把请求送过去，
 * 比让 bridge 持有组件引用稳定——组件卸载后引用会悬空，而订阅者有明确的生命周期。
 */
export type PresentationRequest =
  | { type: "present"; page: number | null }
  | { type: "exit" }
  | { type: "step"; delta: number };

type PresentationListener = (request: PresentationRequest) => void;

const presentationListeners = new Set<PresentationListener>();

export function subscribePresentationRequests(listener: PresentationListener): () => void {
  presentationListeners.add(listener);
  return () => {
    presentationListeners.delete(listener);
  };
}

export function requestPresentation(request: PresentationRequest): void {
  // 单个订阅者抛错不能打断其它订阅者，更不能影响调用方——动作回执仍要照常返回。
  for (const listener of [...presentationListeners]) {
    try {
      listener(request);
    } catch {
      // 订阅者自身的渲染错误由它自己负责，这里不回抛。
    }
  }
}

export function resetPresentationRequestsForTest(): void {
  presentationListeners.clear();
}


/** 演示文稿类文档（放映只对这些开放）。 */
export function isPresentationPath(path: string | undefined): boolean {
  return /\.(pptx?|odp)$/i.test(path ?? "");
}

export interface PageTextResult {
  ok: boolean;
  code?: "not_ready" | "unsupported" | "empty";
  text?: string;
  truncated?: boolean;
  summary?: string;
}

/**
 * 读取某一页的文本，供翻页回执顺带返回。
 *
 * 为什么要它：模型翻到第 N 页后如果拿不到该页内容，就得再去读整个文件——
 * 那既慢又可能把长文档塞满上下文。渲染器已经提供了页级文本通道，直接用。
 *
 * 取不到时**返回 unsupported 而不是空字符串**：空字符串会让模型误以为这一页是空白页。
 */
export async function readPageText(page: number, maxChars = 1200): Promise<PageTextResult> {
  if (!current) {
    return { ok: false, code: "not_ready", summary: "当前没有挂载中的文档" };
  }
  const handle = current.handle;

  // 首选：文本块自带页归属，按页过滤即可。
  const chunks = handle.getDocumentTextChunks?.() ?? [];
  if (chunks.length > 0) {
    const matched = chunks
      .filter((chunk) => chunk?.anchor?.page === page)
      .map((chunk) => (chunk.text ?? "").trim())
      .filter(Boolean);
    if (matched.length > 0) return clipPageText(matched.join("\n"), maxChars);
    // 有文本块但都不带页号：该渲染器不做页级切分，退到页锚点。
    if (chunks.some((chunk) => typeof chunk?.anchor?.page === "number")) {
      return { ok: false, code: "empty", summary: `第 ${page} 页没有可取文本` };
    }
  }

  // 退路：页锚点的 text（有的渲染器只在这里给标题/摘要）。
  try {
    const anchors = (await handle.collectDocumentAnchors?.()) ?? [];
    const anchor = anchors.find((item) => item?.type === "page" && item?.page === page);
    const text = (anchor?.text ?? "").trim();
    if (text) return clipPageText(text, maxChars);
  } catch {
    // 索引构建失败按"读不到"处理，不把异常抛给动作回执。
  }

  return {
    ok: false,
    code: "unsupported",
    summary: "该渲染器不提供页级文本，需要内容请用文件读取工具",
  };
}

function clipPageText(text: string, maxChars: number): PageTextResult {
  if (text.length <= maxChars) return { ok: true, text };
  return { ok: true, text: text.slice(0, maxChars), truncated: true };
}
