import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Code2, Languages, Palette, Sparkles, Volume2 } from "lucide-react";
import { useLocale, useSetLocale, useT, type I18nKey } from "../../i18n";
import { PRESET_CORE_COLORS } from "../../lib/customAppearance";
import {
  disableOptionalFont,
  enableOptionalFont,
  isOptionalFontEnabled,
  OPTIONAL_FONTS,
} from "../../lib/optionalFonts";
import { useThemeStore, type Theme } from "../../stores/themeStore";
import { useEditorPrefsStore, type MonacoThemeId } from "../../stores/editorPrefsStore";
import { APP_NAME } from "../../lib/branding";
import { isAgentAudioEnabled, setAgentAudioEnabled } from "../../lib/audio/agentAudio";
import { DiagramStyleSettings } from "./DiagramStyleSettings";

const FONT_PRESETS = [
  {
    label: "Windows 系统字体（微软雅黑）",
    value:
      "'Microsoft YaHei UI', 'Microsoft YaHei', 'Segoe UI Variable Text', 'Segoe UI', system-ui, sans-serif",
  },
  { label: "现代无衬线", value: "'Inter', 'Noto Sans SC', 'PingFang SC', system-ui, sans-serif" },
  { label: "中文宋体", value: "'Noto Serif SC', 'Songti SC', 'STSong', Georgia, serif" },
  { label: "中文仿宋", value: "'STFangsong', 'FangSong', '仿宋', Georgia, serif" },
  { label: "英文衬线", value: "'Newsreader', Georgia, serif" },
  {
    label: "Maple Mono NF CN / CN（中文等宽）",
    value: "'Maple Mono NF CN', 'Maple Mono CN', 'JetBrains Mono', ui-monospace, monospace",
  },
  { label: "等宽字体", value: "'JetBrains Mono', ui-monospace, monospace" },
];

const THEME_LABEL_KEYS = {
  light: "settings.appearance.theme_light",
  dark: "settings.appearance.theme_dark",
  cyberpunk: "settings.appearance.theme_cyberpunk",
  glass: "settings.appearance.theme_glass",
  system: "settings.appearance.theme_system",
  custom: "settings.appearance.theme_custom",
} as const satisfies Record<Theme, I18nKey>;

const A2UI_MODE_LABEL_KEYS = {
  content: "settings.appearance.a2ui_theme_content",
  app: "settings.appearance.a2ui_theme_app",
} as const satisfies Record<"content" | "app", I18nKey>;

/** 字段标签：整页统一，避免各块字号/颜色不一致。 */
const fieldLabelClass = "text-2xs font-medium text-on-surface-variant/55";

const controlClass =
  "w-full rounded-lg border border-outline-variant/30 bg-surface px-2.5 py-2 text-xs text-on-surface outline-none focus:border-primary";

/**
 * 设置分块：图标 + 标题 + 说明 + 内容区。
 * 与 DiagramStyleSettings 的头部样式保持同一套视觉语言。
 */
function SectionCard({
  icon,
  title,
  hint,
  action,
  children,
}: {
  icon: ReactNode;
  title: string;
  hint?: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="overflow-hidden rounded-2xl border border-outline-variant/30 bg-surface-container/40">
      <div className="flex flex-col gap-3 px-5 py-4 md:flex-row md:items-start md:justify-between">
        <div className="flex min-w-0 items-start gap-3">
          <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
            {icon}
          </span>
          <div className="min-w-0">
            <h3 className="text-sm font-semibold text-on-surface">{title}</h3>
            {hint ? (
              <p className="mt-1 max-w-2xl text-2xs leading-5 text-on-surface-variant/55">
                {hint}
              </p>
            ) : null}
          </div>
        </div>
        {action ? (
          <div className="flex shrink-0 flex-wrap items-center gap-2 md:ml-4">{action}</div>
        ) : null}
      </div>
      <div className="space-y-4 border-t border-outline-variant/15 px-5 py-4">{children}</div>
    </section>
  );
}

/** 同一分块内的子主题（例如「生成界面」里的主题与提交）。 */
function SubBlock({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <div className="space-y-3">
      <div>
        <h4 className="text-xs font-semibold text-on-surface">{title}</h4>
        {hint ? (
          <p className="mt-1 text-2xs leading-5 text-on-surface-variant/55">{hint}</p>
        ) : null}
      </div>
      {children}
    </div>
  );
}

