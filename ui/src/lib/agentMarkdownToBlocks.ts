import { marked } from "marked";
import { hydrateInlineMathInBlocks } from "./hydrateInlineMath";
import { createPluginBlockFromAgentFence } from "./plugin";
import {
  SQL_QUERY_BLOCK_TYPE,
  parseSqlQueryFenceContent,
} from "./blocks/SqlQueryBlock";
import { wikiLinksToMarkdownLinks } from "./wikiLinks";

/**
 * 将 agent 输出的扩展 Markdown 转换为 BlockNote Block 数组。
 *
 * 支持的自定义块语法（方案 A）：
 *   ```mermaid ... ```              → MermaidBlock
 *   ```d2 ... ```                   → D2Block
 *   ```excalidraw ... ```           → ExcalidrawBlock（空占位，内容忽略）
 *   ```mermaid-excalidraw ... ```   → ExcalidrawBlock（Mermaid 自动转 Excalidraw scene）
 *   ```sql-query ... ```            → SqlQueryBlock（dbId + sql + snapshot）
 *   $$\n...\n$$  或  $$ formula $$  → MathBlock
 *   $formula$                         → mathInline（plain 段解析后 hydrate）
 *   :::columns{N}\n...\n:::         → ColumnsBlock（列间用 ||| 分隔）
 *   :::excalidraw:::                → ExcalidrawBlock（旧写法，兼容保留）
 *
 * 其余内容交给 BlockNote 原生 tryParseMarkdownToBlocks 处理。
 */

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type AnyEditor = any;
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Block = any;

type Segment =
  | { kind: "plain"; text: string }
  | { kind: "mermaid"; content: string }
  | { kind: "d2"; content: string }
  | { kind: "math"; formula: string }
  | { kind: "columns"; cols: string; colTexts: string[] }
  | { kind: "excalidraw" }
  | { kind: "mermaid-excalidraw"; code: string }
  | { kind: "table"; markdown: string }
  | { kind: "video"; src: string; width: number; height: number; caption?: string }
  | { kind: "sql-query"; content: string };

// 独占一行的图片后紧跟非空行时，BlockNote 的 markdown 解析器会把两者合并成同一段落，
// 图片语法退化成纯文本、不再是可渲染的 image block。CommonMark 里只有空行才是段落分隔，
// 单个换行是软换行，所以这里补一个空行强制断段。
const STANDALONE_IMAGE_LINE = /^\s*!\[[^\]]*\]\([^)]+\)\s*$/;

function ensureBlankLineAfterStandaloneImages(markdown: string): string {
  const lines = markdown.split(/\r?\n/);
  const result: string[] = [];
  for (let i = 0; i < lines.length; i++) {
    result.push(lines[i]);
    const next = lines[i + 1];
    if (STANDALONE_IMAGE_LINE.test(lines[i]) && next !== undefined && next.trim() !== "") {
      result.push("");
    }
  }
  return result.join("\n");
}

