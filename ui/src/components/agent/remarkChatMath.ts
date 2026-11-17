import type { Parent, Root, RootContent } from "mdast";
import { matchInlineMath } from "./chatMath";

/** 单条公式允许的最大长度，与聊天侧 chatMath 保持一致。 */
const MAX_MATH_SOURCE = 4000;

/** 标记哪个 `<code>` 元素其实是一条公式，渲染端据此换成 KaTeX。 */
export const MATH_CLASS = "tlb-math";
export const MATH_DISPLAY_CLASS = "tlb-math-display";

interface MathHit {
  start: number;
  end: number;
  text: string;
  display: boolean;
}

/**
 * 在 `src[from..]` 里找下一处公式。块级 `$$…$$`（可跨行）先试，再退回行内 `$…$`。
 * 行内判定直接复用聊天侧的 matchInlineMath（不跨行、定界符内侧不能是空白），
 * 这样 "$100 到 200 元" 这类正文不会被当成公式。
 */
function scanMath(src: string, from: number): MathHit | null {
  let index = from;
  while (index < src.length) {
    const char = src[index];
    // 反斜杠转义的 \$ 不是定界符：跳过被转义的字符本身。
    if (char === "\\") {
      index += 2;
      continue;
    }
    if (char !== "$") {
      index += 1;
      continue;
    }
    // 块级：非贪婪配对到下一个 $$；含反引号时放弃，宁可保留原文也不切开行内代码。
    const fenced = /^\$\$([\s\S]*?)\$\$/.exec(src.slice(index));
    if (fenced) {
      const text = fenced[1].trim();
      if (text && text.length <= MAX_MATH_SOURCE && !text.includes("`")) {
        return { start: index, end: index + fenced[0].length, text, display: true };
      }
    }
    const inline = matchInlineMath(src.slice(index));
    if (inline) {
      return {
        start: index,
        end: index + inline.raw.length,
        text: inline.text,
        display: inline.displayMode,
      };
    }
    index += 1;
  }
  return null;
}

function mathNode(text: string, display: boolean): RootContent {
  return {
    type: "inlineCode",
    value: text,
    data: {
      hProperties: {
        className: display ? [MATH_CLASS, MATH_DISPLAY_CLASS] : [MATH_CLASS],
      },
    },
  };
}

function splitMath(value: string): RootContent[] {
  const nodes: RootContent[] = [];
  let cursor = 0;
  let hit = scanMath(value, cursor);
  while (hit) {
    if (hit.start > cursor) {
      nodes.push({ type: "text", value: value.slice(cursor, hit.start) });
    }
    nodes.push(mathNode(hit.text, hit.display));
    cursor = hit.end;
    hit = scanMath(value, cursor);
  }
  if (cursor < value.length) {
    nodes.push({ type: "text", value: value.slice(cursor) });
  }
  return nodes;
}

function rewriteChildren(parent: Parent): void {
  const next: RootContent[] = [];
  for (const child of parent.children) {
    if (child.type === "text") {
      next.push(...splitMath(child.value));
      continue;
    }
    // inlineCode / code / image 等叶子节点没有 children：写在代码里的 $ 必须原样保留。
    const nested = (child as { children?: RootContent[] }).children;
    if (Array.isArray(nested)) {
      rewriteChildren(child as Parent);
    }
    next.push(child);
  }
  parent.children = next;
}

/**
 * remark 插件：把正文里的 `$…$` / `$$…$$` 换成带标记的 inlineCode 节点。
 * 走标准 code 节点而不是自定义节点，是为了让 react-markdown 的组件映射保持公开契约。
 */
export function remarkChatMath() {
  return (tree: Root): void => {
    rewriteChildren(tree as Parent);
  };
}
