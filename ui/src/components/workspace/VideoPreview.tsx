import { convertFileSrc } from "@tauri-apps/api/core";
import { useState } from "react";
import { useT } from "../../i18n";
import { api } from "../../lib/tauri";
import { useFileStore } from "../../stores/fileStore";
import { VideoEmbed } from "../common/VideoEmbed";

/**
 * 工作区视频文件预览（REQ-340）。
 *
 * 直接走 asset 协议（支持 Range 分段，拖动进度条不会整文件读进内存）；
 * 网页引擎解不了的容器由 VideoEmbed 的 onError 换成外部打开卡片。
 */
export function VideoPreview() {
  const t = useT();
  const current = useFileStore((s) => s.current);
  const [openError, setOpenError] = useState<string | null>(null);
  if (!current?.absolutePath) return null;

  const fallback = (
    <div className="max-w-md w-full rounded-xl border border-outline-variant/20 bg-surface-container-low p-6 space-y-3">
      <div className="text-base font-medium text-on-surface">{current.name}</div>
      <div className="text-sm text-on-surface-variant">{t("video.unsupported")}</div>
      {current.size != null && (
        <div className="text-sm text-on-surface-variant">{current.size} bytes</div>
      )}
      <button
        type="button"
        className="px-3 py-2 rounded-lg bg-primary text-on-primary text-sm"
        onClick={async () => {
          setOpenError(null);
          try {
            await api.openVaultResource(current.absolutePath || current.relativePath);
          } catch (e) {
            setOpenError(String(e));
          }
        }}
      >
        {t("workspace_fs.open_external")}
      </button>
      {openError && (
        <div className="text-sm text-error">
          {t("workspace_fs.open_external_failed", { error: openError })}
        </div>
      )}
    </div>
  );

  return (
    <div className="h-full w-full flex items-center justify-center bg-surface overflow-auto p-6">
      <VideoEmbed
        src={convertFileSrc(current.absolutePath)}
        caption={current.name}
        fallback={fallback}
        className="max-w-full"
      />
    </div>
  );
}