function segmentMarkdown(markdown: string): Segment[] {
  const lines = ensureBlankLineAfterStandaloneImages(markdown).split(/\r?\n/);
  const segments: Segment[] = [];
  const plainLines: string[] = [];
  let i = 0;

  const flushPlain = () => {
    const text = plainLines.join("\n").trim();
    if (text) segments.push({ kind: "plain", text });
    plainLines.length = 0;
  };

  while (i < lines.length) {
    const line = lines[i];

    // ```mermaid, ```d2, ```excalidraw, ```mermaid-excalidraw, ```sql-query
    const codeFenceMatch =
      /^```(mermaid-excalidraw|mermaid|d2|excalidraw|sql-query)\s*$/.exec(line);
    if (codeFenceMatch) {
      flushPlain();
      const lang = codeFenceMatch[1] as
        | "mermaid"
        | "d2"
        | "excalidraw"
        | "mermaid-excalidraw"
        | "sql-query";
      const contentLines: string[] = [];
      i++;
      while (i < lines.length && lines[i] !== "```") {
        contentLines.push(lines[i]);
        i++;
      }
      i++; // skip closing ```
      if (lang === "excalidraw") {
        segments.push({ kind: "excalidraw" });
      } else if (lang === "mermaid-excalidraw") {
        segments.push({ kind: "mermaid-excalidraw", code: contentLines.join("\n") });
      } else if (lang === "sql-query") {
        segments.push({ kind: "sql-query", content: contentLines.join("\n") });
      } else {
        segments.push({ kind: lang, content: contentLines.join("\n") });
      }
      continue;
    }

    // $$ (math block) — 两种写法：
    //   多行：$$ 独占一行，公式换行，再 $$ 结束
    //   单行：$$ formula $$ 全在一行
    const singleLineMath = /^\$\$(.+)\$\$$/.exec(line.trim());
    if (singleLineMath) {
      flushPlain();
      segments.push({ kind: "math", formula: singleLineMath[1].trim() });
      i++;
      continue;
    }
    if (line.trim() === "$$") {
      flushPlain();
      const contentLines: string[] = [];
      i++;
      while (i < lines.length && lines[i].trim() !== "$$") {
        contentLines.push(lines[i]);
        i++;
      }
      i++; // skip closing $$
      segments.push({ kind: "math", formula: contentLines.join("\n") });
      continue;
    }

    // :::columns{N}
    const columnsMatch = /^:::columns\{(\d)\}\s*$/.exec(line);
    if (columnsMatch) {
      flushPlain();
      const cols = columnsMatch[1];
      const contentLines: string[] = [];
      i++;
      while (i < lines.length && lines[i].trim() !== ":::") {
        contentLines.push(lines[i]);
        i++;
      }
      i++; // skip :::
      const colTexts = contentLines.join("\n").split(/\n\|\|\|\n/);
      segments.push({ kind: "columns", cols, colTexts });
      continue;
    }

    // :::excalidraw:::
    if (line.trim() === ":::excalidraw:::") {
      flushPlain();
      segments.push({ kind: "excalidraw" });
      i++;
      continue;
    }

    // :::video{"src":"..."}
    const videoMatch = /^:::video\s*(\{.*\})?\s*$/.exec(line.trim());
    if (videoMatch) {
      flushPlain();
      const jsonStr = videoMatch[1] || "";
      let src = "";
      let width = 1024;
      let height = 768;
      let caption = "";
      if (jsonStr) {
        try {
          const data = JSON.parse(jsonStr);
          src = data.src || "";
          width = Number(data.width) || 1024;
          height = Number(data.height) || 768;
          caption = data.caption || "";
        } catch {
          // JSON 解析失败则继续读取围栏内容
        }
      }
      // 读取围栏内剩余内容（如 JSON 不完整时）
      const contentLines: string[] = [];
      i++;
      while (i < lines.length && lines[i].trim() !== ":::") {
        contentLines.push(lines[i]);
        i++;
      }
      i++; // skip :::
      // 如果 JSON 已包含所有信息，直接使用；否则尝试解析围栏内容
      if (!src && contentLines.length > 0) {
        try {
          const data = JSON.parse(contentLines.join("\n").trim());
          src = data.src || "";
          width = Number(data.width) || 1024;
          height = Number(data.height) || 768;
          caption = data.caption || "";
        } catch {
          // 忽略解析错误
        }
      }
      if (src) {
        segments.push({ kind: "video", src, width, height, caption });
      }
      continue;
    }

    // GFM 表格：首行 | ... |，次行为分隔行 | --- | --- |
    // tryParseMarkdownToBlocks 会把表格降级成普通段落，所以单独处理
    if (
      /^\s*\|.+\|/.test(line) &&
      i + 1 < lines.length &&
      /^\s*\|[\s\-:|]+\|/.test(lines[i + 1]) &&
      lines[i + 1].includes("-")
    ) {
      flushPlain();
      const tableLines: string[] = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) {
        tableLines.push(lines[i]);
        i++;
      }
      segments.push({ kind: "table", markdown: tableLines.join("\n") });
      continue;
    }

    plainLines.push(line);
    i++;
  }

  flushPlain();
  return segments;
}

function customSegmentToBlock(segment: Exclude<Segment, { kind: "plain" }>): Block {
  switch (segment.kind) {
    case "mermaid":
      return { type: "mermaid", props: { content: segment.content }, content: [], children: [] };
    case "d2":
      return { type: "d2", props: { content: segment.content }, content: [], children: [] };
    case "math":
      return { type: "mathBlock", props: { formula: segment.formula }, content: [], children: [] };
    case "columns": {
      const props: Record<string, string> = { cols: segment.cols };
      segment.colTexts.slice(0, 3).forEach((text, idx) => {
        props[`col${idx + 1}`] = marked.parse(text.trim()) as string;
      });
      return { type: "columns", props, content: [], children: [] };
    }
    case "excalidraw":
      return { type: "excalidraw", props: { data: "" }, content: [], children: [] };
    case "video":
      return { type: "video", props: { src: segment.src, width: segment.width, height: segment.height, caption: segment.caption || "" }, content: [], children: [] };
    case "sql-query": {
      const payload = parseSqlQueryFenceContent(segment.content);
      return {
        type: SQL_QUERY_BLOCK_TYPE,
        props: {
          dbId: payload.dbId,
          sql: payload.sql,
          snapshot: payload.snapshot ? JSON.stringify(payload.snapshot) : "",
        },
        content: [],
        children: [],
      };
    }
  }
}

