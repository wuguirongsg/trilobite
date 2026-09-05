import { createReactBlockSpec } from "@blocknote/react";
import React, { useCallback, useEffect, useRef, useState } from "react";
import { withBlockError } from "./BlockErrorBoundary";
import {
  D2Layout,
  D2Output,
  D2Theme,
  useDiagramStyleStore,
} from "../../stores/diagramStyleStore";
import { useThemeStore } from "../../stores/themeStore";
import { useInViewport } from "../hooks/useInViewport";
import { useResizableWidth } from "../hooks/useResizableWidth";
import { CodeEditor } from "./CodeEditor";
import { DiagramLightbox } from "./DiagramLightbox";
import { ResizeHandle } from "./ResizeHandle";

let d2Promise: Promise<import("@terrastruct/d2").D2> | null = null;
let renderQueue: Promise<void> = Promise.resolve();

function getD2() {
  if (!d2Promise) {
    d2Promise = import("@terrastruct/d2").then(({ D2 }) => new D2());
  }
  return d2Promise;
}

function sanitizeSvg(svg: string): string {
  const document = new DOMParser().parseFromString(svg, "image/svg+xml");
  document.querySelectorAll("script, foreignObject").forEach((node) => node.remove());

  document.querySelectorAll("*").forEach((node) => {
    for (const attribute of Array.from(node.attributes)) {
      const name = attribute.name.toLowerCase();
      const value = attribute.value.trim().toLowerCase();
      if (name.startsWith("on") || value.startsWith("javascript:")) {
        node.removeAttribute(attribute.name);
      }
      if (
        (name === "href" || name === "xlink:href") &&
        /^(https?:)?\/\//.test(value)
      ) {
        node.removeAttribute(attribute.name);
      }
    }
  });

  const root = document.documentElement;
  if (root.nodeName !== "svg") return "";

  const viewBox = root
    .getAttribute("viewBox")
    ?.trim()
    .split(/\s+/)
    .map(Number);
  if (viewBox?.length === 4 && viewBox[2] > 0 && viewBox[3] > 0) {
    // 默认按图表自然宽度显示（超出容器再缩小），不再强制 560px 高度上限；
    // 实际尺寸由外层 wrapper 的可拖拽宽度控制。
    root.setAttribute(
      "style",
      `width:${Math.round(viewBox[2])}px;max-width:100%;height:auto;display:block`,
    );
  }

  return root.outerHTML;
}

export interface D2RenderConfig {
  output: D2Output;
  theme: D2Theme;
  lightThemeID: number;
  darkThemeID: number;
  sketch: boolean;
  layout: D2Layout;
}

export interface D2RenderResult {
  kind: "svg" | "ascii";
  content: string;
}

export function renderD2(
  code: string,
  salt: string,
  dark: boolean,
  config: D2RenderConfig,
): Promise<D2RenderResult> {
  return new Promise((resolve, reject) => {
    renderQueue = renderQueue
      .catch(() => undefined)
      .then(async () => {
        try {
          const d2 = await getD2();
          const ascii = config.output !== "svg";
          const themeID =
            config.theme === "system"
              ? dark
                ? config.darkThemeID
                : config.lightThemeID
              : config.theme;
          const compileOptions = {
            layout: ascii ? ("elk" as const) : config.layout,
            themeID,
            darkThemeID:
              config.theme === "system" ? config.darkThemeID : undefined,
            sketch: !ascii && config.sketch,
            ascii,
            asciiMode:
              config.output === "ascii-standard"
                ? ("standard" as const)
                : ("extended" as const),
            pad: 24,
            center: true,
            salt,
            noXMLTag: true,
          };
          const result = await d2.compile({
            fs: { index: code },
            inputPath: "index",
            options: compileOptions,
          });
          const output = await d2.render(result.diagram, {
            ...result.renderOptions,
            ...compileOptions,
          });
          resolve({
            kind: ascii ? "ascii" : "svg",
            content: ascii ? output.trimEnd() : sanitizeSvg(output),
          });
        } catch (error) {
          reject(error);
        }
      });
  });
}

