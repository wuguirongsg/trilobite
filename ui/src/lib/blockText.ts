import { type Block } from "@blocknote/core";

// BlockNote 块的文本提取与字数统计、IME 拼音残留块判定。
// 从 Editor.tsx 抽离，行为保持一致。

export function countChars(markdown: string): number {
  const plain = markdown
    .replace(/```[\s\S]*?```/g, "")
    .replace(/`[^`]+`/g, "")
    .replace(/!\[.*?\]\(.*?\)/g, "")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/[#*_~>`-]/g, "")
    .replace(/\s/g, "");
  return plain.length;
}

export function getInlineBlockText(block: Block): string {
  const content = (block as { content?: unknown }).content;
  if (!Array.isArray(content)) return "";
  return content
    .flatMap((item) => {
      const inline = item as { type?: string; text?: string; content?: unknown[] };
      if (inline.type === "text") return [inline.text ?? ""];
      if (inline.type === "link" && Array.isArray(inline.content)) {
        return inline.content
          .map((child) => (child as { type?: string; text?: string }).type === "text"
            ? (child as { text?: string }).text ?? ""
            : "")
          .filter(Boolean);
      }
      return [];
    })
    .join("");
}

export const isShortLatinImeArtifact = (text: string) =>
  /^[a-zA-Z\s']{1,48}$/.test(text) && /[a-zA-Z]/.test(text);

export const hasCjkText = (text: string) => /[㐀-鿿豈-﫿]/.test(text);

// 承载内联文本、可能残留拼音孤儿块的块类型（标题/列表/引用同样受影响，不止段落）
export const INLINE_TEXT_BLOCK_TYPES = new Set([
  "paragraph",
  "heading",
  "quote",
  "bulletListItem",
  "numberedListItem",
  "checkListItem",
  "toggleListItem",
]);

export const isInlineTextBlock = (block: Block) => INLINE_TEXT_BLOCK_TYPES.has(block.type);
