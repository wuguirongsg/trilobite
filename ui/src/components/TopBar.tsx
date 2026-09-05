import { Bot, Check, PanelTop, PanelTopClose } from "lucide-react";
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

  return (
    <header
      className={`glass-pane bg-surface-container-low/90 border-b border-outline-variant/30 flex items-center justify-between px-4 font-mono text-xs flex-shrink-0 transition-transform duration-200 ease-out${
        topbarPinned
          ? " h-9"
          : " h-9 absolute top-0 left-0 right-0 z-[50] shadow-md"
      }`}
      style={{ transform: topbarExpanded ? undefined : "translateY(-100%)" }}
      onMouseLeave={() => !topbarPinned && setTopbarHovered(false)}
    >
      <div className="flex items-center gap-2 select-none min-w-0">
        {view === "workspace" && current ? (
          <div className="flex items-center space-x-2">
            <span className="text-on-surface font-semibold flex items-center">
              {current.relativePath.split("/").pop()}
              <span className="w-1.5 h-1.5 rounded-full bg-primary inline-block ml-2 shadow-[0_0_5px_var(--ink-primary)]"></span>
            </span>
            <span className="text-[10px] text-on-surface-variant/50 truncate max-w-[280px]">
              /{current.relativePath.split("/").slice(0, -1).join("/")}
            </span>
          </div>
        ) : (
          <div className="flex items-center space-x-1.5">
            <span className="text-xs uppercase tracking-widest text-on-surface-variant/50 font-medium whitespace-nowrap">
              {t("topbar.breadcrumb_root")}
            </span>
            <span className="text-on-surface-variant/30 text-sm">/</span>
            <span className="text-xs font-semibold text-on-surface">
              {t(VIEW_LABEL_KEYS[view as Exclude<AppView, "workspace">])}
            </span>
          </div>
        )}
      </div>

      <div className="flex items-center space-x-2.5 flex-shrink-0">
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
              <div className="flex items-center space-x-1 text-[11px] text-primary bg-primary/10 px-2 py-0.5 rounded border border-primary/30">
                <Check size={11} className="text-primary" />
                <span>{saveStatus === "unsaved" ? t("workspace_fs.unsaved") : "已锁入持久突变"}</span>
              </div>
            )}
            {current.kind === "text" && (
              <>
                <select
                  className="h-6 max-w-[110px] rounded border border-outline-variant/30 bg-surface px-1.5 text-[10px] text-on-surface font-mono"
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
                <div className="flex items-center space-x-1 text-on-surface-variant/70 text-[11px]">
                  <span>字号</span>
                  <span className="text-on-surface bg-surface-container px-1.5 py-0.5 rounded border border-outline-variant/30 font-semibold">{fontSize}</span>
                </div>
              </>
            )}
            <button
              onClick={toggleAgentPanel}
              className={`p-1.5 rounded transition-all duration-150 ${
                agentPanelOpen
                  ? "bg-primary/10 text-primary border border-primary/30"
                  : "text-on-surface-variant/60 hover:bg-surface-container hover:text-on-surface"
              }`}
              title={t("topbar.ai_assistant")}
            >
              <Bot size={14} />
            </button>
            <div className="w-px h-4 bg-outline-variant/30 mx-0.5" />
          </>
        )}
        <button
          onClick={toggleTopbarPin}
          className="p-1.5 rounded transition-all duration-150 text-on-surface-variant/40 hover:bg-surface-container hover:text-on-surface"
          title={topbarPinned ? "切换为自动收缩（鼠标靠上方展开）" : "固定显示工具栏"}
        >
          {topbarPinned ? <PanelTopClose size={14} /> : <PanelTop size={14} />}
        </button>
      </div>
    </header>
  );
}
