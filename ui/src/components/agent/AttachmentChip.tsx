import { convertFileSrc } from "@tauri-apps/api/core";
import { File, Film, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../../lib/tauri";
import { useT } from "../../i18n";
import { ImageLightbox } from "../common/ImageLightbox";
import type { Attachment } from "./types";

export function isImageAttachment(attachment: Attachment): boolean {
  return attachment.mimeType.startsWith("image/");
}

// 视频扩展名兜底：mime 未知时前端会拿到 octet-stream，
// 这时仍要按视频图标展示，而不是显示成普通文件。
const VIDEO_EXTS = new Set([
  "mp4", "m4v", "mov", "webm", "mkv", "avi", "flv", "wmv", "mpg", "mpeg", "3gp",
]);

export function isVideoAttachment(attachment: Attachment): boolean {
  if (attachment.mimeType.startsWith("video/")) return true;
  const ext = attachment.path.split(".").pop()?.toLowerCase() ?? "";
  return VIDEO_EXTS.has(ext);
}

// 数据根项目路径：新前缀 `.trilobite/`，兼容旧笔记里的 `.inknote/`。
function isVaultScopedPath(path: string): boolean {
  return path.includes("/.trilobite/") || path.includes("/.inknote/");
}

interface AttachmentChipProps {
  attachment: Attachment;
  onRemove?: () => void;
  removable?: boolean;
  disabled?: boolean;
  maxNameWidth?: string;
}

function ImagePreview({ attachment }: { attachment: Attachment }) {
  const [src, setSrc] = useState<string | null>(() =>
    isVaultScopedPath(attachment.path) ? convertFileSrc(attachment.path) : null,
  );
  const [previewOpen, setPreviewOpen] = useState(false);
  const t = useT();

  useEffect(() => {
    let cancelled = false;

    async function loadPreview() {
      if (isVaultScopedPath(attachment.path)) {
        setSrc(convertFileSrc(attachment.path));
        return;
      }
      try {
        const dataUrl = await api.readImageDataUrl(attachment.path);
        if (!cancelled) setSrc(dataUrl);
      } catch {
        if (!cancelled) setSrc(null);
      }
    }

    void loadPreview();
    return () => {
      cancelled = true;
    };
  }, [attachment.path]);

  if (!src) {
    return (
      <div className="flex items-center gap-1 px-2 py-0.5 rounded-full bg-surface-container text-on-surface-variant text-xs border border-outline-variant/20">
        <File size={11} />
        <span className="max-w-[140px] truncate">{attachment.name}</span>
      </div>
    );
  }

  return (
    <>
      <button
        type="button"
        onClick={() => setPreviewOpen(true)}
        className="block cursor-zoom-in rounded-md focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/60"
        title={t("agent.attach_chip.view_large")}
        aria-label={t("agent.attach_chip.view_large_aria", { name: attachment.name })}
      >
        <img
          src={src}
          alt={attachment.name}
          className="h-16 w-auto max-w-[120px] rounded-md border border-outline-variant/20 object-cover bg-surface-container transition-opacity hover:opacity-90"
        />
      </button>
      {previewOpen && (
        <ImageLightbox
          src={src}
          alt={attachment.name}
          title={attachment.name}
          onClose={() => setPreviewOpen(false)}
        />
      )}
    </>
  );
}

export function AttachmentChip({
  attachment,
  onRemove,
  removable = false,
  disabled = false,
  maxNameWidth = "140px",
}: AttachmentChipProps) {
  if (isImageAttachment(attachment)) {
    return (
      <div className="relative group">
        <ImagePreview attachment={attachment} />
        {removable && onRemove && (
          <button
            type="button"
            onClick={onRemove}
            disabled={disabled}
            className="absolute -top-1.5 -right-1.5 p-0.5 rounded-full bg-surface-container border border-outline-variant/30 text-on-surface-variant/70 hover:text-on-surface disabled:opacity-30"
          >
            <X size={10} />
          </button>
        )}
      </div>
    );
  }

  return (
    <div className="flex items-center gap-1 px-2 py-0.5 rounded-full bg-surface-container text-on-surface-variant text-xs border border-outline-variant/20">
      {isVideoAttachment(attachment) ? <Film size={11} /> : <File size={11} />}
      <span className="truncate" style={{ maxWidth: maxNameWidth }}>
        {attachment.name}
      </span>
      {removable && onRemove && (
        <button
          type="button"
          onClick={onRemove}
          disabled={disabled}
          className="text-on-surface-variant/50 hover:text-on-surface disabled:opacity-30"
        >
          <X size={10} />
        </button>
      )}
    </div>
  );
}
