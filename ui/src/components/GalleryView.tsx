import { FileText, LayoutGrid, List, Lock, PenLine, Plus } from "lucide-react";
import { type CSSProperties, useEffect, useRef, useState } from "react";
import { useT } from "../i18n";
import { api } from "../lib/tauri";
import { useNoteStore } from "../stores/noteStore";
import { useThemeStore } from "../stores/themeStore";
import { useUiStore } from "../stores/uiStore";
import { getPaperBg } from "./editor/paperStyles";
import KnowledgeLibraryBrowser from "./KnowledgeLibraryBrowser";
import ResourceBrowser from "./ResourceBrowser";
import DatabasePage from "./DatabasePage";
import type { NoteColor, NoteMetadata } from "../types";

const COLOR_HEX: Record<NoteColor, string> = {
  red:    "#C4614A",
  orange: "#D0844A",
  yellow: "#C2A840",
  green:  "#7A8C3A",
  cyan:   "#3D8A7A",
  blue:   "#5B7DA8",
  purple: "#7B6A9A",
  gray:   "#9A8070",
};

function formatCardDate(isoStr: string): string {
  const date = new Date(isoStr);
  const now = new Date();
  const diffDays = Math.floor((now.getTime() - date.getTime()) / 86_400_000);
  if (diffDays === 0) return "今天";
  if (diffDays < 7) return `${diffDays}天前`;
  if (date.getFullYear() === now.getFullYear()) {
    return `${date.getMonth() + 1}月${date.getDate()}日`;
  }
  return `${date.getFullYear()}/${date.getMonth() + 1}/${date.getDate()}`;
}

function svgToDataUrl(svgContent: string): string {
  try {
    return `data:image/svg+xml;base64,${btoa(unescape(encodeURIComponent(svgContent)))}`;
  } catch {
    return "";
  }
}

const GALLERY_PAPER_SCALE = 0.62;

function getGalleryPaperStyle(note: NoteMetadata, dark: boolean): CSSProperties {
  if (!note.paper) return {};
  return {
    ...getPaperBg(note.paper, dark, GALLERY_PAPER_SCALE),
    backgroundAttachment: "local",
  };
}

function HandwritingCardBackground({ svgPath }: { svgPath: string }) {
  const [dataUrl, setDataUrl] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const loadedRef = useRef(false);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting && !loadedRef.current) {
          loadedRef.current = true;
          observer.disconnect();
          void api.getAnnotationSvgContent(svgPath).then((content) => {
            if (content) setDataUrl(svgToDataUrl(content));
          });
        }
      },
      { rootMargin: "100px" },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [svgPath]);

  return (
    <div
      ref={containerRef}
      className="pointer-events-none absolute inset-0 overflow-hidden"
      aria-hidden="true"
    >
      {dataUrl ? (
        <img
          src={dataUrl}
          alt=""
          className="h-full w-full scale-[1.35] object-cover opacity-75 saturate-[1.08] transition-transform duration-300 group-hover:scale-[1.42]"
          style={{ objectPosition: "50% 38%" }}
        />
      ) : (
        <div className="h-full w-full bg-surface-container-lowest/20" />
      )}
    </div>
  );
}

function NoteIcon({ note }: { note: NoteMetadata }) {
  if (note.encrypted) return <Lock size={13} className="text-on-surface-variant/50 group-hover:text-primary/70 transition-colors duration-200" />;
  if (note.note_type === "handwriting") return <PenLine size={13} className="text-on-surface-variant/50 group-hover:text-primary/70 transition-colors duration-200" />;
  return <FileText size={13} className="text-on-surface-variant/50 group-hover:text-primary/70 transition-colors duration-200" />;
}

