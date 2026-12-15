import { convertFileSrc } from "@tauri-apps/api/core";
import { type MouseEvent, useEffect, useMemo, useState } from "react";
// KaTeX 样式（含字体资源，Vite 会按相对 base 产出，兼容自定义协议 nonce 前缀）
import "katex/dist/katex.min.css";
import { api } from "../../lib/tauri";
import { ImageLightbox } from "../common/ImageLightbox";
import { AnimatedEllipsis } from "./AnimatedEllipsis";
import { ChatD2 } from "./ChatD2";
import { ChatMermaid } from "./ChatMermaid";
import { ChatVideo } from "./ChatVideo";
import { splitChatMarkdown } from "./chatMarkdown";
import { useSmoothText } from "./useSmoothText";
import { parseChatMarkdown } from "./highlightChatCode";
import {
  applyResolvedImageSrcs,
  collectLocalImageSrcs,
  isRemoteImageSrc,
  normalizeChatImageSrc,
} from "./markdownImages";

const resolvedSrcCache = new Map<string, string>();

async function resolveLocalImageUrls(srcs: string[]): Promise<Map<string, string>> {
  const unique = [...new Set(srcs)];
  const missing = unique.filter((src) => !resolvedSrcCache.has(src));
  if (missing.length > 0) {
    const results = await api.resolveAssetPaths(
      missing.map((src) => {
        const normalized = normalizeChatImageSrc(src);
        return {
          relative_path: isRemoteImageSrc(normalized) ? src : normalized,
        };
      }),
    );
    for (let i = 0; i < missing.length; i++) {
      const absolute = results[i]?.resolved_path;
      if (absolute) {
        resolvedSrcCache.set(missing[i], convertFileSrc(absolute));
      }
    }
  }
  const resolved = new Map<string, string>();
  for (const src of unique) {
    const url = resolvedSrcCache.get(src);
    if (url) resolved.set(src, url);
  }
  return resolved;
}

function parseMarkdown(markdown: string): string {
  if (!markdown) return "";
  try {
    return parseChatMarkdown(markdown);
  } catch {
    return markdown;
  }
}

function MarkdownHtml({ markdown, inheritTypography = false }: { markdown: string; inheritTypography?: boolean }) {
  const rawHtml = useMemo(() => parseMarkdown(markdown), [markdown]);
  const [resolved, setResolved] = useState<{ markdown: string; html: string } | null>(null);
  const [preview, setPreview] = useState<{ src: string; alt: string } | null>(null);

  useEffect(() => {
    let cancelled = false;
    if (!markdown) {
      return;
    }

    const localSrcs = collectLocalImageSrcs(rawHtml);
    if (localSrcs.length === 0) {
      return;
    }

    void resolveLocalImageUrls(localSrcs)
      .then((resolvedSrcs) => {
        if (!cancelled) {
          setResolved({
            markdown,
            html: applyResolvedImageSrcs(rawHtml, resolvedSrcs),
          });
        }
      })
      .catch(() => undefined);

    return () => {
      cancelled = true;
    };
  }, [markdown, rawHtml]);

  const html = resolved?.markdown === markdown ? resolved.html : rawHtml;
  // 正文图片点击放大：用事件委托，避免在 dangerouslySetInnerHTML 里挂 React 事件
  const handleClickCapture = (event: MouseEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement | null;
    if (!target || target.tagName !== "IMG") return;
    const img = target as HTMLImageElement;
    if (!img.src) return;
    event.preventDefault();
    setPreview({ src: img.src, alt: img.alt || "" });
  };
  if (!html) return null;
  return (
    <>
      <div
        className={`history-rendered agent-md text-sm${inheritTypography ? " a2ui-md" : ""}`}
        onClickCapture={handleClickCapture}
        dangerouslySetInnerHTML={{ __html: html }}
      />
      {preview && (
        <ImageLightbox src={preview.src} alt={preview.alt} onClose={() => setPreview(null)} />
      )}
    </>
  );
}

export function MarkdownContent({ content, streaming, inheritTypography = false }: { content: string; streaming?: boolean; inheritTypography?: boolean }) {
  // 含图表围栏时不逐字揭示：图块是独立组件，按帧重渲染会反复触发图表解析与重排，
  // 成本远大于收益（而且图本来要等围栏闭合才渲染）。
  const hasDiagram = content.includes("```mermaid") || content.includes("```d2");
  // 视频块同理：逐字揭示会让 <video> 元素反复重建（每次挂载都重新拉取元数据）。
  const hasVideo = content.includes(":::video");
  const smoothStreaming = Boolean(streaming) && !hasDiagram && !hasVideo;
  const visible = useSmoothText(content, smoothStreaming);
  const segments = useMemo(() => splitChatMarkdown(visible), [visible]);

  if (!content && !streaming) return null;

  return (
    <div className="relative">
      {visible ? (
        segments.map((segment, index) => {
          if (segment.kind === "diagram") {
            const pending = Boolean(segment.pending && streaming);
            return segment.lang === "d2" ? (
              <ChatD2 key={`d2-${index}`} code={segment.text} pending={pending} />
            ) : (
              <ChatMermaid key={`mermaid-${index}`} code={segment.text} pending={pending} />
            );
          }
          if (segment.kind === "video") {
            return (
              <ChatVideo
                key={`video-${index}`}
                src={segment.src}
                caption={segment.caption}
                width={segment.width}
                height={segment.height}
              />
            );
          }
          return <MarkdownHtml key={`md-${index}`} markdown={segment.text} inheritTypography={inheritTypography} />;
        })
      ) : (
        <AnimatedEllipsis />
      )}
      {streaming && content && (
        <span className="inline-block w-0.5 h-3.5 bg-current ml-0.5 align-text-bottom animate-pulse" />
      )}
    </div>
  );
}
