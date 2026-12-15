import { isVideoFile } from "../../lib/fileKind";
import { parseVideoPayload, type VideoDirectiveSpec } from "../../lib/videoBlocks";

export type ChatDiagramLang = "mermaid" | "d2";

/** :::video 围栏或独立一行视频链接解析出来的播放器参数。 */
export type ChatVideoSpec = VideoDirectiveSpec;

export type ChatMarkdownSegment =
  | { kind: "md"; text: string }
  | { kind: "diagram"; lang: ChatDiagramLang; text: string; pending?: boolean }
  | ({ kind: "video"; pending?: boolean } & ChatVideoSpec);

const DIAGRAM_OPEN = /^```(mermaid|d2)\b/;
const FENCE_CLOSE = /^```\s*$/;
const VIDEO_OPEN = /^:::video\s*(.*)$/;
const VIDEO_CLOSE = /^:::\s*$/;
// 独立一行的 Markdown 图片/链接，目标指向视频文件（如 ![演示](video/demo.mp4)）。
const STANDALONE_LINK = /^!?\[([^\]]*)\]\(\s*([^)\s]+)(?:\s+"[^"]*")?\s*\)\s*$/;

function stripQuery(target: string): string {
  return target.split("#", 1)[0].split("?", 1)[0];
}

/**
 * Split chat markdown so ```mermaid / ```d2 fences and :::video blocks
 * can render as dedicated components instead of raw text.
 */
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
    const line = lines[i];

    const open = DIAGRAM_OPEN.exec(line);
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

    const video = VIDEO_OPEN.exec(line);
    if (video) {
      const start = i;
      const payloadLines: string[] = [];
      if (video[1].trim()) payloadLines.push(video[1].trim());
      i += 1;
      let closed = false;
      while (i < lines.length) {
        if (VIDEO_CLOSE.test(lines[i])) {
          closed = true;
          i += 1;
          break;
        }
        payloadLines.push(lines[i]);
        i += 1;
      }
      const spec = closed ? parseVideoPayload(payloadLines.join("\n")) : null;
      if (spec) {
        flushPlain();
        segments.push({ kind: "video", ...spec, pending: false });
      } else {
        // 围栏还没闭合（流式输出中）或载荷非法：保留原文本，闭合后再解析。
        for (let k = start; k < i; k++) plain.push(lines[k]);
      }
      continue;
    }

    const link = STANDALONE_LINK.exec(line.trim());
    if (link && isVideoFile(stripQuery(link[2]))) {
      flushPlain();
      const alt = link[1].trim();
      segments.push({ kind: "video", src: link[2], caption: alt || undefined, pending: false });
      i += 1;
      continue;
    }

    plain.push(line);
    i += 1;
  }
  flushPlain();
  return segments;
}
