import { convertFileSrc } from "@tauri-apps/api/core";
import { api } from "./tauri";

const TEXT_EXTENSIONS = new Set(["txt", "md", "markdown", "csv", "json", "log"]);

export function referenceFileKind(
  path: string,
): "pdf" | "word" | "text" | "image" | "html" | "unsupported" {
  const ext = path.split(/[\\/]/).pop()?.split(".").pop()?.toLowerCase() ?? "";
  if (ext === "pdf") return "pdf";
  if (ext === "docx") return "word";
  if (ext === "html" || ext === "htm") return "html";
  if (TEXT_EXTENSIONS.has(ext)) return "text";
  if (["png", "jpg", "jpeg", "gif", "webp", "svg"].includes(ext)) return "image";
  return "unsupported";
}

export function formatReferenceError(err: unknown): string {
  if (typeof err === "string") return err;
  if (err instanceof Error) return err.message;
  return "材料预览失败";
}

export async function stageReferenceFile(path: string): Promise<string> {
  return api.stageReferenceFile(path);
}

export async function prepareLocalHtmlReference(path: string): Promise<string> {
  const resolved = await api.prepareReferenceHtml(path);
  return convertFileSrc(resolved);
}

export async function fetchStagedArrayBuffer(stagedPath: string): Promise<ArrayBuffer> {
  const response = await fetch(convertFileSrc(stagedPath));
  if (!response.ok) {
    throw new Error(`材料读取失败（${response.status}）`);
  }
  return response.arrayBuffer();
}

export async function fetchStagedText(stagedPath: string): Promise<string> {
  const response = await fetch(convertFileSrc(stagedPath));
  if (!response.ok) {
    throw new Error(`材料读取失败（${response.status}）`);
  }
  return response.text();
}
