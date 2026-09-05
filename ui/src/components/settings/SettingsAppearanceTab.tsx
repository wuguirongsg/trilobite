import { useEffect, useState } from "react";
import { TFunction, useLocale, useSetLocale, useT } from "../../i18n";
import { PRESET_CORE_COLORS } from "../../lib/customAppearance";
import { DEFAULT_HANDWRITING, useHandwritingStore } from "../../stores/handwritingStore";
import { useThemeStore } from "../../stores/themeStore";
import { useEditorPrefsStore, type MonacoThemeId } from "../../stores/editorPrefsStore";
import {
  HeadingLevel,
  HeadingStyle,
  TextStyle,
  useTypographyStore,
} from "../../stores/typographyStore";
import { DiagramStyleSettings } from "./DiagramStyleSettings";
import { HTML_COPY_THEMES, loadHtmlCopyTheme, saveHtmlCopyTheme, type HtmlCopyThemeId } from "../../lib/htmlCopyTheme";

const FONT_PRESETS = [
  { label: "现代无衬线", value: "'Inter', 'Noto Sans SC', 'PingFang SC', system-ui, sans-serif" },
  { label: "中文宋体", value: "'Noto Serif SC', 'Songti SC', 'STSong', Georgia, serif" },
  { label: "中文仿宋", value: "'STFangsong', 'FangSong', '仿宋', Georgia, serif" },
  { label: "英文衬线", value: "'Newsreader', Georgia, serif" },
  { label: "等宽字体", value: "'JetBrains Mono', ui-monospace, monospace" },
];

function toColorInputValue(value: string): string {
  const m = value.trim().match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i);
  if (!m) return "#000000";
  let h = m[1];
  if (h.length === 3) h = h.split("").map((c) => c + c).join("");
  return `#${h.toLowerCase()}`;
}

const controlClass =
  "w-full rounded-lg border border-outline-variant/30 bg-surface px-2.5 py-2 text-xs text-on-surface outline-none focus:border-primary";

