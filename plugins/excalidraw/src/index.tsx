import type { InkStaticBlockPlugin } from "@inknote/plugin-sdk";
import { ExcalidrawBlock, exportExcalidrawDataToSvg, parseExcalidrawData } from "./ExcalidrawBlock";

/* eslint-disable @typescript-eslint/no-explicit-any */

const BLOCK_TYPE = "excalidraw";
const PLACEHOLDER = "<!-- excalidraw (visual content in blocknote_content) -->";
const AGENT_NOTE_FORMAT_PROMPT = [
  "**Mermaid vs Excalidraw 区别（重要）**",
  "- ```mermaid``` — 渲染为**矢量流程图**，不可手动编辑图形元素，适合自动化场景",
  "- ```mermaid-excalidraw``` — 渲染为**可编辑的手绘画板**，用户可拖动节点、修改样式，适合需要用户二次编辑的场景",
  "- 用户明确说\"用 mermaid-excalidraw\"或\"手绘图\"时，**必须使用 mermaid-excalidraw 围栏**，绝对不能用普通 mermaid",
  "",
  "**Excalidraw 手绘图（从 Mermaid 自动生成）** — 用 mermaid-excalidraw 围栏，写法与 mermaid 完全相同：",
  "````",
  "```mermaid-excalidraw",
  "graph TD",
  "  用户 --> 服务器 --> 数据库",
  "```",
  "````",
  "转换后用户可在画板中继续手动编辑。若只需占位空画板，用：",
  "````",
  "```excalidraw",
  "```",
  "````",
].join("\n");

async function mermaidToExcalidrawBlock(code: string): Promise<any> {
  try {
    const [{ parseMermaidToExcalidraw }, { convertToExcalidrawElements }] = await Promise.all([
      import("@excalidraw/mermaid-to-excalidraw"),
      import("@excalidraw/excalidraw"),
    ]);
    const { elements: skeletons, files } = await parseMermaidToExcalidraw(code);
    const elements = convertToExcalidrawElements(skeletons, { regenerateIds: true });
    if (!elements.length) {
      console.warn("[mermaid-excalidraw] conversion produced 0 elements, falling back to mermaid");
      return { type: "mermaid", props: { content: code }, content: [], children: [] };
    }
    const data = JSON.stringify({ elements, files: files ?? {} });
    return { type: BLOCK_TYPE, props: { data }, content: [], children: [] };
  } catch (err) {
    console.warn("[mermaid-excalidraw] conversion failed, falling back to mermaid:", err);
    return { type: "mermaid", props: { content: code }, content: [], children: [] };
  }
}

const excalidrawPlugin: InkStaticBlockPlugin = {
  manifest: {
    id: "inknote.excalidraw",
    blockType: BLOCK_TYPE,
    name: "Excalidraw",
    version: "0.1.0",
    apiVersion: "0.1",
    kind: "static-block",
    main: "index.js",
    source: "bundled",
    defaultEnabled: true,
    description: "Hand-drawn canvas block for sketches, diagrams, and editable Mermaid conversions.",
  },
  blockSpec: ExcalidrawBlock,
  agentPrompt: {
    noteFormat: AGENT_NOTE_FORMAT_PROMPT,
  },
  slashItems: ({ editor, tr }) => [
    {
      title: tr("slash_menu.excalidraw_title"),
      onItemClick: () => {
        const block = editor.getTextCursorPosition().block;
        editor.replaceBlocks([block], [{ type: BLOCK_TYPE, props: { data: "" } }]);
      },
      aliases: ["excalidraw", "draw", "sketch", "canvas", "画板", "绘图"],
      group: tr("slash_menu.group_media"),
      icon: <span className="text-base">✏️</span>,
      hint: tr("slash_menu.excalidraw_hint"),
    },
  ],
  codeFence: ({ lang }) => {
    if (lang !== BLOCK_TYPE) return null;
    return { type: BLOCK_TYPE, props: { data: "" } };
  },
  agentFence: ({ lang, code }) => {
    if (lang === BLOCK_TYPE) {
      return { type: BLOCK_TYPE, props: { data: "" }, content: [], children: [] };
    }
    if (lang === "mermaid-excalidraw") {
      return mermaidToExcalidrawBlock(code);
    }
    return null;
  },
  serializeMarkdown: (block) => (block?.type === BLOCK_TYPE ? PLACEHOLDER : null),
  renderSnapshotHtml: async (block) => {
    const data = parseExcalidrawData(block.props?.data ?? "");
    const svg = await exportExcalidrawDataToSvg(data, "light");
    return `<div class="diagram-svg excalidraw-svg">${svg}</div>`;
  },
  toSearchText: () => "",
};

export default excalidrawPlugin;
export { ExcalidrawBlock };
