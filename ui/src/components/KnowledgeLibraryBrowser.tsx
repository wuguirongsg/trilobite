import { useCallback, useEffect, useRef, useState } from "react";
import { BookOpen, Loader2, Search, Settings } from "lucide-react";
import { useI18n, useT } from "../i18n";
import { getStableCardTintClass } from "../lib/cardTints";
import { resolveSidecarPort, SidecarNotReadyError } from "../lib/sidecar";
import {
  listZimBooks,
  searchZimBook,
  zimContentUrl,
  type ZimBook,
  type ZimSearchHit,
} from "../lib/zim";
import { useUiStore } from "../stores/uiStore";
import { WebViewer } from "./editor/reference/WebViewer";

function formatArticleCount(count: number, t: ReturnType<typeof useT>) {
  return t("gallery.knowledge_article_count", { count });
}

export default function KnowledgeLibraryBrowser() {
  const t = useT();
  const {
    galleryKnowledgeBookId,
    openKnowledgeGallery,
    setView,
  } = useUiStore();
  const [books, setBooks] = useState<ZimBook[]>([]);
  const [selectedBookId, setSelectedBookId] = useState<string | null>(galleryKnowledgeBookId);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [results, setResults] = useState<ZimSearchHit[]>([]);
  const [viewerUrl, setViewerUrl] = useState<string | null>(null);
  const [viewerTitle, setViewerTitle] = useState("");
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadBooks = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const items = await listZimBooks();
      if (!mountedRef.current) return;
      setBooks(items);
      setSelectedBookId((current) => {
        if (current && items.some((book) => book.book_id === current)) return current;
        if (galleryKnowledgeBookId && items.some((book) => book.book_id === galleryKnowledgeBookId)) {
          return galleryKnowledgeBookId;
        }
        return items[0]?.book_id ?? null;
      });
    } catch (e) {
      if (!mountedRef.current) return;
      const translate = useI18n.getState().t;
      if (e instanceof SidecarNotReadyError) {
        setError(translate("settings.knowledge.sidecar_not_ready"));
      } else {
        const message = String(e);
        setError(
          message.includes("404") || message.toLowerCase().includes("not found")
            ? translate("settings.knowledge.sidecar_outdated")
            : message,
        );
      }
      setBooks([]);
      setSelectedBookId(null);
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, [galleryKnowledgeBookId]);

  useEffect(() => {
    void loadBooks();
  }, [loadBooks]);

  useEffect(() => {
    if (galleryKnowledgeBookId) setSelectedBookId(galleryKnowledgeBookId);
  }, [galleryKnowledgeBookId]);

  const openArticle = async (bookId: string, path: string, title: string) => {
    try {
      const port = await resolveSidecarPort();
      setViewerUrl(zimContentUrl(port, bookId, path));
      setViewerTitle(title);
      setSelectedBookId(bookId);
      openKnowledgeGallery(bookId);
    } catch (e) {
      setError(e instanceof SidecarNotReadyError ? t("settings.knowledge.sidecar_not_ready") : String(e));
    }
  };

  const openMainEntry = async (book: ZimBook) => {
    if (!book.main_entry_path) {
      setError(t("settings.knowledge.no_main_entry"));
      return;
    }
    await openArticle(book.book_id, book.main_entry_path, book.title);
  };

  const runSearch = async () => {
    const trimmed = query.trim();
    if (!trimmed || !selectedBookId) return;
    const selected = books.find((book) => book.book_id === selectedBookId);
    if (selected && !selected.has_fulltext_index) {
      setError(t("settings.knowledge.no_fulltext_index"));
      return;
    }
    setSearching(true);
    setError("");
    try {
      setResults(await searchZimBook(selectedBookId, trimmed, 20));
    } catch (e) {
      setError(String(e));
      setResults([]);
    } finally {
      setSearching(false);
    }
  };

  const openKnowledgeSettings = () => {
    const url = new URL(window.location.href);
    url.searchParams.set("tab", "knowledge");
    window.history.replaceState({}, "", url);
    setView("settings");
  };

  const selectedBook = books.find((book) => book.book_id === selectedBookId) ?? null;

  return (
    <div className="grid grid-cols-1 xl:grid-cols-[320px_minmax(0,1fr)] gap-4 min-h-[620px]">
      <aside className="space-y-4">
        <div className="rounded-lg border border-outline-variant/40 bg-surface-container-lowest p-3">
          <div className="flex items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-on-surface">
                {t("gallery.knowledge_title")}
              </h2>
              <p className="mt-1 text-xs text-on-surface-variant/55">
                {t("gallery.knowledge_subtitle")}
              </p>
            </div>
            <button
              type="button"
              onClick={openKnowledgeSettings}
              className="h-8 w-8 rounded-md border border-outline-variant/40 text-on-surface-variant hover:text-on-surface hover:bg-surface-container transition-colors flex items-center justify-center"
              title={t("gallery.knowledge_manage")}
            >
              <Settings size={14} />
            </button>
          </div>
        </div>

        <div className="rounded-lg border border-outline-variant/40 bg-surface-container-lowest p-3 space-y-2">
          <div className="flex items-center gap-2 text-xs font-semibold text-on-surface">
            <BookOpen size={14} />
            {t("gallery.knowledge_books")}
          </div>
          {loading ? (
            <div className="flex items-center justify-center gap-2 py-8 text-xs text-on-surface-variant">
              <Loader2 size={14} className="animate-spin" />
              {t("settings.knowledge.loading")}
            </div>
          ) : books.length === 0 ? (
            <div className="py-6 text-center">
              <p className="text-xs text-on-surface-variant">
                {t("gallery.knowledge_empty")}
              </p>
              <button
                type="button"
                onClick={openKnowledgeSettings}
                className="mt-3 rounded-md border border-outline-variant px-3 py-1.5 text-xs text-on-surface-variant hover:text-on-surface hover:bg-surface-container transition-colors"
              >
                {t("gallery.knowledge_add")}
              </button>
            </div>
          ) : (
            <div className="space-y-1.5">
              {books.map((book) => {
                const selected = book.book_id === selectedBookId;
                const tintClass = getStableCardTintClass(book.book_id);
                return (
                  <button
                    type="button"
                    key={book.book_id}
                    onClick={() => {
                      setResults([]);
                      void openMainEntry(book);
                    }}
                    className={`w-full rounded-md border px-3 py-2 text-left transition-colors ${tintClass} ${
                      selected
                        ? "border-primary/60 ring-1 ring-primary/20"
                        : "border-outline-variant/35 hover:border-outline"
                    }`}
                  >
                    <div className="text-xs font-medium text-on-surface truncate">
                      {book.title}
                    </div>
                    <div className="mt-1 text-[11px] text-on-surface-variant/60">
                      {book.language || t("settings.knowledge.unknown_language")}
                      {" · "}
                      {formatArticleCount(book.article_count, t)}
                    </div>
                    {!book.has_fulltext_index && (
                      <div className="mt-1 text-[10px] text-warning">
                        {t("settings.knowledge.no_fulltext_index")}
                      </div>
                    )}
                  </button>
                );
              })}
            </div>
          )}
        </div>

        <div className="rounded-lg border border-outline-variant/40 bg-surface-container-lowest p-3 space-y-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-on-surface">
            <Search size={14} />
            {t("gallery.knowledge_search")}
          </div>
          <div className="flex gap-2">
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={(event) => event.key === "Enter" && void runSearch()}
              disabled={!selectedBookId}
              placeholder={t("gallery.knowledge_search_placeholder")}
              className="min-w-0 flex-1 rounded-md border border-outline-variant bg-background px-3 py-2 text-xs text-on-surface placeholder:text-on-surface-variant/40 focus:outline-none focus:ring-1 focus:ring-primary/40 disabled:opacity-50"
            />
            <button
              type="button"
              onClick={() => void runSearch()}
              disabled={!selectedBookId || searching || !query.trim()}
              className="h-8 w-8 rounded-md bg-primary/10 text-primary hover:bg-primary/20 disabled:opacity-40 transition-colors flex items-center justify-center"
              title={t("gallery.knowledge_search")}
            >
              {searching ? <Loader2 size={13} className="animate-spin" /> : <Search size={13} />}
            </button>
          </div>
          {results.length > 0 && (
            <div className="max-h-[300px] overflow-y-auto space-y-1">
              {results.map((hit) => (
                <button
                  type="button"
                  key={`${hit.book_id}:${hit.path}`}
                  onClick={() => void openArticle(hit.book_id, hit.path, hit.title)}
                  className="w-full rounded-md px-2 py-2 text-left hover:bg-surface-container transition-colors"
                >
                  <div className="text-xs font-medium text-on-surface line-clamp-2">
                    {hit.title}
                  </div>
                  <div className="mt-0.5 text-[10px] text-on-surface-variant/55 truncate">
                    {hit.book_title || selectedBook?.title}
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>

        {error && (
          <div className="rounded-lg border border-error/25 bg-error/5 px-3 py-2 text-xs text-error">
            {error}
          </div>
        )}
      </aside>

      <section className="rounded-lg border border-outline-variant/40 bg-surface-container-lowest overflow-hidden flex flex-col min-h-[620px]">
        <div className="border-b border-outline-variant/40 px-4 py-3 flex items-center justify-between gap-3">
          <div className="min-w-0">
            <div className="text-sm font-semibold text-on-surface truncate">
              {viewerTitle || selectedBook?.title || t("gallery.knowledge_viewer_empty")}
            </div>
            <div className="mt-0.5 text-[11px] text-on-surface-variant/55 truncate">
              {selectedBook
                ? `${selectedBook.language || t("settings.knowledge.unknown_language")} · ${formatArticleCount(selectedBook.article_count, t)}`
                : t("gallery.knowledge_viewer_hint")}
            </div>
          </div>
        </div>
        <div className="flex-1 min-h-0">
          {viewerUrl ? (
            <WebViewer url={viewerUrl} />
          ) : (
            <div className="h-full flex flex-col items-center justify-center px-8 text-center">
              <BookOpen size={28} className="text-on-surface-variant/35" />
              <p className="mt-3 text-sm font-medium text-on-surface">
                {t("gallery.knowledge_viewer_empty")}
              </p>
              <p className="mt-1 max-w-md text-xs leading-relaxed text-on-surface-variant/55">
                {books.length === 0
                  ? t("gallery.knowledge_empty_hint")
                  : t("gallery.knowledge_viewer_hint")}
              </p>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
