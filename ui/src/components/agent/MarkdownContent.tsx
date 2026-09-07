import { convertFileSrc } from "@tauri-apps/api/core";
import { marked } from "marked";
import { useEffect, useState } from "react";
import { api } from "../../lib/tauri";
import { AnimatedEllipsis } from "./AnimatedEllipsis";
import {
  applyResolvedImageSrcs,
  collectLocalImageSrcs,
  isRemoteImageSrc,
  normalizeChatImageSrc,
} from "./markdownImages";

marked.setOptions({ breaks: true });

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

export function MarkdownContent({ content, streaming }: { content: string; streaming?: boolean }) {
  const [html, setHtml] = useState("");

  useEffect(() => {
    let cancelled = false;
    if (!content) {
      setHtml("");
      return;
    }

    let raw: string;
    try {
      raw = marked.parse(content) as string;
    } catch {
      setHtml(content);
      return;
    }

    const localSrcs = collectLocalImageSrcs(raw);
    setHtml(raw);
    if (localSrcs.length === 0) {
      return;
    }

    void resolveLocalImageUrls(localSrcs)
      .then((resolved) => {
        if (!cancelled) setHtml(applyResolvedImageSrcs(raw, resolved));
      })
      .catch(() => {
        if (!cancelled) setHtml(raw);
      });

    return () => {
      cancelled = true;
    };
  }, [content]);

  if (!content && !streaming) return null;

  return (
    <div className="relative">
      {html ? (
        <div
          className="history-rendered agent-md text-sm"
          dangerouslySetInnerHTML={{ __html: html }}
        />
      ) : (
        <AnimatedEllipsis />
      )}
      {streaming && content && (
        <span className="inline-block w-0.5 h-3.5 bg-current ml-0.5 align-text-bottom animate-pulse" />
      )}
    </div>
  );
}