function formatError(error: unknown): string {
  if (error instanceof Error) return error.message;
  return String(error);
}

const MemoD2Svg = React.memo(function MemoD2Svg({
  html,
  className,
}: {
  html: string;
  className?: string;
}) {
  return <div className={className} dangerouslySetInnerHTML={{ __html: html }} />;
});

function sanitizeSvgForExport(svg: string): string {
  const doc = new DOMParser().parseFromString(svg, "image/svg+xml");
  doc.querySelectorAll("script").forEach((n) => n.remove());
  doc.querySelectorAll("*").forEach((node) => {
    for (const attr of Array.from(node.attributes)) {
      const name = attr.name.toLowerCase();
      const val = attr.value.trim().toLowerCase();
      if (name.startsWith("on") || val.startsWith("javascript:")) {
        node.removeAttribute(attr.name);
      }
    }
  });
  const root = doc.documentElement;
  if (root.nodeName !== "svg") return "";
  root.setAttribute("style", "max-width:100%;height:auto;display:block");
  return root.outerHTML;
}

export async function renderD2ForExport(code: string): Promise<string> {
  return new Promise((resolve, reject) => {
    renderQueue = renderQueue
      .catch(() => undefined)
      .then(async () => {
        try {
          const d2 = await getD2();
          const compileOptions = {
            layout: "dagre" as const,
            themeID: 0,
            sketch: false,
            pad: 24,
            center: true,
            noXMLTag: true,
          };
          const result = await d2.compile({
            fs: { index: code },
            inputPath: "index",
            options: compileOptions,
          });
          const svg = await d2.render(result.diagram, {
            ...result.renderOptions,
            ...compileOptions,
          });
          resolve(sanitizeSvgForExport(svg));
        } catch (error) {
          reject(error);
        }
      });
  });
}

