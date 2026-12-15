/**
 * :::video 围栏指令的解析（REQ-341/342）。
 *
 * 视频生成工具（generate_video_script）把播放器参数写成：
 *
 *   :::video
 *   {"src": "video/demo/video.mp4", "width": 1024, "height": 768, "caption": "…"}
 *   :::
 *
 * 对话与工作区 Markdown 预览都要能把它渲染成播放器，所以解析放在 lib 里共用。
 */

export interface VideoDirectiveSpec {
  src: string;
  caption?: string;
  width?: number;
  height?: number;
}

const VIDEO_OPEN = /^:::video\s*(.*)$/;
const VIDEO_CLOSE = /^:::\s*$/;

/** 解析围栏里的 JSON 载荷；解析不出来返回 null（调用方退回普通文本）。 */
export function parseVideoPayload(payload: string, captionFallback?: string): VideoDirectiveSpec | null {
  const raw = payload.trim();
  if (!raw) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!parsed || typeof parsed !== "object") return null;
  const record = parsed as Record<string, unknown>;
  const src = typeof record.src === "string" ? record.src.trim() : "";
  if (!src) return null;
  const asNumber = (value: unknown): number | undefined =>
    typeof value === "number" && Number.isFinite(value) && value > 0 ? value : undefined;
  const caption =
    typeof record.caption === "string" && record.caption.trim()
      ? record.caption.trim()
      : captionFallback;
  return { src, caption, width: asNumber(record.width), height: asNumber(record.height) };
}

export type VideoMarkdownBlock =
  | { kind: "md"; text: string }
  | ({ kind: "video" } & VideoDirectiveSpec);

/**
 * 只把 :::video 围栏拆出来，其余 Markdown 原样保留（交给各自的 Markdown 渲染器）。
 * 未闭合或载荷非法时按普通文本保留，流式输出过程中不会丢掉原文。
 */
export function splitVideoBlocks(markdown: string): VideoMarkdownBlock[] {
  if (!markdown) return [];
  const lines = markdown.split(/\r?\n/);
  const blocks: VideoMarkdownBlock[] = [];
  let plain: string[] = [];
  let i = 0;

  const flushPlain = () => {
    if (plain.length === 0) return;
    blocks.push({ kind: "md", text: plain.join("\n") });
    plain = [];
  };

  while (i < lines.length) {
    const open = VIDEO_OPEN.exec(lines[i]);
    if (!open) {
      plain.push(lines[i]);
      i += 1;
      continue;
    }
    const start = i;
    const payloadLines: string[] = [];
    if (open[1].trim()) payloadLines.push(open[1].trim());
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
      blocks.push({ kind: "video", ...spec });
    } else {
      for (let k = start; k < i; k++) plain.push(lines[k]);
    }
  }
  flushPlain();
  return blocks;
}
