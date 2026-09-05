import { open } from "@tauri-apps/plugin-shell";
import type { NoteMetadata } from "../types";

type RouteNoteLinkOptions = {
  href: string;
  notes: NoteMetadata[];
  openNote: (id: string) => Promise<void>;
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

function normalizePath(value: string): string {
  let path = decodeUrl(value.trim());
  if (!path) return "";

  if (/^[a-z][a-z0-9+.-]*:/i.test(path)) {
    try {
      const url = new URL(path);
      if (url.protocol === "https:" && url.hostname === "inknote.local") {
        path = url.pathname;
      } else if (url.protocol === "inknote:" && url.hostname === "note") {
        path = url.pathname;
      } else if (url.protocol === "file:") {
        path = url.pathname;
      } else if (url.protocol === "http:" || url.protocol === "https:" || url.protocol === "tauri:") {
        const host = decodeUrl(url.hostname);
        const pathname = decodeUrl(url.pathname);
        const pathLooksEmpty = pathname === "" || pathname === "/";
        const hostLooksLikeNote = host.endsWith(".md") || host === ".";
        path = pathLooksEmpty && hostLooksLikeNote ? host : pathname;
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

function withoutMdExtension(value: string): string {
  return value.toLowerCase().replace(/\.md$/i, "");
}

function noteCandidates(note: NoteMetadata): string[] {
  const path = normalizePath(note.path);
  const file = path.split("/").pop() ?? path;
  const title = note.title.trim();
  return [note.id, path, file, withoutMdExtension(path), withoutMdExtension(file), title]
    .filter(Boolean)
    .map((v) => decodeUrl(v).toLowerCase());
}

export function findNoteByHref(href: string, notes: NoteMetadata[]): NoteMetadata | undefined {
  const normalized = normalizePath(href);
  if (!normalized) return undefined;

  const direct = withoutMdExtension(normalized).toLowerCase();
  const file = withoutMdExtension(normalized.split("/").pop() ?? normalized).toLowerCase();
  return notes.find((note) => {
    const candidates = noteCandidates(note);
    return candidates.includes(direct) || candidates.includes(file);
  });
}

export function isExternalHttpLink(href: string): boolean {
  return /^https?:\/\//i.test(href.trim());
}

export function isLikelyNoteHref(href: string): boolean {
  const value = href.trim();
  if (!value || value.startsWith("#")) return false;
  if (!/^[a-z][a-z0-9+.-]*:/i.test(value)) return true;

  try {
    const url = new URL(value);
    if (url.protocol === "inknote:" || url.protocol === "file:" || url.protocol === "tauri:") return true;
    if (url.protocol !== "http:" && url.protocol !== "https:") return false;

    const host = url.hostname.toLowerCase();
    return host === "inknote.local"
      || host === "."
      || host === "localhost"
      || host.endsWith(".md")
      || normalizePath(value).endsWith(".md");
  } catch {
    return false;
  }
}

export function routeNoteLink(options: RouteNoteLinkOptions): boolean {
  const match = findNoteByHref(options.href, options.notes);
  if (!match) return false;

  options.setView("workspace");
  options.openNote(match.id).catch(console.error);
  return true;
}

export function routeAppLink(options: RouteNoteLinkOptions): boolean {
  if (routeNoteLink(options)) return true;
  if (isLikelyNoteHref(options.href)) return true;
  if (isExternalHttpLink(options.href)) {
    open(options.href).catch(console.error);
    return true;
  }
  return false;
}
