import { createReactBlockSpec } from "@blocknote/react";
import React, { useCallback, useEffect, useRef, useState } from "react";
import { withBlockError } from "./BlockErrorBoundary";
import {
  MermaidLook,
  MermaidTheme,
  useDiagramStyleStore,
} from "../../stores/diagramStyleStore";
import { useThemeStore } from "../../stores/themeStore";
import { useInViewport } from "../hooks/useInViewport";
import { useResizableWidth } from "../hooks/useResizableWidth";
import { CodeEditor } from "./CodeEditor";
import { DiagramLightbox } from "./DiagramLightbox";
import { ResizeHandle } from "./ResizeHandle";

let mermaidPromise: Promise<typeof import("mermaid")["default"]> | null = null;
let renderQueue: Promise<void> = Promise.resolve();
let lastInitKey = "";

function cleanupMermaidRenderArtifacts(id: string, container?: HTMLElement) {
  container?.remove();
  document.getElementById(id)?.remove();
  document.getElementById(`d${id}`)?.remove();
}

function formatMermaidError(error: unknown): string {
  const message = error instanceof Error ? error.message : String(error);
  return message
    .replace(/^Error:\s*/i, "")
    .split("\n")
    .map((line) => line.trim())
    .find(Boolean) ?? "Mermaid syntax error";
}

function getMermaid() {
  if (!mermaidPromise) {
    mermaidPromise = import("mermaid").then(({ default: mermaid }) => mermaid);
  }
  return mermaidPromise;
}

export function renderDiagram(
  code: string,
  theme: MermaidTheme,
  look: MermaidLook,
  dark: boolean,
): Promise<string> {
  return new Promise((resolve, reject) => {
    renderQueue = renderQueue
      .catch(() => undefined)
      .then(async () => {
        let scratch: HTMLDivElement | undefined;
        let id = "";
        try {
          const mermaid = await getMermaid();
          const initKey = `${theme}-${dark}-${look}`;
          if (initKey !== lastInitKey) {
            mermaid.initialize({
              startOnLoad: false,
              securityLevel: "loose",
              theme: theme === "system" ? (dark ? "dark" : "neutral") : theme,
              look,
            });
            lastInitKey = initKey;
          }
          await mermaid.parse(code, { suppressErrors: false });
          id = `mermaid-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
          scratch = document.createElement("div");
          scratch.setAttribute("aria-hidden", "true");
          scratch.style.cssText = "position:absolute;left:-10000px;top:-10000px;width:0;height:0;overflow:hidden;";
          document.body.appendChild(scratch);
          const { svg } = await mermaid.render(id, code, scratch);
          resolve(svg);
        } catch (error) {
          reject(new Error(formatMermaidError(error)));
        } finally {
          if (id) cleanupMermaidRenderArtifacts(id, scratch);
          else scratch?.remove();
        }
      });
  });
}

/**
 * 导出专用渲染：关闭 htmlLabels，避免 foreignObject，便于 SVG→PNG 栅格化。
 * 调用方应先 sanitize 掉 <br> 等 HTML 标签。
 */
export function renderDiagramForExport(code: string): Promise<string> {
  return new Promise((resolve, reject) => {
    renderQueue = renderQueue
      .catch(() => undefined)
      .then(async () => {
        let scratch: HTMLDivElement | undefined;
        let id = "";
        try {
          const mermaid = await getMermaid();
          // 强制与编辑器配置区分，导出后编辑器会按自己的 key 重新 initialize
          mermaid.initialize({
            startOnLoad: false,
            securityLevel: "loose",
            theme: "neutral",
            look: "classic",
            flowchart: { htmlLabels: false, useMaxWidth: true },
            sequence: { useMaxWidth: true },
            gantt: { useMaxWidth: true },
          });
          lastInitKey = "export-raster";
          await mermaid.parse(code, { suppressErrors: false });
          id = `mermaid-export-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
          scratch = document.createElement("div");
          scratch.setAttribute("aria-hidden", "true");
          scratch.style.cssText =
            "position:absolute;left:-10000px;top:-10000px;width:0;height:0;overflow:hidden;";
          document.body.appendChild(scratch);
          const { svg } = await mermaid.render(id, code, scratch);
          resolve(svg);
        } catch (error) {
          reject(new Error(formatMermaidError(error)));
        } finally {
          if (id) cleanupMermaidRenderArtifacts(id, scratch);
          else scratch?.remove();
        }
      });
  });
}

/** 去掉节点里的 HTML，避免 htmlLabels:false 时解析/渲染失败。 */
export function sanitizeMermaidForExport(code: string): string {
  return code
    .replace(/<br\s*\/?>/gi, " / ")
    .replace(/<\/?(?:b|i|strong|em|span|u|p|div)\b[^>]*>/gi, "");
}

const MemoSvg = React.memo(function MemoSvg({
  html,
  className,
}: {
  html: string;
  className?: string;
}) {
  // securityLevel="loose" 避免 Tauri WebView CSP 阻断 strict 模式的 iframe 沙箱
  return <div className={className} dangerouslySetInnerHTML={{ __html: html }} />;
});