/** 分段选择：主题、生成界面主题、语言共用一套按钮规格。 */
function SegmentedControl<T extends string>({
  label,
  value,
  options,
  onChange,
  className = "grid-cols-2",
}: {
  label?: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
  className?: string;
}) {
  return (
    <div className="space-y-2">
      {label ? <span className={fieldLabelClass}>{label}</span> : null}
      <div role="group" aria-label={label} className={`grid gap-2 ${className}`}>
        {options.map((option) => {
          const active = option.value === value;
          return (
            <button
              key={option.value}
              type="button"
              aria-pressed={active}
              onClick={() => onChange(option.value)}
              className={`rounded-lg px-3 py-2.5 text-xs font-medium transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary ${
                active
                  ? "bg-primary text-on-primary"
                  : "border border-outline-variant/40 bg-surface text-on-surface-variant hover:bg-surface-container-high"
              }`}
            >
              {option.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

/**
 * 可选字体的按需下载控件：字库不随包分发，由用户在此启用后注入 `@font-face`。
 * 逻辑见 lib/optionalFonts.ts（REQ-94）。
 */
function OptionalFontControl() {
  const t = useT();
  const font = OPTIONAL_FONTS[0];
  const [enabled, setEnabled] = useState(() => (font ? isOptionalFontEnabled(font.id) : false));
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  if (!font) return null;

  const onEnable = async () => {
    setBusy(true);
    setFailed(false);
    try {
      await enableOptionalFont(font.id);
      setEnabled(true);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  };

  const onRemove = () => {
    disableOptionalFont(font.id);
    setEnabled(false);
    setFailed(false);
  };

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-outline-variant/15 pt-3">
      <span className="text-2xs font-medium text-on-surface-variant/70">
        {t("settings.appearance.code_font_optional_label")}
      </span>
      <span className="text-2xs text-on-surface-variant/50">
        {t("settings.appearance.code_font_optional_hint")}
      </span>
      <div className="ml-auto flex items-center gap-2">
        {enabled ? (
          <>
            <span className="text-2xs text-primary">
              {t("settings.appearance.code_font_optional_enabled")}
            </span>
            <button
              type="button"
              onClick={onRemove}
              className="rounded-lg border border-outline-variant/30 px-3 py-1.5 text-2xs text-on-surface-variant hover:bg-surface-container"
            >
              {t("settings.appearance.code_font_optional_remove")}
            </button>
          </>
        ) : (
          <button
            type="button"
            onClick={onEnable}
            disabled={busy}
            className="rounded-lg border border-outline-variant/30 px-3 py-1.5 text-2xs text-on-surface hover:bg-surface-container disabled:opacity-50"
          >
            {busy
              ? t("settings.appearance.code_font_optional_downloading")
              : t("settings.appearance.code_font_optional_enable")}
          </button>
        )}
      </div>
      {failed ? (
        <span className="w-full text-2xs text-error">
          {t("settings.appearance.code_font_optional_failed")}
        </span>
      ) : null}
    </div>
  );
}

function toColorInputValue(value: string): string {
  const m = value.trim().match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i);
  if (!m) return "#000000";
  let h = m[1];
  if (h.length === 3) h = h.split("").map((c) => c + c).join("");
  return `#${h.toLowerCase()}`;
}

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
      <span className={fieldLabelClass}>{label}</span>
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
      <span className={fieldLabelClass}>{label}</span>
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

/** 编辑器选项的统一开关外观（仍使用原生 checkbox 语义）。 */
function OptionCheck({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
}) {
  return (
    <label
      className={`inline-flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-xs transition-colors ${
        checked
          ? "border-primary/40 bg-primary/10 text-on-surface"
          : "border-outline-variant/35 bg-surface text-on-surface-variant hover:bg-surface-container-high"
      }`}
    >
      <input
        type="checkbox"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
        className="h-3.5 w-3.5 accent-primary"
      />
      {label}
    </label>
  );
}

/**
 * Agent 运行时音效开关（REQ-AUDIO-1）。
 * 只影响本机播放，不改变 agent 行为；关掉后不再创建 AudioContext。
 */
function AgentAudioToggle() {
  const t = useT();
  const [enabled, setEnabled] = useState(() => isAgentAudioEnabled());

  useEffect(() => {
    const sync = () => setEnabled(isAgentAudioEnabled());
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);

  return (
    <label
      className={`flex w-full max-w-md cursor-pointer items-center justify-between gap-3 rounded-xl border px-3.5 py-3 text-xs transition-colors ${
        enabled
          ? "border-primary/40 bg-primary/10 text-on-surface"
          : "border-outline-variant/35 bg-surface text-on-surface-variant hover:bg-surface-container-high"
      }`}
    >
      <span className="font-medium">{t("settings.appearance.agent_audio_enable")}</span>
      <input
        type="checkbox"
        role="switch"
        aria-label={t("settings.appearance.agent_audio_title")}
        checked={enabled}
        onChange={(event) => {
          const next = event.target.checked;
          setAgentAudioEnabled(next);
          setEnabled(next);
        }}
        className="h-4 w-4 accent-primary"
      />
    </label>
  );
}

/** 自定义主题面板：仅在主题选择「自定义」时出现在「界面主题」分块内。 */
function CustomThemePanel() {
  const t = useT();
  const customAppearance = useThemeStore((s) => s.customAppearance);
  const setCustomAppearance = useThemeStore((s) => s.setCustomAppearance);
  const resetCustomAppearance = useThemeStore((s) => s.resetCustomAppearance);

  return (
    <div className="space-y-4 rounded-xl border border-outline-variant/15 bg-surface/60 p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h4 className="text-xs font-semibold text-on-surface">
            {t("settings.appearance.custom_theme_title")}
          </h4>
          <p className="mt-1 text-2xs leading-5 text-on-surface-variant/55">
            {t("settings.appearance.custom_theme_hint")}
          </p>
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
            onClick={() => setCustomAppearance({ colors: { ...PRESET_CORE_COLORS.cyberpunk } })}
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
            <span className={fieldLabelClass}>{t(`settings.appearance.${labelKey}`)}</span>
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

      <div className="grid grid-cols-1 gap-3 md:grid-cols-[minmax(0,1fr)_140px]">
        <label className="space-y-1.5">
          <span className={fieldLabelClass}>{t("settings.appearance.ui_font")}</span>
          <input
            type="text"
            list="typography-font-presets"
            value={customAppearance.ui.fontFamily}
            onChange={(e) => setCustomAppearance({ ui: { fontFamily: e.target.value } })}
            className="w-full rounded-lg border border-outline-variant/20 bg-surface px-3 py-2 text-xs text-on-surface"
          />
        </label>
        <label className="space-y-1.5">
          <span className={fieldLabelClass}>{t("settings.appearance.ui_font_size")}</span>
          <input
            type="number"
            min={12}
            max={20}
            step={1}
            value={customAppearance.ui.fontSize}
            onChange={(e) => setCustomAppearance({ ui: { fontSize: Number(e.target.value) || 14 } })}
            className="w-full rounded-lg border border-outline-variant/20 bg-surface px-3 py-2 text-xs text-on-surface"
          />
        </label>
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
  const a2uiThemeMode = useThemeStore((s) => s.a2uiThemeMode);
  const setA2uiThemeMode = useThemeStore((s) => s.setA2uiThemeMode);
  const a2uiSubmit = useThemeStore((s) => s.a2uiSubmit);
  const setA2uiSubmit = useThemeStore((s) => s.setA2uiSubmit);
  const editorPrefs = useEditorPrefsStore();

  useEffect(() => {
    document.title = `${t("settings.tabs.appearance")} · ${APP_NAME}`;
  }, [t]);

  const themeOptions = (Object.keys(THEME_LABEL_KEYS) as Theme[]).map((opt) => ({
    value: opt,
    label: t(THEME_LABEL_KEYS[opt]),
  }));

  const a2uiModeOptions = (["content", "app"] as const).map((mode) => ({
    value: mode,
    label: t(A2UI_MODE_LABEL_KEYS[mode]),
  }));

  return (
    <section className="space-y-5">
      <datalist id="typography-font-presets">
        {FONT_PRESETS.map((font) => (
          <option key={font.label} value={font.value}>
            {font.label}
          </option>
        ))}
      </datalist>

      <header>
        <h3 className="text-sm font-semibold text-on-surface">
          {t("settings.appearance.section_title")}
        </h3>
        <p className="mt-1 max-w-2xl text-2xs leading-5 text-on-surface-variant/55">
          {t("settings.appearance.section_hint")}
        </p>
      </header>

      <SectionCard
        icon={<Palette size={16} />}
        title={t("settings.appearance.group_theme")}
        hint={t("settings.appearance.group_theme_hint")}
      >
        <SegmentedControl<Theme>
          label={t("settings.appearance.theme")}
          value={theme}
          options={themeOptions}
          onChange={setTheme}
          className="grid-cols-2 sm:grid-cols-3 lg:grid-cols-6"
        />
        {theme === "custom" ? <CustomThemePanel /> : null}
      </SectionCard>

      <SectionCard
        icon={<Sparkles size={16} />}
        title={t("settings.appearance.group_agent_ui")}
        hint={t("settings.appearance.group_agent_ui_hint")}
      >
        <SubBlock
          title={t("settings.appearance.a2ui_theme_title")}
          hint={t("settings.appearance.a2ui_theme_hint")}
        >
          <SegmentedControl
            value={a2uiThemeMode}
            options={a2uiModeOptions}
            onChange={setA2uiThemeMode}
            className="grid-cols-1 sm:grid-cols-2"
          />
        </SubBlock>

        <div className="border-t border-outline-variant/15" />

        <SubBlock
          title={t("settings.appearance.a2ui_submit_title")}
          hint={t("settings.appearance.a2ui_submit_hint")}
        >
          <button
            type="button"
            aria-pressed={a2uiSubmit}
            onClick={() => setA2uiSubmit(!a2uiSubmit)}
            className={`rounded-lg px-3 py-2.5 text-xs font-medium transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary ${
              a2uiSubmit
                ? "bg-primary text-on-primary"
                : "border border-outline-variant/30 bg-surface text-on-surface-variant hover:bg-surface-container-high"
            }`}
          >
            {t(a2uiSubmit ? "settings.appearance.a2ui_submit_on" : "settings.appearance.a2ui_submit_off")}
          </button>
        </SubBlock>
      </SectionCard>

      <SectionCard
        icon={<Languages size={16} />}
        title={t("settings.appearance.group_language")}
        hint={t("settings.appearance.group_language_hint")}
      >
        <SegmentedControl
          value={locale}
          options={[
            { value: "zh-CN", label: t("settings.appearance.lang_zh") },
            { value: "en-US", label: t("settings.appearance.lang_en") },
          ]}
          onChange={setLocale}
          className="grid-cols-2 sm:max-w-md"
        />
      </SectionCard>

      <SectionCard
        icon={<Code2 size={16} />}
        title={t("settings.appearance.code_editor")}
        hint={t("settings.appearance.code_editor_hint")}
      >
        <div className="grid grid-cols-2 gap-3 md:grid-cols-[140px_120px_minmax(0,1fr)]">
          <label className="space-y-1">
            <span className={fieldLabelClass}>{t("settings.appearance.code_editor_theme")}</span>
            <select
              className={controlClass}
              value={editorPrefs.theme}
              onChange={(e) => editorPrefs.setTheme(e.target.value as MonacoThemeId)}
            >
              {(["auto", "vs", "vs-dark", "hc-light", "hc-black"] as const).map((id) => (
                <option key={id} value={id}>
                  {t(
                    `settings.appearance.code_theme_${id === "vs-dark" ? "vs_dark" : id === "hc-light" ? "hc_light" : id === "hc-black" ? "hc_black" : id}`,
                  )}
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
          <div className="col-span-2 md:col-span-1">
            <FontField
              label={t("settings.appearance.code_font")}
              value={editorPrefs.fontFamily}
              onChange={editorPrefs.setFontFamily}
            />
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <OptionCheck
            checked={editorPrefs.wordWrap}
            onChange={editorPrefs.setWordWrap}
            label={t("settings.appearance.code_word_wrap")}
          />
          <OptionCheck
            checked={editorPrefs.lineNumbers}
            onChange={editorPrefs.setLineNumbers}
            label={t("settings.appearance.code_line_numbers")}
          />
          <OptionCheck
            checked={editorPrefs.minimap}
            onChange={editorPrefs.setMinimap}
            label={t("settings.appearance.code_minimap")}
          />
        </div>
        <OptionalFontControl />
      </SectionCard>

      <SectionCard
        icon={<Volume2 size={16} />}
        title={t("settings.appearance.agent_audio_title")}
        hint={t("settings.appearance.agent_audio_hint")}
      >
        <AgentAudioToggle />
      </SectionCard>

      <DiagramStyleSettings />
    </section>
  );
}
