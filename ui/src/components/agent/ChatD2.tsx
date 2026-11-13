import { useEffect, useMemo, useState } from "react";
import { type D2RenderResult, renderD2 } from "../../lib/diagrams/d2Renderer";
import { DiagramLightbox } from "../../lib/blocks/DiagramLightbox";
import { useT } from "../../i18n";
import { useDiagramStyleStore } from "../../stores/diagramStyleStore";
import { useThemeStore } from "../../stores/themeStore";

/** 由源码派生稳定 salt：sketch 抖动的随机种子固定下来，同一份代码重渲染不会再换布局。 */
function stableSalt(code: string): string {
  let hash = 0;
  for (let i = 0; i < code.length; i += 1) {
    hash = (Math.imul(hash, 31) + code.charCodeAt(i)) | 0;
  }
  return `chat-${(hash >>> 0).toString(36)}`;
}

/** 聊天与工作区 Markdown 共用的 D2 图块：配置取外观设置，渲染失败回退为源码。 */
export function ChatD2({ code, pending }: { code: string; pending?: boolean }) {
  const t = useT();
  const resolvedTheme = useThemeStore((state) => state.resolved);
  const d2Style = useDiagramStyleStore((state) => state.config.d2);
  const [result, setResult] = useState<D2RenderResult | null>(null);
  const [err, setErr] = useState("");
  const [lightboxOpen, setLightboxOpen] = useState(false);
  const trimmed = code.trim();
  const salt = useMemo(() => stableSalt(trimmed), [trimmed]);

  useEffect(() => {
    if (pending || !trimmed) {
      setResult(null);
      setErr("");
      return;
    }
    let dead = false;
    renderD2(trimmed, salt, resolvedTheme === "dark", d2Style)
      .then((next) => {
        if (dead) return;
        // sanitizeSvg 在根节点不是 svg 时返回空串，按渲染失败处理，避免卡在「渲染中」。
        if (next.kind === "svg" && !next.content) {
          setResult(null);
          setErr(t("agent.diagram.d2_invalid"));
          return;
        }
        setResult(next);
        setErr("");
      })
      .catch((error: unknown) => {
        if (dead) return;
        setResult(null);
        setErr(error instanceof Error ? error.message : String(error));
      });
    return () => {
      dead = true;
    };
  }, [pending, trimmed, salt, d2Style, resolvedTheme, t]);

  const svg = result?.kind === "svg" ? result.content : "";
  const ascii = result?.kind === "ascii" ? result.content : "";

  return (
    <>
      <div className="my-2 rounded-lg border border-outline-variant/30 bg-surface overflow-hidden">
        <div className="flex items-center gap-2 border-b border-outline-variant/20 bg-surface-container/60 px-3 py-1.5">
          <span className="select-none font-mono text-[11px] text-on-surface-variant/50">d2</span>
          {svg && (
            <button
              type="button"
              onClick={() => setLightboxOpen(true)}
              className="ml-auto rounded border border-outline-variant/40 px-2 py-0.5 text-[11px] text-on-surface-variant hover:bg-surface-container"
            >
              {t("agent.diagram.zoom")}
            </button>
          )}
        </div>
        {pending ? (
          <div className="px-3 py-2 text-[11px] text-on-surface-variant/60 font-mono">{t("agent.diagram.drawing")}</div>
        ) : err ? (
          <pre className="px-3 py-2 text-[11px] font-mono text-error/80 whitespace-pre-wrap overflow-x-auto">
            {err}
            {"\n\n"}
            {trimmed}
          </pre>
        ) : ascii ? (
          <pre className="px-3 py-2 text-[11px] leading-snug font-mono text-on-surface-variant overflow-x-auto">
            {ascii}
          </pre>
        ) : svg ? (
          <div className="overflow-x-auto p-3 [&_svg]:max-w-full [&_svg]:h-auto [&_svg]:block">
            <div dangerouslySetInnerHTML={{ __html: svg }} />
          </div>
        ) : (
          <div className="p-3 text-[11px] text-on-surface-variant/40 text-center select-none">{t("agent.diagram.rendering")}</div>
        )}
      </div>
      {lightboxOpen && (
        <DiagramLightbox open={lightboxOpen} onClose={() => setLightboxOpen(false)} title="d2">
          <div
            className="w-[88vw] rounded-xl bg-white p-8 dark:bg-[#1a1a1a] [&_svg]:!block [&_svg]:!h-auto [&_svg]:!w-full"
            dangerouslySetInnerHTML={{ __html: svg }}
          />
        </DiagramLightbox>
      )}
    </>
  );
}
