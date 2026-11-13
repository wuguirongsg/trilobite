import { useEffect, useState } from "react";
import { renderDiagram } from "../../lib/diagrams/mermaidRenderer";
import { DiagramLightbox } from "../../lib/blocks/DiagramLightbox";
import { useT } from "../../i18n";
import { useDiagramStyleStore } from "../../stores/diagramStyleStore";
import { useThemeStore } from "../../stores/themeStore";

export function ChatMermaid({ code, pending }: { code: string; pending?: boolean }) {
  const t = useT();
  const resolvedTheme = useThemeStore((state) => state.resolved);
  const mermaidStyle = useDiagramStyleStore((state) => state.config.mermaid);
  const [svg, setSvg] = useState("");
  const [err, setErr] = useState("");
  const [lightboxOpen, setLightboxOpen] = useState(false);
  const trimmed = code.trim();

  useEffect(() => {
    if (pending || !trimmed) {
      setSvg("");
      setErr("");
      return;
    }
    let dead = false;
    renderDiagram(
      trimmed,
      mermaidStyle.theme,
      mermaidStyle.look,
      resolvedTheme === "dark",
    )
      .then((next) => {
        if (!dead) {
          setSvg(next);
          setErr("");
        }
      })
      .catch((error: unknown) => {
        if (!dead) {
          setSvg("");
          setErr(error instanceof Error ? error.message : String(error));
        }
      });
    return () => {
      dead = true;
    };
  }, [pending, trimmed, mermaidStyle, resolvedTheme]);

  return (
    <>
      <div className="my-2 rounded-lg border border-outline-variant/30 bg-surface overflow-hidden">
        <div className="flex items-center gap-2 border-b border-outline-variant/20 bg-surface-container/60 px-3 py-1.5">
          <span className="select-none font-mono text-[11px] text-on-surface-variant/50">mermaid</span>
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
        ) : svg ? (
          <div className="overflow-x-auto p-3 [&_svg]:max-w-full [&_svg]:h-auto [&_svg]:block">
            <div dangerouslySetInnerHTML={{ __html: svg }} />
          </div>
        ) : (
          <div className="p-3 text-[11px] text-on-surface-variant/40 text-center select-none">{t("agent.diagram.rendering")}</div>
        )}
      </div>
      {lightboxOpen && (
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
      )}
    </>
  );
}
