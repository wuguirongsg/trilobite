import { createReactBlockSpec } from "@blocknote/react";
import { open as openFileDialog } from "@tauri-apps/plugin-dialog";
import { convertFileSrc } from "@tauri-apps/api/core";
import { useEffect, useState } from "react";
import { api } from "../tauri";

export const AUDIO_BLOCK_TYPE = "audio" as const;

export const AudioBlock = createReactBlockSpec(
  {
    type: AUDIO_BLOCK_TYPE,
    propSchema: {
      url: { default: "" },
      name: { default: "" },
      caption: { default: "" },
    },
    content: "none",
  },
  {
    render: ({ block, editor }) => {
      const { url, name, caption } = block.props;
      return (
        <AudioBlockInner
          url={url}
          name={name}
          caption={caption}
          onAudioSaved={(previewUrl, relativePath, fileName) => {
            // eslint-disable-next-line @typescript-eslint/no-explicit-any
            (editor as any).updateBlock(block, {
              type: AUDIO_BLOCK_TYPE,
              props: {
                ...block.props,
                url: previewUrl,
                name: fileName,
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

interface AudioBlockInnerProps {
  url: string;
  name: string;
  caption: string;
  onAudioSaved: (previewUrl: string, relativePath: string, fileName: string) => void;
}

function AudioBlockInner({ url, name, caption, onAudioSaved }: AudioBlockInnerProps) {
  const [uploadState, setUploadState] = useState<UploadState>({ status: "idle" });
  const [resolvedUrl, setResolvedUrl] = useState(url);
  const [relativePath, setRelativePath] = useState(url);
  const [opening, setOpening] = useState(false);

  useEffect(() => {
    if (!url) {
      setResolvedUrl("");
      setRelativePath("");
      return;
    }
    if (url.startsWith("asset://") || url.startsWith("http://") || url.startsWith("https://")) {
      setResolvedUrl(url);
      setRelativePath(url);
      return;
    }

    let cancelled = false;
    (async () => {
      try {
        const abs = await api.resolveAssetPath(url);
        if (cancelled) return;
        const preview = convertFileSrc(abs);
        setResolvedUrl(preview);
        setRelativePath(url);
      } catch {
        if (cancelled) return;
        setResolvedUrl(url);
        setRelativePath(url);
      }
    })();
    return () => { cancelled = true; };
  }, [url]);

  const handlePickAudio = async () => {
    if (uploadState.status === "uploading") return;
    try {
      const selected = await openFileDialog({
        multiple: false,
        filters: [
          {
            name: "音频文件",
            extensions: ["mp3", "wav", "m4a", "flac", "ogg", "aac"],
          },
        ],
      });
      if (!selected || typeof selected !== "string") return;

      setUploadState({ status: "uploading" });
      const bytes = await api.readReferenceFileBytes(selected);
      const filename = selected.split(/[\/\\]/).pop() || "audio.mp3";
      const saved = await api.saveAsset(
        bytes,
        "audio/mpeg",
        filename,
      );
      const preview = convertFileSrc(saved.absolute_path);
      setUploadState({ status: "idle" });
      onAudioSaved(preview, saved.markdown_path, filename);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setUploadState({ status: "error", message });
    }
  };

  const handleOpenAudio = async (e?: React.MouseEvent) => {
    if (e) e.stopPropagation();
    if (!url && !relativePath) return;
    setOpening(true);
    try {
      await api.openVaultResource(relativePath || url);
    } catch (err) {
      console.error("Failed to open audio:", err);
    } finally {
      setOpening(false);
    }
  };

  // ── 空状态 ──
  if (!url) {
    return (
      <div contentEditable={false} className="audio-block-empty my-3 select-none">
        {uploadState.status === "uploading" ? (
          <div className="flex flex-col items-center gap-2.5 rounded-2xl border border-dashed border-violet-500/30 bg-violet-500/5 p-7 text-center shadow-inner">
            <div className="h-7 w-7 animate-spin rounded-full border-2 border-violet-500 border-t-transparent" />
            <p className="text-xs font-medium text-violet-600 dark:text-violet-400">正在保存音频到 Vault 资源库…</p>
          </div>
        ) : (
          <button
            type="button"
            onClick={handlePickAudio}
            className="group flex w-full flex-col items-center gap-2.5 rounded-2xl border-2 border-dashed border-on-surface-variant/20 bg-surface-variant/10 p-7 text-center transition-all duration-200 hover:border-violet-500/50 hover:bg-violet-500/5 hover:shadow-md"
          >
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-surface/80 text-2xl shadow-sm border border-on-surface-variant/10 transition-transform group-hover:scale-110">
              🎧
            </div>
            <div className="flex flex-col items-center gap-0.5">
              <span className="text-xs font-bold tracking-wide text-on-surface group-hover:text-violet-600 dark:group-hover:text-violet-400 transition-colors">
                点击附加音频文件
              </span>
              <span className="text-[11px] text-on-surface-variant/60">
                支持 MP3 / WAV / M4A / FLAC / OGG (最大 50 MB)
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

  // ── 已有音频：内联播放器 + 外部打开按钮 ──
  return (
    <div contentEditable={false} className="audio-block my-3 select-none">
      <div className="rounded-2xl border border-on-surface-variant/20 bg-gradient-to-r from-violet-500/10 via-surface/80 to-surface-variant/20 p-4 shadow-sm backdrop-blur-md transition-all duration-200 hover:border-violet-500/40 hover:shadow-md">
        <div className="flex items-center justify-between gap-3 mb-3">
          <div className="flex items-center gap-3 min-w-0">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-violet-500/20 to-purple-600/30 border border-violet-500/30 text-violet-600 dark:text-violet-400 text-xl font-bold shadow-inner">
              🎵
            </div>
            <div className="min-w-0">
              <span className="truncate text-sm font-semibold text-on-surface tracking-tight block">
                {name || "音频文件"}
              </span>
              <span className="text-[11px] text-violet-600/80 dark:text-violet-400/80 font-medium">
                音频附件
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={handleOpenAudio}
              disabled={opening}
              className="flex items-center gap-1.5 rounded-xl bg-violet-600/10 px-3 py-1.5 text-xs font-semibold text-violet-700 dark:bg-violet-500/20 dark:text-violet-300 transition-all hover:bg-violet-600/20 active:scale-95 disabled:opacity-50"
              title="使用系统默认播放器 (QuickTime 等) 打开"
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
              onClick={(e) => { e.stopPropagation(); handlePickAudio(); }}
              className="rounded-xl border border-on-surface-variant/15 bg-surface/80 p-2 text-xs text-on-surface-variant/70 transition-all hover:bg-on-surface-variant/10 hover:text-on-surface active:scale-95"
              title="替换音频"
            >
              <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
              </svg>
            </button>
          </div>
        </div>

        <audio
          controls
          className="w-full h-9 rounded-xl"
          src={resolvedUrl}
        >
          您的浏览器不支持音频播放。
        </audio>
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
