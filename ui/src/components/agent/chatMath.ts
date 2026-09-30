import katex from "katex";
import type { Tokens } from "marked";

/** 单条公式允许的最大长度，避免超长输入带来不必要的渲染开销。 */
const MAX_MATH_SOURCE = 4000;

export interface ChatMathToken extends Tokens.Generic {
  // type 必须与扩展 name 一致，marked 按 token.type 查找扩展 renderer。
  type: "chatMathInline" | "chatMathBlock";
  text: string;
  displayMode: boolean;
}

export interface InlineMathMatch {
  raw: string;
  text: string;
  displayMode: boolean;
}

interface ChatMathExtension {
  name: string;
  level: "block" | "inline";
  start(src: string): number | undefined;
  tokenizer(src: string): ChatMathToken | undefined;
  renderer(token: Tokens.Generic): string;
}

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function mathFallback(text: string, displayMode: boolean): string {
  const raw = displayMode ? `$$${text}$$` : `$${text}$`;
  return `<span class="chat-math-error">${escapeHtml(raw)}</span>`;
}

/**
 * 用 KaTeX 渲染一条公式。非法 LaTeX 不抛错、不白屏，回退显示原始源码。
 * trust=false（KaTeX 默认）会禁用 \href / \includegraphics 等可信任命令。
 */
export function renderChatMath(text: string, displayMode: boolean): string {
  const source = text.trim();
  if (!source || source.length > MAX_MATH_SOURCE) {
    return mathFallback(text, displayMode);
  }
  try {
    const html = katex.renderToString(source, {
      displayMode,
      throwOnError: true,
      strict: "ignore",
      trust: false,
      output: "htmlAndMathml",
    });
    const className = displayMode ? "chat-math chat-math-display" : "chat-math";
    return `<span class="${className}">${html}</span>`;
  } catch {
    return mathFallback(text, displayMode);
  }
}

function isMathBody(text: string, displayMode: boolean): boolean {
  if (!text.trim() || text.length > MAX_MATH_SOURCE) return false;
  // 含反引号时直接放弃：宁可保留原文，也不要把行内代码从中间切开。
  if (text.includes("`")) return false;
  // 行内 $...$ 要求定界符内侧不是空白，避免把 "$ 100 元 ... $" 之类当公式。
  if (!displayMode && (/^\s/.test(text) || /\s$/.test(text))) return false;
  return true;
}

/**
 * 从字符串开头解析一段行内公式：$...$ 或 $$...$$（后者按 display 渲染）。
 * 行内公式不跨行，反斜杠可转义 $；找不到合法闭合时返回 null。
 */
export function matchInlineMath(src: string): InlineMathMatch | null {
  if (!src.startsWith("$")) return null;
  const displayMode = src.startsWith("$$");
  const open = displayMode ? 2 : 1;
  let i = open;
  while (i < src.length) {
    const ch = src[i];
    if (ch === "\n") return null;
    if (ch === "\\") {
      i += 2;
      continue;
    }
    if (ch === "$") {
      if (displayMode && src[i + 1] !== "$") {
        i += 1;
        continue;
      }
      const text = src.slice(open, i);
      if (!isMathBody(text, displayMode)) return null;
      return { raw: src.slice(0, i + open), text: text.trim(), displayMode };
    }
    i += 1;
  }
  return null;
}

/**
 * 块级公式的两种形态：
 * - 围栏式：`$$` 独占一行，公式可跨行，闭合 `$$` 必须落在行尾；
 * - 单行式：整行就是 `$$...$$`。
 * 闭合位置必须收敛到「行尾」：否则正文里一个孤立的 `$$`（典型如写在行内代码中的示例）
 * 会被当成公式起点，一路把后面若干段正文吞进来，KaTeX 解析失败后再回退成一大段原文。
 */
const BLOCK_MATH_FENCED = /^\$\$[ \t]*\n([\s\S]*?)[ \t]*\$\$[ \t]*(?=\n|$)/;
const BLOCK_MATH_SINGLE_LINE = /^\$\$([^\n$]+?)\$\$[ \t]*(?=\n|$)/;

/** 块级公式：$$ 独占一行（可跨行）或整行成块的 $$...$$。 */
export const chatMathBlockExtension: ChatMathExtension = {
  name: "chatMathBlock",
  level: "block",
  start(src) {
    // 段落断句只在「行首的 $$」处发生；行内的 $ 交给行内扩展处理，
    // 否则会把行内代码（如 `$…$`、`$$…$$` 示例）从中间切断。
    const index = src.indexOf("\n$$");
    return index < 0 ? undefined : index;
  },
  tokenizer(src) {
    const match = BLOCK_MATH_FENCED.exec(src) ?? BLOCK_MATH_SINGLE_LINE.exec(src);
    if (!match) return undefined;
    const text = match[1].trim();
    if (!text || text.length > MAX_MATH_SOURCE) return undefined;
    return { type: "chatMathBlock", raw: match[0], text, displayMode: true };
  },
  renderer(token) {
    const math = token as ChatMathToken;
    return `${renderChatMath(math.text, math.displayMode)}\n`;
  },
};

/** 行内公式：$...$，同一行内的 $$...$$ 按 display 渲染。 */
export const chatMathInlineExtension: ChatMathExtension = {
  name: "chatMathInline",
  level: "inline",
  start(src) {
    const index = src.indexOf("$");
    return index < 0 ? undefined : index;
  },
  tokenizer(src) {
    const match = matchInlineMath(src);
    if (!match) return undefined;
    return {
      type: "chatMathInline",
      raw: match.raw,
      text: match.text,
      displayMode: match.displayMode,
    };
  },
  renderer(token) {
    const math = token as ChatMathToken;
    return renderChatMath(math.text, math.displayMode);
  },
};
