import { Copy, ExternalLink, Play } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../lib/tauri";
import { useFileStore } from "../../stores/fileStore";
import { useT } from "../../i18n";
import { copySpreadsheetSelection, installSpreadsheetClipboard } from "../../lib/spreadsheetClipboard";
import {
  getDocumentState,
  registerDocumentHandle,
  subscribePresentationRequests,
  unregisterDocumentHandle,
  updateDocumentViewState,
  type DocumentHandle,
} from "../../lib/documentControl";
import { createPptxDocumentHandle } from "../../lib/pptxSlideshow";
import { ExternalFileCard } from "./ExternalFileCard";
import { PresentationOverlay } from "./PresentationOverlay";

// 懒加载：file-viewer 及其 office 渲染器体积较大，仅在打开文档时按需加载（REQ-83）。
const FileViewer = lazy(() => import("@file-viewer/react"));

function base64ToArrayBuffer(base64: string): ArrayBuffer {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes.buffer;
}

/**
 * 工作区内嵌文档预览（REQ-83）：只读渲染 pdf/docx/xlsx/pptx。
 *
 * 字节经 `readWorkspaceFileBytes` 取得（与 `readWorkspaceFile` 同一套路径校验），
 * 以 ArrayBuffer 喂给 file-viewer，避免 asset:// 跨源读取的不确定性。
 * 读取失败或渲染出错时回落到 ExternalFileCard（外部应用打开）。
 *
 * 复制（REQ-DOCCOPY）：xlsx 由 e-virt-table 以 canvas 绘制，单元格文字不在 DOM 里，
 * 浏览器原生复制拿不到内容；macOS 原生菜单又占住了 ⌘C 加速键，页面收不到按键。
 * 因此除了安装剪贴板桥，工具条还提供「复制选区」按钮——不依赖键盘，可直接验证链路。
 * 需要真正编辑时用「用外部应用打开」交给系统默认应用。
 */
