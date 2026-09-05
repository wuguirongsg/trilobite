import { useEffect, useState } from "react";
import { convertFileSrc } from "@tauri-apps/api/core";
import { api } from "../../lib/tauri";
import type { AnnotationDocument } from "../../types";

/** 解析批注中的 image stroke 资源 URL */
export function useAnnotationImageCache(document: AnnotationDocument | null, noteId: string) {
  const [imageUrlCache, setImageUrlCache] = useState<Map<string, string>>(new Map());

  useEffect(() => {
    const imageStrokes = document?.strokes.filter((s) => s.tool === "image" && s.src) ?? [];
    if (imageStrokes.length === 0) return;
    let cancelled = false;
    void (async () => {
      const entries: [string, string][] = [];
      for (const s of imageStrokes) {
        if (!s.src) continue;
        if (s.src.startsWith("data:image/")) {
          entries.push([s.src, s.src]);
          continue;
        }
        try {
          const absPath = await api.resolveAssetPath(s.src, noteId, undefined);
          entries.push([s.src, convertFileSrc(absPath)]);
        } catch {
          // ignore unresolvable assets
        }
      }
      if (!cancelled) {
        setImageUrlCache((prev) => {
          const next = new Map(prev);
          entries.forEach(([k, v]) => next.set(k, v));
          return next;
        });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [document?.strokes, noteId]);

  return imageUrlCache;
}
