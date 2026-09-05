import { createExtension } from "@blocknote/core";
import { routeAppLink } from "./noteLinkRouting";
import { useNoteStore } from "../stores/noteStore";
import { useUiStore } from "../stores/uiStore";
import { createPluginBlockFromCodeFence } from "./plugin";
import { parseCompletedWikiLinkInput, wikiLinkHref } from "./wikiLinks";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type AnyEditor = any;

export const noteLinkClickExtension = createExtension({
  key: "noteLinkClick",
  mount({ dom, signal }) {
    const findHref = (event: Event) => {
      const target = event.target;
      if (!(target instanceof HTMLElement)) return undefined;
      const anchor = target.closest("a");
      const href = anchor?.getAttribute("href");
      return href && !href.startsWith("#") ? href : undefined;
    };

    const preventNativeLink = (event: Event) => {
      if (!findHref(event)) return;
      event.preventDefault();
      event.stopPropagation();
    };

    const routeLink = (event: Event) => {
      const href = findHref(event);
      if (!href) return;

      event.preventDefault();
      event.stopPropagation();

      const { notes, openNote } = useNoteStore.getState();
      const { setView } = useUiStore.getState();
      routeAppLink({ href, notes, openNote, setView });
    };

    dom.addEventListener("pointerdown", preventNativeLink, { capture: true, signal });
    dom.addEventListener("click", routeLink, { capture: true, signal });
  },
});

function getBlockText(block: { content: unknown }): string {
  if (!Array.isArray(block.content)) return "";
  return (block.content as Array<{ type: string; text?: string; content?: unknown[] }>)
    .flatMap((c) => {
      if (c.type === "text") return [c.text ?? ""];
      if (c.type === "link" && Array.isArray(c.content))
        return (c.content as Array<{ type: string; text?: string }>)
          .filter((lc) => lc.type === "text")
          .map((lc) => lc.text ?? "");
      return [];
    })
    .join("");
}

// `code` → inline code mark
export const inlineCodeExtension = createExtension({
  key: "markdownInlineCode",
  keyboardShortcuts: {
    "`": ({ editor }: { editor: AnyEditor }) => {
      const state = editor.prosemirrorState;
      const { from } = state.selection;
      const codeMark = state.schema.marks["code"];
      if (!codeMark) return false;

      const blockStart = state.doc.resolve(from).start();
      const textBefore: string = state.doc.textBetween(blockStart, from);

      // Match last unmatched opening backtick
      const match = /`([^`\n]+)$/.exec(textBefore);
      if (!match) return false;

      const matchStart = blockStart + match.index;
      const { tr } = state;
      tr.delete(matchStart, from).insert(
        matchStart,
        state.schema.text(match[1], [codeMark.create()])
      );
      // Move cursor to end of inserted text
      tr.setSelection(
        state.selection.constructor.near(tr.doc.resolve(matchStart + match[1].length))
      );
      editor.prosemirrorView.dispatch(tr);
      return true;
    },
  },
});

// [text](url) → link mark
export const inlineLinkExtension = createExtension({
  key: "markdownInlineLink",
  keyboardShortcuts: {
    ")": ({ editor }: { editor: AnyEditor }) => {
      const state = editor.prosemirrorState;
      const { from } = state.selection;
      const linkMark = state.schema.marks["link"];
      if (!linkMark) return false;

      const blockStart = state.doc.resolve(from).start();
      const textBefore: string = state.doc.textBetween(blockStart, from);

      // Match [text](url — closing ) not yet inserted
      const match = /\[([^\]\n]+)\]\(([^)\n]+)$/.exec(textBefore);
      if (!match) return false;

      const linkText = match[1];
      const linkHref = match[2];
      const matchStart = blockStart + match.index;

      const { tr } = state;
      tr.delete(matchStart, from).insert(
        matchStart,
        state.schema.text(linkText, [linkMark.create({ href: linkHref })])
      );
      tr.setSelection(
        state.selection.constructor.near(tr.doc.resolve(matchStart + linkText.length))
      );
      editor.prosemirrorView.dispatch(tr);
      return true;
    },
  },
});

