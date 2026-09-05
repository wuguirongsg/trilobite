import { open as openDialog, save } from "@tauri-apps/plugin-dialog";
import { Archive, BookOpen, FileType2, FileText, FolderPlus, Pencil, Plus, Printer, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { LucideIcon } from "lucide-react";
import { api } from "../../lib/tauri";
import { resolveSidecarPort, postSidecar, SidecarNotReadyError } from "../../lib/sidecar";
import type { ContextMenuInfo } from "./types";
import type { FrontMatter } from "../../types";

type MenuItem =
  | { icon: LucideIcon; label: string; danger: boolean; action: () => void }
  | null;

async function readImportError(resp: Response): Promise<string> {
  const raw = await resp.text();
  if (!raw) return `HTTP ${resp.status}`;
  try {
    const data = JSON.parse(raw) as { detail?: unknown };
    if (typeof data.detail === "string") return data.detail;
    if (data.detail) return JSON.stringify(data.detail);
  } catch {
    // Fall through to raw text.
  }
  return raw;
}

export function FolderContextMenu({
  info,
  onNewNote,
  onNewFolder,
  onRenameFolder,
  onDeleteFolder,
  onClose,
  onNotesChanged,
  onNotify,
}: {
  info: ContextMenuInfo;
  onNewNote: (folderPath: string) => void;
  onNewFolder: (folderPath: string) => void;
  onRenameFolder?: (folderPath: string) => void;
  onDeleteFolder: (folderPath: string) => void;
  onClose: () => void;
  onNotesChanged?: () => void;
  onNotify?: (ok: boolean, text: string, timeoutMs?: number) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [toast, setToast] = useState<string | null>(null);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("mousedown", handler);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", handler);
      document.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 2000);
  };

  const parts = info.folderPath ? info.folderPath.split("/").filter(Boolean) : [];
  const folderName = parts.length > 0 ? (parts[parts.length - 1] ?? "folder") : "notes";

  const handleExportZip = async (format: "md" | "html") => {
    onClose();
    try {
      const savePath = await save({
        defaultPath: `${folderName}-${format}.zip`,
        filters: [{ name: "ZIP 压缩包", extensions: ["zip"] }],
      });
      if (!savePath) return;
      await api.exportFolderZip(info.folderPath, format, savePath);
      showToast(`已导出 ${format.toUpperCase()} 压缩包`);
    } catch {
      showToast("导出失败");
    }
  };

  const handleExportDocxZip = async () => {
    onClose();
    try {
      const savePath = await save({
        defaultPath: `${folderName}-docx.zip`,
        filters: [{ name: "ZIP 压缩包", extensions: ["zip"] }],
      });
      if (!savePath) return;
      await api.exportFolderDocxZip(info.folderPath, savePath);
      showToast("已导出 DOCX 压缩包");
    } catch {
      showToast("导出失败");
    }
  };

  const handleExportFolderPdf = async () => {
    onClose();
    try {
      await api.openFolderPrintPreview(info.folderPath);
    } catch {
      showToast("打印失败");
    }
  };

  const handleImportEpub = async () => {
    onClose();
    try {
      const filePath = await openDialog({
        filters: [{ name: "EPUB 电子书", extensions: ["epub"] }],
        multiple: false,
      });
      if (!filePath || typeof filePath !== "string") return;

      onNotify?.(true, "正在解析 EPUB…", 0);
      const port = await resolveSidecarPort();
      const resp = await postSidecar(port, "/import/epub", {
        file_path: filePath,
        target_folder: info.folderPath,
      });
      if (!resp.ok) {
        if (resp.status === 404) throw new Error("AI_NOT_READY");
        throw new Error(await readImportError(resp));
      }

      const { chapters } = await resp.json() as { chapters: { title: string; content: string }[] };
      if (chapters.length === 0) {
        onNotify?.(false, "EPUB 未解析到可导入章节");
        return;
      }
      let saved = 0;
      for (const ch of chapters) {
        onNotify?.(true, `正在保存 EPUB 章节 ${saved + 1}/${chapters.length}…`, 0);
        const fm: FrontMatter = {
          title: ch.title,
          source: filePath,
          source_type: "manual",
          auto_generated: false,
          tags: [],
        };
        try {
          await api.saveNote({
            id: "",
            target_folder: info.folderPath || undefined,
            front_matter: fm,
            body: ch.content,
          });
        } catch (saveError) {
          throw new Error(`保存章节 ${saved + 1}/${chapters.length} 失败：${String(saveError)}`);
        }
        saved++;
      }
      onNotify?.(true, `已导入 ${saved} 个章节`);
      onNotesChanged?.();
    } catch (e) {
      if (
        e instanceof SidecarNotReadyError ||
        (e instanceof Error && e.message === "AI_NOT_READY")
      ) {
        onNotify?.(false, "请先重启 AI 服务（设置 → LLM → 重启）");
      } else if (e instanceof TypeError) {
        onNotify?.(false, "EPUB 导入失败：无法连接 AI 服务");
      } else if (e instanceof Error) {
        onNotify?.(false, `EPUB 导入失败：${e.message}`, 8000);
      } else {
        onNotify?.(false, `EPUB 导入失败：${String(e)}`, 8000);
      }
      console.error(e);
    }
  };

  const menuItems: MenuItem[] = [
    { icon: Plus, label: "新建笔记", danger: false, action: () => { onNewNote(info.folderPath); onClose(); } },
    { icon: FolderPlus, label: "新建文件夹", danger: false, action: () => { onNewFolder(info.folderPath); onClose(); } },
    ...(info.folderPath && onRenameFolder
      ? [{ icon: Pencil, label: "重命名", danger: false, action: () => { onRenameFolder(info.folderPath); onClose(); } } as MenuItem]
      : []),
    null,
    { icon: BookOpen, label: "导入 EPUB", danger: false, action: handleImportEpub },
    null,
    { icon: FileText, label: "批量导出 MD (zip)", danger: false, action: () => handleExportZip("md") },
    { icon: Archive, label: "批量导出 HTML (zip)", danger: false, action: () => handleExportZip("html") },
    { icon: FileType2, label: "批量导出 DOCX (zip)", danger: false, action: handleExportDocxZip },
    { icon: Printer, label: "合并打印 / PDF", danger: false, action: handleExportFolderPdf },
    ...(info.folderPath
      ? [null, { icon: Trash2, label: "删除文件夹", danger: true, action: () => { onDeleteFolder(info.folderPath); onClose(); } }]
      : [] as MenuItem[]),
  ];

  return (
    <>
      <div
        ref={ref}
        className="fixed z-[9999] bg-surface border border-outline-variant/20 rounded-xl shadow-xl py-1 min-w-[200px] overflow-hidden"
        style={{ top: info.y, left: info.x }}
        onContextMenu={(e) => e.preventDefault()}
      >
        {menuItems.map((item, i) =>
          item === null ? (
            <div key={`sep-${i}`} className="my-1 mx-2 border-t border-outline-variant/20" />
          ) : (
            <button
              key={item.label}
              onClick={item.action}
              className={`flex items-center gap-2.5 w-full px-3 py-2 text-left text-[13px] transition-colors ${
                item.danger
                  ? "text-red-500 hover:bg-red-50 dark:hover:bg-red-950/30"
                  : "text-on-surface hover:bg-surface-container"
              }`}
            >
              <item.icon
                size={13}
                className={`flex-shrink-0 ${item.danger ? "text-red-400" : "text-on-surface-variant/60"}`}
              />
              {item.label}
            </button>
          )
        )}
      </div>
      {toast && (
        <div className="fixed bottom-6 left-1/2 -translate-x-1/2 z-[10000] bg-on-surface text-surface text-[12px] px-3 py-1.5 rounded-lg shadow-lg pointer-events-none">
          {toast}
        </div>
      )}
    </>
  );
}
