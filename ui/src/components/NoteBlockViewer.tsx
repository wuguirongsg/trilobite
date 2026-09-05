import { BlockNoteView } from "@blocknote/mantine";
import { useCreateBlockNote } from "@blocknote/react";
import { useEffect } from "react";
import { noteBlockSchema } from "../lib/noteBlockSchema";
import { useThemeStore } from "../stores/themeStore";

interface Props {
  blocknoteContent: string;
}

export function NoteBlockViewer({ blocknoteContent }: Props) {
  const { resolved: theme } = useThemeStore();

  const editor = useCreateBlockNote({ schema: noteBlockSchema });

  useEffect(() => {
    if (!blocknoteContent) return;
    try {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const blocks = JSON.parse(blocknoteContent) as any[];
      editor.replaceBlocks(editor.document, blocks);
    } catch {
      // JSON 无效则不操作
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [blocknoteContent]);

  return (
    <BlockNoteView
      editor={editor}
      editable={false}
      theme={theme}
      slashMenu={false}
      linkToolbar={false}
    />
  );
}
