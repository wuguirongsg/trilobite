import { INLINE_TEXT_BLOCK_TYPES } from "./blockText";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type AnyBlock = any;

/** 匹配 $formula$，排除 $$...$$ 块级公式 */
const INLINE_MATH_RE = /(?<!\$)\$([^$\n]+)\$(?!\$)/g;

function splitTextWithInlineMath(
  text: string,
  styles: Record<string, boolean>,
): AnyBlock[] {
  const result: AnyBlock[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  INLINE_MATH_RE.lastIndex = 0;

  while ((match = INLINE_MATH_RE.exec(text)) !== null) {
    const formula = match[1].trim();
    if (!formula) continue;

    if (match.index > lastIndex) {
      result.push({ type: "text", text: text.slice(lastIndex, match.index), styles });
    }
    result.push({ type: "mathInline", props: { formula } });
    lastIndex = match.index + match[0].length;
  }

  if (lastIndex < text.length) {
    result.push({ type: "text", text: text.slice(lastIndex), styles });
  }

  return result.length > 0 ? result : [{ type: "text", text, styles }];
}

function hydrateInlineContent(content: unknown): AnyBlock[] {
  if (!Array.isArray(content)) return [];

  return content.flatMap((item) => {
    const inline = item as { type?: string; text?: string; styles?: Record<string, boolean> };
    if (inline.type === "mathInline") return [item];
    if (inline.type === "text" && typeof inline.text === "string" && inline.text.includes("$")) {
      return splitTextWithInlineMath(inline.text, inline.styles ?? {});
    }
    return [item];
  });
}

function hydrateBlock(block: AnyBlock): AnyBlock {
  const next = { ...block };

  if (INLINE_TEXT_BLOCK_TYPES.has(block.type) && Array.isArray(block.content)) {
    next.content = hydrateInlineContent(block.content);
  } else if (block.type === "table" && block.content && typeof block.content === "object") {
    const tableContent = block.content as { type?: string; rows?: Array<{ cells?: AnyBlock[][] }> };
    if (Array.isArray(tableContent.rows)) {
      next.content = {
        ...tableContent,
        rows: tableContent.rows.map((row) => {
          if (!row || !Array.isArray(row.cells)) return row;
          return {
            ...row,
            cells: row.cells.map((cell) =>
              Array.isArray(cell) ? hydrateInlineContent(cell) : cell
            ),
          };
        }),
      };
    }
  }

  if (Array.isArray(block.children)) {
    next.children = block.children.map(hydrateBlock);
  }

  return next;
}

/** 将段落/标题/列表/表格等块内残留的 `$formula$` 文本转为 mathInline 节点 */
export function hydrateInlineMathInBlocks<T extends AnyBlock>(blocks: T[]): T[] {
  return blocks.map(hydrateBlock);
}