export const MermaidBlock = createReactBlockSpec(
  {
    type: "mermaid",
    propSchema: {
      content: { default: "" },
      width: { default: 0 },
    },
    content: "none",
  },
  {
    render: withBlockError(({ block, editor }) => {
      const resolvedTheme = useThemeStore((state) => state.resolved);
      const mermaidStyle = useDiagramStyleStore(
        (state) => state.config.mermaid,
      );
      const isEmpty = !block.props.content.trim();
      const [mode, setMode] = useState<"edit" | "preview">(isEmpty ? "edit" : "preview");
      const [svg, setSvg] = useState("");
      const [err, setErr] = useState("");
      const [draft, setDraft] = useState(block.props.content);
      const [lightboxOpen, setLightboxOpen] = useState(false);
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const editable = (editor as any).isEditable !== false;
      const autoTimer = useRef<ReturnType<typeof setTimeout>>();
      const { ref: containerRef, inViewport } = useInViewport();
      const { wrapperRef, width, onPointerDown } = useResizableWidth(
        block.props.width,
        (w) => editor.updateBlock(block, { props: { width: w } }),
      );
      const mediaClass = width
        ? "w-full [&_svg]:!w-full [&_svg]:!max-w-none [&_svg]:!h-auto [&_svg]:block"
        : "w-fit max-w-full [&_svg]:max-w-full [&_svg]:h-auto [&_svg]:block";

      // 停止输入 1.5s 后自动提交并切到预览
      const scheduleAutoPreview = (value: string) => {
        clearTimeout(autoTimer.current);
        if (value.trim()) {
          autoTimer.current = setTimeout(() => commit(value), 1500);
        }
      };

      useEffect(() => () => clearTimeout(autoTimer.current), []);

      useEffect(() => {
        if (!inViewport || mode !== "preview" || !block.props.content.trim()) return;
        let dead = false;
        renderDiagram(
          block.props.content,
          mermaidStyle.theme,
          mermaidStyle.look,
          resolvedTheme === "dark",
        )
          .then((s) => { if (!dead) { setSvg(s); setErr(""); } })
          .catch((e: unknown) => { if (!dead) { setSvg(""); setErr(String(e)); } });
        return () => { dead = true; };
      }, [inViewport, block.props.content, mermaidStyle, mode, resolvedTheme]);

      const commit = useCallback((value = draft) => {
        clearTimeout(autoTimer.current);
        editor.updateBlock(block, { props: { content: value } });
        if (value.trim()) setMode("preview");
      // eslint-disable-next-line react-hooks/exhaustive-deps
      }, [draft]);

      if (mode === "edit" && editable) {
        return (
          <div className="my-1 rounded-lg border border-outline-variant/30 bg-surface-container/40 overflow-hidden">
            <div className="flex items-center gap-2 px-3 py-1.5 border-b border-outline-variant/20 bg-surface-container/60">
              <span className="text-[11px] font-mono text-on-surface-variant/50 select-none">mermaid</span>
              <span className="ml-auto text-[10px] text-on-surface-variant/40 select-none">停止输入后自动预览 · Esc 立即预览</span>
            </div>
            <CodeEditor
              language="mermaid"
              value={draft}
              autoFocus
              onChange={(val) => { setDraft(val); scheduleAutoPreview(val); }}
              onBlur={() => commit()}
              onEscape={() => commit()}
              placeholder={"graph TD\n  A[开始] --> B[结束]"}
              minHeight="200px"
              dark={resolvedTheme === "dark"}
            />
          </div>
        );
      }

      return (
        <>
          <div
            ref={containerRef}
            className="my-1 rounded-lg border border-outline-variant/20 overflow-hidden"
          >
            <div className="flex items-center gap-2 border-b border-outline-variant/20 bg-surface-container/60 px-3 py-1.5">
              <span className="select-none font-mono text-[11px] text-on-surface-variant/50">mermaid</span>
              <div className="ml-auto flex items-center gap-1.5">
                {svg && (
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
            ) : err ? (
              <div className="px-3 py-2 text-xs font-mono text-error/80 whitespace-pre-wrap">{err}</div>
            ) : svg ? (
              <div className="overflow-x-auto p-4">
                <div
                  ref={wrapperRef}
                  className="group/diagram relative mx-auto w-fit max-w-full"
                  style={width ? { width } : undefined}
                >
                  <MemoSvg className={mediaClass} html={svg} />
                  {editable && <ResizeHandle onPointerDown={onPointerDown} />}
                </div>
              </div>
            ) : (
              <div className="p-4 text-sm text-on-surface-variant/40 text-center select-none">渲染中…</div>
            )}
          </div>
          <DiagramLightbox
            open={lightboxOpen}
            onClose={() => setLightboxOpen(false)}
            title="mermaid"
          >
            <div
              className="w-[88vw] rounded-xl bg-white p-8 dark:bg-[#1a1a1a] [&_svg]:!block [&_svg]:!h-auto [&_svg]:!w-full"
              dangerouslySetInnerHTML={{ __html: svg }}
            />
          </DiagramLightbox>
        </>
      );
    }, "mermaid", (p) => p.block.props.content),
  }
)();