export const D2Block = createReactBlockSpec(
  {
    type: "d2",
    propSchema: {
      content: { default: "" },
      width: { default: 0 },
    },
    content: "none",
  },
  {
    render: withBlockError(({ block, editor }) => {
      const { resolved: theme } = useThemeStore();
      const d2Style = useDiagramStyleStore((state) => state.config.d2);
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const editable = (editor as any).isEditable !== false;
      const isEmpty = !block.props.content.trim();
      const [mode, setMode] = useState<"edit" | "preview">(
        isEmpty ? "edit" : "preview",
      );
      const [draft, setDraft] = useState(block.props.content);
      const [rendered, setRendered] = useState<D2RenderResult | null>(null);
      const [error, setError] = useState("");
      const [lightboxOpen, setLightboxOpen] = useState(false);
      const autoTimer = useRef<ReturnType<typeof setTimeout>>();
      const renderVersion = useRef(0);
      const { ref: containerRef, inViewport } = useInViewport();
      const { wrapperRef, width, onPointerDown } = useResizableWidth(
        block.props.width,
        (w) => editor.updateBlock(block, { props: { width: w } }),
      );
      const mediaClass = width
        ? "w-full [&_svg]:!w-full [&_svg]:!max-w-none [&_svg]:!h-auto [&_svg]:block"
        : "w-fit max-w-full [&_svg]:max-w-full [&_svg]:h-auto [&_svg]:block";

      const commit = useCallback((value = draft) => {
        clearTimeout(autoTimer.current);
        editor.updateBlock(block, { props: { content: value } });
        if (value.trim()) setMode("preview");
      // eslint-disable-next-line react-hooks/exhaustive-deps
      }, [draft]);

      const scheduleAutoPreview = (value: string) => {
        clearTimeout(autoTimer.current);
        if (value.trim()) {
          autoTimer.current = setTimeout(() => commit(value), 1500);
        }
      };

      useEffect(() => () => clearTimeout(autoTimer.current), []);

      useEffect(() => {
        if (!inViewport || mode !== "preview" || !block.props.content.trim()) return;

        let cancelled = false;
        const version = ++renderVersion.current;
        setError("");

        void renderD2(
          block.props.content,
          `${block.id}-${version}`,
          theme === "dark",
          d2Style,
        )
          .then((result) => {
            if (!cancelled) {
              setRendered(result);
              setError("");
            }
          })
          .catch((renderError: unknown) => {
            if (!cancelled) setError(formatError(renderError));
          });

        return () => {
          cancelled = true;
        };
      }, [inViewport, block.id, block.props.content, d2Style, mode, theme]);

      if (mode === "edit" && editable) {
        return (
          <div className="my-1 overflow-hidden rounded-lg border border-outline-variant/30 bg-surface-container/40">
            <div className="flex items-center gap-2 border-b border-outline-variant/20 bg-surface-container/60 px-3 py-1.5">
              <span className="select-none font-mono text-[11px] text-on-surface-variant/50">
                d2
              </span>
              <span className="ml-auto select-none text-[10px] text-on-surface-variant/40">
                停止输入后自动预览 · Esc 立即预览
              </span>
            </div>
            <CodeEditor
              language="d2"
              value={draft}
              autoFocus
              onChange={(val) => { setDraft(val); scheduleAutoPreview(val); }}
              onBlur={() => commit()}
              onEscape={() => commit()}
              placeholder={"client -> api\napi -> database"}
              minHeight="200px"
              dark={theme === "dark"}
            />
          </div>
        );
      }

      return (
        <>
          <div
            ref={containerRef}
            className="group relative my-1 w-full overflow-hidden rounded-lg border border-outline-variant/20"
          >
            <div className="flex items-center gap-2 border-b border-outline-variant/15 bg-surface-container/50 px-3 py-1.5">
              <span className="font-mono text-[11px] text-on-surface-variant/50">D2</span>
              <div className="ml-auto flex items-center gap-1.5">
                {rendered && (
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
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => { setDraft(block.props.content); setMode("edit"); }}
                    className="rounded border border-outline-variant/40 px-2 py-0.5 text-[11px] text-on-surface-variant hover:bg-surface-container"
                  >
                    编辑
                  </button>
                )}
              </div>
            </div>

            {!inViewport ? (
              <div className="min-h-16" />
            ) : error ? (
              <div className="space-y-2 px-3 py-3">
                <p className="text-xs font-medium text-error/80">D2 编译失败</p>
                <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded-md bg-error/5 p-2 font-mono text-[11px] leading-5 text-error/75">
                  {error}
                </pre>
              </div>
            ) : rendered?.kind === "svg" ? (
              <div className="overflow-x-auto p-3">
                <div
                  ref={wrapperRef}
                  className="group/diagram relative mx-auto w-fit max-w-full"
                  style={width ? { width } : undefined}
                >
                  <MemoD2Svg className={mediaClass} html={rendered.content} />
                  {editable && <ResizeHandle onPointerDown={onPointerDown} />}
                </div>
              </div>
            ) : rendered?.kind === "ascii" ? (
              <pre className="max-h-[560px] overflow-auto bg-surface px-4 py-4 font-mono text-xs leading-5 text-on-surface">
                {rendered.content}
              </pre>
            ) : (
              <div className="p-6 text-center text-sm text-on-surface-variant/40">
                正在加载 D2 引擎并渲染…
              </div>
            )}
          </div>
          <DiagramLightbox
            open={lightboxOpen}
            onClose={() => setLightboxOpen(false)}
            title="D2"
          >
            {rendered?.kind === "svg" ? (
              <div
                className="w-[88vw] rounded-xl bg-white p-8 dark:bg-[#1a1a1a] [&_svg]:!block [&_svg]:!h-auto [&_svg]:!w-full"
                dangerouslySetInnerHTML={{ __html: rendered.content }}
              />
            ) : rendered?.kind === "ascii" ? (
              <pre className="rounded-xl bg-surface p-8 font-mono text-sm leading-5 text-on-surface">
                {rendered.content}
              </pre>
            ) : null}
          </DiagramLightbox>
        </>
      );
    }, "d2", (p) => p.block.props.content),
  },
)();
