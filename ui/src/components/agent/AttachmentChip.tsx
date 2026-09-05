import { convertFileSrc } from "@tauri-apps/api/core";
import { File, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../../lib/tauri";
import type { Attachment } from "./types";

export function isImageAttachment(attachment: Attachment): boolean {
  return attachment.mimeType.startsWith("image/");
}

function isVaultScopedPath(path: string): boolean {
  return path.includes("/.inknote/");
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
    <img
      src={src}
      alt={attachment.name}
      className="h-16 w-auto max-w-[120px] rounded-md border border-outline-variant/20 object-cover bg-surface-container"
    />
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
      <File size={11} />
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
