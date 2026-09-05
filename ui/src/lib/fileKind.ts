export type WorkspaceFileKind = "text" | "image" | "external";

const TEXT_EXT = new Set([
  "md", "markdown", "txt", "json", "jsonc", "yaml", "yml", "toml", "xml",
  "html", "css", "scss", "ts", "tsx", "js", "jsx", "mjs", "cjs", "py", "rs",
  "go", "java", "kt", "swift", "c", "h", "cpp", "hpp", "cs", "rb", "php",
  "sh", "bash", "zsh", "fish", "sql", "graphql", "vue", "svelte", "astro",
  "ini", "cfg", "conf", "env", "gitignore", "dockerignore", "editorconfig",
  "lock", "csv", "log", "r", "lua", "zig", "dart",
]);

const IMAGE_EXT = new Set(["png", "jpg", "jpeg", "webp", "gif", "svg"]);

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

export function classifyWorkspaceFile(relativePath: string): WorkspaceFileKind {
  const ext = extname(relativePath);
  if (IMAGE_EXT.has(ext)) return "image";
  if (TEXT_EXT.has(ext)) return "text";
  return "external";
}

export function monacoLanguage(relativePath: string): string {
  return LANG[extname(relativePath)] ?? "plaintext";
}

export function workspaceErrorKind(message: string): "too_large" | "not_utf8" | "other" {
  if (message === "too large") return "too_large";
  if (message === "not utf-8") return "not_utf8";
  return "other";
}