function NoteCard({
  note,
  onClick,
  untitledLabel,
}: {
  note: NoteMetadata;
  onClick: () => void;
  untitledLabel: string;
}) {
  const hex = note.color ? COLOR_HEX[note.color] : undefined;
  const isHandwriting = note.note_type === "handwriting";
  const handwritingSvgPath = isHandwriting && !note.encrypted ? note.annotation_svg_path : undefined;
  const resolvedTheme = useThemeStore((state) => state.resolved);
  const paperStyle = getGalleryPaperStyle(note, resolvedTheme === "dark");

  return (
    <button
      onClick={onClick}
      className="group relative min-h-[156px] border border-outline-variant/20 rounded-lg p-4 text-left shadow-[0_8px_24px_rgba(26,28,27,0.035)] hover:shadow-[0_10px_28px_rgba(26,28,27,0.055)] hover:border-primary/25 transition-colors duration-200 flex flex-col gap-3 overflow-hidden"
      style={{
        ...paperStyle,
        backgroundColor: hex ? `color-mix(in srgb, ${hex} 10%, var(--ink-surface-container-lowest))` : "var(--ink-surface-container-lowest)",
      }}
    >
      {handwritingSvgPath && <HandwritingCardBackground svgPath={handwritingSvgPath} />}
      {handwritingSvgPath && (
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-surface-container-lowest/85 via-surface-container-lowest/30 to-surface-container-lowest/75" />
      )}
      {/* 有颜色时左侧竖线 */}
      {hex && (
        <div
          className="absolute left-0 top-3 bottom-3 z-10 w-0.5 rounded-full"
          style={{ backgroundColor: hex }}
        />
      )}
      {/* 标题行：图标 + 标题 + 颜色点 */}
      <div className="relative z-10 flex items-center gap-2.5">
        <div className="w-7 h-7 rounded-md bg-surface-container/70 flex items-center justify-center flex-shrink-0 group-hover:bg-primary/10 transition-colors duration-200">
          <NoteIcon note={note} />
        </div>
        <h3 className="flex-1 font-semibold text-sm text-on-surface leading-snug truncate">
          {note.title || untitledLabel}
        </h3>
        {hex && (
          <div className="w-2 h-2 rounded-full flex-shrink-0" style={{ backgroundColor: hex }} />
        )}
      </div>

      {/* 预览区域 */}
      {note.encrypted ? (
        <div className="relative z-10 flex items-center gap-2 flex-1 min-h-[2.5rem] text-on-surface-variant/35">
          <Lock size={13} />
          <span className="text-xs">内容已加密</span>
        </div>
      ) : isHandwriting && note.annotation_svg_path ? (
        <div className="relative z-10 flex-1 min-h-[2.5rem]" />
      ) : isHandwriting ? (
        <div className="relative z-10 flex items-center gap-2 flex-1 min-h-[2.5rem] text-on-surface-variant/25">
          <PenLine size={13} />
          <span className="text-xs">尚无手写内容</span>
        </div>
      ) : (
        <p className="relative z-10 text-xs text-on-surface-variant/55 leading-relaxed line-clamp-2 flex-1 min-h-[2.5rem]">
          {note.summary ?? ""}
        </p>
      )}

      {/* 底部：标签 + 日期 */}
      <div className="relative z-10 flex items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1 min-w-0 overflow-hidden">
          {note.tags.slice(0, 2).map((tag) => (
            <span
              key={tag}
              className="text-[10px] leading-[16px] px-1.5 rounded-full font-medium flex-shrink-0"
              style={{
                color: "var(--inknode-note-tag)",
                backgroundColor: "color-mix(in srgb, var(--inknode-note-tag) 12%, transparent)",
              }}
            >
              #{tag}
            </span>
          ))}
        </div>
        <span className="text-[10px] text-on-surface-variant/35 flex-shrink-0 tabular-nums">
          {formatCardDate(note.updated_at)}
        </span>
      </div>
    </button>
  );
}

const BOOKS_PER_SHELF = 10;
const BOOK_SPINE_COLORS = ["#8D483A", "#355E6B", "#9B6C36", "#5A4638", "#59683C", "#765167", "#314C62", "#A17B45"];

function stableBookNumber(value: string): number {
  return [...value].reduce((total, character) => ((total * 31) + character.charCodeAt(0)) >>> 0, 7);
}