export function DocumentPreview() {
  const t = useT();
  const current = useFileStore((s) => s.current);
  const projectId = useFileStore((s) => s.projectId);
  const relativePath = current?.relativePath ?? "";
  const [buffer, setBuffer] = useState<ArrayBuffer | null>(null);
  const [failed, setFailed] = useState(false);
  const [openError, setOpenError] = useState<string | null>(null);
  const [copyNote, setCopyNote] = useState<{ tone: "ok" | "warn"; text: string } | null>(null);
  const [presenting, setPresenting] = useState(false);
  const [presentStartPage, setPresentStartPage] = useState(1);

  // 文档动作与放映视图不在同一棵树里：订阅请求通道，把 present/exit 转成界面状态。
  // request.page 为空时从当前页开始，这样「放映这一页」不需要模型先读一次页号。
  useEffect(
    () =>
      subscribePresentationRequests((request) => {
        if (request.type === "present") {
          setPresentStartPage(request.page ?? getDocumentState()?.page ?? 1);
          setPresenting(true);
        } else if (request.type === "exit") {
          setPresenting(false);
        }
      }),
    [],
  );

  // 放映只对演示文稿有意义；其它格式不显示入口，避免点了报错。
  const isPresentation = /\.pptx?$/i.test(current?.name ?? "");

  // 每次加载（换文件或内容变化）都是新的文档实例：旧实例的动作不转交新实例执行。
  const documentId = useMemo(
    () => (relativePath ? `${relativePath}#${crypto.randomUUID()}` : ""),
    [relativePath, buffer],
  );
  const handleRef = useRef<DocumentHandle | null>(null);
  const hostRef = useRef<HTMLDivElement | null>(null);
  const attachHandle = useCallback(
    (instance: unknown) => {
      const raw = (instance as DocumentHandle | null) ?? null;
      handleRef.current = raw;
      if (!documentId) return;
      if (!raw) {
        unregisterDocumentHandle(documentId);
        return;
      }
      const wrapped = /\.pptx$/i.test(relativePath)
        ? createPptxDocumentHandle(raw, () => hostRef.current)
        : raw;
      handleRef.current = wrapped;
      registerDocumentHandle({ documentId, path: relativePath, handle: wrapped });
    },
    [documentId, relativePath],
  );
  useEffect(() => () => unregisterDocumentHandle(documentId), [documentId]);

  useEffect(() => {
    let cancelled = false;
    setBuffer(null);
    setFailed(false);
    if (!relativePath) return;
    void (async () => {
      try {
        const base64 = await api.readWorkspaceFileBytes(relativePath, projectId);
        if (!cancelled) setBuffer(base64ToArrayBuffer(base64));
      } catch {
        if (!cancelled) setFailed(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [relativePath, projectId]);

  // 表格走 canvas 渲染，DOM 里没有可复制的文字；安装桥让框选后 ⌘C 生效（REQ-DOCCOPY）。
  useEffect(() => {
    let dispose: (() => void) | null = null;
    let released = false;
    void installSpreadsheetClipboard().then((fn) => {
      if (released) fn();
      else dispose = fn;
    });
    return () => {
      released = true;
      dispose?.();
    };
  }, []);

  useEffect(() => {
    setOpenError(null);
    setCopyNote(null);
    setPresenting(false);
  }, [relativePath]);

  // 提示 4 秒后自动消失，避免顶栏长期占用。
  useEffect(() => {
    if (!copyNote) return;
    const timer = window.setTimeout(() => setCopyNote(null), 4000);
    return () => window.clearTimeout(timer);
  }, [copyNote]);

  // 显式复制：不经过 ⌘C，绕开 macOS 原生菜单对加速键的占用（REQ-DOCCOPY）。
  const handleCopySelection = async () => {
    setOpenError(null);
    const result = await copySpreadsheetSelection();
    if (result.ok) {
      setCopyNote({ tone: "ok", text: t("workspace_fs.copied_cells", { count: result.cells }) });
      return;
    }
    const message =
      result.reason === "no_table"
        ? t("workspace_fs.copy_no_table")
        : result.reason === "no_selection"
          ? t("workspace_fs.copy_no_selection")
          : t("workspace_fs.copy_failed");
    setCopyNote({ tone: "warn", text: message });
  };

  if (!current) return null;
  if (failed) return <ExternalFileCard />;

  const loading = (
    <div className="h-full w-full flex items-center justify-center text-sm text-on-surface-variant">
      {t("workspace_fs.document_loading")}
    </div>
  );

  if (!buffer) return loading;

  return (
    <div ref={hostRef} className="h-full w-full flex flex-col">
      {/*
        点击工具条不要冒泡到 window：e-virt-table 在 window 的 mousedown 里判定
        「点到了表格外面」并清空选区（outsideMousedown → clearSelector），
        不拦的话「框好区域 → 点复制」这一步本身的点击就会把选区清掉。
      */}
      <div
        className="h-11 shrink-0 px-3 border-b border-outline-variant/20 flex items-center gap-2 bg-surface-container-low/50"
        onMouseDown={(event) => event.stopPropagation()}
      >
        {(copyNote || openError) && (
          <div
            className={`mr-auto min-w-0 truncate text-sm ${
              copyNote ? (copyNote.tone === "ok" ? "text-primary" : "text-error") : "text-error"
            }`}
          >
            {copyNote?.text ??
              (openError ? t("workspace_fs.open_external_failed", { error: openError }) : "")}
          </div>
        )}
        <div className="ml-auto flex shrink-0 items-center gap-2">
          {isPresentation && (
            <button
              type="button"
              title={t("workspace_fs.present_hint")}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-outline-variant/30 px-2.5 py-1.5 text-sm text-on-surface-variant hover:bg-surface-container hover:text-on-surface"
              onClick={() => {
                // pptx 用自己的渲染器放映（它会接管全屏与翻页键盘）；自建覆盖层
                // 对 pptx 依赖 applyViewState，永远确认不到页，只会留一块黑屏。
                if (handleRef.current?.slideshow) {
                  void handleRef.current.slideshow.start(1);
                  return;
                }
                setPresenting(true);
              }}
            >
              <Play size={14} aria-hidden="true" />
              {t("workspace_fs.present")}
            </button>
          )}
        <button
          type="button"
          title={t("workspace_fs.copy_selection_hint")}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-outline-variant/30 px-2.5 py-1.5 text-sm text-on-surface-variant hover:bg-surface-container hover:text-on-surface"
          onClick={() => {
            void handleCopySelection();
          }}
        >
          <Copy size={14} aria-hidden="true" />
          {t("workspace_fs.copy_selection")}
        </button>
        <button
          type="button"
          title={t("workspace_fs.document_copy_hint")}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-outline-variant/30 px-2.5 py-1.5 text-sm text-on-surface-variant hover:bg-surface-container hover:text-on-surface"
          onClick={async () => {
            setOpenError(null);
            setCopyNote(null);
            try {
              // open_vault_resource 按「工程数据目录 + vault 根」解析相对路径，
              // 对挂在外部目录的工作区（工程根在 vault 之外）找不到文件；
              // current.absolutePath 是工作区根下的真实路径，直接走它的绝对路径分支。
              const target = current.absolutePath || current.relativePath;
              await api.openVaultResource(target, undefined, undefined, projectId);
            } catch (e) {
              setOpenError(e instanceof Error ? e.message : String(e));
            }
          }}
        >
          <ExternalLink size={14} aria-hidden="true" />
          {t("workspace_fs.open_external")}
        </button>
        </div>
      </div>
      <div className="flex-1 min-h-0">
        <Suspense fallback={loading}>
          <FileViewer
            key={relativePath}
            ref={attachHandle}
            className="h-full w-full"
            buffer={buffer}
            name={current.name}
            filename={current.name}
            options={{ toolbar: { position: "bottom-right" } }}
            onStateChange={(state) => {
              if (state.error) setFailed(true);
              if (!documentId) return;
              updateDocumentViewState(documentId, {
                ...state,
                viewState: handleRef.current?.getViewState?.() ?? state.viewState,
              });
            }}
          />
        </Suspense>
      </div>

      {presenting && buffer && (
        <PresentationOverlay
          buffer={buffer}
          name={current.name}
          startPage={presentStartPage}
          pageCount={getDocumentState()?.pageCount ?? null}
          onExit={() => setPresenting(false)}
        />
      )}
    </div>
  );
}
