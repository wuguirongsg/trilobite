import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useT } from "../../i18n";
import {
  resolvePresentationStep,
  setPresentationState,
  subscribePresentationRequests,
  type DocumentHandle,
} from "../../lib/documentControl";

// 与 DocumentPreview 同源懒加载：办公渲染器体积大，只在真正放映时再拉一次（命中同一模块缓存）。
const FileViewer = lazy(() => import("@file-viewer/react"));

interface Props {
  buffer: ArrayBuffer;
  name: string;
  startPage: number;
  pageCount: number | null;
  onExit: () => void;
}

interface ViewerStateLike {
  ready?: boolean;
  error?: unknown;
  viewState?: { page?: number; pageCount?: number } | null;
}

/**
 * 应用内放映（S1）。
 *
 * 渲染器没有 `enterSlideshow()` 公开命令，所以这里不调用渲染器放映，而是用公开契约
 * 拼一个等效视图：`fit: contain` 让一页填满、`applyViewState({page})` 逐页推进并以
 * 返回值确认到页、`toolbar: false` 去掉渲染器自己的按钮。翻页键由本组件监听，
 * 不依赖渲染器的按键映射，也不碰任何私有 DOM。
 *
 * 为什么另起一个 FileViewer 实例而不复用主预览的：主实例若被移进全屏容器就要卸载重挂
 * （React 不跨树移动），代价一样；而独立实例让退出放映后主文档保持原页不变。
 */
