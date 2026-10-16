/**
 * 可选字体：按需下载并自托管，避免把 CJK 字库打进安装包（REQ-94）。
 *
 * 取舍：
 * - Maple Mono CN 全字库以 MB 计（单字重 TTF ≈17.6MB，五字重 woff2 全套 ≈62MB），
 *   不适合随包分发；这里改为运行时从上游 OFL 网页字体包注入 `@font-face`。
 *   该包按 `unicode-range` 切分，浏览器只下载当前页面真正用到的区间。
 * - 字体二进制不进包、不写入工作区；后续复用依赖浏览器 HTTP 缓存（首次需联网）。
 * - 许可：SIL OFL 1.1，允许再分发。
 */

export interface OptionalFontSource {
  /** 稳定 id：用作 style 元素 id 与启用状态的键 */
  id: string;
  /** CSS `font-family` 使用的族名（与上游 webfont 包一致） */
  family: string;
  /** 界面展示名 */
  label: string;
  /** 上游 webfont 包的 pinned CSS 入口（内部以相对路径引用 woff2） */
  cssUrl: string;
  /** 许可证名（用于界面标注） */
  license: string;
  licenseUrl: string;
}

export const OPTIONAL_FONTS: readonly OptionalFontSource[] = [
  {
    id: "maple-mono-cn",
    family: "Maple Mono CN",
    label: "Maple Mono CN",
    // 固定版本便于复现；升级时只改这里
    cssUrl: "https://cdn.jsdelivr.net/npm/@automann/maple-mono-cn@7.9.2/dist/regular.css",
    license: "SIL OFL 1.1",
    licenseUrl: "https://github.com/subframe7536/maple-font",
  },
];

const ENABLED_KEY = "trilobite:optional-fonts";
const STYLE_ID_PREFIX = "tlb-optional-font-";

function readEnabledIds(): string[] {
  if (typeof localStorage === "undefined") return [];
  try {
    const raw = localStorage.getItem(ENABLED_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((v): v is string => typeof v === "string") : [];
  } catch {
    return [];
  }
}

function writeEnabledIds(ids: string[]): void {
  if (typeof localStorage === "undefined") return;
  localStorage.setItem(ENABLED_KEY, JSON.stringify([...new Set(ids)]));
}

export function getOptionalFont(id: string): OptionalFontSource | undefined {
  return OPTIONAL_FONTS.find((f) => f.id === id);
}

export function isOptionalFontEnabled(id: string): boolean {
  return readEnabledIds().includes(id);
}

function styleElementId(id: string): string {
  return `${STYLE_ID_PREFIX}${id}`;
}

/** 注入上游 CSS（幂等：已注入则直接成功）。 */
export function injectOptionalFont(font: OptionalFontSource): Promise<void> {
  if (typeof document === "undefined") return Promise.resolve();
  return new Promise<void>((resolve, reject) => {
    const elId = styleElementId(font.id);
    if (document.getElementById(elId)) {
      resolve();
      return;
    }
    const link = document.createElement("link");
    link.id = elId;
    link.rel = "stylesheet";
    link.href = font.cssUrl;
    link.crossOrigin = "anonymous";
    link.addEventListener("load", () => resolve());
    link.addEventListener("error", () => {
      link.remove();
      reject(new Error(`无法加载字体样式：${font.cssUrl}`));
    });
    document.head.appendChild(link);
  });
}

export function removeOptionalFont(id: string): void {
  if (typeof document === "undefined") return;
  document.getElementById(styleElementId(id))?.remove();
}

/** 下载并启用：注入 `@font-face` 并持久化选择。 */
export async function enableOptionalFont(id: string): Promise<void> {
  const font = getOptionalFont(id);
  if (!font) throw new Error(`未知的可选字体：${id}`);
  await injectOptionalFont(font);
  writeEnabledIds([...readEnabledIds(), id]);
}

/** 停用：移除注入并清除选择。 */
export function disableOptionalFont(id: string): void {
  removeOptionalFont(id);
  writeEnabledIds(readEnabledIds().filter((v) => v !== id));
}

/** 启动时恢复：对已启用的字体重新注入；失败不阻塞启动（静默回退到字体栈后续项）。 */
export function bootstrapOptionalFonts(): void {
  for (const id of readEnabledIds()) {
    const font = getOptionalFont(id);
    if (!font) continue;
    void injectOptionalFont(font).catch(() => undefined);
  }
}
