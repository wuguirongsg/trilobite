const FILE_EXT: Record<string, string> = {
  ts: "typescript",
  tsx: "react_ts",
  js: "javascript",
  jsx: "react",
  mjs: "javascript",
  cjs: "javascript",
  json: "json",
  jsonc: "json",
  md: "markdown",
  markdown: "markdown",
  mdx: "markdown",
  py: "python",
  rs: "rust",
  go: "go",
  java: "java",
  kt: "kotlin",
  swift: "swift",
  c: "c",
  h: "c",
  cpp: "cpp",
  hpp: "cpp",
  cs: "csharp",
  rb: "ruby",
  php: "php",
  html: "html",
  htm: "html",
  css: "css",
  scss: "sass",
  sass: "sass",
  less: "less",
  yaml: "yaml",
  yml: "yaml",
  toml: "toml",
  xml: "xml",
  svg: "image",
  png: "image",
  jpg: "image",
  jpeg: "image",
  webp: "image",
  gif: "image",
  pdf: "pdf",
  ppt: "powerpoint",
  pptx: "powerpoint",
  doc: "word",
  docx: "word",
  xls: "table",
  xlsx: "table",
  csv: "table",
  sh: "console",
  bash: "console",
  zsh: "console",
  sql: "database",
  graphql: "graphql",
  vue: "vue",
  svelte: "svelte",
  astro: "astro",
  lock: "lock",
  env: "tune",
  gitignore: "git",
  dockerfile: "docker",
  zip: "zip",
};

const FILE_NAME: Record<string, string> = {
  "package.json": "npm",
  "package-lock.json": "npm",
  "pnpm-lock.yaml": "pnpm",
  "pnpm-workspace.yaml": "pnpm",
  "cargo.toml": "rust",
  "cargo.lock": "lock",
  "tsconfig.json": "typescript",
  "vite.config.ts": "vite",
  "vite.config.js": "vite",
  "tailwind.config.js": "tailwindcss",
  "tailwind.config.ts": "tailwindcss",
  "tauri.conf.json": "tauri",
  dockerfile: "docker",
  "docker-compose.yml": "docker",
  makefile: "makefile",
  "readme.md": "markdown",
  license: "license",
  "license.md": "license",
  "license.txt": "license",
};

const FOLDER_NAME: Record<string, string> = {
  src: "folder-src",
  source: "folder-src",
  lib: "folder-lib",
  node_modules: "folder-node",
  ".git": "folder-git",
  ".github": "folder-github",
  ".config": "folder-config",
  config: "folder-config",
  test: "folder-test",
  tests: "folder-test",
  __tests__: "folder-test",
  dist: "folder-dist",
  build: "folder-dist",
  target: "folder-target",
  components: "folder-components",
  public: "folder-public",
  assets: "folder-images",
  images: "folder-images",
  img: "folder-images",
  docs: "folder-docs",
  ".vscode": "folder-vscode",
  ui: "folder-ui",
  "src-tauri": "folder-src-tauri",
};

function extOf(name: string): string {
  if (name.startsWith(".") && !name.slice(1).includes(".")) return name.slice(1).toLowerCase();
  const dot = name.lastIndexOf(".");
  if (dot <= 0) return "";
  return name.slice(dot + 1).toLowerCase();
}

export function materialFileIcon(name: string): string {
  const low = name.toLowerCase();
  return FILE_NAME[low] ?? FILE_EXT[extOf(name)] ?? "file";
}

export function materialFolderIcon(name: string, opened: boolean): string {
  const base = FOLDER_NAME[name.toLowerCase()] ?? "folder";
  if (!opened) return base;
  if (base === "folder") return "folder-open";
  return `${base}-open`;
}
