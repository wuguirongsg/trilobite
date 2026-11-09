import { useEffect, useState } from "react";
import { useLocale, useSetLocale, useT } from "../../i18n";
import { PRESET_CORE_COLORS } from "../../lib/customAppearance";
import {
  disableOptionalFont,
  enableOptionalFont,
  isOptionalFontEnabled,
  OPTIONAL_FONTS,
} from "../../lib/optionalFonts";
import { useThemeStore } from "../../stores/themeStore";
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
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-outline-variant/20 pt-3">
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
    <div className="space-y-3 rounded-xl border border-outline-variant/20 bg-surface-container/30 p-4">
      <div>
        <h3 className="text-sm font-semibold text-on-surface">
          {t("settings.appearance.agent_audio_title")}
        </h3>
        <p className="mt-1 text-2xs text-on-surface-variant/50">
          {t("settings.appearance.agent_audio_hint")}
        </p>
      </div>
      <label className="flex items-center gap-2 text-xs text-on-surface">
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
        {t("settings.appearance.agent_audio_enable")}
      </label>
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
  const customAppearance = useThemeStore((s) => s.customAppearance);
  const setCustomAppearance = useThemeStore((s) => s.setCustomAppearance);
  const resetCustomAppearance = useThemeStore((s) => s.resetCustomAppearance);
  const editorPrefs = useEditorPrefsStore();

  useEffect(() => {
    document.title = `${t("settings.tabs.appearance")} · ${APP_NAME}`;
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
          <h3 className="text-sm font-semibold text-on-surface">{t("settings.appearance.a2ui_theme_title")}</h3>
          <p className="mt-1 text-2xs text-on-surface-variant/70">{t("settings.appearance.a2ui_theme_hint")}</p>
        </div>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {(["content", "app"] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              aria-pressed={a2uiThemeMode === mode}
              onClick={() => setA2uiThemeMode(mode)}
              className={`rounded-lg px-3 py-2.5 text-xs font-medium transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary ${a2uiThemeMode === mode ? "bg-primary text-on-primary" : "border border-outline-variant/30 bg-surface text-on-surface-variant hover:bg-surface-container-high"}`}
            >
              {t(mode === "content" ? "settings.appearance.a2ui_theme_content" : "settings.appearance.a2ui_theme_app")}
            </button>
          ))}
        </div>
      </div>

      <div className="space-y-3 rounded-xl border border-outline-variant/20 bg-surface-container/30 p-4">
        <div>
          <h3 className="text-sm font-semibold text-on-surface">{t("settings.appearance.a2ui_submit_title")}</h3>
          <p className="mt-1 text-2xs text-on-surface-variant/70">{t("settings.appearance.a2ui_submit_hint")}</p>
        </div>
        <button
          type="button"
          aria-pressed={a2uiSubmit}
          onClick={() => setA2uiSubmit(!a2uiSubmit)}
          className={`rounded-lg px-3 py-2.5 text-xs font-medium transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary ${a2uiSubmit ? "bg-primary text-on-primary" : "border border-outline-variant/30 bg-surface text-on-surface-variant hover:bg-surface-container-high"}`}
        >
          {t(a2uiSubmit ? "settings.appearance.a2ui_submit_on" : "settings.appearance.a2ui_submit_off")}
        </button>
      </div>

      <AgentAudioToggle />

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
        <OptionalFontControl />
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

      <DiagramStyleSettings />
    </section>
  );
}