function getBookSummary(summary?: string): string {
  return summary
    ?.replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/&amp;/g, "&")
    .replace(/[`*_#]/g, "")
    .replace(/\s+/g, " ")
    .trim() ?? "";
}

function Bookshelf({
  notes,
  onOpen,
  untitledLabel,
}: {
  notes: NoteMetadata[];
  onOpen: (id: string) => void;
  untitledLabel: string;
}) {
  const shelves = Array.from(
    { length: Math.ceil(notes.length / BOOKS_PER_SHELF) },
    (_, index) => notes.slice(index * BOOKS_PER_SHELF, (index + 1) * BOOKS_PER_SHELF),
  );

  return (
    <div className="space-y-3 rounded-2xl border border-[#553521]/20 bg-[#2d1a11] p-3 shadow-[0_18px_48px_rgba(55,31,17,0.18)]">
      {shelves.map((shelfNotes, shelfIndex) => (
        <section
          key={shelfNotes[0]?.id ?? shelfIndex}
          className="relative min-h-[206px] overflow-visible rounded-[10px] px-4 pt-3 hover:z-30 focus-within:z-30"
          style={{
            background: "linear-gradient(90deg, #4f2c19 0%, #80502c 16%, #5a341f 49%, #8b5a32 83%, #472717 100%)",
            boxShadow: "inset 0 1px rgba(255,235,195,.22), inset 0 -14px 24px rgba(25,11,5,.28)",
          }}
        >
          <div className="relative z-10 flex h-[181px] items-end gap-1.5 overflow-visible px-1">
            {shelfNotes.map((note) => {
              const number = stableBookNumber(note.id);
              const spineColor = note.color ? COLOR_HEX[note.color] : BOOK_SPINE_COLORS[number % BOOK_SPINE_COLORS.length];
              const height = 126 + (number % 54);
              const width = 36 + ((number >>> 4) % 30);
              const title = note.title || untitledLabel;
              const summary = getBookSummary(note.summary);

              return (
                <button
                  key={note.id}
                  type="button"
                  onClick={() => onOpen(note.id)}
                  aria-label={`打开笔记：${title}`}
                  className="group/book relative flex shrink-0 items-center justify-center overflow-visible rounded-sm border border-black/20 px-1 pb-3 pt-2 text-left transition-[transform,filter] duration-200 hover:z-20 hover:-translate-y-2 hover:brightness-110 focus-visible:z-20 focus-visible:-translate-y-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#f3cc86]"
                  style={{
                    width,
                    height,
                    background: `linear-gradient(90deg, color-mix(in srgb, ${spineColor} 64%, #111) 0%, ${spineColor} 15%, color-mix(in srgb, ${spineColor} 80%, #fff) 50%, ${spineColor} 86%, color-mix(in srgb, ${spineColor} 60%, #111) 100%)`,
                    boxShadow: "3px 1px 4px rgba(16,8,3,.48), inset 1px 0 rgba(255,239,199,.22), inset -1px 0 rgba(31,13,5,.42)",
                  }}
                >
                  <span className="absolute inset-x-1 top-2 h-px bg-[#f3d69b]/50" />
                  <span className="absolute inset-x-1 bottom-2 h-px bg-[#f3d69b]/50" />
                  <span
                    className="max-h-[calc(100%-25px)] overflow-hidden text-center font-serif text-[11px] font-semibold leading-[1.1] text-[#fff1ce] [text-shadow:0_1px_1px_rgba(0,0,0,.75)]"
                    style={{ writingMode: "vertical-rl", textOrientation: "mixed" }}
                  >
                    {title}
                  </span>
                  {note.encrypted && <Lock className="absolute bottom-4 h-3 w-3 text-[#ffe6ae]" />}
                  <span className="pointer-events-none absolute bottom-[calc(100%+10px)] left-1/2 z-30 w-48 -translate-x-1/2 rounded-md border border-[#f0d49c]/30 bg-[#24140d]/95 p-2 text-left text-[11px] leading-relaxed text-[#f8e8c2] opacity-0 shadow-xl transition-opacity duration-150 group-hover/book:opacity-100 group-focus-visible/book:opacity-100">
                    <strong className="block text-xs">{title}</strong>
                    <span className="mt-1 block line-clamp-2 text-[#ead1a6]/80">{note.encrypted ? "内容已加密" : summary || "暂无摘要"}</span>
                    <span className="mt-1 block text-[#d4b47d]/70">{formatCardDate(note.updated_at)}</span>
                  </span>
                </button>
              );
            })}
          </div>
          <div
            className="absolute inset-x-0 bottom-0 h-5 rounded-b-[10px] border-y border-[#2f170c]/80"
            style={{
              background: "linear-gradient(#be8450 0%, #714020 25%, #351b0d 88%, #1e0f08 100%)",
              boxShadow: "0 5px 7px rgba(18,8,3,.5), inset 0 1px rgba(255,219,160,.38)",
            }}
          />
        </section>
      ))}
    </div>
  );
}

