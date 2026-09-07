const REMOTE_SRC = /^(asset|tauri|data|blob|https?):/i;

export function isRemoteImageSrc(src: string): boolean {
  return REMOTE_SRC.test(src);
}

export function normalizeChatImageSrc(src: string): string {
  let decoded = src;
  try {
    decoded = decodeURIComponent(src);
  } catch {
    decoded = src;
  }
  return decoded.replace(/^\.\//, "").replace(/^(\.\.\/)+/, "");
}

export function collectLocalImageSrcs(html: string): string[] {
  if (!html.includes("<img")) return [];
  const srcs: string[] = [];
  const re = /<img[^>]+src="([^"]+)"/gi;
  let match: RegExpExecArray | null;
  while ((match = re.exec(html))) {
    const src = match[1];
    if (!isRemoteImageSrc(src)) srcs.push(src);
  }
  return srcs;
}

export function applyResolvedImageSrcs(
  html: string,
  resolvedBySrc: Map<string, string>,
): string {
  if (!html.includes("<img") || resolvedBySrc.size === 0) return html;
  return html.replace(/(<img[^>]+src=")([^"]+)(")/gi, (full, prefix, src, suffix) => {
    if (isRemoteImageSrc(src)) return full;
    const resolved =
      resolvedBySrc.get(src) ?? resolvedBySrc.get(normalizeChatImageSrc(src));
    if (!resolved) return full;
    return `${prefix}${resolved}${suffix}`;
  });
}
