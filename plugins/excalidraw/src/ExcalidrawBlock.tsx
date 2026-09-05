import { createReactBlockSpec } from "@blocknote/react";
import "@excalidraw/excalidraw/index.css";
import React, { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  DiagramLightbox,
  ResizeHandle,
  useResizableWidth,
  useThemeStore,
  withBlockError,
} from "@inknote/plugin-host";

const ExcalidrawLazy = React.lazy(() =>
  import("@excalidraw/excalidraw").then((module) => ({
    default: module.Excalidraw,
  })),
);

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type ExcalidrawElement = any;
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type ExcalidrawAppState = any;
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type ExcalidrawFiles = any;

export interface StoredExcalidrawData {
  elements: ExcalidrawElement[];
  appState?: ExcalidrawAppState;
  files?: ExcalidrawFiles;
}

export function parseExcalidrawData(raw: string): StoredExcalidrawData {
  if (!raw) return { elements: [] };
  try {
    const parsed = JSON.parse(raw) as StoredExcalidrawData;
    return {
      elements: Array.isArray(parsed.elements) ? parsed.elements : [],
      appState: parsed.appState,
      files: parsed.files,
    };
  } catch {
    return { elements: [] };
  }
}

export async function exportExcalidrawDataToSvg(
  data: StoredExcalidrawData,
  theme: "light" | "dark",
): Promise<string> {
  const { exportToSvg } = await import("@excalidraw/excalidraw");
  const svgElement = await exportToSvg({
    elements: data.elements,
    appState: {
      ...data.appState,
      exportBackground: true,
      exportWithDarkMode: theme === "dark",
    },
    files: data.files ?? null,
    exportPadding: 24,
  });
  return svgElement.outerHTML;
}

function ExcalidrawPreview({
  data,
  theme,
}: {
  data: StoredExcalidrawData;
  theme: "light" | "dark";
}) {
  const [preview, setPreview] = useState<{
    svg: string;
    aspectRatio: number;
  } | null>(null);

  useEffect(() => {
    let cancelled = false;

    void import("@excalidraw/excalidraw").then(async ({ exportToSvg }) => {
      const svgElement = await exportToSvg({
        elements: data.elements,
        appState: {
          ...data.appState,
          exportBackground: true,
          exportWithDarkMode: theme === "dark",
        },
        files: data.files ?? null,
        exportPadding: 24,
      });

      const viewBox = svgElement.viewBox.baseVal;
      const width = viewBox.width || svgElement.width.baseVal.value || 1;
      const height = viewBox.height || svgElement.height.baseVal.value || 1;

      if (!cancelled) {
        setPreview({
          svg: svgElement.outerHTML,
          aspectRatio: width / height,
        });
      }
    });

    return () => {
      cancelled = true;
    };
  }, [data, theme]);

  if (!preview) {
    return (
      <div className="flex min-h-40 items-center justify-center text-sm text-on-surface-variant/40">
        正在生成预览…
      </div>
    );
  }

  return (
    <div className="w-full p-3">
      <div
        className="w-full overflow-hidden [&>svg]:block [&>svg]:h-full [&>svg]:w-full"
        style={{ aspectRatio: preview.aspectRatio }}
        dangerouslySetInnerHTML={{ __html: preview.svg }}
      />
    </div>
  );
}