export default function GalleryView() {
  const t = useT();
  const [layout, setLayout] = useState<"grid" | "list">("grid");
  const { notes, openNote, newNote } = useNoteStore();
  const { gallerySection, setGallerySection, setView } = useUiStore();

  const handleOpen = (id: string) => {
    openNote(id);
    setView("workspace");
  };

  const handleNew = () => {
    newNote();
    setView("workspace");
  };

  return (
    <div className="h-full overflow-y-auto bg-background">
      <div className="max-w-[1120px] mx-auto px-8 py-10">
        <div className="flex flex-wrap items-end justify-between gap-4 mb-8">
          <div>
            <h1 className="text-2xl font-semibold text-on-surface">
              {t("gallery.title")}
            </h1>
            <p className="text-xs text-on-surface-variant/50 mt-1">
              {gallerySection === "notes"
                ? t("gallery.count", { n: notes.length })
                : gallerySection === "knowledge"
                  ? t("gallery.knowledge_count_hint")
                  : gallerySection === "resources"
                    ? t("gallery.resources_count_hint")
                    : t("gallery.databases_count_hint")}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center rounded-lg border border-outline-variant/50 bg-surface-container-lowest p-0.5">
              <button
                type="button"
                onClick={() => setGallerySection("notes")}
                className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                  gallerySection === "notes"
                    ? "bg-on-surface text-background"
                    : "text-on-surface-variant hover:text-on-surface hover:bg-surface-container"
                }`}
              >
                {t("gallery.section_notes")}
              </button>
              <button
                type="button"
                onClick={() => setGallerySection("knowledge")}
                className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                  gallerySection === "knowledge"
                    ? "bg-on-surface text-background"
                    : "text-on-surface-variant hover:text-on-surface hover:bg-surface-container"
                }`}
              >
                {t("gallery.section_knowledge")}
              </button>
              <button
                type="button"
                onClick={() => setGallerySection("resources")}
                className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                  gallerySection === "resources"
                    ? "bg-on-surface text-background"
                    : "text-on-surface-variant hover:text-on-surface hover:bg-surface-container"
                }`}
              >
                {t("gallery.section_resources")}
              </button>
              <button
                type="button"
                onClick={() => setGallerySection("databases")}
                className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                  gallerySection === "databases"
                    ? "bg-on-surface text-background"
                    : "text-on-surface-variant hover:text-on-surface hover:bg-surface-container"
                }`}
              >
                {t("gallery.section_databases")}
              </button>
            </div>
            {gallerySection === "notes" && (
              <div className="flex items-center gap-1.5">
                <button
                  onClick={() => setLayout("grid")}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded border text-xs font-medium transition-all ${
                    layout === "grid"
                      ? "bg-on-surface text-background border-on-surface"
                      : "border-outline-variant text-on-surface-variant hover:border-outline"
                  }`}
                >
                  <LayoutGrid size={13} />
                  {t("gallery.layout_grid")}
                </button>
                <button
                  onClick={() => setLayout("list")}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded border text-xs font-medium transition-all ${
                    layout === "list"
                      ? "bg-on-surface text-background border-on-surface"
                      : "border-outline-variant text-on-surface-variant hover:border-outline"
                  }`}
                >
                  <List size={13} />
                  {t("gallery.layout_list")}
                </button>
              </div>
            )}
          </div>
        </div>

        {gallerySection === "knowledge" ? (
          <KnowledgeLibraryBrowser />
        ) : gallerySection === "resources" ? (
          <ResourceBrowser />
        ) : gallerySection === "databases" ? (
          <DatabasePage />
        ) : notes.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-16 gap-6">
            <p className="text-sm text-on-surface-variant/50">
              {t("gallery.empty_title")}
            </p>
            <button
              onClick={handleNew}
              className="border border-dashed border-outline-variant/30 rounded-lg p-8 flex flex-col items-center justify-center gap-2 text-on-surface-variant/60 hover:text-on-surface hover:border-outline-variant/60 hover:bg-surface-container-lowest transition-colors duration-200 min-w-[260px]"
            >
              <Plus size={28} />
              <span className="text-sm font-medium">
                {t("gallery.new_note")}
              </span>
            </button>
            <p className="text-2xs text-on-surface-variant/40">
              {t("gallery.empty_hint")}
            </p>
          </div>
        ) : layout === "grid" ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {notes.map((note) => (
              <NoteCard
                key={note.id}
                note={note}
                onClick={() => handleOpen(note.id)}
                untitledLabel={t("gallery.untitled")}
              />
            ))}
            <button
              onClick={handleNew}
              className="border border-dashed border-outline-variant/30 rounded-lg p-5 flex flex-col items-center justify-center gap-2 text-on-surface-variant/40 hover:text-on-surface hover:border-outline-variant/60 hover:bg-surface-container-lowest transition-colors duration-200 min-h-[156px]"
            >
              <Plus size={22} />
              <span className="text-xs font-medium">{t("gallery.new_note")}</span>
            </button>
          </div>
        ) : (
          <div className="space-y-3">
            <Bookshelf
              notes={notes}
              onOpen={handleOpen}
              untitledLabel={t("gallery.untitled")}
            />
            <button
              onClick={handleNew}
              className="flex items-center justify-center gap-2 w-full px-4 py-3 border border-dashed border-outline-variant/30 rounded-lg text-on-surface-variant/40 hover:text-on-surface hover:border-outline-variant/60 hover:bg-surface-container-lowest transition-colors duration-200"
            >
              <Plus size={14} />
              <span className="text-xs font-medium">{t("gallery.new_note")}</span>
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
