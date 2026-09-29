import { open } from "@tauri-apps/plugin-shell";
import { api } from "./tauri";
import { useFileStore } from "../stores/fileStore";

type RouteFileLinkOptions = {
  href: string;
  openFile: (path: string) => Promise<boolean>;
  setView: (view: "workspace") => void;
};

function stripHashAndQuery(value: string): string {
  return value.split("#")[0].split("?")[0];
}

function decodeUrl(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

/// 把链接 href 规范化为 workspace 相对路径。
export function normalizeWorkspacePath(value: string): string {
  let path = value.trim();
  if (!path) return "";
  if (/^[a-z]:[\\/]/i.test(path) || /^\\\\/.test(path)) {
    return decodeUrl(stripHashAndQuery(path)).replace(/\\/g, "/");
  }

  if (/^[a-z][a-z0-9+.-]*:/i.test(path)) {
    try {
      const url = new URL(path);
      if (url.protocol === "https:" && url.hostname === "tlb.local") {
        path = url.pathname;
      } else if (url.protocol === "tlb:" && url.hostname === "note") {
        path = url.pathname;
      } else if (url.protocol === "file:") {
        const local = decodeUrl(url.pathname);
        return url.hostname && url.hostname !== "localhost"
          ? `//${url.hostname}${local}`
          : local.replace(/^\/([a-z]:\/)/i, "$1");
      } else if (url.protocol === "http:" || url.protocol === "https:" || url.protocol === "tauri:") {
        const host = decodeUrl(url.hostname);
        const pathname = decodeUrl(url.pathname);
        const pathLooksEmpty = pathname === "" || pathname === "/";
        const hostLooksLikeFile = host.endsWith(".md") || host === ".";
        path = pathLooksEmpty && hostLooksLikeFile ? host : pathname;
      }
    } catch {
      path = path.replace(/^[a-z][a-z0-9+.-]*:\/\/[^/]*/i, "");
    }
  }

  return decodeUrl(stripHashAndQuery(path))
    .replace(/^\/+/, "")
    .replace(/\/+$/, "")
    .replace(/^\.\//, "")
    .replace(/\\/g, "/");
}

export function isExternalHttpLink(href: string): boolean {
  return /^https?:\/\//i.test(href.trim());
}

/// 判断 href 是否可能指向 workspace 内的文件（相对路径或已知的本地协议）。
export function isLikelyWorkspaceFileHref(href: string): boolean {
  const value = href.trim();
  if (!value || value.startsWith("#")) return false;
  if (/^[a-z]:[\\/]/i.test(value) || /^\\\\/.test(value)) return true;
  if (!/^[a-z][a-z0-9+.-]*:/i.test(value)) return true;

  try {
    const url = new URL(value);
    if (url.protocol === "tlb:" || url.protocol === "file:" || url.protocol === "tauri:") return true;
    if (url.protocol !== "http:" && url.protocol !== "https:") return false;

    const host = url.hostname.toLowerCase();
    return host === "tlb.local"
      || host === "."
      || host === "localhost"
      || host.endsWith(".md")
      || normalizeWorkspacePath(value).endsWith(".md");
  } catch {
    return false;
  }
}

function isAbsoluteFilePath(path: string): boolean {
  return /^[a-z]:\//i.test(path) || path.startsWith("/");
}

/// Convert only a component child of the selected workspace. The Host still
/// verifies the resulting relative path and resolves any filesystem links.
export function relativeWorkspaceFilePath(path: string, root: string): string | null {
  const base = root.replace(/\\/g, "/").replace(/\/+$/, "");
  const target = path.replace(/\\/g, "/");
  if (!isAbsoluteFilePath(base) || !isAbsoluteFilePath(target)) return null;
  if (target.split("/").includes("..")) return null;
  const windows = /^[a-z]:\//i.test(base) || base.startsWith("//");
  const comparableBase = windows ? base.toLowerCase() : base;
  const comparableTarget = windows ? target.toLowerCase() : target;
  if (!comparableTarget.startsWith(comparableBase + "/")) return null;
  return target.slice(base.length + 1);
}

/// 内部链接路由到工作区文件：仅当目标文件存在时才打开，避免清空当前文件。
export function routeFileLink(options: RouteFileLinkOptions): boolean {
  if (!isLikelyWorkspaceFileHref(options.href)) return false;
  let path = normalizeWorkspacePath(options.href);
  if (!path) return false;
  const projectId = useFileStore.getState().projectId;

  void (async () => {
    try {
      if (isAbsoluteFilePath(path)) {
        // Absolute links never fall back to an unrelated active vault.
        if (!projectId) return;
        const detail = await api.getProject(projectId);
        const relative = relativeWorkspaceFilePath(path, detail.project.path ?? "");
        if (!relative) return;
        path = relative;
      }
      await api.resolveWorkspacePath(path, projectId);
    } catch {
      return;
    }
    if (useFileStore.getState().projectId !== projectId) return;
    options.setView("workspace");
    void options.openFile(path);
  })();
  return true;
}

export function routeAppLink(options: RouteFileLinkOptions): boolean {
  if (routeFileLink(options)) return true;
  if (isExternalHttpLink(options.href)) {
    open(options.href).catch(console.error);
    return true;
  }
  return false;
}
