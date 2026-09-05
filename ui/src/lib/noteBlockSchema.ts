import {
  BlockNoteSchema,
  createCodeBlockSpec,
  createPageBreakBlockSpec,
  defaultBlockSpecs,
  defaultInlineContentSpecs,
} from "@blocknote/core";
import { codeBlockOptions } from "@blocknote/code-block";
import { MermaidBlock } from "./blocks/MermaidBlock";
import { MathBlock } from "./blocks/MathBlock";
import { MathInline } from "./blocks/MathInline";
import { ColumnsBlock } from "./blocks/ColumnsBlock";
import { D2Block } from "./blocks/D2Block";
import { WritingCommentBlock } from "./blocks/WritingCommentBlock";
import { VideoBlock } from "./blocks/VideoBlock";
import { FileBlock } from "./blocks/FileBlock";
import { AudioBlock } from "./blocks/AudioBlock";
import { SqlQueryBlock } from "./blocks/SqlQueryBlock";
import { buildPluginBlockSpecs } from "./plugin";

// 插件启用/停用后本就要求重载应用，因此 schema 可安全地在模块级只创建一次。
export const noteBlockSchema = BlockNoteSchema.create({
  blockSpecs: {
    ...defaultBlockSpecs,
    file: FileBlock,
    audio: AudioBlock,
    codeBlock: createCodeBlockSpec(codeBlockOptions),
    mermaid: MermaidBlock,
    mathBlock: MathBlock,
    columns: ColumnsBlock,
    d2: D2Block,
    pageBreak: createPageBreakBlockSpec(),
    writingComment: WritingCommentBlock,
    video: VideoBlock,
    sqlQuery: SqlQueryBlock,
    ...buildPluginBlockSpecs(),
  },
  inlineContentSpecs: {
    ...defaultInlineContentSpecs,
    mathInline: MathInline,
  },
});