export const ExcalidrawBlock = createReactBlockSpec(
  {
    type: "excalidraw",
    propSchema: {
      data: { default: "" },
      width: { default: 0 },
    },
    content: "none",
  },
  {
    render: withBlockError(({ block, editor }) => {
      const { resolved: theme } = useThemeStore();
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const editable = (editor as any).isEditable !== false;
      const [isEditing, setIsEditing] = useState(false);
      const [lightboxOpen, setLightboxOpen] = useState(false);
      const storedData = useMemo(() => parseExcalidrawData(block.props.data), [block.props.data]);
      const draftRef = useRef<StoredExcalidrawData>(storedData);
      const { wrapperRef, width, onPointerDown } = useResizableWidth(
        block.props.width,
        (w) => editor.updateBlock(block, { props: { width: w } }),
      );

      useEffect(() => {
        if (!isEditing) return;

        const previousOverflow = document.body.style.overflow;
        document.body.style.overflow = "hidden";

        const handleEscape = (event: KeyboardEvent) => {
          if (event.key === "Escape") setIsEditing(false);
        };
        window.addEventListener("keydown", handleEscape);

        let suppressFn: ((e: PointerEvent) => void) | null = null;
        const handleWindowBlur = () => {
          suppressFn = (e: PointerEvent) => {
            e.stopImmediatePropagation();
          };
          document.addEventListener("pointerdown", suppressFn, { capture: true });
        };
        const handleWindowFocus = () => {
          if (suppressFn) {
            document.removeEventListener("pointerdown", suppressFn, { capture: true });
            suppressFn = null;
          }
        };
        window.addEventListener("blur", handleWindowBlur);
        window.addEventListener("focus", handleWindowFocus);

        return () => {
          document.body.style.overflow = previousOverflow;
          window.removeEventListener("keydown", handleEscape);
          window.removeEventListener("blur", handleWindowBlur);
          window.removeEventListener("focus", handleWindowFocus);
          handleWindowFocus();
        };
      }, [isEditing]);

      const openEditor = useCallback(() => {
        draftRef.current = {
          elements: [...storedData.elements],
          appState: storedData.appState,
          files: storedData.files,
        };
        setIsEditing(true);
      }, [storedData]);

      const handleChange = useCallback(
        (
          elements: readonly ExcalidrawElement[],
          appState: ExcalidrawAppState,
          files: ExcalidrawFiles,
        ) => {
          draftRef.current = {
            elements: Array.from(elements),
            appState: {
              viewBackgroundColor: appState.viewBackgroundColor,
              gridSize: appState.gridSize,
              gridStep: appState.gridStep,
              gridModeEnabled: appState.gridModeEnabled,
            },
            files,
          };
        },
        [],
      );

      const handleSave = useCallback(() => {
        const draft = draftRef.current;
        const data = draft.elements.length > 0 ? JSON.stringify(draft) : "";
        editor.updateBlock(block, { props: { data } });
        setIsEditing(false);
      }, [block, editor]);

      const isEmpty = storedData.elements.length === 0;
      const modal = isEditing
        ? createPortal(
            <div
              className="fixed inset-0 z-[10000] isolate bg-surface"
              role="dialog"
              aria-modal="true"
              aria-label="Excalidraw 画板编辑器"
              onMouseDown={(event) => event.stopPropagation()}
              onKeyDown={(event) => event.stopPropagation()}
            >
              <div className="absolute inset-0 overflow-hidden">
                <Suspense
                  fallback={
                    <div className="absolute inset-0 flex items-center justify-center text-sm text-on-surface-variant/50">
                      正在加载画板…
                    </div>
                  }
                >
                  <ExcalidrawLazy
                    initialData={{
                      elements: draftRef.current.elements,
                      appState: draftRef.current.appState,
                      files: draftRef.current.files,
                    }}
                    onChange={handleChange}
                    theme={theme === "dark" ? "dark" : "light"}
                    autoFocus
                    renderTopRightUI={(isMobile) => (
                      <div
                        className="flex items-center gap-1.5 rounded-lg border border-outline-variant/30 bg-surface/95 p-1.5 shadow-lg backdrop-blur-sm"
                        onPointerDown={(event) => event.stopPropagation()}
                      >
                        <button
                          type="button"
                          onClick={() => setIsEditing(false)}
                          className="rounded-md px-2.5 py-1.5 text-xs font-medium text-on-surface-variant hover:bg-surface-container-high"
                        >
                          取消
                        </button>
                        <button
                          type="button"
                          onClick={handleSave}
                          className="rounded-md bg-primary px-2.5 py-1.5 text-xs font-medium text-on-primary hover:bg-primary/90"
                        >
                          {isMobile ? "保存" : "保存并退出"}
                        </button>
                      </div>
                    )}
                  />
                </Suspense>
              </div>
            </div>,
            document.body,
          )
        : null;

      const lightbox = !isEmpty ? (
        <DiagramLightbox
          open={lightboxOpen}
          onClose={() => setLightboxOpen(false)}
          title="Excalidraw"
        >
          <div className="w-[88vw] rounded-xl bg-[#f8f9fa] p-4 dark:bg-[#1e1e1e]">
            <ExcalidrawPreview data={storedData} theme={theme === "dark" ? "dark" : "light"} />
          </div>
        </DiagramLightbox>
      ) : null;

      return (
        <>
          <div className="my-1 w-full overflow-hidden rounded-lg border border-outline-variant/20">
            <div className="flex items-center gap-2 border-b border-outline-variant/20 bg-surface-container/60 px-3 py-1.5">
              <span className="select-none font-mono text-[11px] text-on-surface-variant/50">
                Excalidraw
              </span>
              <div className="ml-auto flex items-center gap-1.5">
                {!isEmpty && (
                  <button
                    type="button"
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => setLightboxOpen(true)}
                    className="rounded border border-outline-variant/40 px-2 py-0.5 text-[11px] text-on-surface-variant hover:bg-surface-container"
                  >
                    放大查看
                  </button>
                )}
                {editable && (
                  <button
                    type="button"
                    onMouseDown={(event) => {
                      event.preventDefault();
                      openEditor();
                    }}
                    className="rounded border border-outline-variant/40 px-2 py-0.5 text-[11px] text-on-surface-variant hover:bg-surface-container"
                  >
                    {isEmpty ? "开始绘图" : "全屏编辑"}
                  </button>
                )}
              </div>
            </div>

            <div
              className="relative bg-[#f8f9fa] dark:bg-[#1e1e1e]"
              style={isEmpty ? { height: 112 } : undefined}
              onDoubleClick={editable ? openEditor : undefined}
            >
              {isEmpty ? (
                <div className="absolute inset-0 flex select-none items-center justify-center text-sm text-on-surface-variant/40">
                  {editable ? '点击"开始绘图"打开全屏画板' : "（空画板）"}
                </div>
              ) : (
                <div
                  ref={wrapperRef}
                  className="group/diagram relative mx-auto max-w-full"
                  style={width ? { width } : undefined}
                >
                  <ExcalidrawPreview
                    data={storedData}
                    theme={theme === "dark" ? "dark" : "light"}
                  />
                  {editable && <ResizeHandle onPointerDown={onPointerDown} />}
                </div>
              )}
            </div>
          </div>
          {modal}
          {lightbox}
        </>
      );
    }, "excalidraw"),
  },
)();
