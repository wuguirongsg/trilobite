import { Bot, PanelTop, PanelTopClose } from "lucide-react";
import { useEffect, useState } from "react";
import { useFileStore } from "../stores/fileStore";
import { useEditorPrefsStore, type MonacoThemeId } from "../stores/editorPrefsStore";
import { useUiStore, type AppView } from "../stores/uiStore";
import { useT, type I18nKey } from "../i18n";

const THEME_OPTIONS: MonacoThemeId[] = ["auto", "vs", "vs-dark", "hc-light", "hc-black"];

const VIEW_LABEL_KEYS: Record<Exclude<AppView, "workspace">, I18nKey> = {
  gallery: "nav.gallery",
  projects: "nav.projects",
  agent: "nav.agent",
  capture: "nav.capture",
  git: "nav.git",
  settings: "nav.settings",
};

export default function TopBar() {
  const t = useT();
  const { view, agentPanelOpen, toggleAgentPanel } = useUiStore();
  const current = useFileStore((s) => s.current);
  const saveStatus = useFileStore((s) => s.saveStatus);
  const saveError = useFileStore((s) => s.saveError);
  const save = useFileStore((s) => s.save);
  const editorTheme = useEditorPrefsStore((s) => s.theme);
  const fontSize = useEditorPrefsStore((s) => s.fontSize);
  const setEditorTheme = useEditorPrefsStore((s) => s.setTheme);
  const setFontSize = useEditorPrefsStore((s) => s.setFontSize);

  const hideForEmptyWorkspace = view === "workspace" && !current;

  const [topbarPinned, setTopbarPinned] = useState(
    () => localStorage.getItem("inknote-topbar-pinned") !== "false"
  );
  const [topbarHovered, setTopbarHovered] = useState(false);
  const topbarExpanded = topbarPinned || topbarHovered;

  const toggleTopbarPin = () => {
    const next = !topbarPinned;
    localStorage.setItem("inknote-topbar-pinned", String(next));
    setTopbarPinned(next);
    if (next) setTopbarHovered(false);
  };

  useEffect(() => {
    if (topbarPinned || hideForEmptyWorkspace) return;
    const onMouseMove = (e: MouseEvent) => {
      const mainEl = document.querySelector("main") as HTMLElement | null;
      const mainTop = mainEl?.getBoundingClientRect().top ?? 0;
      const headerHeight = (document.querySelector("main > header") as HTMLElement | null)
        ?.getBoundingClientRect().height ?? 56;
      setTopbarHovered((expanded) => {
        if (e.clientY >= mainTop && e.clientY <= mainTop + 14) return true;
        if (e.clientY < mainTop || e.clientY > mainTop + headerHeight) return false;
        return expanded;
      });
    };
    document.addEventListener("mousemove", onMouseMove);
    return () => document.removeEventListener("mousemove", onMouseMove);
  }, [topbarPinned, hideForEmptyWorkspace]);

  if (hideForEmptyWorkspace) {
    return null;
  }

  const statusKey =
    saveStatus === "saving"
      ? "workspace_fs.saving"
      : saveStatus === "unsaved"
        ? "workspace_fs.unsaved"
        : "workspace_fs.saved";

  return (
    <header
      className={`glass-pane bg-surface-container-low border-b border-outline-variant/20 flex items-center justify-between px-6 flex-shrink-0 transition-transform duration-200 ease-out${
        topbarPinned
          ? " h-14"
          : " h-14 absolute top-0 left-0 right-0 z-[50] shadow-md"
      }`}
      style={{ transform: topbarExpanded ? undefined : "translateY(-100%)" }}
      onMouseLeave={() => !topbarPinned && setTopbarHovered(false)}
    >
      <div className="flex items-center gap-2 select-none min-w-0">
        {view === "workspace" && current ? (
          <span className="text-sm font-semibold text-on-surface truncate">
            {current.relativePath}
          </span>
        ) : (
          <>
            <span className="text-xs uppercase tracking-widest text-on-surface-variant/50 font-medium whitespace-nowrap">
              {t("topbar.breadcrumb_root")}
            </span>
            <span className="text-on-surface-variant/30 text-sm">/</span>
            <span className="text-sm font-semibold text-on-surface">
              {t(VIEW_LABEL_KEYS[view as Exclude<AppView, "workspace">])}
            </span>
          </>
        )}
      </div>

      <div className="flex items-center gap-1.5 flex-shrink-0">
        {view === "workspace" && current && (
          <>
            {saveError ? (
              <button
                type="button"
                className="text-xs text-error underline px-2"
                onClick={() => void save()}
              >
                {t("workspace_fs.save_failed")}
              </button>
            ) : (
              <span className="text-xs text-on-surface-variant/70 px-2">{t(statusKey)}</span>
            )}
            {current.kind === "text" && (
              <>
                <select
                  className="h-7 max-w-[120px] rounded-md border border-outline-variant/30 bg-surface px-1.5 text-2xs text-on-surface"
                  value={editorTheme}
                  onChange={(e) => setEditorTheme(e.target.value as MonacoThemeId)}
                  title={t("settings.appearance.code_editor_theme")}
                >
                  {THEME_OPTIONS.map((id) => (
                    <option key={id} value={id}>
                      {t(`settings.appearance.code_theme_${id === "vs-dark" ? "vs_dark" : id === "hc-light" ? "hc_light" : id === "hc-black" ? "hc_black" : id}`)}
                    </option>
                  ))}
                </select>
                <label className="flex items-center gap-1 text-2xs text-on-surface-variant/70">
                  {t("settings.appearance.code_font_size")}
                  <input
                    type="number"
                    min={10}
                    max={22}
                    className="h-7 w-12 rounded-md border border-outline-variant/30 bg-surface px-1 text-2xs text-on-surface"
                    value={fontSize}
                    onChange={(e) => {
                      const n = Number(e.target.value);
                      if (Number.isFinite(n)) setFontSize(Math.min(22, Math.max(10, n)));
                    }}
                  />
                </label>
              </>
            )}
            <button
              onClick={toggleAgentPanel}
              className={`p-2 rounded-lg transition-all duration-150 ${
                agentPanelOpen
                  ? "bg-primary/10 text-primary"
                  : "text-on-surface-variant/60 hover:bg-surface-container hover:text-on-surface"
              }`}
              title={t("topbar.ai_assistant")}
            >
              <Bot size={16} />
            </button>
            <div className="w-px h-5 bg-outline-variant/30 mx-1" />
          </>
        )}
        <button
          onClick={toggleTopbarPin}
          className="p-2 rounded-lg transition-all duration-150 text-on-surface-variant/40 hover:bg-surface-container hover:text-on-surface"
          title={topbarPinned ? "切换为自动收缩（鼠标靠上方展开）" : "固定显示工具栏"}
        >
          {topbarPinned ? <PanelTopClose size={16} /> : <PanelTop size={16} />}
        </button>
      </div>
    </header>
  );
}
