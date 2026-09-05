/**
 * 从官方 @tabler/icons 包生成手写笔记使用的精选目录。
 * 输出同时被 React 画布与 Python 手写笔记布局引擎消费，避免两端图标不一致。
 */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";

const root = resolve(import.meta.dirname, "..");
const iconRoot = resolve(root, "ui/node_modules/@tabler/icons/icons/outline");
const metadata = JSON.parse(readFileSync(resolve(root, "ui/node_modules/@tabler/icons/icons.json"), "utf8"));

const groups = {
  "知识与学习": ["book", "book-2", "books", "bookmark", "bookmark-plus", "school", "school-bell", "notebook", "notes", "file-text", "file-description", "clipboard", "clipboard-check", "pencil", "edit", "bulb", "brain", "brain", "language", "letter-a", "math", "math-symbols", "atom", "microscope", "flask", "test-pipe", "certificate", "target-arrow", "zoom-question", "help-circle"],
  "知识管理": ["folder", "folder-open", "folders", "archive", "database", "server", "cloud", "cloud-upload", "cloud-download", "link", "link-off", "share", "git-branch", "git-merge", "git-fork", "network", "hierarchy", "binary-tree", "sitemap", "route", "timeline", "history", "search", "filter", "tags", "tag", "hash", "key"],
  "工作流程": ["calendar", "calendar-event", "calendar-check", "clock", "alarm", "hourglass", "check", "checks", "circle-check", "square-check", "list-check", "playlist-add", "progress", "repeat", "refresh", "arrows-exchange", "arrow-right", "arrow-down", "arrows-right", "corner-down-right", "flag", "flag-3", "rocket", "briefcase", "building", "users", "user", "user-plus"],
  "数据与图表": ["chart-bar", "chart-line", "chart-pie", "chart-donut", "chart-area", "chart-candle", "chart-dots", "trending-up", "trending-down", "activity", "chart-grid-dots", "table", "table-options", "table-export", "report", "report-analytics", "dashboard", "gauge", "presentation", "map", "map-pin", "world", "eye", "focus-2", "scan", "barcode", "qrcode", "chart-radar"],
  "创作与媒体": ["palette", "color-swatch", "brush", "brush-off", "photo", "photo-spark", "camera", "video", "music", "microphone", "headphones", "movie", "wand", "sparkles", "stars", "star", "heart", "message", "messages", "send", "mail", "brand-openai", "robot", "code", "terminal", "command", "device-laptop", "puzzle"],
  "生活与状态": ["home", "sun", "moon", "cloud", "cloud-rain", "umbrella", "coffee", "apple", "salad", "pill", "heartbeat", "walk", "run", "bike", "plane", "car", "train", "map-2", "tent", "trees", "leaf", "plant", "shopping-cart", "wallet", "currency-yuan", "bell", "settings", "lock"],
  "强调与连接": ["circle", "circle-dot", "circle-number-1", "circle-number-2", "circle-number-3", "circle-number-4", "circle-number-5", "circle-number-6", "circle-number-7", "circle-number-8", "circle-number-9", "square-rounded", "triangle", "hexagon", "bolt", "flame", "award", "thumb-up", "exclamation-mark", "info-circle", "quote", "point", "pin", "paperclip", "pinned", "arrow-up-right", "arrows-diagonal", "maximize"],
};

function svgBody(name) {
  const source = readFileSync(resolve(iconRoot, `${name}.svg`), "utf8");
  return source
    .replace(/^[\s\S]*?>\s*/, "")
    .replace(/<\/svg>\s*$/, "")
    .replace(/\sclass="[^"]*"/g, "")
    .trim();
}

const seen = new Set();
const icons = [];
for (const [group, names] of Object.entries(groups)) {
  for (const name of names) {
    if (seen.has(name)) continue;
    if (!metadata[name]) throw new Error(`Unknown Tabler icon: ${name}`);
    seen.add(name);
    icons.push({ name, group, tags: metadata[name].tags ?? [], svg: svgBody(name) });
  }
}
if (icons.length < 150) throw new Error(`Expected 150+ curated icons, got ${icons.length}`);

const json = `${JSON.stringify({ version: 1, source: "Tabler Icons", icons }, null, 2)}\n`;
for (const target of [
  resolve(root, "ui/src/assets/handwriting-icons.json"),
  resolve(root, "sidecar/inknote_agent/resources/handwriting-icons.json"),
]) {
  mkdirSync(dirname(target), { recursive: true });
  writeFileSync(target, json);
}
console.log(`Generated ${icons.length} curated Tabler icons.`);
