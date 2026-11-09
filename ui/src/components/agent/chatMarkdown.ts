export type ChatDiagramLang = "mermaid" | "d2";

export type ChatMarkdownSegment =
  | { kind: "md"; text: string }
  | { kind: "diagram"; lang: ChatDiagramLang; text: string; pending?: boolean };

const DIAGRAM_OPEN = /^```(mermaid|d2)\b/;
const FENCE_CLOSE = /^```\s*$/;

/** Split chat markdown so ```mermaid / ```d2 fences can render as diagrams. */
export function splitChatMarkdown(markdown: string): ChatMarkdownSegment[] {
  if (!markdown) return [];
  const lines = markdown.split(/\r?\n/);
  const segments: ChatMarkdownSegment[] = [];
  let plain: string[] = [];
  let i = 0;

  const flushPlain = () => {
    if (plain.length === 0) return;
    segments.push({ kind: "md", text: plain.join("\n") });
    plain = [];
  };

  while (i < lines.length) {
    const open = DIAGRAM_OPEN.exec(lines[i]);
    if (open) {
      flushPlain();
      const lang = open[1] as ChatDiagramLang;
      i += 1;
      const body: string[] = [];
      let closed = false;
      while (i < lines.length) {
        if (FENCE_CLOSE.test(lines[i])) {
          closed = true;
          i += 1;
          break;
        }
        body.push(lines[i]);
        i += 1;
      }
      segments.push({ kind: "diagram", lang, text: body.join("\n"), pending: !closed });
      continue;
    }
    plain.push(lines[i]);
    i += 1;
  }
  flushPlain();
  return segments;
}
