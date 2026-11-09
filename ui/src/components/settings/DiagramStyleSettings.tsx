import { ReactNode, useEffect, useState } from "react";
import { Brush, ChevronDown, RotateCcw, Sparkles, Workflow } from "lucide-react";
import { useT } from "../../i18n";
import { type D2RenderResult, renderD2 } from "../../lib/diagrams/d2Renderer";
import { renderDiagram } from "../../lib/diagrams/mermaidRenderer";
import {
  D2Output,
  D2Theme,
  MermaidLook,
  MermaidTheme,
  useDiagramStyleStore,
} from "../../stores/diagramStyleStore";
import { useThemeStore } from "../../stores/themeStore";

const controlClass =
  "w-full rounded-lg border border-outline-variant/30 bg-surface px-2.5 py-2 text-xs text-on-surface outline-none focus:border-primary";

const D2_THEME_OPTIONS = [
  { label: "Neutral Default", value: 0 },
  { label: "Neutral Grey", value: 1 },
  { label: "Cool Classics", value: 4 },
  { label: "Mixed Berry Blue", value: 5 },
  { label: "Grape Soda", value: 6 },
  { label: "Aubergine", value: 7 },
  { label: "Vanilla Nitro Cola", value: 100 },
  { label: "Earth Tones", value: 103 },
  { label: "Everglade Green", value: 104 },
  { label: "Dark Mauve", value: 200 },
  { label: "Terminal", value: 300 },
];

const panelClass =
  "overflow-hidden rounded-xl border border-outline-variant/20 bg-surface-container/50 shadow-sm";

function DiagramBadge({ children }: { children: ReactNode }) {
  return (
    <span className="rounded-full border border-outline-variant/25 bg-surface px-2 py-1 text-[10px] font-medium text-on-surface-variant">
      {children}
    </span>
  );
}

function DiagramSelect({
  label,
  value,
  onChange,
  disabled,
  children,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  children: ReactNode;
}) {
  return (
    <label className="space-y-1">
      <span className="text-2xs text-on-surface-variant/60">{label}</span>
      <select
        className={`${controlClass} disabled:cursor-not-allowed disabled:opacity-50`}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
      >
        {children}
      </select>
    </label>
  );
}

function D2StylePreview() {
  const resolvedTheme = useThemeStore((state) => state.resolved);
  const config = useDiagramStyleStore((state) => state.config.d2);
  const [result, setResult] = useState<D2RenderResult | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    setError("");
    void renderD2(
      "direction: right\nclient: Browser\napi: API\ndb: Database\nclient -> api -> db",
      "settings-preview",
      resolvedTheme === "dark",
      config,
    )
      .then((next) => {
        if (!cancelled) setResult(next);
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(String(reason));
      });
    return () => {
      cancelled = true;
    };
  }, [config, resolvedTheme]);

  if (error) return <p className="p-4 text-xs text-error">{error}</p>;
  if (result?.kind === "ascii") {
    return (
      <pre className="min-h-[188px] overflow-auto p-4 text-center font-mono text-[10px] leading-4 text-on-surface">
        {result.content}
      </pre>
    );
  }
  if (result?.kind === "svg") {
    return (
      <div
        className="flex min-h-[188px] items-center justify-center overflow-hidden p-4 [&>svg]:max-h-44 [&>svg]:max-w-full"
        dangerouslySetInnerHTML={{ __html: result.content }}
      />
    );
  }
  return (
    <p className="p-4 text-center text-xs text-on-surface-variant/45">
      Loading D2…
    </p>
  );
}

function MermaidStylePreview() {
  const resolvedTheme = useThemeStore((state) => state.resolved);
  const config = useDiagramStyleStore((state) => state.config.mermaid);
  const [svg, setSvg] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    setError("");
    void renderDiagram(
      "flowchart LR\n  A[Capture] --> B[Organize] --> C[Connect]",
      config.theme,
      config.look,
      resolvedTheme === "dark",
    )
      .then((next) => {
        if (!cancelled) setSvg(next);
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(String(reason));
      });
    return () => {
      cancelled = true;
    };
  }, [config, resolvedTheme]);

  if (error) return <p className="p-4 text-xs text-error">{error}</p>;
  if (!svg) {
    return (
      <p className="p-4 text-center text-xs text-on-surface-variant/45">
        Loading Mermaid…
      </p>
    );
  }
  return (
    <div
      className="flex min-h-[188px] items-center justify-center overflow-hidden p-4 [&_svg]:max-h-44 [&_svg]:max-w-full"
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}

