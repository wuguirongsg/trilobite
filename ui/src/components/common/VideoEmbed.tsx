import { type ReactNode, useEffect, useState } from "react";
import { useT } from "../../i18n";

interface VideoEmbedProps {
  /** 已解析成可播放地址（asset / data / https）的 src；null 时渲染 fallback。 */
  src: string | null;
  caption?: string;
  width?: number;
  height?: number;
  /** 解码或加载失败时的替代内容；不给就显示一行「无法在应用内播放」。 */
  fallback?: ReactNode;
  className?: string;
}

/**
 * 内联视频播放器（REQ-340/341）。
 *
 * 只做「能播就播」：容器/codec 由网页引擎决定，MP4（H.264/AAC）稳定可播，
 * MOV/WebM 多数可播，MKV/AVI/FLV/WMV 等加载失败时走 onError 换成 fallback，
 * 不在这里做转码或容器探测。
 */
export function VideoEmbed({ src, caption, width, height, fallback, className }: VideoEmbedProps) {
  const t = useT();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setFailed(false);
  }, [src]);

  if (!src) return <>{fallback ?? null}</>;

  if (failed) {
    return (
      <>
        {fallback ?? (
          <div className="text-xs text-on-surface-variant">{t("video.unsupported")}</div>
        )}
      </>
    );
  }

  return (
    <div className={`space-y-1 ${className ?? ""}`}>
      <video
        src={src}
        controls
        playsInline
        preload="metadata"
        width={width}
        height={height}
        className="max-w-full rounded-lg bg-black"
        style={{ maxHeight: "70vh" }}
        onError={() => setFailed(true)}
      />
      {caption && <div className="text-xs text-on-surface-variant">{caption}</div>}
    </div>
  );
}