// [[笔记标题]] / [[笔记标题|显示文字]] → InkNote 内部链接
export const wikiLinkExtension = createExtension({
  key: "wikiLink",
  keyboardShortcuts: {
    "]": ({ editor }: { editor: AnyEditor }) => {
      const state = editor.prosemirrorState;
      const { from, $from } = state.selection;
      const linkMark = state.schema.marks["link"];
      if (!linkMark || $from.marks().some((mark: { type: { name: string } }) => mark.type.name === "code")) {
        return false;
      }

      const blockStart = state.doc.resolve(from).start();
      const textBefore: string = state.doc.textBetween(blockStart, from);
      // The first closing bracket is already in the document; this shortcut handles the second.
      const match = parseCompletedWikiLinkInput(textBefore);
      if (!match) return false;

      const matchStart = blockStart + match.index;
      const { tr } = state;
      tr.delete(matchStart, from).insert(
        matchStart,
        state.schema.text(match.displayText, [linkMark.create({ href: wikiLinkHref(match.target) })]),
      );
      tr.setSelection(
        state.selection.constructor.near(tr.doc.resolve(matchStart + match.displayText.length)),
      );
      editor.prosemirrorView.dispatch(tr);
      return true;
    },
  },
});

// ```lang + Enter → codeBlock / mermaid / d2 / excalidraw
export const codeBlockExtension = createExtension({
  key: "markdownCodeBlock",
  keyboardShortcuts: {
    Enter: ({ editor }: { editor: AnyEditor }) => {
      const pos = editor.getTextCursorPosition();
      const block = pos.block;
      if (block.type !== "paragraph") return false;

      const text = getBlockText(block).trim();
      const match = /^```(\w*)$/.exec(text);
      if (!match) return false;

      const lang = match[1] || "plaintext";
      if (lang === "mermaid") {
        editor.replaceBlocks([block], [{ type: "mermaid", props: { content: "" } }]);
      } else if (lang === "d2") {
        editor.replaceBlocks([block], [{ type: "d2", props: { content: "" } }]);
      } else {
        const pluginBlock = createPluginBlockFromCodeFence({ lang, code: "" });
        if (pluginBlock) {
          editor.replaceBlocks([block], [pluginBlock]);
        } else {
          editor.replaceBlocks([block], [{ type: "codeBlock", props: { language: lang } }]);
        }
      }
      return true;
    },
  },
});

// $$ + Enter → mathBlock
export const mathBlockExtension = createExtension({
  key: "markdownMathBlock",
  keyboardShortcuts: {
    Enter: ({ editor }: { editor: AnyEditor }) => {
      const pos = editor.getTextCursorPosition();
      const block = pos.block;
      if (block.type !== "paragraph") return false;
      if (getBlockText(block).trim() !== "$$") return false;
      editor.replaceBlocks([block], [{ type: "mathBlock", props: { formula: "" } }]);
      return true;
    },
  },
});

// $formula$ → mathInline node（输入第二个 $ 时触发）
export const inlineMathExtension = createExtension({
  key: "markdownInlineMath",
  keyboardShortcuts: {
    "$": ({ editor }: { editor: AnyEditor }) => {
      const state = editor.prosemirrorState;
      const { from } = state.selection;
      const blockStart = state.doc.resolve(from).start();
      const textBefore: string = state.doc.textBetween(blockStart, from);

      // 匹配 $formula（前面有开启 $，公式非空，不跨行）
      const match = /(?:^|[^$])\$([^$\n]+)$/.exec(textBefore);
      if (!match) return false;

      const formula = match[1];
      const nodeType = state.schema.nodes["mathInline"];
      if (!nodeType) return false;

      // match.index 指向 $ 之前的字符（或行首），公式的 $ 在 match.index + match[0].length - formula.length - 1
      const dollarPos = blockStart + match.index + match[0].length - formula.length - 1;
      const node = nodeType.create({ formula });
      const { tr } = state;
      tr.delete(dollarPos, from).insert(dollarPos, node);
      tr.setSelection(
        state.selection.constructor.near(tr.doc.resolve(dollarPos + node.nodeSize))
      );
      editor.prosemirrorView.dispatch(tr);
      return true;
    },
  },
});

export const markdownExtensions = [
  noteLinkClickExtension,
  inlineCodeExtension,
  inlineLinkExtension,
  wikiLinkExtension,
  mathBlockExtension,
  inlineMathExtension,
  codeBlockExtension,
];
