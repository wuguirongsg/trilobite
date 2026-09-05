import { createReactBlockSpec } from "@blocknote/react";
import { open } from "@tauri-apps/plugin-dialog";
import { convertFileSrc } from "@tauri-apps/api/core";
import { useEffect, useRef, useState } from "react";
import { api } from "../tauri";

/**
 * VideoBlock — 在笔记中嵌入本地视频。
 *
 * 路径说明：
 * - 保存/序列化时，src 存相对 vault 的路径（如 .inknote/assets/2026/07/xxx-video.mp4）
 * - 加载时，Editor.tsx 通过 hydrateAssetBlocks 将相对路径 resolve 为 asset:// URL
 * - 渲染时直接使用 src（已保证是 asset:// URL），不再二次转换
 *
 * Markdown 序列化:
 *   :::video
 *   {"src":".inknote/assets/2026/07/xxx-video.mp4","width":1024,"height":768}
 *   :::
 */

export const VIDEO_BLOCK_TYPE = "video" as const;

// 支持的视频格式扩展名（与 Rust 端 video_extension() 保持一致）
const VIDEO_EXTENSIONS = ["mp4", "webm", "mov", "mkv", "avi", "m4v"] as const;

export const VideoBlock = createReactBlockSpec(
  {
    type: VIDEO_BLOCK_TYPE,
    propSchema: {
      src: { default: "" },      // asset:// URL（加载后）或相对路径（保存前）
      width: { default: 1024 },
      height: { default: 768 },
      caption: { default: "" },
    },
    content: "none",
  },
  {
    render: ({ block, editor }) => {
      const { src, width, caption } = block.props;
      return (
        <VideoBlockInner
          src={src}
          width={width}
          caption={caption}
          onVideoSaved={(previewUrl, relativePath) => {
            // eslint-disable-next-line @typescript-eslint/no-explicit-any
            (editor as any).updateBlock(block, {
              type: VIDEO_BLOCK_TYPE,
              props: { ...block.props, src: previewUrl },
            });
            // 把 previewUrl → relativePath 的映射存入 assetUrlsRef
            // Editor.tsx 的 prepareAssetBlocksForStorage 会用这个 Map 反查
            // 我们通过自定义 DOM 事件把映射推给 Editor.tsx
            window.dispatchEvent(
              new CustomEvent("inknote:video-asset-registered", {
                detail: { previewUrl, relativePath },
              })
            );
          }}
        />
      );
    },
  },
)();

// ─────────────────────────────────────────────────────────────
// 内部渲染组件（带文件选择 + 上传状态）
// ─────────────────────────────────────────────────────────────

type UploadState =
  | { status: "idle" }
  | { status: "uploading" }
  | { status: "error"; message: string };

interface VideoBlockInnerProps {
  src: string;
  width: number;
  caption: string;
  onVideoSaved: (previewUrl: string, relativePath: string) => void;
}

