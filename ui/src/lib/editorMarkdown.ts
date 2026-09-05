import { type Block } from "@blocknote/core";
import { colsToMarkdownTable } from "./blocks/ColumnsBlock";
import { WRITING_COMMENT_BLOCK_TYPE } from "./blocks/WritingCommentBlock";
import { videoBlockToMarkdown } from "./blocks/VideoBlock";
import {
  SQL_QUERY_BLOCK_TYPE,
  serializeSqlQueryMarkdown,
} from "./blocks/SqlQueryBlock";
import { serializePluginBlock } from "./plugin";
import { markdownLinksToWikiLinks } from "./wikiLinks";

// 将 BlockNote 块序列化为 Markdown，并对自定义块（mermaid/d2/数学/excalidraw/多列）
// 做专门处理。从 Editor.tsx 抽离，行为保持一致。

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type AnyEditor = any;

export async function blocksToMarkdownWithCustom(
  ed: AnyEditor,
  blocks: Block[]
): Promise<string> {
  const parts: string[] = [];
  for (const block of blocks) {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const b = block as any;
    const pluginMarkdown = serializePluginBlock(b);
    if (pluginMarkdown !== null) {
      parts.push(pluginMarkdown);
    } else if (b.type === "mermaid") {
      parts.push(`\`\`\`mermaid\n${b.props.content ?? ""}\n\`\`\``);
    } else if (b.type === "d2") {
      parts.push(`\`\`\`d2\n${b.props.content ?? ""}\n\`\`\``);
    } else if (b.type === "mathBlock") {
      parts.push(`$$\n${b.props.formula ?? ""}\n$$`);
    } else if (b.type === "columns") {
      const colCount = Number(b.props.cols ?? 2) as 2 | 3;
      const colData = ([b.props.col1, b.props.col2, b.props.col3] as string[]).slice(0, colCount);
      parts.push(colsToMarkdownTable(colData));
    } else if (b.type === "video") {
      parts.push(videoBlockToMarkdown({
        src: b.props.src ?? "",
        width: b.props.width ?? 1024,
        height: b.props.height ?? 768,
        caption: b.props.caption ?? "",
      }));
    } else if (b.type === SQL_QUERY_BLOCK_TYPE) {
      parts.push(
        serializeSqlQueryMarkdown({
          dbId: b.props.dbId ?? "",
          sql: b.props.sql ?? "",
          snapshot: b.props.snapshot ?? "",
        }),
      );
    } else if (b.type === WRITING_COMMENT_BLOCK_TYPE) {
      // 写作注释块仅存在于 blocknote_content，不进入 body / 导出 / 搜索
    } else {
      const md: string = await ed.blocksToMarkdownLossy([b]);
      if (md.trim()) parts.push(markdownLinksToWikiLinks(md.trim()));
    }
  }
  return parts.join("\n\n");
}
