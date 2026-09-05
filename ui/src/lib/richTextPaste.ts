/**
 * 将转换后的 Markdown 交回 BlockNote/ProseMirror 的粘贴事务。
 *
 * pasteMarkdown 会在编辑器的实际 selection 处插入或替换内容；不能改用
 * insertBlocks(..., "after")，后者只接受块锚点，无法表达块内或跨块选区。
 */
export function pasteMarkdownAtSelection(
  editor: { pasteMarkdown: (markdown: string) => unknown },
  markdown: string,
): void {
  editor.pasteMarkdown(markdown);
}
