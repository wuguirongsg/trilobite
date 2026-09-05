/**
 * Visual recipes for the rich HTML placed on the clipboard.  They deliberately
 * contain only values that can be emitted as inline styles, so pasting into
 * WeChat's editor keeps the intended typography and hierarchy.
 */
export type HtmlCopyThemeId =
  | "moyu-green"
  | "red-white"
  | "graphite-minimal"
  | "zen-whitespace"
  | "moyu-ticket"
  | "olive-journal";

export interface HtmlCopyTheme {
  id: HtmlCopyThemeId;
  name: string;
  nameEn: string;
  description: string;
  primary: string;
  accent: string;
  ink: string;
  muted: string;
  soft: string;
  border: string;
  headingFont?: string;
  heading2: string;
}

export const HTML_COPY_THEMES: HtmlCopyTheme[] = [
  {
    id: "moyu-green", name: "薄荷导读", nameEn: "Mint Guide", description: "教程、清单与工具盘点", primary: "#059669", accent: "#f59e0b", ink: "#1f2937", muted: "#6b7280", soft: "#ecfdf5", border: "#a7f3d0",
    heading2: "padding:8px 12px;border-left:4px solid #059669;background:#ecfdf5;color:#065f46;",
  },
  {
    id: "red-white", name: "朱红简报", nameEn: "Vermilion Brief", description: "观点、深度分析与评论", primary: "#dc2626", accent: "#f59e0b", ink: "#1f1f1f", muted: "#6b7280", soft: "#fef2f2", border: "#fecaca",
    heading2: "padding:8px 12px;border-left:4px solid #dc2626;background:#fef2f2;color:#991b1b;",
  },
  {
    id: "graphite-minimal", name: "石墨简约", nameEn: "Graphite Simple", description: "设计、科技与专业观点", primary: "#52525b", accent: "#27272a", ink: "#27272a", muted: "#71717a", soft: "#fafafa", border: "#d4d4d8",
    heading2: "padding:2px 0 2px 12px;border-left:3px solid #52525b;color:#27272a;",
  },
  {
    id: "zen-whitespace", name: "留白随笔", nameEn: "Quiet Margin", description: "随笔、生活与艺术留白", primary: "#4a5d52", accent: "#8a6e45", ink: "#36413a", muted: "#78837b", soft: "#f7f8f4", border: "#d8dfd8", headingFont: "Georgia,'Noto Serif SC','Songti SC',serif",
    heading2: "padding:8px 0;text-align:center;color:#4a5d52;letter-spacing:0.12em;",
  },
  {
    id: "moyu-ticket", name: "票根便笺", nameEn: "Ticket Note", description: "评测、对比与创意工具", primary: "#059669", accent: "#f97316", ink: "#1f2937", muted: "#6b7280", soft: "#fffbeb", border: "#fcd34d",
    heading2: "padding:9px 12px;border:1px solid #fcd34d;background:#fffbeb;color:#065f46;box-shadow:3px 3px 0 #059669;",
  },
  {
    id: "olive-journal", name: "夜读手记", nameEn: "Night Journal", description: "内刊、案例复盘与深度评测", primary: "#1e1f23", accent: "#ed7b2f", ink: "#292a2e", muted: "#6b6c70", soft: "#f6f3ed", border: "#ded8cd", headingFont: "Georgia,'Noto Serif SC','Songti SC',serif",
    heading2: "padding:9px 12px;border-left:4px solid #ed7b2f;background:#1e1f23;color:#ffffff;letter-spacing:0.04em;",
  },
];

export const DEFAULT_HTML_COPY_THEME: HtmlCopyThemeId = "moyu-green";
const STORAGE_KEY = "inknote:html-copy-theme";

export function getHtmlCopyTheme(id: HtmlCopyThemeId = loadHtmlCopyTheme()): HtmlCopyTheme {
  return HTML_COPY_THEMES.find((theme) => theme.id === id) ?? HTML_COPY_THEMES[0];
}

export function loadHtmlCopyTheme(): HtmlCopyThemeId {
  if (typeof localStorage === "undefined") return DEFAULT_HTML_COPY_THEME;
  const stored = localStorage.getItem(STORAGE_KEY);
  return HTML_COPY_THEMES.some((theme) => theme.id === stored)
    ? (stored as HtmlCopyThemeId)
    : DEFAULT_HTML_COPY_THEME;
}

export function saveHtmlCopyTheme(theme: HtmlCopyThemeId): void {
  if (typeof localStorage !== "undefined") localStorage.setItem(STORAGE_KEY, theme);
}