// 每个 plain 分块的最大行数；超出则分批处理并在批次间让出主线程
const PARSE_CHUNK_LINES = 150;

type FenceMarker = { char: "`" | "~"; length: number };

function openingFenceMarker(line: string): FenceMarker | null {
  const match = /^(?: {0,3})(`{3,}|~{3,})/.exec(line);
  if (!match) return null;
  const marker = match[1];
  return { char: marker[0] as "`" | "~", length: marker.length };
}

function closesFence(line: string, marker: FenceMarker): boolean {
  const trimmed = line.trim();
  const fence = marker.char.repeat(marker.length);
  if (!trimmed.startsWith(fence)) return false;
  return new RegExp(`^\\${marker.char}{${marker.length},}\\s*$`).test(trimmed);
}

export function splitPlainMarkdownForParsing(text: string, maxLines = PARSE_CHUNK_LINES): string[] {
  const lines = text.split("\n");
  const chunks: string[] = [];
  let current: string[] = [];
  let activeFence: FenceMarker | null = null;

  for (const line of lines) {
    current.push(line);

    if (activeFence) {
      if (closesFence(line, activeFence)) {
        activeFence = null;
      }
    } else {
      activeFence = openingFenceMarker(line);
    }

    if (!activeFence && current.length >= maxLines) {
      chunks.push(current.join("\n"));
      current = [];
    }
  }

  if (current.length > 0) {
    chunks.push(current.join("\n"));
  }
  return chunks;
}

async function parsePlainSegment(editor: AnyEditor, text: string): Promise<Block[]> {
  const chunks = splitPlainMarkdownForParsing(text);
  if (chunks.length <= 1) {
    const blocks = await Promise.resolve(
      editor.tryParseMarkdownToBlocks(text) as Block[] | Promise<Block[]>,
    );
    return Array.isArray(blocks) ? blocks : [];
  }

  const result: Block[] = [];
  for (const chunk of chunks) {
    // 让出主线程，防止 UI 冻结
    await new Promise<void>((r) => setTimeout(r, 0));
    const blocks = await Promise.resolve(
      editor.tryParseMarkdownToBlocks(chunk) as Block[] | Promise<Block[]>,
    );
    result.push(...(Array.isArray(blocks) ? blocks : []));
  }
  return result;
}

export async function agentMarkdownToBlocks(
  editor: AnyEditor,
  markdown: string,
): Promise<Block[]> {
  const segments = segmentMarkdown(markdown);
  const result: Block[] = [];

  for (const segment of segments) {
    if (segment.kind === "plain") {
      result.push(...(await parsePlainSegment(editor, wikiLinksToMarkdownLinks(segment.text))));
    } else if (segment.kind === "excalidraw") {
      const block = await createPluginBlockFromAgentFence({ lang: "excalidraw", code: "" });
      if (block) result.push(block);
    } else if (segment.kind === "mermaid-excalidraw") {
      const block = await createPluginBlockFromAgentFence({
        lang: "mermaid-excalidraw",
        code: segment.code,
      });
      result.push(block ?? { type: "mermaid", props: { content: segment.code }, content: [], children: [] });
    } else if (segment.kind === "video") {
      result.push(customSegmentToBlock(segment));
    } else if (segment.kind === "table") {
      // tryParseMarkdownToBlocks 会把 GFM 表格降级成段落，改用 tryParseHTMLToBlocks
      const html = marked.parse(wikiLinksToMarkdownLinks(segment.markdown)) as string;
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const blocks = (editor as any).tryParseHTMLToBlocks(html) as Block[];
      result.push(...(Array.isArray(blocks) ? blocks : []));
    } else {
      result.push(customSegmentToBlock(segment));
    }
  }

  return hydrateInlineMathInBlocks(result);
}
