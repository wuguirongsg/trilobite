import { convertFileSrc } from "@tauri-apps/api/core";
import { api } from "./tauri";

export const NOTE_ASSET_PREFIX = ".inknote/assets/";
export const MAX_ASSET_BYTES = 50 * 1024 * 1024;
export const MAX_IMAGE_BYTES = MAX_ASSET_BYTES;

function shouldResolveAssetUrl(url: string): boolean {
  if (!url || url.startsWith("http://") || url.startsWith("https://") || url.startsWith("data:")) {
    return false;
  }
  if (url.includes("asset.localhost") || url.startsWith("asset://")) {
    return false;
  }
  return !url.includes("://");
}

export interface AssetBlock {
  type: string;
  props?: Record<string, unknown>;
  children?: AssetBlock[];
  [key: string]: unknown;
}

export async function uploadNoteAsset(
  file: File,
  urlToRelativePath: Map<string, string>,
  noteId?: string,
  draftFolder?: string,
): Promise<Record<string, unknown>> {
  if (file.size > MAX_ASSET_BYTES) {
    throw new Error("文件不能超过 50 MB");
  }

  const saved = await api.saveAsset(
    Array.from(new Uint8Array(await file.arrayBuffer())),
    file.type || "application/octet-stream",
    file.name || "attachment",
    noteId,
    draftFolder,
  );
  const previewUrl = convertFileSrc(saved.absolute_path);
  urlToRelativePath.set(previewUrl, saved.markdown_path);

  return {
    props: {
      name: file.name || "attachment",
      url: previewUrl,
      ...(file.size ? { size: file.size } : {}),
    },
  };
}

export const uploadNoteImage = uploadNoteAsset;

function collectAssetRefs(
  blocks: AssetBlock[],
): { index: number[]; relative_path: string }[] {
  const refs: { index: number[]; relative_path: string }[] = [];
  function walk(bs: AssetBlock[], parentIndex: number[]) {
    for (let i = 0; i < bs.length; i++) {
      const currentIndex = [...parentIndex, i];
      const block = bs[i];
      const url = typeof block.props?.url === "string" ? block.props.url : undefined;
      if (url && shouldResolveAssetUrl(url)) {
        refs.push({
          index: currentIndex,
          relative_path: url,
        });
      }
      const src = typeof block.props?.src === "string" ? block.props.src : undefined;
      if (src && shouldResolveAssetUrl(src)) {
        refs.push({
          index: currentIndex,
          relative_path: src,
        });
      }
      if (block.children) {
        walk(block.children, currentIndex);
      }
    }
  }
  walk(blocks, []);
  return refs;
}

function applyResolvedUrls(
  blocks: AssetBlock[],
  urlMap: Map<string, string>,
): AssetBlock[] {
  return blocks.map((block) => {
    const children = block.children
      ? applyResolvedUrls(block.children, urlMap)
      : block.children;

    const url = typeof block.props?.url === "string" ? block.props.url : undefined;
    if (url && shouldResolveAssetUrl(url)) {
      const previewUrl = urlMap.get(url);
      if (previewUrl) {
        return {
          ...block,
          children,
          props: {
            ...block.props,
            url: previewUrl,
          },
        };
      }
    }
    const src = typeof block.props?.src === "string" ? block.props.src : undefined;
    if (src && shouldResolveAssetUrl(src)) {
      const previewUrl = urlMap.get(src);
      if (previewUrl) {
        return {
          ...block,
          children,
          props: {
            ...block.props,
            src: previewUrl,
          },
        };
      }
    }
    return { ...block, children };
  });
}

export async function hydrateAssetBlocks(
  blocks: AssetBlock[],
  urlToRelativePath: Map<string, string>,
  noteId?: string,
  draftFolder?: string,
): Promise<AssetBlock[]> {
  const refs = collectAssetRefs(blocks);
  if (refs.length === 0) return blocks;

  const results = await api.resolveAssetPaths(
    refs.map((r) => ({
      relative_path: r.relative_path,
      note_id: noteId,
      draft_folder: draftFolder,
    })),
  );

  const urlMap = new Map<string, string>();
  for (let i = 0; i < refs.length; i++) {
    const result = results[i];
    if (result && result.resolved_path && !result.error) {
      const previewUrl = convertFileSrc(result.resolved_path);
      urlToRelativePath.set(previewUrl, refs[i].relative_path);
      urlMap.set(refs[i].relative_path, previewUrl);
    }
  }

  return applyResolvedUrls(blocks, urlMap);
}

export function prepareAssetBlocksForStorage(
  blocks: AssetBlock[],
  urlToRelativePath: Map<string, string>,
): AssetBlock[] {
  return blocks.map((block) => {
    // image block
    const url = typeof block.props?.url === "string" ? block.props.url : undefined;
    const imageRelativePath = url ? urlToRelativePath.get(url) : undefined;
    if (imageRelativePath) {
      return {
        ...block,
        children: block.children
          ? prepareAssetBlocksForStorage(block.children, urlToRelativePath)
          : block.children,
        props: {
          ...block.props,
          url: imageRelativePath,
        },
      };
    }

    // video block
    const src = typeof block.props?.src === "string" ? block.props.src : undefined;
    const videoRelativePath = src ? urlToRelativePath.get(src) : undefined;
    if (videoRelativePath) {
      return {
        ...block,
        children: block.children
          ? prepareAssetBlocksForStorage(block.children, urlToRelativePath)
          : block.children,
        props: {
          ...block.props,
          src: videoRelativePath,
        },
      };
    }

    return {
      ...block,
      children: block.children
        ? prepareAssetBlocksForStorage(block.children, urlToRelativePath)
        : block.children,
    };
  });
}
