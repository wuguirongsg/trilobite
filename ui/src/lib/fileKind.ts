export type WorkspaceFileKind = "text" | "image" | "document" | "video" | "external";

const TEXT_EXT = new Set([
  "md", "markdown", "txt", "json", "jsonc", "yaml", "yml", "toml", "xml",
  "html", "css", "scss", "ts", "tsx", "js", "jsx", "mjs", "cjs", "py", "rs",
  "go", "java", "kt", "swift", "c", "h", "cpp", "hpp", "cs", "rb", "php",
  "sh", "bash", "zsh", "fish", "sql", "graphql", "vue", "svelte", "astro",
  "ini", "cfg", "conf", "env", "gitignore", "dockerignore", "editorconfig",
  "lock", "csv", "log", "r", "lua", "zig", "dart",
]);

const IMAGE_EXT = new Set(["png", "jpg", "jpeg", "webp", "gif", "svg"]);
// 内嵌文档预览（REQ-83）：OOXML 与 PDF。二进制 .doc/.xls/.ppt 保持 external
// （.ppt 渲染引擎带水印、需商业授权，统一交给外部应用打开）。
const DOCUMENT_EXT = new Set(["pdf", "docx", "docm", "xlsx", "xlsm", "pptx", "pptm"]);
// 视频内嵌预览（REQ-340）：运行时只支持网页引擎能解码的容器（MP4/MOV/WebM 多数可播），
// 其余（MKV/AVI/FLV/WMV…）也归到 video，由 VideoPreview 在解码失败时回退到外部打开。
const VIDEO_EXT = new Set([
  "mp4", "m4v", "mov", "webm", "mkv", "avi", "flv", "wmv", "mpg", "mpeg", "3gp",
]);
const MARKDOWN_EXT = new Set(["md", "markdown"]);
// 可内嵌渲染的 HTML（REQ-209）：仍属 text 类型参与源码编辑，额外提供 iframe 预览。
const HTML_EXT = new Set(["html", "htm"]);

const LANG: Record<string, string> = {
  md: "markdown", markdown: "markdown", txt: "plaintext",
  json: "json", jsonc: "json", yaml: "yaml", yml: "yaml",
  xml: "xml", html: "html", css: "css", scss: "scss",
  ts: "typescript", tsx: "typescript", js: "javascript", jsx: "javascript",
  mjs: "javascript", cjs: "javascript", py: "python", rs: "rust",
  go: "go", java: "java", kt: "kotlin", swift: "swift",
  c: "c", h: "c", cpp: "cpp", hpp: "cpp", cs: "csharp",
  rb: "ruby", php: "php", sh: "shell", bash: "shell", zsh: "shell",
  fish: "shell", sql: "sql", graphql: "graphql",
};

export function extname(relativePath: string): string {
  const base = relativePath.split("/").pop() ?? relativePath;
  if (base.startsWith(".") && !base.slice(1).includes(".")) {
    return base.slice(1).toLowerCase();
  }
  const dot = base.lastIndexOf(".");
  if (dot <= 0) return "";
  return base.slice(dot + 1).toLowerCase();
}

/** 视频文件（按扩展名，大小写不敏感）。 */
export function isVideoFile(relativePath: string): boolean {
  return VIDEO_EXT.has(extname(relativePath));
}

export function classifyWorkspaceFile(relativePath: string): WorkspaceFileKind {
  const ext = extname(relativePath);
  if (IMAGE_EXT.has(ext)) return "image";
  if (DOCUMENT_EXT.has(ext)) return "document";
  if (VIDEO_EXT.has(ext)) return "video";
  if (TEXT_EXT.has(ext)) return "text";
  return "external";
}

export function monacoLanguage(relativePath: string): string {
  return LANG[extname(relativePath)] ?? "plaintext";
}

export function isMarkdownFile(relativePath: string): boolean {
  return MARKDOWN_EXT.has(extname(relativePath));
}

/** HTML 文件（.html/.htm，扩展名大小写不敏感）。 */
export function isHtmlFile(relativePath: string): boolean {
  return HTML_EXT.has(extname(relativePath));
}

/**
 * Resolve a Markdown relative reference against the Markdown file itself.
 * The returned value is always a vault-relative path; paths that escape the
 * vault or use a URI scheme are deliberately rejected.
 */
export function resolveWorkspaceMarkdownPath(
  markdownPath: string,
  reference: string,
): string | null {
  let path = reference.trim();
  try {
    path = decodeURIComponent(path);
  } catch {
    // Keep the original value: an undecodable path must still pass all checks.
  }

  path = path.split("#", 1)[0].split("?", 1)[0].replace(/\\/g, "/");
  if (!path || path.startsWith("/") || /^[a-z][a-z0-9+.-]*:/i.test(path)) return null;

  const parts = markdownPath.split("/").slice(0, -1);
  for (const segment of path.split("/")) {
    if (!segment || segment === ".") continue;
    if (segment === "..") {
      if (parts.length === 0) return null;
      parts.pop();
      continue;
    }
    if (segment.includes(":")) return null;
    parts.push(segment);
  }
  return parts.length > 0 ? parts.join("/") : null;
}

export function workspaceErrorKind(message: string): "too_large" | "not_utf8" | "other" {
  if (message === "too large") return "too_large";
  if (message === "not utf-8") return "not_utf8";
  return "other";
}
