import {
  requestSidecarJson,
  resolveSidecarPort,
  sidecarUrl,
} from "./sidecar";

export interface ZimBook {
  book_id: string;
  file_path: string;
  title: string;
  language: string;
  article_count: number;
  main_entry_path: string;
  has_fulltext_index: boolean;
}

export interface ZimSearchHit {
  book_id: string;
  book_title: string;
  path: string;
  title: string;
  snippet: string;
}

export interface ZimArticle {
  book_id: string;
  path: string;
  title: string;
  text: string;
  mimetype: string;
}

async function withPort<T>(fn: (port: number) => Promise<T>): Promise<T> {
  const port = await resolveSidecarPort();
  return fn(port);
}

export async function listZimBooks(): Promise<ZimBook[]> {
  const payload = await withPort((port) =>
    requestSidecarJson<{ books: ZimBook[] }>(port, "/zim/books"),
  );
  return payload.books;
}

export async function addZimBook(filePath: string): Promise<ZimBook> {
  return withPort((port) =>
    requestSidecarJson<ZimBook>(port, "/zim/books", {
      method: "POST",
      body: { file_path: filePath },
    }),
  );
}

export async function removeZimBook(bookId: string): Promise<void> {
  await withPort((port) =>
    requestSidecarJson<{ status: string }>(port, `/zim/books/${encodeURIComponent(bookId)}`, {
      method: "DELETE",
    }),
  );
}

export async function searchZimBook(
  bookId: string,
  query: string,
  k = 10,
): Promise<ZimSearchHit[]> {
  const params = new URLSearchParams({ q: query, k: String(k) });
  const payload = await withPort((port) =>
    requestSidecarJson<{ results: ZimSearchHit[] }>(
      port,
      `/zim/books/${encodeURIComponent(bookId)}/search?${params.toString()}`,
    ),
  );
  return payload.results;
}

export async function readZimArticle(bookId: string, entryPath: string): Promise<ZimArticle> {
  const encodedPath = entryPath
    .split("/")
    .map((segment) => encodeURIComponent(segment))
    .join("/");
  return withPort((port) =>
    requestSidecarJson<ZimArticle>(
      port,
      `/zim/books/${encodeURIComponent(bookId)}/article/${encodedPath}`,
    ),
  );
}

export function zimReferenceHref(bookId: string, entryPath: string): string {
  const encodedPath = entryPath
    .split("/")
    .map((segment) => encodeURIComponent(segment))
    .join("/");
  return `inknote://kb/${encodeURIComponent(bookId)}/${encodedPath}`;
}

export function parseZimReferenceHref(href: string): { bookId: string; path: string } | null {
  if (!href.trim().toLowerCase().startsWith("inknote://kb/")) return null;
  try {
    const url = new URL(href);
    if (url.protocol !== "inknote:" || url.hostname !== "kb") return null;
    const segments = url.pathname.replace(/^\/+/, "").split("/");
    const bookId = decodeURIComponent(segments.shift() ?? "");
    const path = segments.map((segment) => decodeURIComponent(segment)).join("/");
    if (!bookId || !path) return null;
    return { bookId, path };
  } catch {
    return null;
  }
}

export function zimContentUrl(port: number, bookId: string, entryPath: string): string {
  const encodedPath = entryPath
    .split("/")
    .map((segment) => encodeURIComponent(segment))
    .join("/");
  return sidecarUrl(
    port,
    `/zim/books/${encodeURIComponent(bookId)}/content/${encodedPath}`,
  );
}