export function DiagramStyleSettings() {
  const t = useT();
  const config = useDiagramStyleStore((state) => state.config);
  const updateD2 = useDiagramStyleStore((state) => state.updateD2);
  const updateMermaid = useDiagramStyleStore((state) => state.updateMermaid);
  const reset = useDiagramStyleStore((state) => state.reset);
  const d2ThemeLabel =
    config.d2.theme === "system"
      ? t("settings.appearance.diagram_follow_app")
      : D2_THEME_OPTIONS.find((option) => option.value === config.d2.theme)?.label ??
        String(config.d2.theme);
  const d2OutputLabel =
    config.d2.output === "svg"
      ? "SVG"
      : config.d2.output === "ascii-extended"
        ? t("settings.appearance.diagram_ascii_extended")
        : t("settings.appearance.diagram_ascii_standard");
  const mermaidThemeLabel =
    config.mermaid.theme === "system"
      ? t("settings.appearance.diagram_follow_app")
      : config.mermaid.theme;
  const mermaidLookLabel =
    config.mermaid.look === "handDrawn" ? "Hand-drawn" : config.mermaid.look;

  return (
    <div className="space-y-5">
      <div className="overflow-hidden rounded-2xl border border-outline-variant/30 bg-surface-container/40">
        <div className="flex flex-col gap-4 px-5 py-4 md:flex-row md:items-start md:justify-between">
          <div className="flex items-start gap-3">
            <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
              <Workflow size={16} strokeWidth={2} />
            </span>
            <div>
              <h3 className="text-sm font-semibold text-on-surface">
            {t("settings.appearance.diagram_styles")}
              </h3>
              <p className="mt-1 max-w-2xl text-2xs leading-5 text-on-surface-variant/55">
                {t("settings.appearance.diagram_styles_hint")}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={reset}
            className="inline-flex shrink-0 items-center justify-center gap-2 rounded-lg border border-outline-variant/30 bg-surface px-3 py-2 text-2xs font-medium text-on-surface-variant transition-colors hover:bg-surface-container-high"
          >
            <RotateCcw size={13} />
            {t("settings.appearance.reset_diagrams")}
          </button>
        </div>

      <div className="space-y-3 border-t border-outline-variant/15 px-5 py-4">
        <details
          open
          className={`${panelClass} group`}
        >
        <summary className="cursor-pointer list-none border-b border-outline-variant/15 px-4 py-3">
          <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
            <div className="flex items-center gap-3">
              <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary/10 text-primary">
                <Brush size={16} />
              </span>
              <div>
                <h4 className="text-xs font-semibold text-on-surface">D2</h4>
                <p className="mt-0.5 text-[10px] text-on-surface-variant/50">
                  {d2OutputLabel} · {config.d2.output === "svg" ? config.d2.layout.toUpperCase() : "ELK"} · {d2ThemeLabel}
                </p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <DiagramBadge>{d2OutputLabel}</DiagramBadge>
              {config.d2.output === "svg" ? <DiagramBadge>{config.d2.layout.toUpperCase()}</DiagramBadge> : null}
              {config.d2.sketch && config.d2.output === "svg" ? (
                <DiagramBadge>{t("settings.appearance.diagram_sketch")}</DiagramBadge>
              ) : null}
              <ChevronDown
                size={14}
                className="text-on-surface-variant/40 transition-transform group-open:rotate-180"
              />
            </div>
          </div>
        </summary>
        <div className="grid gap-4 p-4 lg:grid-cols-[minmax(0,0.9fr)_minmax(360px,1.1fr)]">
          <div className="space-y-4">
            <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
              <DiagramSelect
                label={t("settings.appearance.diagram_output")}
                value={config.d2.output}
                onChange={(value) => updateD2({ output: value as D2Output })}
              >
                <option value="svg">SVG</option>
                <option value="ascii-extended">
                  {t("settings.appearance.diagram_ascii_extended")}
                </option>
                <option value="ascii-standard">
                  {t("settings.appearance.diagram_ascii_standard")}
                </option>
              </DiagramSelect>
              <DiagramSelect
                label={t("settings.appearance.diagram_layout")}
                value={config.d2.output === "svg" ? config.d2.layout : "elk"}
                disabled={config.d2.output !== "svg"}
                onChange={(value) =>
                  updateD2({ layout: value as "dagre" | "elk" })
                }
              >
                <option value="dagre">Dagre</option>
                <option value="elk">ELK</option>
              </DiagramSelect>
              <DiagramSelect
                label={t("settings.appearance.diagram_theme")}
                value={String(config.d2.theme)}
                disabled={config.d2.output !== "svg"}
                onChange={(value) =>
                  updateD2({
                    theme:
                      value === "system"
                        ? "system"
                        : (Number(value) as D2Theme),
                  })
                }
              >
                <option value="system">
                  {t("settings.appearance.diagram_follow_app")}
                </option>
                {D2_THEME_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </DiagramSelect>
              <label className="space-y-1">
                <span className="text-2xs text-on-surface-variant/60">
                  {t("settings.appearance.diagram_style")}
                </span>
                <span className="flex h-[34px] items-center gap-2 rounded-lg border border-outline-variant/30 bg-surface px-3 text-xs text-on-surface">
                  <input
                    type="checkbox"
                    checked={config.d2.sketch}
                    disabled={config.d2.output !== "svg"}
                    onChange={(event) =>
                      updateD2({ sketch: event.target.checked })
                    }
                  />
                  {t("settings.appearance.diagram_sketch")}
                </span>
              </label>
            </div>
            {config.d2.output !== "svg" ? (
              <p className="rounded-lg bg-amber-500/10 px-3 py-2 text-2xs leading-5 text-amber-700 dark:text-amber-300">
                {t("settings.appearance.diagram_ascii_hint")}
              </p>
            ) : null}
          </div>
          <div className="overflow-hidden rounded-lg border border-outline-variant/20 bg-surface">
            <div className="flex items-center justify-between border-b border-outline-variant/15 px-3 py-2">
              <span className="text-[10px] font-semibold uppercase tracking-wider text-on-surface-variant/45">
                Preview
              </span>
              <Sparkles size={13} className="text-on-surface-variant/40" />
            </div>
            <D2StylePreview />
          </div>
        </div>
      </details>

      <details className={`${panelClass} group`}>
        <summary className="cursor-pointer list-none border-b border-outline-variant/15 px-4 py-3">
          <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
            <div className="flex items-center gap-3">
              <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary/10 text-primary">
                <Workflow size={16} />
              </span>
              <div>
                <h4 className="text-xs font-semibold text-on-surface">Mermaid</h4>
                <p className="mt-0.5 text-[10px] text-on-surface-variant/50">
                  {mermaidThemeLabel} · {mermaidLookLabel}
                </p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <DiagramBadge>{mermaidThemeLabel}</DiagramBadge>
              <DiagramBadge>{mermaidLookLabel}</DiagramBadge>
              <ChevronDown
                size={14}
                className="text-on-surface-variant/40 transition-transform group-open:rotate-180"
              />
            </div>
          </div>
        </summary>
        <div className="grid gap-4 p-4 lg:grid-cols-[minmax(0,0.9fr)_minmax(360px,1.1fr)]">
          <div className="grid content-start gap-3 md:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
            <DiagramSelect
              label={t("settings.appearance.diagram_theme")}
              value={config.mermaid.theme}
              onChange={(value) =>
                updateMermaid({ theme: value as MermaidTheme })
              }
            >
              <option value="system">
                {t("settings.appearance.diagram_follow_app")}
              </option>
              <option value="default">Default</option>
              <option value="neutral">Neutral</option>
              <option value="dark">Dark</option>
              <option value="forest">Forest</option>
              <option value="neo">Neo</option>
            </DiagramSelect>
            <DiagramSelect
              label={t("settings.appearance.diagram_look")}
              value={config.mermaid.look}
              onChange={(value) =>
                updateMermaid({ look: value as MermaidLook })
              }
            >
              <option value="classic">Classic</option>
              <option value="handDrawn">Hand-drawn</option>
              <option value="neo">Neo</option>
            </DiagramSelect>
          </div>
          <div className="overflow-hidden rounded-lg border border-outline-variant/20 bg-surface">
            <div className="flex items-center justify-between border-b border-outline-variant/15 px-3 py-2">
              <span className="text-[10px] font-semibold uppercase tracking-wider text-on-surface-variant/45">
                Preview
              </span>
              <Sparkles size={13} className="text-on-surface-variant/40" />
            </div>
            <MermaidStylePreview />
          </div>
        </div>
        </details>
      </div>
      </div>
    </div>
  );
}
