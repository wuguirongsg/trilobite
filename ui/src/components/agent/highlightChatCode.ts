import hljs from "highlight.js/lib/common";
import { Marked, type Tokens } from "marked";
import { chatMathBlockExtension, chatMathInlineExtension } from "./chatMath";

const LANG_ALIASES: Record<string, string> = {
  tsx: "typescript",
  jsx: "javascript",
  toml: "ini",
};

export function normalizeHighlightLang(lang?: string): string {
  const raw = (lang ?? "").trim().split(/\s+/)[0]?.toLowerCase() ?? "";
  if (!raw) return "";
  return LANG_ALIASES[raw] ?? raw;
}

export function chatCodeClassName(lang?: string): string {
  const language = normalizeHighlightLang(lang).replace(/[^a-z0-9_+-]/g, "");
  return language ? `hljs language-${language}` : "hljs";
}

export function highlightChatCode(code: string, lang?: string): string {
  const language = normalizeHighlightLang(lang);
  try {
    if (language && hljs.getLanguage(language)) {
      return hljs.highlight(code, { language }).value;
    }
    return hljs.highlightAuto(code).value;
  } catch {
    return hljs.highlight(code, { language: "plaintext" }).value;
  }
}

const chatMarked = new Marked();
chatMarked.setOptions({ breaks: true });
chatMarked.use({
  renderer: {
    code({ text, lang }: Tokens.Code) {
      return `<pre><code class="${chatCodeClassName(lang)}">${highlightChatCode(text, lang)}</code></pre>\n`;
    },
  },
});
chatMarked.use({
  extensions: [chatMathBlockExtension, chatMathInlineExtension],
});

export function parseChatMarkdown(markdown: string): string {
  if (!markdown) return "";
  try {
    return chatMarked.parse(markdown) as string;
  } catch {
    return markdown;
  }
}
