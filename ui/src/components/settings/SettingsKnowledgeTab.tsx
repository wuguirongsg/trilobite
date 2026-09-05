import { useCallback, useEffect, useRef, useState } from "react";
import { BookOpen, ExternalLink, Loader2, Plus, Trash2 } from "lucide-react";
import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { useI18n, useT } from "../../i18n";
import { SidecarNotReadyError } from "../../lib/sidecar";
import {
  addZimBook,
  listZimBooks,
  removeZimBook,
  type ZimBook,
} from "../../lib/zim";
import { useUiStore } from "../../stores/uiStore";

const KIWIX_LIBRARY_URL = "https://browse.library.kiwix.org/#lang=eng";

export function SettingsKnowledgeTab() {
  const t = useT();
  const { openKnowledgeGallery } = useUiStore();
  const [books, setBooks] = useState<ZimBook[]>([]);
  const [loading, setLoading] = useState(true);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState("");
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
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadBooks();
  }, [loadBooks]);

  const handleAddBook = async () => {
    setError("");
    try {
      const filePath = await openDialog({
        filters: [{ name: "ZIM", extensions: ["zim"] }],
        multiple: false,
      });
      if (!filePath || typeof filePath !== "string") return;

      setAdding(true);
      const book = await addZimBook(filePath);
      setBooks((items) => [...items.filter((item) => item.book_id !== book.book_id), book]);
      setLoading(false);
    } catch (e) {
      const translate = useI18n.getState().t;
      if (e instanceof SidecarNotReadyError) {
        setError(translate("settings.knowledge.sidecar_not_ready"));
      } else {
        const message = String(e);
        setError(
          message.includes("404") || message.toLowerCase().includes("not found")
            ? translate("settings.knowledge.sidecar_outdated")
            : message.includes("libzim")
              ? translate("settings.knowledge.libzim_missing")
              : message,
        );
      }
    } finally {
      setAdding(false);
    }
  };

  const handleRemoveBook = async (bookId: string) => {
    setError("");
    try {
      await removeZimBook(bookId);
      setBooks((items) => items.filter((item) => item.book_id !== bookId));
    } catch (e) {
      setError(String(e));
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="text-sm font-semibold text-on-surface">{t("settings.knowledge.title")}</h2>
          <p className="mt-1 text-xs text-on-surface-variant">{t("settings.knowledge.subtitle")}</p>
          <p className="mt-2 text-xs text-on-surface-variant">
            {t("settings.knowledge.download_hint")}{" "}
            <a
              href={KIWIX_LIBRARY_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-0.5 text-primary hover:underline"
            >
              {t("settings.knowledge.download_link")}
              <ExternalLink size={10} />
            </a>
          </p>
        </div>
        <button
          onClick={() => void handleAddBook()}
          disabled={adding}
          className="flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs bg-primary text-on-primary hover:bg-primary/90 disabled:opacity-50 transition-colors"
        >
          {adding ? <Loader2 size={12} className="animate-spin" /> : <Plus size={12} />}
          {adding ? t("settings.knowledge.adding") : t("settings.knowledge.add_book")}
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-error/30 bg-error/5 px-3 py-2 text-xs text-error">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 gap-4">
        <div className="rounded-xl border border-outline-variant bg-surface-container p-3 space-y-2">
            <h3 className="text-xs font-semibold text-on-surface">{t("settings.knowledge.books_title")}</h3>
            {loading ? (
              <div className="flex items-center gap-2 text-xs text-on-surface-variant py-6 justify-center">
                <Loader2 size={14} className="animate-spin" />
                {t("settings.knowledge.loading")}
              </div>
            ) : books.length === 0 ? (
              <p className="text-xs text-on-surface-variant py-4">{t("settings.knowledge.empty")}</p>
            ) : (
              books.map((book) => (
                  <div
                    key={book.book_id}
                    className="rounded-lg border border-outline-variant p-3 transition-colors hover:border-outline"
                  >
                    <div className="flex items-start gap-2">
                      <BookOpen size={14} className="text-on-surface-variant/60 mt-0.5" />
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-medium text-on-surface truncate">{book.title}</div>
                        <div className="mt-1 text-[11px] text-on-surface-variant">
                          {book.language || t("settings.knowledge.unknown_language")}
                          {" · "}
                          {t("settings.knowledge.article_count", { count: book.article_count })}
                        </div>
                        {!book.has_fulltext_index && (
                          <div className="mt-1 text-[10px] text-warning">
                            {t("settings.knowledge.no_fulltext_index")}
                          </div>
                        )}
                      </div>
                    </div>
                    <div className="mt-2 flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => openKnowledgeGallery(book.book_id)}
                        className="text-[11px] text-primary hover:underline"
                      >
                        {t("settings.knowledge.browse_book")}
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleRemoveBook(book.book_id)}
                        className="ml-auto p-1 rounded text-error/70 hover:text-error hover:bg-error/10 transition-colors"
                        title={t("settings.knowledge.remove_book")}
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                  </div>
              ))
            )}
          </div>
      </div>
    </div>
  );
}
