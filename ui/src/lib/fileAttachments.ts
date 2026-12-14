/**
 * 文件路径 → 附件描述（REQ-COMP-ATTACH）。
 *
 * 附件只传路径与身份，字节留在磁盘上由后端读：前端不做 base64，也就不会
 * 出现「界面里一份、后端读另一份」的偏差。MIME 表是全应用唯一一份，
 * 主对话输入框与机器人气泡共用，避免两边对同一个扩展名给出不同结论。
 */

export interface PickedAttachment {
  path: string;
  name: string;
  mimeType: string;
}

const MIME_BY_EXT: Record<string, string> = {
  pdf: "application/pdf",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  doc: "application/msword",
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  xls: "application/vnd.ms-excel",
  pptx: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  ppt: "application/vnd.ms-powerpoint",
  txt: "text/plain",
  md: "text/markdown",
  csv: "text/csv",
  json: "application/json",
  yaml: "application/yaml",
  yml: "application/yaml",
  js: "application/javascript",
  ts: "application/typescript",
  html: "text/html",
  css: "text/css",
  sh: "application/x-sh",
  log: "text/plain",
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  gif: "image/gif",
  webp: "image/webp",
  bmp: "image/bmp",
  svg: "image/svg+xml",
  // 视频（REQ-330）：主对话可直接附加视频，由 sidecar 抽帧交给视觉模型。
  mp4: "video/mp4",
  m4v: "video/x-m4v",
  mov: "video/quicktime",
  webm: "video/webm",
  mkv: "video/x-matroska",
  avi: "video/x-msvideo",
  flv: "video/x-flv",
  wmv: "video/x-ms-wmv",
  mpg: "video/mpeg",
  mpeg: "video/mpeg",
  "3gp": "video/3gpp",
};

export function guessMime(path: string): string {
  const ext = path.split(".").pop()?.toLowerCase() ?? "";
  return MIME_BY_EXT[ext] ?? "application/octet-stream";
}

export function describePaths(paths: readonly string[]): PickedAttachment[] {
  return paths
    .filter((path) => path.trim().length > 0)
    .map((path) => ({
      path,
      name: path.split(/[\\/]/).pop() || path,
      mimeType: guessMime(path),
    }));
}

/** 同一个文件拖两次不该变成两份附件：按路径去重，保留首次出现的顺序。 */
export function mergeAttachments(
  current: readonly PickedAttachment[],
  incoming: readonly PickedAttachment[],
  limit: number,
): PickedAttachment[] {
  const seen = new Set(current.map((item) => item.path));
  const merged = [...current];
  for (const item of incoming) {
    if (merged.length >= limit) break;
    if (seen.has(item.path)) continue;
    seen.add(item.path);
    merged.push(item);
  }
  return merged;
}
