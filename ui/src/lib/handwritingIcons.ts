import catalog from "../assets/handwriting-icons.json";

export type HandwritingIcon = {
  name: string;
  group: string;
  tags: Array<string | number>;
  svg: string;
};

export const HANDWRITING_ICONS = catalog.icons as HandwritingIcon[];

export const HANDWRITING_ICON_GROUPS = [...new Set(HANDWRITING_ICONS.map((icon) => icon.group))];

export function findHandwritingIcon(name: string): HandwritingIcon | undefined {
  return HANDWRITING_ICONS.find((icon) => icon.name === name);
}

/** 生成可持久化的本地 SVG data URL；不依赖外部网络或图片文件。 */
export function handwritingIconDataUrl(name: string, color: string, strokeWidth = 2): string | null {
  const icon = findHandwritingIcon(name);
  if (!icon) return null;
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="${color}" stroke-width="${Math.min(4, Math.max(1, strokeWidth))}" stroke-linecap="round" stroke-linejoin="round">${icon.svg}</svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

/** 兼容首次上线前插入的图标：从 SVG 内容反推出其 Tabler 名称。 */
export function handwritingIconNameFromDataUrl(src: string | undefined): string | undefined {
  if (!src?.startsWith("data:image/svg+xml")) return undefined;
  try {
    const svg = decodeURIComponent(src.slice(src.indexOf(",") + 1));
    return HANDWRITING_ICONS.find((icon) => svg.includes(icon.svg))?.name;
  } catch {
    return undefined;
  }
}
