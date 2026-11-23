import { invoke } from "@tauri-apps/api/core";

export interface BrowserBounds { x: number; y: number; width: number; height: number }
export interface BrowserPageEvent { kind: "loading" | "loaded" | "title" | "notice"; value: string }
export type ManualAction = "back" | "forward" | "reload" | "demo";

/** Mirrors `BrowserOpenOutcome` in src-tauri/src/cef_helper.rs. */
export interface BrowserOpenOutcome {
  backend: "cef" | "webkit-fallback";
  running: boolean;
  helper?: string | null;
  origin?: string | null;
  reason?: string | null;
  searched?: string[];
}

export function normalizeBrowserUrl(input: string): string {
  const trimmed = input.trim();
  if (!trimmed) throw new Error("请输入网址");
  const hasScheme = /^[a-z][a-z\d+.-]*:/i.test(trimmed);
  // A dotted hostname followed by :port is not a URL scheme.
  const hostnamePort = /^[\w.-]+\.[a-z]+:\d+(?:\/|$)/i.test(trimmed);
  const url = new URL(!hasScheme || hostnamePort ? `https://${trimmed}` : trimmed);
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) {
    throw new Error("仅支持不含账号密码的 HTTP/HTTPS 网址");
  }
  if (url.href.length > 4096) throw new Error("网址过长");
  return url.href;
}

export const browserClient = {
  open: (locale?: string) => invoke<BrowserOpenOutcome>("open_cef_browser_workspace", { locale: locale ?? "en-US" }),
  status: () => invoke<BrowserOpenOutcome>("browser_backend_status"),
  attach: (bounds: BrowserBounds, viewportHeight: number) => invoke<string>("browser_attach", { bounds, viewportHeight }),
  navigate: (url: string) => invoke<void>("browser_navigate", { url }),
  action: (action: ManualAction) => invoke<void>("browser_manual_action", { action }),
};
