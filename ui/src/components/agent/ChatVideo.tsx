import { convertFileSrc } from "@tauri-apps/api/core";
import { useEffect, useState } from "react";
import { useT } from "../../i18n";
import { api } from "../../lib/tauri";
import { VideoEmbed } from "../common/VideoEmbed";

/** 已经是可直接播放的地址，不需要走路径解析。 */
const DIRECT_SRC = /^(asset|tauri|data|blob|https?):/i;
/** 生成类视频是后台渲染 MP4 的，文件还没落地时按这个节奏重试探测。 */
const RETRY_MS = 4000;
const MAX_ATTEMPTS = 30;

interface ChatVideoProps {
  src: string;
  caption?: string;
  width?: number;
  height?: number;
}

/**
 * 对话里的视频播放器（REQ-341）。
 *
 * src 多为智能体给出的相对路径（如 `video/演示/video.mp4`）：
 * - 用 resolveAssetPaths 解析成绝对路径并放行 asset 协议；
 * - 文件还没渲染出来时保持占位并按 RETRY_MS 轮询，避免「点了没反应」；
 * - 超过重试上限给出文件名 + 手动重试，不阻塞同条消息的其余内容。
 */
export function ChatVideo({ src, caption, width, height }: ChatVideoProps) {
  const t = useT();
  const [url, setUrl] = useState<string | null>(() => (DIRECT_SRC.test(src) ? src : null));
  const [exhausted, setExhausted] = useState(false);
  const [attemptKey, setAttemptKey] = useState(0);

  useEffect(() => {
    if (DIRECT_SRC.test(src)) {
      setUrl(src);
      setExhausted(false);
      return;
    }
    let cancelled = false;
    let attempt = 0;
    let timer: number | undefined;

    const probe = async () => {
      attempt += 1;
      try {
        const [result] = await api.resolveAssetPaths([{ relative_path: src }]);
        if (cancelled) return;
        const absolute = result?.resolved_path;
        if (absolute) {
          setUrl(convertFileSrc(absolute));
          setExhausted(false);
          return;
        }
      } catch {
        // 解析失败按「文件还没出现」处理，继续轮询
      }
      if (cancelled) return;
      if (attempt >= MAX_ATTEMPTS) {
        setExhausted(true);
        return;
      }
      timer = window.setTimeout(() => void probe(), RETRY_MS);
    };

    setUrl(null);
    setExhausted(false);
    void probe();

    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [src, attemptKey]);

  if (url) {
    return <VideoEmbed src={url} caption={caption} width={width} height={height} />;
  }

  return (
    <div className="my-2 inline-flex items-center gap-2 rounded-lg border border-outline-variant/25 bg-surface-container-low px-3 py-2 text-xs text-on-surface-variant">
      {exhausted ? (
        <>
          <span>{t("video.missing", { name: src })}</span>
          <button
            type="button"
            className="underline text-primary"
            onClick={() => setAttemptKey((key) => key + 1)}
          >
            {t("video.retry")}
          </button>
        </>
      ) : (
        <span>{t("video.rendering")}</span>
      )}
    </div>
  );
}