export function PresentationOverlay({ buffer, name, startPage, pageCount, onExit }: Props) {
  const t = useT();
  const rootRef = useRef<HTMLDivElement | null>(null);
  const handleRef = useRef<DocumentHandle | null>(null);
  const initialised = useRef(false);
  const [page, setPage] = useState(startPage);
  const [total, setTotal] = useState<number | null>(pageCount);
  const [chromeVisible, setChromeVisible] = useState(true);

  useEffect(() => {
    setPresentationState({ active: true, page: startPage, pageCount });
    return () => {
      setPresentationState({ active: false, page: 1, pageCount: null });
    };
  }, [startPage, pageCount]);

  // 控件静止一会儿自动淡出，避免长期压住画面。
  useEffect(() => {
    if (!chromeVisible) return;
    const timer = window.setTimeout(() => setChromeVisible(false), 2600);
    return () => window.clearTimeout(timer);
  }, [chromeVisible, page]);

  // 浏览器级全屏；被拒（非用户手势、或宿主限制）时仍是覆盖层，功能不打折。
  useEffect(() => {
    const element = rootRef.current;
    if (!element || typeof element.requestFullscreen !== "function") return;
    void element.requestFullscreen().catch(() => undefined);
    return () => {
      if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    };
  }, []);

  const goTo = useCallback(async (target: number) => {
    const handle = handleRef.current;
    if (!handle?.applyViewState) return;
    const applied = await handle.applyViewState({ page: target });
    // 渲染器没确认到页就不改页码：放映里"以为翻过去了"比不动更糟。
    if (typeof applied?.page !== "number" || applied.page !== target) return;
    setPage(applied.page);
    setPresentationState({ page: applied.page });
  }, []);

  const step = useCallback(
    (delta: number) => {
      const next = resolvePresentationStep(page, total, delta);
      if (!next.changed) return;
      void goTo(next.page);
    },
    [goTo, page, total],
  );

  // 动作请求的翻页（document.control 的 next/prev）交给放映视图执行，
  // 这样模型与键盘走同一条到页确认路径。
  useEffect(
    () =>
      subscribePresentationRequests((request) => {
        if (request.type === "step") step(request.delta);
      }),
    [step],
  );

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onExit();
        return;
      }
      const forward =
        event.key === "ArrowRight" ||
        event.key === "ArrowDown" ||
        event.key === " " ||
        event.key === "PageDown";
      const backward =
        event.key === "ArrowLeft" || event.key === "ArrowUp" || event.key === "PageUp";
      if (!forward && !backward) return;
      event.preventDefault();
      setChromeVisible(true);
      step(forward ? 1 : -1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onExit, step]);

  const attach = useCallback((instance: unknown) => {
    handleRef.current = (instance as DocumentHandle | null) ?? null;
  }, []);

  const handleStateChange = useCallback(
    (state: ViewerStateLike) => {
      const count = state?.viewState?.pageCount;
      if (typeof count === "number") setTotal(count);

      if (initialised.current) {
        const current = state?.viewState?.page;
        if (typeof current === "number") {
          setPage(current);
          setPresentationState({ page: current, pageCount: typeof count === "number" ? count : null });
        }
        return;
      }

      // 首帧就绪后才定位到起始页：mount 阶段 applyViewState 可能还没有渲染内容。
      if (!state?.ready && typeof count !== "number") return;
      initialised.current = true;
      void (async () => {
        const handle = handleRef.current;
        if (!handle?.applyViewState) return;
        const applied = await handle.applyViewState({ page: startPage });
        const confirmed = typeof applied?.page === "number" ? applied.page : startPage;
        setPage(confirmed);
        setPresentationState({
          page: confirmed,
          pageCount: typeof count === "number" ? count : null,
        });
      })();
    },
    [startPage],
  );

  return (
    <div
      ref={rootRef}
      className="fixed inset-0 z-[100] flex flex-col bg-black"
      onMouseMove={() => setChromeVisible(true)}
    >
      <div className="min-h-0 flex-1">
        <Suspense
          fallback={
            <div className="flex h-full w-full items-center justify-center text-sm text-white/60">
              {t("workspace_fs.document_loading")}
            </div>
          }
        >
          <FileViewer
            ref={attach}
            className="h-full w-full"
            buffer={buffer}
            name={name}
            filename={name}
            options={{
              theme: "dark",
              // 只藏渲染器工具栏按钮；controller API 不受影响（硬阻断只走 toolbar.permissions）。
              toolbar: false,
              fit: { mode: "contain" },
              ui: { surfaceBackground: "transparent" },
            }}
            onStateChange={handleStateChange}
          />
        </Suspense>
      </div>

      <div
        className={`pointer-events-none absolute inset-x-0 bottom-0 flex items-center justify-center gap-2 pb-5 transition-opacity duration-300 ${
          chromeVisible ? "opacity-100" : "opacity-0"
        }`}
      >
        <div className="pointer-events-auto flex items-center gap-1 rounded-full bg-black/70 px-2 py-1.5 text-white shadow-lg ring-1 ring-white/10">
          <button
            type="button"
            title={t("workspace_fs.present_prev")}
            aria-label={t("workspace_fs.present_prev")}
            className="rounded-full p-1.5 hover:bg-white/15 disabled:opacity-35"
            disabled={page <= 1}
            onClick={() => step(-1)}
          >
            <ChevronLeft size={18} aria-hidden="true" />
          </button>
          <span className="min-w-16 text-center text-xs tabular-nums text-white/80">
            {t("workspace_fs.present_page", { page, total: total ?? "?" })}
          </span>
          <button
            type="button"
            title={t("workspace_fs.present_next")}
            aria-label={t("workspace_fs.present_next")}
            className="rounded-full p-1.5 hover:bg-white/15 disabled:opacity-35"
            disabled={total !== null && page >= total}
            onClick={() => step(1)}
          >
            <ChevronRight size={18} aria-hidden="true" />
          </button>
          <div className="mx-1 h-4 w-px bg-white/20" aria-hidden="true" />
          <button
            type="button"
            title={t("workspace_fs.present_exit")}
            aria-label={t("workspace_fs.present_exit")}
            className="rounded-full p-1.5 hover:bg-white/15"
            onClick={onExit}
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>
      </div>
    </div>
  );
}