function VideoBlockInner({ src, width, caption, onVideoSaved }: VideoBlockInnerProps) {
  const [uploadState, setUploadState] = useState<UploadState>({ status: "idle" });
  // 自我恢复：如果 hydration 时 resolve 失败，组件自己尝试 resolve
  const [resolvedSrc, setResolvedSrc] = useState(src);
  const [resolveError, setResolveError] = useState<string | null>(null);
  const resolvedRef = useRef(false);

  useEffect(() => {
    // 只有相对路径才需要 resolve；asset:// / http:// / 空值直接放行
    if (!src || src.startsWith("asset://") || src.startsWith("http://") || src.startsWith("https://")) {
      setResolvedSrc(src);
      setResolveError(null);
      resolvedRef.current = true;
      return;
    }

    let cancelled = false;
    (async () => {
      try {
        const absolutePath = await api.resolveAssetPath(src);
        if (cancelled) return;
        const previewUrl = convertFileSrc(absolutePath);
        setResolvedSrc(previewUrl);
        setResolveError(null);
        resolvedRef.current = true;
        // 把映射回传给 Editor，方便下次保存时 prepareAssetBlocksForStorage 反查
        window.dispatchEvent(
          new CustomEvent("inknote:video-asset-registered", {
            detail: { previewUrl, relativePath: src },
          })
        );
      } catch (err) {
        if (cancelled) return;
        const msg = err instanceof Error ? err.message : String(err);
        setResolveError(msg);
        // 保持 resolvedSrc = src，让下方渲染占位 UI
      }
    })();

    return () => { cancelled = true; };
  }, [src]);

  const handlePickVideo = async () => {
    if (uploadState.status === "uploading") return;
    try {
      const selected = await open({
        multiple: false,
        filters: [
          {
            name: "视频文件",
            extensions: [...VIDEO_EXTENSIONS],
          },
        ],
      });
      if (!selected || typeof selected !== "string") return;

      setUploadState({ status: "uploading" });
      const saved = await api.saveVideo(selected);
      const previewUrl = convertFileSrc(saved.absolute_path);
      setUploadState({ status: "idle" });
      onVideoSaved(previewUrl, saved.markdown_path);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setUploadState({ status: "error", message });
    }
  };

  // ── 空状态：显示文件选择按钮 ──
  if (!resolvedSrc) {
    return (
      <div contentEditable={false} className="video-block-empty my-4">
        {uploadState.status === "uploading" ? (
          <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed border-on-surface-variant/20 bg-surface/50 p-8">
            <div className="h-8 w-8 animate-spin rounded-full border-2 border-primary border-t-transparent" />
            <p className="text-sm text-on-surface-variant/60">正在拷贝视频到笔记库…</p>
          </div>
        ) : (
          <button
            type="button"
            onClick={handlePickVideo}
            className="group flex w-full flex-col items-center gap-3 rounded-lg border border-dashed border-on-surface-variant/20 bg-surface/50 p-8 transition-colors hover:border-primary/40 hover:bg-primary/5"
          >
            <span className="text-4xl transition-transform group-hover:scale-110">🎬</span>
            <span className="text-sm font-medium text-on-surface-variant/70 group-hover:text-primary">
              点击选择视频文件
            </span>
            <span className="text-xs text-on-surface-variant/40">
              支持 MP4 / WebM / MOV / MKV / AVI / M4V，最大 500 MB
            </span>
            {uploadState.status === "error" && (
              <span className="mt-1 text-xs text-red-500">{uploadState.message}</span>
            )}
          </button>
        )}
      </div>
    );
  }

  // ── resolve 失败：显示占位 + 刷新按钮 ──
  if (resolveError) {
    return (
      <div contentEditable={false} className="video-block-empty my-4">
        <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed border-amber-500/30 bg-amber-50/50 p-6">
          <span className="text-2xl">⏳</span>
          <p className="text-sm text-amber-700/80">视频文件尚未就绪</p>
          <p className="text-xs text-amber-600/60">{resolveError}</p>
          <button
            type="button"
            onClick={() => {
              setResolveError(null);
              setResolvedSrc(src);
              resolvedRef.current = false;
              // 触发 useEffect 重新 resolve
            }}
            className="mt-1 rounded-md bg-amber-600/10 px-3 py-1 text-xs text-amber-700 transition-colors hover:bg-amber-600/20"
          >
            重试
          </button>
        </div>
      </div>
    );
  }

  // ── 已有视频：正常渲染播放器 ──
  return (
    <div contentEditable={false} className="video-block my-4">
      <div className="relative">
        <video
          controls
          preload="metadata"
          className="w-full rounded-lg shadow-lg"
          style={{ maxWidth: width ? `${width}px` : "100%" }}
          src={resolvedSrc}
        >
          <p className="text-sm text-on-surface-variant/60">
            您的浏览器不支持视频播放。{" "}
            <a href={resolvedSrc} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">
              直接下载
            </a>
          </p>
        </video>
        {/* 替换按钮：放在视频右上角，不遮挡播放器控制条 */}
        <button
          type="button"
          onClick={handlePickVideo}
          className="absolute right-2 top-2 rounded-md bg-black/50 px-2 py-1 text-xs text-white opacity-0 transition-opacity hover:bg-black/70 hover:opacity-100 focus:opacity-100"
          style={{ pointerEvents: "auto" }}
          title="替换视频"
          onMouseEnter={(e) => { (e.target as HTMLElement).style.opacity = "1"; }}
          onMouseLeave={(e) => { (e.target as HTMLElement).style.opacity = "0"; }}
        >
          {uploadState.status === "uploading" ? "拷贝中…" : "替换"}
        </button>
      </div>
      {uploadState.status === "error" && (
        <p className="mt-1 text-xs text-red-500">{uploadState.message}</p>
      )}
      {caption && (
        <p className="mt-2 text-center text-sm text-on-surface-variant/60 italic">{caption}</p>
      )}
    </div>
  );
}

/**
 * 将 VideoBlock 序列化为 Markdown。
 * 使用 :::video 围栏格式，便于 agentMarkdownToBlocks 识别。
 */
export function videoBlockToMarkdown(props: {
  src: string;
  width: number;
  height: number;
  caption?: string;
}): string {
  const { src, width, height, caption } = props;
  const json = JSON.stringify({ src, width, height, caption });
  return `:::video\n${json}\n:::`;
}

/**
 * 从 :::video 围栏内容解析 VideoBlock props。
 */
export function parseVideoBlockMarkdown(content: string): {
  src: string;
  width: number;
  height: number;
  caption?: string;
} | null {
  try {
    const data = JSON.parse(content.trim());
    if (!data.src || typeof data.src !== "string") return null;
    return {
      src: data.src,
      width: Number(data.width) || 1024,
      height: Number(data.height) || 768,
      caption: data.caption || "",
    };
  } catch {
    return null;
  }
}
