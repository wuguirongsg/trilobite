// 自定义 slash 菜单项（媒体块 mermaid/d2/math/excalidraw + 布局多列 + 写作注释）。
// 从 Editor.tsx 抽离，行为保持一致。tr 为 i18n 翻译函数，editor 为 BlockNote 实例。

import type { TFunction } from "../../i18n";
import { WRITING_COMMENT_BLOCK_TYPE } from "../../lib/blocks/WritingCommentBlock";
import { SQL_QUERY_BLOCK_TYPE } from "../../lib/blocks/SqlQueryBlock";
import { buildPluginSlashItems } from "../../lib/plugin";

/* eslint-disable @typescript-eslint/no-explicit-any */
export function buildCustomSlashItems(editor: any, tr: TFunction): any[] {
  return [
    {
      title: tr("slash_menu.mermaid_title"),
      onItemClick: () => {
        const block = editor.getTextCursorPosition().block;
        editor.replaceBlocks([block], [{ type: "mermaid", props: { content: "" } }]);
      },
      aliases: ["mermaid", "/mermaid", "diagram", "flow", "图表", "流程图"],
      group: tr("slash_menu.group_media"),
      icon: <span className="text-base">📊</span>,
      hint: tr("slash_menu.mermaid_hint"),
    },
    {
      title: tr("slash_menu.d2_title"),
      onItemClick: () => {
        const block = editor.getTextCursorPosition().block;
        editor.replaceBlocks([block], [{ type: "d2", props: { content: "" } }]);
      },
      aliases: ["d2", "/d2", "architecture", "diagram", "架构图", "系统图"],
      group: tr("slash_menu.group_media"),
      icon: <span className="text-base">◆</span>,
      hint: tr("slash_menu.d2_hint"),
    },
    {
      title: tr("slash_menu.math_title"),
      onItemClick: () => {
        const block = editor.getTextCursorPosition().block;
        editor.replaceBlocks([block], [{ type: "mathBlock", props: { formula: "" } }]);
      },
      aliases: ["math", "/math", "latex", "formula", "equation", "katex", "公式", "数学"],
      group: tr("slash_menu.group_media"),
      icon: <span className="text-base">∑</span>,
      hint: tr("slash_menu.math_hint"),
    },
    {
      title: tr("slash_menu.video_title"),
      onItemClick: () => {
        const block = editor.getTextCursorPosition().block;
        editor.replaceBlocks([block], [{ type: "video", props: { src: "" } }]);
      },
      aliases: ["video", "/video", "mp4", "movie", "视频", "影片"],
      group: tr("slash_menu.group_media"),
      icon: <span className="text-base">🎬</span>,
      hint: tr("slash_menu.video_hint"),
    },
    ...buildPluginSlashItems({ editor, tr }),
    {
      title: tr("slash_menu.two_cols_title"),
      onItemClick: () => {
        const block = editor.getTextCursorPosition().block;
        editor.replaceBlocks([block], [{ type: "columns", props: { cols: "2", col1: "", col2: "", col3: "" } }]);
      },
      aliases: ["columns", "two columns", "2col", "/2col", "两列", "双列", "并排", "分栏"],
      group: tr("slash_menu.group_layout"),
      icon: <span className="text-base">⬛⬛</span>,
      hint: tr("slash_menu.two_cols_hint"),
    },
    {
      title: tr("slash_menu.three_cols_title"),
      onItemClick: () => {
        const block = editor.getTextCursorPosition().block;
        editor.replaceBlocks([block], [{ type: "columns", props: { cols: "3", col1: "", col2: "", col3: "" } }]);
      },
      aliases: ["three columns", "3col", "/3col", "三列", "三栏"],
      group: tr("slash_menu.group_layout"),
      icon: <span className="text-base">⬛⬛⬛</span>,
      hint: tr("slash_menu.three_cols_hint"),
    },
    {
      title: tr("slash_menu.writing_comment_title"),
      onItemClick: () => {
        const block = editor.getTextCursorPosition().block;
        editor.replaceBlocks([block], [{ type: WRITING_COMMENT_BLOCK_TYPE, props: { text: "" } }]);
      },
      aliases: ["comment", "/comment", "note", "draft", "注释", "批注", "构思", "梗概"],
      group: tr("slash_menu.group_writing"),
      icon: <span className="text-base">💬</span>,
      hint: tr("slash_menu.writing_comment_hint"),
    },
    {
      title: tr("slash_menu.sql_query_title"),
      onItemClick: () => {
        const block = editor.getTextCursorPosition().block;
        editor.replaceBlocks(
          [block],
          [{ type: SQL_QUERY_BLOCK_TYPE, props: { dbId: "", sql: "", snapshot: "" } }],
        );
      },
      aliases: [
        "sql",
        "/sql",
        "query",
        "database",
        "table",
        "数据查询",
        "数据库",
        "sql查询",
        "查询",
      ],
      group: tr("slash_menu.group_data"),
      icon: <span className="text-base">▦</span>,
      hint: tr("slash_menu.sql_query_hint"),
    },
  ];
}
