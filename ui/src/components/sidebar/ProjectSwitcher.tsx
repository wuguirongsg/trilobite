import { ChevronDown, Folder, FolderKanban, Plus } from "lucide-react";
import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { useEffect, useRef, useState } from "react";
import { api } from "../../lib/tauri";
import { useFileStore } from "../../stores/fileStore";
import { useWorkspaceProjectId } from "../../lib/workspaceProject";
import { useT } from "../../i18n";
import type { ProjectSummary } from "../../types";

/**
 * 浏览项目选择器：只切换 Files / Git 的根，不绑定或切换聊天。
 */
export function ProjectSwitcher({
  placement = "down",
  compact = false,
}: {
  placement?: "down" | "up";
  /** REQ-72：图标栏里的纯图标按钮形态（无文字、无背景），菜单向上弹出。 */
  compact?: boolean;
}) {
  const t = useT();
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [addMode, setAddMode] = useState(false);
  const [addPath, setAddPath] = useState("");
  const [addName, setAddName] = useState("");
  const [addError, setAddError] = useState("");
  const rootRef = useRef<HTMLDivElement>(null);
  const activeProjectId = useWorkspaceProjectId();

  useEffect(() => {
    if (!open) return;
    const closeOutside = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    window.addEventListener("pointerdown", closeOutside);
    window.addEventListener("keydown", closeOnEscape);
    return () => {
      window.removeEventListener("pointerdown", closeOutside);
      window.removeEventListener("keydown", closeOnEscape);
    };
  }, [open]);

  useEffect(() => {
    const refresh = () => {
      api.listProjects().then(setProjects).catch(() => {});
    };
    refresh();
    window.addEventListener("tlb:conv-index-changed", refresh);
    return () => window.removeEventListener("tlb:conv-index-changed", refresh);
  }, []);

  const activeName =
    projects.find((p) => p.id === activeProjectId)?.title ?? t("sidebar.loading_project");

  const handleSwitch = async (project: ProjectSummary) => {
    if (busy || project.id === activeProjectId) {
      setOpen(false);
      return;
    }
    setBusy(true);
    setAddError("");
    try {
      await useFileStore.getState().setProject(project.id);
      setOpen(false);
    } catch (e) {
      setAddError(String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleAddSubmit = async () => {
    if (!addPath.trim()) {
      setAddError(t("settings.project.path_required"));
      return;
    }
    const name = addName.trim() || addPath.trim().split("/").pop() || "New Project";
    try {
      const detail = await api.createProject({
        title: name,
        kind: "blank",
        workspacePath: addPath.trim(),
      });
      setProjects((ps) => [...ps.filter((p) => p.id !== detail.project.id), detail.project]);
      setAddMode(false);
      setAddPath("");
      setAddName("");
      setAddError("");
    } catch (e) {
      setAddError(t("settings.project.add_failed", { error: String(e) }));
    }
  };

  const handlePickDirectory = async () => {
    try {
      const selected = await openDialog({
        directory: true,
        multiple: false,
        title: t("settings.project.add_title"),
      });
      if (typeof selected === "string") {
        setAddPath(selected);
        setAddName((name) => name || selected.split("/").filter(Boolean).pop() || "New Project");
        setAddError("");
      }
    } catch (e) {
      setAddError(t("settings.project.add_failed", { error: String(e) }));
    }
  };

  return (
    <div className="relative" ref={rootRef}>
      <button
        onClick={() => { setOpen(!open); setAddMode(false); setAddError(""); }}
        className={
          compact
            ? "flex h-10 w-10 items-center justify-center rounded-lg text-on-surface-variant transition-colors hover:bg-surface-container-lowest dark:hover:bg-surface-container-high"
            : "flex items-center gap-2 w-full px-3 py-1.5 hover:bg-surface-container-low rounded-lg transition-colors text-left"
        }
        title={compact ? (activeProjectId ? activeName : t("workspace_fs.unbound_title")) : t("sidebar.switch_project")}
        aria-label={t("sidebar.switch_project")}
        aria-expanded={open}
      >
        <FolderKanban size={compact ? 18 : 14} className="text-on-surface-variant/50 flex-shrink-0" />
        {!compact && (
          <>
            <span className="text-sm text-on-surface-variant/70 truncate flex-1">
              {activeProjectId ? activeName : t("workspace_fs.unbound_title")}
            </span>
            <ChevronDown size={12} className={`text-on-surface-variant/40 flex-shrink-0 transition-transform ${open ? "" : "-rotate-90"}`} />
          </>
        )}
      </button>

      {open && (
        <div
          className={`absolute z-50 w-56 max-w-[calc(100vw-2rem)] max-h-[60vh] overflow-y-auto bg-surface border border-outline-variant/20 rounded-xl shadow-lg ${
            compact ? "bottom-full left-0 mb-1" : placement === "up" ? "bottom-full right-0 mb-1" : "top-full left-0 mt-1"
          }`}
          onPointerDown={(e) => e.stopPropagation()}
        >
          {!addMode && addError && <p role="alert" className="px-3 py-2 text-xs text-error">{addError}</p>}
          {/* 项目列表（与当前对话绑定无关） */}
          {!addMode && projects.map((p) => (
            <button
              key={p.id}
              disabled={busy}
              onClick={() => void handleSwitch(p)}
              className={`flex items-center gap-2 w-full px-3 py-2 text-left text-sm hover:bg-surface-container transition-colors disabled:opacity-50 ${
                p.id === activeProjectId ? "text-primary font-medium" : "text-on-surface"
              }`}
            >
              <Folder size={13} className={p.id === activeProjectId ? "text-primary" : "text-on-surface-variant/50"} />
              <div className="flex-1 min-w-0">
                <div className="truncate">{p.title}</div>
                <div className="text-2xs text-on-surface-variant/50 truncate">{p.path ?? ""}</div>
              </div>
              {p.id === activeProjectId && <span className="text-2xs text-primary">✓</span>}
            </button>
          ))}

          {/* 添加项目工作区表单 */}
          {addMode ? (
            <div className="p-3 space-y-2">
              <p className="text-xs font-semibold text-on-surface">{t("settings.project.add_title")}</p>
              <div className="flex gap-2">
                <input
                  autoFocus
                  value={addPath}
                  onChange={(e) => setAddPath(e.target.value)}
                  placeholder="/Users/xxx/my-notes"
                  className="min-w-0 flex-1 text-xs px-2 py-1.5 rounded-lg border border-outline-variant/30 bg-surface-container focus:outline-none focus:border-primary/50"
                />
                <button
                  onClick={handlePickDirectory}
                  className="px-2 py-1.5 rounded-lg bg-surface-container text-xs text-on-surface-variant hover:bg-outline-variant/20"
                >
                  {t("settings.project.pick_directory")}
                </button>
              </div>
              <input
                value={addName}
                onChange={(e) => setAddName(e.target.value)}
                placeholder={t("settings.project.name_placeholder")}
                className="w-full text-xs px-2 py-1.5 rounded-lg border border-outline-variant/30 bg-surface-container focus:outline-none focus:border-primary/50"
              />
              {addError && <p className="text-2xs text-red-500">{addError}</p>}
              <div className="flex gap-2">
                <button
                  onClick={handleAddSubmit}
                  className="flex-1 py-1.5 rounded-lg bg-primary text-on-primary text-xs font-medium hover:opacity-90"
                >
                  {t("common.add")}
                </button>
                <button
                  onClick={() => { setAddMode(false); setAddError(""); }}
                  className="flex-1 py-1.5 rounded-lg bg-surface-container text-on-surface-variant text-xs hover:bg-outline-variant/20"
                >
                  {t("common.cancel")}
                </button>
              </div>
            </div>
          ) : (
            <button
              onClick={() => { setAddMode(true); setAddError(""); }}
              className="flex items-center gap-2 w-full px-3 py-2 text-sm text-on-surface-variant hover:bg-surface-container transition-colors border-t border-outline-variant/10"
            >
              <Plus size={13} />
              {t("sidebar.add_project_short")}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
