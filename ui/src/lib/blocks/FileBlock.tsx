import { createReactBlockSpec } from "@blocknote/react";
import { open as openFileDialog } from "@tauri-apps/plugin-dialog";
import { convertFileSrc } from "@tauri-apps/api/core";
import { useEffect, useState } from "react";
import { api } from "../tauri";

export const FILE_BLOCK_TYPE = "file" as const;

export const FileBlock = createReactBlockSpec(
  {
    type: FILE_BLOCK_TYPE,
    propSchema: {
      url: { default: "" },
      name: { default: "" },
      size: { default: 0 },
      caption: { default: "" },
    },
    content: "none",
  },
  {
    render: ({ block, editor }) => {
      const { url, name, size, caption } = block.props;
      return (
        <FileBlockInner
          url={url}
          name={name}
          size={Number(size) || 0}
          caption={caption}
          onFileSaved={(previewUrl, relativePath, fileName, fileSize) => {
            // eslint-disable-next-line @typescript-eslint/no-explicit-any
            (editor as any).updateBlock(block, {
              type: FILE_BLOCK_TYPE,
              props: {
                ...block.props,
                url: previewUrl,
                name: fileName,
                size: fileSize,
              },
            });
            window.dispatchEvent(
              new CustomEvent("inknote:asset-registered", {
                detail: { previewUrl, relativePath },
              })
            );
          }}
        />
      );
    },
  },
)();

type UploadState =
  | { status: "idle" }
  | { status: "uploading" }
  | { status: "error"; message: string };

interface FileBlockInnerProps {
  url: string;
  name: string;
  size: number;
  caption: string;
  onFileSaved: (previewUrl: string, relativePath: string, fileName: string, fileSize: number) => void;
}