function FontField({
  value,
  onChange,
  label,
}: {
  value: string;
  onChange: (value: string) => void;
  label: string;
}) {
  return (
    <label className="space-y-1">
      <span className="text-2xs text-on-surface-variant/60">{label}</span>
      <input
        list="typography-font-presets"
        className={controlClass}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}

function NumberField({
  value,
  onChange,
  label,
  min,
  max,
  step = 1,
  suffix,
}: {
  value: number;
  onChange: (value: number) => void;
  label: string;
  min: number;
  max: number;
  step?: number;
  suffix?: string;
}) {
  return (
    <label className="space-y-1">
      <span className="text-2xs text-on-surface-variant/60">{label}</span>
      <div className="relative">
        <input
          type="number"
          className={`${controlClass} ${suffix ? "pr-8" : ""}`}
          value={value}
          min={min}
          max={max}
          step={step}
          onChange={(event) => {
            const next = Number(event.target.value);
            if (Number.isFinite(next)) onChange(Math.min(max, Math.max(min, next)));
          }}
        />
        {suffix ? (
          <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-2xs text-on-surface-variant/40">
            {suffix}
          </span>
        ) : null}
      </div>
    </label>
  );
}

function ColorField({
  value,
  onChange,
  label,
  t,
}: {
  value: string;
  onChange: (value: string) => void;
  label: string;
  t: TFunction;
}) {
  const followsTheme = value.startsWith("var(");
  return (
    <div className="space-y-1">
      <span className="text-2xs text-on-surface-variant/60">{label}</span>
      <div className="flex items-center gap-2">
        <input
          type="color"
          className="h-8 w-10 cursor-pointer rounded border border-outline-variant/30 bg-surface p-1"
          value={followsTheme ? "#252523" : value}
          onChange={(event) => onChange(event.target.value)}
        />
        <button
          type="button"
          onClick={() => onChange("var(--inknode-body)")}
          className={`h-8 flex-1 rounded-lg border px-2 text-2xs transition-colors ${
            followsTheme
              ? "border-primary/50 bg-primary/10 text-primary"
              : "border-outline-variant/30 bg-surface text-on-surface-variant"
          }`}
        >
          {followsTheme ? t("settings.appearance.follow_theme") : value}
        </button>
      </div>
    </div>
  );
}

function HeadingEditor({
  level,
  style,
  onChange,
  t,
}: {
  level: HeadingLevel;
  style: HeadingStyle;
  onChange: (patch: Partial<HeadingStyle>) => void;
  t: TFunction;
}) {
  return (
    <details className="group rounded-xl border border-outline-variant/20 bg-surface-container/40">
      <summary className="flex cursor-pointer list-none items-center justify-between px-4 py-3 text-xs font-semibold text-on-surface">
        H{level}
        <span className="text-2xs font-normal text-on-surface-variant/50">
          {style.fontSize}px · {style.bold ? t("settings.appearance.bold") : t("settings.appearance.regular")}
        </span>
      </summary>
      <div className="grid grid-cols-2 gap-3 border-t border-outline-variant/15 px-4 py-4 md:grid-cols-4">
        <div className="col-span-2">
          <FontField label={t("settings.appearance.font")} value={style.fontFamily} onChange={(fontFamily) => onChange({ fontFamily })} />
        </div>
        <NumberField label={t("settings.appearance.font_size")} value={style.fontSize} min={10} max={72} suffix="px" onChange={(fontSize) => onChange({ fontSize })} />
        <ColorField t={t} label={t("settings.appearance.default_color")} value={style.color} onChange={(color) => onChange({ color })} />
        <NumberField label={t("settings.appearance.space_before")} value={style.spaceBefore} min={0} max={120} suffix="px" onChange={(spaceBefore) => onChange({ spaceBefore })} />
        <NumberField label={t("settings.appearance.space_after")} value={style.spaceAfter} min={0} max={80} suffix="px" onChange={(spaceAfter) => onChange({ spaceAfter })} />
        <label className="flex items-end">
          <span className="flex h-[34px] w-full items-center gap-2 rounded-lg border border-outline-variant/30 bg-surface px-3 text-xs text-on-surface">
            <input type="checkbox" checked={style.bold} onChange={(event) => onChange({ bold: event.target.checked })} />
            {t("settings.appearance.bold")}
          </span>
        </label>
      </div>
    </details>
  );
}

function TextStyleEditor({
  title,
  style,
  onChange,
  t,
}: {
  title: string;
  style: TextStyle;
  onChange: (patch: Partial<TextStyle>) => void;
  t: TFunction;
}) {
  return (
    <div className="rounded-xl border border-outline-variant/20 bg-surface-container/40 p-4">
      <h4 className="mb-3 text-xs font-semibold text-on-surface">{title}</h4>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <div className="col-span-2">
          <FontField label={t("settings.appearance.font")} value={style.fontFamily} onChange={(fontFamily) => onChange({ fontFamily })} />
        </div>
        <NumberField label={t("settings.appearance.font_size")} value={style.fontSize} min={10} max={40} suffix="px" onChange={(fontSize) => onChange({ fontSize })} />
        <ColorField t={t} label={t("settings.appearance.default_color")} value={style.color} onChange={(color) => onChange({ color })} />
      </div>
    </div>
  );
}

export function SettingsAppearanceTab() {
  const t = useT();
  const locale = useLocale();
  const setLocale = useSetLocale();
  const theme = useThemeStore((s) => s.theme);
  const setTheme = useThemeStore((s) => s.setTheme);
  const customAppearance = useThemeStore((s) => s.customAppearance);
  const setCustomAppearance = useThemeStore((s) => s.setCustomAppearance);
  const resetCustomAppearance = useThemeStore((s) => s.resetCustomAppearance);
  const layoutStyle = useThemeStore((s) => s.layoutStyle);
  const setLayoutStyle = useThemeStore((s) => s.setLayoutStyle);
  const showLineNumbers = useThemeStore((s) => s.showLineNumbers);
  const setShowLineNumbers = useThemeStore((s) => s.setShowLineNumbers);
  const editorPrefs = useEditorPrefsStore();
  const [htmlCopyTheme, setHtmlCopyTheme] = useState<HtmlCopyThemeId>(loadHtmlCopyTheme);
  const { config, updateHeading, updateTextStyle, updateBlockStyle, updateRhythm, reset } =
    useTypographyStore();

  useEffect(() => {
    document.title = `${t("settings.tabs.appearance")} · Trilobite`;
  }, [t]);

  return (
    <section className="space-y-8">
      <datalist id="typography-font-presets">
        {FONT_PRESETS.map((font) => <option key={font.label} value={font.value}>{font.label}</option>)}
      </datalist>

      <h3 className="border-b border-outline-variant/20 pb-3 text-xs font-bold uppercase tracking-widest text-on-surface-variant/50">
        {t("settings.appearance.section_title")}
      </h3>

      <div className="space-y-3">
        <label className="text-2xs uppercase tracking-wider text-on-surface-variant/50">{t("settings.appearance.theme")}</label>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
          {(["light", "dark", "cyberpunk", "glass", "system", "custom"] as const).map((opt) => (
            <button
              key={opt}
              onClick={() => setTheme(opt)}
              className={`rounded-lg px-3 py-2.5 text-xs font-medium transition-all ${theme === opt ? "bg-primary text-on-primary" : "border border-outline-variant/20 bg-surface-container text-on-surface-variant hover:bg-surface-container-high"}`}
            >
              {opt === "light"
                ? t("settings.appearance.theme_light")
                : opt === "dark"
                  ? t("settings.appearance.theme_dark")
                  : opt === "cyberpunk"
                  ? t("settings.appearance.theme_cyberpunk")
                  : opt === "glass"
                    ? t("settings.appearance.theme_glass")
                    : opt === "system"
                      ? t("settings.appearance.theme_system")
                      : t("settings.appearance.theme_custom")}
            </button>
          ))}
        </div>
      </div>

      <div className="space-y-3 rounded-xl border border-outline-variant/20 bg-surface-container/30 p-4">
        <div>
          <h3 className="text-sm font-semibold text-on-surface">{t("settings.appearance.code_editor")}</h3>
          <p className="mt-1 text-2xs text-on-surface-variant/50">{t("settings.appearance.code_editor_hint")}</p>
        </div>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <label className="space-y-1">
            <span className="text-2xs text-on-surface-variant/60">{t("settings.appearance.code_editor_theme")}</span>
            <select
              className={controlClass}
              value={editorPrefs.theme}
              onChange={(e) => editorPrefs.setTheme(e.target.value as MonacoThemeId)}
            >
              {(["auto", "vs", "vs-dark", "hc-light", "hc-black"] as const).map((id) => (
                <option key={id} value={id}>
                  {t(`settings.appearance.code_theme_${id === "vs-dark" ? "vs_dark" : id === "hc-light" ? "hc_light" : id === "hc-black" ? "hc_black" : id}`)}
                </option>
              ))}
            </select>
          </label>
          <NumberField
            label={t("settings.appearance.code_font_size")}
            value={editorPrefs.fontSize}
            min={10}
            max={22}
            suffix="px"
            onChange={editorPrefs.setFontSize}
          />
          <div className="col-span-2">
            <FontField
              label={t("settings.appearance.code_font")}
              value={editorPrefs.fontFamily}
              onChange={editorPrefs.setFontFamily}
            />
          </div>
        </div>
        <div className="flex flex-wrap gap-4 text-xs text-on-surface">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={editorPrefs.wordWrap} onChange={(e) => editorPrefs.setWordWrap(e.target.checked)} />
            {t("settings.appearance.code_word_wrap")}
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={editorPrefs.lineNumbers} onChange={(e) => editorPrefs.setLineNumbers(e.target.checked)} />
            {t("settings.appearance.code_line_numbers")}
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={editorPrefs.minimap} onChange={(e) => editorPrefs.setMinimap(e.target.checked)} />
            {t("settings.appearance.code_minimap")}
          </label>
        </div>
      </div>

      {theme === "custom" ? (
        <div className="space-y-5 rounded-xl border border-outline-variant/20 bg-surface-container/30 p-4">
          <div className="flex items-start justify-between gap-4">
            <div>
              <h3 className="text-sm font-semibold text-on-surface">{t("settings.appearance.custom_theme_title")}</h3>
              <p className="mt-1 text-2xs text-on-surface-variant/50">{t("settings.appearance.custom_theme_hint")}</p>
            </div>
            <div className="flex shrink-0 flex-wrap justify-end gap-2">
              <button
                type="button"
                onClick={() => setCustomAppearance({ colors: { ...PRESET_CORE_COLORS.light } })}
                className="rounded-lg border border-outline-variant/30 px-3 py-2 text-2xs text-on-surface-variant hover:bg-surface-container"
              >
                {t("settings.appearance.import_light")}
              </button>
              <button
                type="button"
                onClick={() => setCustomAppearance({ colors: { ...PRESET_CORE_COLORS.dark } })}
                className="rounded-lg border border-outline-variant/30 px-3 py-2 text-2xs text-on-surface-variant hover:bg-surface-container"
              >
                {t("settings.appearance.import_dark")}
              </button>
              <button
                type="button"
                onClick={() =>
                  setCustomAppearance({ colors: { ...PRESET_CORE_COLORS.cyberpunk } })
                }
                className="rounded-lg border border-outline-variant/30 px-3 py-2 text-2xs text-on-surface-variant hover:bg-surface-container"
              >
                {t("settings.appearance.import_cyberpunk")}
              </button>
              <button
                type="button"
                onClick={() => resetCustomAppearance()}
                className="rounded-lg border border-outline-variant/30 px-3 py-2 text-2xs text-on-surface-variant hover:bg-surface-container"
              >
                {t("settings.appearance.reset_custom_theme")}
              </button>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            {(
              [
                ["background", "color_background"],
                ["surface", "color_surface"],
                ["primary", "color_primary"],
                ["onPrimary", "color_on_primary"],
                ["onSurface", "color_on_surface"],
                ["onSurfaceVariant", "color_on_surface_variant"],
                ["outline", "color_outline"],
                ["error", "color_error"],
              ] as const
            ).map(([key, labelKey]) => (
              <label key={key} className="space-y-1.5">
                <span className="text-2xs text-on-surface-variant/60">{t(`settings.appearance.${labelKey}`)}</span>
                <div className="flex items-center gap-2">
                  <input
                    type="color"
                    value={toColorInputValue(customAppearance.colors[key])}
                    onChange={(e) => setCustomAppearance({ colors: { [key]: e.target.value } })}
                    className="h-8 w-10 cursor-pointer rounded border border-outline-variant/30 bg-transparent p-0.5"
                  />
                  <input
                    type="text"
                    value={customAppearance.colors[key]}
                    onChange={(e) => setCustomAppearance({ colors: { [key]: e.target.value } })}
                    className="min-w-0 flex-1 rounded-lg border border-outline-variant/20 bg-surface px-2 py-1.5 text-2xs text-on-surface"
                  />
                </div>
              </label>
            ))}
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <label className="space-y-1.5">
              <span className="text-2xs text-on-surface-variant/60">{t("settings.appearance.ui_font")}</span>
              <input
                type="text"
                list="typography-font-presets"
                value={customAppearance.ui.fontFamily}
                onChange={(e) => setCustomAppearance({ ui: { fontFamily: e.target.value } })}
                className="w-full rounded-lg border border-outline-variant/20 bg-surface px-3 py-2 text-xs text-on-surface"
              />
            </label>
            <label className="space-y-1.5">
              <span className="text-2xs text-on-surface-variant/60">{t("settings.appearance.ui_font_size")}</span>
              <input
                type="number"
                min={12}
                max={20}
                step={1}
                value={customAppearance.ui.fontSize}
                onChange={(e) =>
                  setCustomAppearance({ ui: { fontSize: Number(e.target.value) || 14 } })
                }
                className="w-full rounded-lg border border-outline-variant/20 bg-surface px-3 py-2 text-xs text-on-surface"
              />
            </label>
          </div>
        </div>
      ) : null}

      <div className="space-y-3">
        <label className="text-2xs uppercase tracking-wider text-on-surface-variant/50">{t("settings.appearance.language")}</label>
        <div className="grid grid-cols-2 gap-2">
          {(["zh-CN", "en-US"] as const).map((opt) => (
            <button key={opt} onClick={() => setLocale(opt)} className={`rounded-lg px-3 py-2.5 text-xs font-medium transition-all ${locale === opt ? "bg-primary text-on-primary" : "border border-outline-variant/20 bg-surface-container text-on-surface-variant hover:bg-surface-container-high"}`}>
              {opt === "zh-CN" ? t("settings.appearance.lang_zh") : t("settings.appearance.lang_en")}
            </button>
          ))}
        </div>
      </div>

      <div className="space-y-3">
        <label className="text-2xs uppercase tracking-wider text-on-surface-variant/50">{t("settings.appearance.layout_style")}</label>
        <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
          {(["modern", "classic", "zen", "custom"] as const).map((opt) => (
            <button key={opt} onClick={() => setLayoutStyle(opt)} className={`rounded-lg px-3 py-2.5 text-xs font-medium transition-all ${layoutStyle === opt ? "bg-primary text-on-primary" : "border border-outline-variant/20 bg-surface-container text-on-surface-variant hover:bg-surface-container-high"}`}>
              {opt === "modern"
                ? t("settings.appearance.layout_style_modern")
                : opt === "classic"
                  ? t("settings.appearance.layout_style_classic")
                  : opt === "zen"
                    ? t("settings.appearance.layout_style_zen")
                    : t("settings.appearance.layout_style_custom")}
            </button>
          ))}
        </div>
        <p className="rounded-lg border border-amber-500/20 bg-amber-500/10 px-3 py-2 text-2xs leading-5 text-amber-700 dark:text-amber-300">
          {t("settings.appearance.layout_style_annotation_hint")}
        </p>
      </div>

      <div className="space-y-3">
        <label className="text-2xs uppercase tracking-wider text-on-surface-variant/50">{t("settings.appearance.editor_options")}</label>
        <label className="flex items-center justify-between gap-4 rounded-xl border border-outline-variant/20 bg-surface-container/40 px-4 py-3 cursor-pointer">
          <div>
            <p className="text-xs font-medium text-on-surface">{t("settings.appearance.show_line_numbers")}</p>
            <p className="text-2xs text-on-surface-variant/50 mt-0.5">{t("settings.appearance.show_line_numbers_hint")}</p>
          </div>
          <button
            role="switch"
            aria-checked={showLineNumbers}
            onClick={() => setShowLineNumbers(!showLineNumbers)}
            className={`relative shrink-0 h-5 w-9 rounded-full transition-colors ${showLineNumbers ? "bg-primary" : "bg-outline-variant/40"}`}
          >
            <span className={`absolute top-0.5 left-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${showLineNumbers ? "translate-x-4" : "translate-x-0"}`} />
          </button>
        </label>
      </div>

      {layoutStyle === "custom" ? (
        <div className="space-y-6 border-t border-outline-variant/20 pt-6">
          <div className="flex items-start justify-between gap-4">
            <div>
              <h3 className="text-sm font-semibold text-on-surface">{t("settings.appearance.custom_title")}</h3>
              <p className="mt-1 text-2xs text-on-surface-variant/50">{t("settings.appearance.custom_hint")}</p>
            </div>
            <button onClick={reset} className="shrink-0 rounded-lg border border-outline-variant/30 px-3 py-2 text-2xs text-on-surface-variant hover:bg-surface-container">
              {t("settings.appearance.reset_custom")}
            </button>
          </div>

          <div className="space-y-2">
            <h4 className="text-2xs font-bold uppercase tracking-wider text-on-surface-variant/50">{t("settings.appearance.headings")}</h4>
            {([1, 2, 3, 4, 5, 6] as HeadingLevel[]).map((level) => (
              <HeadingEditor t={t} key={level} level={level} style={config.headings[level]} onChange={(patch) => updateHeading(level, patch)} />
            ))}
          </div>

          <div className="space-y-3">
            <h4 className="text-2xs font-bold uppercase tracking-wider text-on-surface-variant/50">{t("settings.appearance.body_structure")}</h4>
            <TextStyleEditor t={t} title={t("settings.appearance.body")} style={config.body} onChange={(patch) => updateTextStyle("body", patch)} />
            <TextStyleEditor t={t} title={t("settings.appearance.list")} style={config.list} onChange={(patch) => updateTextStyle("list", patch)} />
            <TextStyleEditor t={t} title={t("settings.appearance.table")} style={config.table} onChange={(patch) => updateTextStyle("table", patch)} />
          </div>

          <div className="rounded-xl border border-outline-variant/20 bg-surface-container/40 p-4">
            <h4 className="mb-3 text-xs font-semibold text-on-surface">{t("settings.appearance.paragraph_rhythm")}</h4>
            <div className="grid grid-cols-2 gap-3">
              <NumberField label={t("settings.appearance.paragraph_spacing")} value={config.paragraphSpacing} min={0} max={48} step={0.5} suffix="px" onChange={(paragraphSpacing) => updateRhythm({ paragraphSpacing })} />
              <NumberField label={t("settings.appearance.line_height")} value={config.lineHeight} min={1} max={3} step={0.05} onChange={(lineHeight) => updateRhythm({ lineHeight })} />
            </div>
          </div>

          <div className="grid gap-3 md:grid-cols-2">
            {(["code", "quote"] as const).map((target) => (
              <div key={target} className="rounded-xl border border-outline-variant/20 bg-surface-container/40 p-4">
                <h4 className="mb-3 text-xs font-semibold text-on-surface">{target === "code" ? t("settings.appearance.code_block") : t("settings.appearance.quote_block")}</h4>
                <div className="space-y-3">
                  <FontField label={t("settings.appearance.font")} value={config[target].fontFamily} onChange={(fontFamily) => updateBlockStyle(target, { fontFamily })} />
                  <NumberField label={t("settings.appearance.font_size")} value={config[target].fontSize} min={10} max={40} suffix="px" onChange={(fontSize) => updateBlockStyle(target, { fontSize })} />
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      <DiagramStyleSettings />
      <HandwritingSettings />
      <div className="space-y-3 border-t border-outline-variant/20 pt-6">
        <div>
          <label className="text-2xs uppercase tracking-wider text-on-surface-variant/50">复制为 HTML 排版</label>
          <p className="mt-1 text-2xs leading-5 text-on-surface-variant/60">复制笔记到剪贴板时使用的公众号富文本主题。样式均内联，粘贴到公众号编辑器后仍可保留层级。</p>
        </div>
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {HTML_COPY_THEMES.map((themeOption) => {
            const active = htmlCopyTheme === themeOption.id;
            return <button key={themeOption.id} type="button" onClick={() => { setHtmlCopyTheme(themeOption.id); saveHtmlCopyTheme(themeOption.id); }} className={`rounded-xl border p-3 text-left transition-colors ${active ? "border-primary bg-primary/10" : "border-outline-variant/25 bg-surface-container/40 hover:bg-surface-container"}`}>
              <span className="mb-2 block h-1.5 w-12 rounded-full" style={{ backgroundColor: themeOption.primary }} />
              <span className="block text-xs font-semibold text-on-surface">{locale === "zh-CN" ? themeOption.name : themeOption.nameEn}</span>
              <span className="mt-1 block text-2xs text-on-surface-variant/55">{themeOption.description}</span>
            </button>;
          })}
        </div>
      </div>
    </section>
  );
}

function HandwritingSettings() {
  const t = useT();
  const { config, update, reset } = useHandwritingStore();

  return (
    <div className="space-y-4 border-t border-outline-variant/20 pt-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h3 className="text-sm font-semibold text-on-surface">{t("settings.appearance.handwriting_title")}</h3>
          <p className="mt-1 text-2xs text-on-surface-variant/50">{t("settings.appearance.handwriting_hint")}</p>
        </div>
        <button
          onClick={reset}
          className="shrink-0 rounded-lg border border-outline-variant/30 px-3 py-2 text-2xs text-on-surface-variant hover:bg-surface-container"
        >
          {t("settings.appearance.reset_handwriting")}
        </button>
      </div>

      <SliderField
        label={t("settings.appearance.handwriting_thinning")}
        hint={t("settings.appearance.handwriting_thinning_hint")}
        value={config.thinning}
        min={0}
        max={1}
        step={0.01}
        defaultValue={DEFAULT_HANDWRITING.thinning}
        onChange={(thinning) => update({ thinning })}
      />
      <SliderField
        label={t("settings.appearance.handwriting_smoothing")}
        hint={t("settings.appearance.handwriting_smoothing_hint")}
        value={config.smoothing}
        min={0}
        max={1}
        step={0.01}
        defaultValue={DEFAULT_HANDWRITING.smoothing}
        onChange={(smoothing) => update({ smoothing })}
      />
      <SliderField
        label={t("settings.appearance.handwriting_streamline")}
        hint={t("settings.appearance.handwriting_streamline_hint")}
        value={config.streamline}
        min={0}
        max={1}
        step={0.01}
        defaultValue={DEFAULT_HANDWRITING.streamline}
        onChange={(streamline) => update({ streamline })}
      />
      <SliderField
        label={t("settings.appearance.handwriting_text_jitter")}
        hint={t("settings.appearance.handwriting_text_jitter_hint")}
        value={config.textJitter}
        min={0}
        max={2}
        step={0.05}
        defaultValue={DEFAULT_HANDWRITING.textJitter}
        onChange={(textJitter) => update({ textJitter })}
      />
    </div>
  );
}

function SliderField({
  label,
  hint,
  value,
  min,
  max,
  step,
  defaultValue,
  onChange,
}: {
  label: string;
  hint: string;
  value: number;
  min: number;
  max: number;
  step: number;
  defaultValue: number;
  onChange: (value: number) => void;
}) {
  return (
    <div className="rounded-xl border border-outline-variant/20 bg-surface-container/40 px-4 py-3 space-y-2">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-on-surface">{label}</span>
        <div className="flex items-center gap-2">
          <span className="w-8 text-right text-2xs tabular-nums text-on-surface-variant">{(value * 100).toFixed(0)}%</span>
          {value !== defaultValue && (
            <button
              type="button"
              onClick={() => onChange(defaultValue)}
              className="text-2xs text-primary hover:underline"
            >
              ↩
            </button>
          )}
        </div>
      </div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="w-full accent-primary"
      />
      <p className="text-2xs text-on-surface-variant/50 leading-4">{hint}</p>
    </div>
  );
}
