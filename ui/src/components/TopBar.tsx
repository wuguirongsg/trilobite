import { BookOpen, Bot, Lock, LockOpen, PanelRight, PanelTop, PanelTopClose, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { useEditorDisplayStore } from "../stores/editorDisplayStore";
import { useNoteStore } from "../stores/noteStore";
import { useUiStore, type AppView } from "../stores/uiStore";
import { useT, type I18nKey } from "../i18n";
import EncryptionDialog from "./EncryptionDialog";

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
  const {
    view,
    agentPanelOpen,
    toggleAgentPanel,
    rightPanelOpen,
    toggleRightPanel,
    encryptionDialogMode,
    openEncryptionDialog,
    closeEncryptionDialog,
  } = useUiStore();
  const { currentNote, draftFolder, setCurrentNote, workspaceHomeVisible } = useNoteStore();
  const colorEinkMode = useEditorDisplayStore((state) => state.mode === "color-eink");
  const toggleColorEink = useEditorDisplayStore((state) => state.toggleColorEink);

  const isWorkspaceHome = view === "workspace" && (!currentNote || workspaceHomeVisible);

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

  // 当 unpinned 且不在首页时，鼠标靠近顶部触发展开
  useEffect(() => {
    if (topbarPinned || isWorkspaceHome) return;
    const onMouseMove = (e: MouseEvent) => {
      // 父 main 从 AppTitleBar 下方开始，用 14px 作为触发阈值
      const mainEl = (document.querySelector("main") as HTMLElement | null);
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
  }, [topbarPinned, isWorkspaceHome]);

  if (isWorkspaceHome) {
    return null;
  }

  const noteFolderParts = currentNote
    ? (currentNote.id ? currentNote.id.split("/").slice(0, -1) : draftFolder.split("/"))
        .filter(Boolean)
    : [];

  return (
    <>
    <header
      className={`glass-pane bg-surface-container-low border-b border-outline-variant/20 flex items-center justify-between px-6 flex-shrink-0 transition-transform duration-200 ease-out${
        topbarPinned
          ? " h-14"
          : " h-14 absolute top-0 left-0 right-0 z-[50] shadow-md"
      }`}
      style={{ transform: topbarExpanded ? undefined : "translateY(-100%)" }}
      onMouseLeave={() => !topbarPinned && setTopbarHovered(false)}
    >
      {/* Breadcrumb */}
      <div className="flex items-center gap-2 select-none min-w-0">
        <span className="text-xs uppercase tracking-widest text-on-surface-variant/50 font-medium whitespace-nowrap">
          {t("topbar.breadcrumb_root")}
        </span>
        {view !== "workspace" && (
          <>
            <span className="text-on-surface-variant/30 text-sm">/</span>
            <span className="text-sm font-semibold text-on-surface">
              {t(VIEW_LABEL_KEYS[view])}
            </span>
          </>
        )}
        {view === "workspace" && currentNote && !workspaceHomeVisible && (
          <>
            {noteFolderParts.map((part, index) => (
              <span key={`${part}-${index}`} className="contents">
                <span className="text-on-surface-variant/30 text-sm">/</span>
                <span className="text-sm text-on-surface-variant/70 whitespace-nowrap">
                  {part}
                </span>
              </span>
            ))}
            <span className="text-on-surface-variant/30 text-sm">/</span>
            <span className="text-sm font-semibold text-on-surface truncate max-w-[320px]">
              {currentNote.front_matter.title || t("sidebar.untitled_note")}
            </span>
          </>
        )}
      </div>

      {/* Actions */}
      <div className="flex items-center gap-1.5 flex-shrink-0">
        {view === "workspace" && (
          <>
            {currentNote && !workspaceHomeVisible && (
              <button
                type="button"
                data-testid="editor-color-eink-toggle"
                aria-pressed={colorEinkMode}
                onClick={toggleColorEink}
                className={`p-2 rounded-lg transition-all duration-150 ${
                  colorEinkMode
                    ? "bg-primary/10 text-primary"
                    : "text-on-surface-variant/50 hover:bg-surface-container hover:text-on-surface"
                }`}
                title={t(colorEinkMode ? "topbar.color_eink_disable" : "topbar.color_eink_enable")}
              >
                <BookOpen size={16} />
              </button>
            )}
            <button
              onClick={() => window.dispatchEvent(new CustomEvent("inknote:find-in-page"))}
              className="p-2 rounded-lg transition-all duration-150 text-on-surface-variant/50 hover:bg-surface-container hover:text-on-surface"
              title={t("menu.find_in_page") + " (⌘F)"}
            >
              <Search size={16} />
            </button>
            <div className="w-px h-5 bg-outline-variant/30 mx-2" />
            {currentNote && currentNote.id && !workspaceHomeVisible && (
              currentNote.front_matter.encrypted ? (
                <button
                  onClick={() => openEncryptionDialog(currentNote.is_locked ? "unlock" : "decrypt")}
                  className="p-2 rounded-lg transition-all duration-150 text-amber-500 hover:bg-amber-500/10"
                  title={currentNote.is_locked ? t("topbar.note_locked") : t("topbar.note_unlocked")}
                >
                  {currentNote.is_locked ? <Lock size={16} /> : <LockOpen size={16} />}
                </button>
              ) : (
                <button
                  onClick={() => openEncryptionDialog("encrypt")}
                  className="p-2 rounded-lg transition-all duration-150 text-on-surface-variant/50 hover:bg-surface-container hover:text-on-surface"
                  title={t("topbar.encrypt_note")}
                >
                  <Lock size={16} />
                </button>
              )
            )}
            <button
              onClick={toggleRightPanel}
              className={`p-2 rounded-lg transition-all duration-150 ${
                rightPanelOpen
                  ? "bg-primary/10 text-primary"
                  : "text-on-surface-variant/60 hover:bg-surface-container hover:text-on-surface"
              }`}
              title={t("topbar.right_panel")}
            >
              <PanelRight size={16} />
            </button>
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
        {/* 顶部工具栏 pin 开关 - 始终显示 */}
        <button
          onClick={toggleTopbarPin}
          className="p-2 rounded-lg transition-all duration-150 text-on-surface-variant/40 hover:bg-surface-container hover:text-on-surface"
          title={topbarPinned ? "切换为自动收缩（鼠标靠上方展开）" : "固定显示工具栏"}
        >
          {topbarPinned ? <PanelTopClose size={16} /> : <PanelTop size={16} />}
        </button>
      </div>

      {encryptionDialogMode && currentNote && (
        <EncryptionDialog
          mode={encryptionDialogMode}
          noteId={currentNote.id}
          onClose={closeEncryptionDialog}
          onSuccess={(updatedNote) => {
            setCurrentNote(updatedNote);
            closeEncryptionDialog();
          }}
        />
      )}
    </header>
    </>
  );
}