function formatFileSize(bytes: number): string {
  if (!bytes) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

interface FileCategoryStyle {
  icon: string;
  bgGradient: string;
  badgeBg: string;
  textColor: string;
  label: string;
}

function getFileCategory(filename: string): FileCategoryStyle {
  const ext = filename.split(".").pop()?.toLowerCase() || "";
  if (["pdf"].includes(ext)) {
    return {
      icon: "📕",
      bgGradient: "from-rose-500/15 via-red-500/10 to-rose-600/20 border-rose-500/30",
      badgeBg: "bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/20",
      textColor: "text-rose-600 dark:text-rose-400",
      label: "PDF",
    };
  }
  if (["doc", "docx"].includes(ext)) {
    return {
      icon: "📘",
      bgGradient: "from-blue-500/15 via-indigo-500/10 to-blue-600/20 border-blue-500/30",
      badgeBg: "bg-blue-500/15 text-blue-700 dark:text-blue-300 border-blue-500/20",
      textColor: "text-blue-600 dark:text-blue-400",
      label: "DOCX",
    };
  }
  if (["xls", "xlsx", "csv"].includes(ext)) {
    return {
      icon: "📗",
      bgGradient: "from-emerald-500/15 via-teal-500/10 to-emerald-600/20 border-emerald-500/30",
      badgeBg: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/20",
      textColor: "text-emerald-600 dark:text-emerald-400",
      label: ext.toUpperCase(),
    };
  }
  if (["ppt", "pptx"].includes(ext)) {
    return {
      icon: "📙",
      bgGradient: "from-amber-500/15 via-orange-500/10 to-amber-600/20 border-amber-500/30",
      badgeBg: "bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/20",
      textColor: "text-amber-600 dark:text-amber-400",
      label: "PPT",
    };
  }
  if (["zip", "rar", "7z", "tar", "gz"].includes(ext)) {
    return {
      icon: "📦",
      bgGradient: "from-purple-500/15 via-violet-500/10 to-purple-600/20 border-purple-500/30",
      badgeBg: "bg-purple-500/15 text-purple-700 dark:text-purple-300 border-purple-500/20",
      textColor: "text-purple-600 dark:text-purple-400",
      label: "ZIP",
    };
  }
  if (["mp3", "wav", "m4a", "flac", "ogg", "aac"].includes(ext)) {
    return {
      icon: "🎧",
      bgGradient: "from-violet-500/15 via-purple-500/10 to-indigo-600/20 border-violet-500/30",
      badgeBg: "bg-violet-500/15 text-violet-700 dark:text-violet-300 border-violet-500/20",
      textColor: "text-violet-600 dark:text-violet-400",
      label: "AUDIO",
    };
  }
  if (["mp4", "mov", "webm", "mkv", "avi"].includes(ext)) {
    return {
      icon: "🎬",
      bgGradient: "from-pink-500/15 via-rose-500/10 to-pink-600/20 border-pink-500/30",
      badgeBg: "bg-pink-500/15 text-pink-700 dark:text-pink-300 border-pink-500/20",
      textColor: "text-pink-600 dark:text-pink-400",
      label: "VIDEO",
    };
  }
  if (["js", "ts", "py", "rs", "json", "html", "css", "md", "txt", "cpp", "c", "h"].includes(ext)) {
    return {
      icon: "💻",
      bgGradient: "from-cyan-500/15 via-sky-500/10 to-cyan-600/20 border-cyan-500/30",
      badgeBg: "bg-cyan-500/15 text-cyan-700 dark:text-cyan-300 border-cyan-500/20",
      textColor: "text-cyan-600 dark:text-cyan-400",
      label: ext.toUpperCase(),
    };
  }
  return {
    icon: "📄",
    bgGradient: "from-gray-500/15 via-slate-500/10 to-gray-600/20 border-gray-500/30",
    badgeBg: "bg-gray-500/15 text-gray-700 dark:text-gray-300 border-gray-500/20",
    textColor: "text-gray-600 dark:text-gray-400",
    label: ext.toUpperCase() || "FILE",
  };
}

function FileBlockInner({ url, name, size, caption, onFileSaved }: FileBlockInnerProps) {
  const [uploadState, setUploadState] = useState<UploadState>({ status: "idle" });
  const [relativePath, setRelativePath] = useState(url);
  const [opening, setOpening] = useState(false);

  useEffect(() => {
    if (!url) {
      setRelativePath("");
      return;
    }
    if (url.startsWith("asset://") || url.startsWith("http://") || url.startsWith("https://")) {
      setRelativePath(url);
      return;
    }

    let cancelled = false;
    (async () => {
      try {
        await api.resolveAssetPath(url);
        if (cancelled) return;
        setRelativePath(url);
      } catch {
        if (cancelled) return;
        setRelativePath(url);
      }
    })();
    return () => { cancelled = true; };
  }, [url]);

  const handlePickFile = async () => {
    if (uploadState.status === "uploading") return;
    try {
      const selected = await openFileDialog({ multiple: false });
      if (!selected || typeof selected !== "string") return;

      setUploadState({ status: "uploading" });
      const bytes = await api.readReferenceFileBytes(selected);
      const filename = selected.split(/[\/\\]/).pop() || "attachment";
      const saved = await api.saveAsset(
        bytes,
        "application/octet-stream",
        filename,
      );
      const preview = convertFileSrc(saved.absolute_path);
      setUploadState({ status: "idle" });
      onFileSaved(preview, saved.markdown_path, filename, bytes.length);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setUploadState({ status: "error", message });
    }
  };

  const handleOpenFile = async (e?: React.MouseEvent) => {
    if (e) e.stopPropagation();
    if (!url && !relativePath) return;
    setOpening(true);
    try {
      await api.openVaultResource(relativePath || url);
    } catch (err) {
      console.error("Failed to open file:", err);
    } finally {
      setOpening(false);
    }
  };

  // ── 空状态：显示选择附件按钮 ──
  if (!url) {
    return (
      <div contentEditable={false} className="file-block-empty my-3 select-none">
        {uploadState.status === "uploading" ? (
          <div className="flex flex-col items-center gap-2.5 rounded-2xl border border-dashed border-primary/30 bg-primary/5 p-7 text-center shadow-inner">
            <div className="h-7 w-7 animate-spin rounded-full border-2 border-primary border-t-transparent" />
            <p className="text-xs font-medium text-primary">正在保存附加文件到 Vault 资源库…</p>
          </div>
        ) : (
          <button
            type="button"
            onClick={handlePickFile}
            className="group flex w-full flex-col items-center gap-2.5 rounded-2xl border-2 border-dashed border-on-surface-variant/20 bg-surface-variant/10 p-7 text-center transition-all duration-200 hover:border-primary/50 hover:bg-primary/5 hover:shadow-md"
          >
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-surface/80 text-2xl shadow-sm border border-on-surface-variant/10 transition-transform group-hover:scale-110">
              📎
            </div>
            <div className="flex flex-col items-center gap-0.5">
              <span className="text-xs font-bold tracking-wide text-on-surface group-hover:text-primary transition-colors">
                点击附加文件到此笔记
              </span>
              <span className="text-[11px] text-on-surface-variant/60">
                支持 PDF、Office 文档、压缩包、代码、音视频等 (最大 50 MB)
              </span>
            </div>
            {uploadState.status === "error" && (
              <span className="mt-1 rounded-md bg-red-500/10 px-2 py-0.5 text-xs text-red-500">{uploadState.message}</span>
            )}
          </button>
        )}
      </div>
    );
  }

  // ── 已有文件：精致的附件大卡片，双重打开（点击整卡 / 专用打开按钮） ──
  const category = getFileCategory(name || url);

  return (
    <div contentEditable={false} className="file-block my-3 select-none">
      <div
        onClick={handleOpenFile}
        className="group relative flex items-center justify-between gap-4 rounded-2xl border border-on-surface-variant/20 bg-gradient-to-r from-surface-variant/30 via-surface/80 to-surface-variant/20 p-4 shadow-sm backdrop-blur-md transition-all duration-200 hover:border-primary/50 hover:bg-primary/5 hover:shadow-md cursor-pointer"
      >
        {/* 左侧大图标 & 档案标识 */}
        <div className="flex items-center gap-3.5 min-w-0 flex-1">
          <div className={`relative flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br ${category.bgGradient} border text-2xl shadow-inner transition-transform group-hover:scale-105`}>
            {category.icon}
          </div>

          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <span className="truncate text-sm font-semibold text-on-surface group-hover:text-primary transition-colors tracking-tight">
                {name || "附加文件"}
              </span>
              <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-bold tracking-wider ${category.badgeBg}`}>
                {category.label}
              </span>
            </div>

            <div className="mt-1 flex items-center gap-2 text-xs text-on-surface-variant/60">
              {size > 0 && <span>{formatFileSize(size)}</span>}
              {size > 0 && <span className="text-on-surface-variant/30">•</span>}
              <span className="inline-flex items-center gap-1 text-[11px] text-primary/80 font-medium">
                <svg className="h-3 w-3" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
                </svg>
                已归档于 Vault
              </span>
            </div>
          </div>
        </div>

        {/* 右侧操作按钮组 */}
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={handleOpenFile}
            disabled={opening}
            className="flex items-center gap-1.5 rounded-xl bg-primary px-3.5 py-1.5 text-xs font-semibold text-on-primary shadow-sm transition-all duration-150 hover:bg-primary/90 hover:shadow active:scale-95 disabled:opacity-50"
            title="使用系统默认应用打开 (如 预览 / MS Word / Acrobat / Finder)"
          >
            {opening ? (
              <span>打开中…</span>
            ) : (
              <>
                <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                </svg>
                <span>外部打开</span>
              </>
            )}
          </button>

          <button
            type="button"
            onClick={(e) => { e.stopPropagation(); handlePickFile(); }}
            className="rounded-xl border border-on-surface-variant/15 bg-surface/80 p-2 text-xs text-on-surface-variant/70 transition-all hover:bg-on-surface-variant/10 hover:text-on-surface hover:border-on-surface-variant/30 active:scale-95"
            title="替换附件"
          >
            <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
            </svg>
          </button>
        </div>
      </div>

      {uploadState.status === "error" && (
        <p className="mt-1 text-xs text-red-500">{uploadState.message}</p>
      )}
      {caption && (
        <p className="mt-1.5 text-center text-xs text-on-surface-variant/60 italic">{caption}</p>
      )}
    </div>
  );
}
