import { useMemo, useState } from "react";
import {
  ArrowUpRight, Bot, Bookmark, Clock3, FileText, Globe,
  HelpCircle, Lock, PenLine, RefreshCw, Search,
} from "lucide-react";
import { useLocale, useT } from "../i18n";
import { useNoteStore } from "../stores/noteStore";
import { useUiStore } from "../stores/uiStore";
import type { NoteMetadata } from "../types";
import "./WorkspaceHome.css";

const INSPIRATIONS = [
  { zh: "把今天真正重要的一件事写清楚，就已经是在向前走。", en: "Write down the one thing that truly matters today. That is already progress." },
  { zh: "不必一次想明白所有事，先记录此刻最真实的念头。", en: "You do not need every answer at once. Start with the truest thought you have now." },
  { zh: "微小但持续的整理，会让复杂的世界慢慢显出脉络。", en: "Small, steady acts of organization help a complex world reveal its shape." },
  { zh: "今天留下的一段文字，会成为未来理解自己的线索。", en: "A few words saved today can become a clue to understanding yourself tomorrow." },
  { zh: "先写下来，再慢慢修正；清晰往往诞生于行动之后。", en: "Write it first, then refine it. Clarity often arrives after action begins." },
  { zh: "知识不必立刻完整，只要它仍在生长。", en: "Knowledge does not need to be complete today. It only needs room to keep growing." },
  { zh: "给一个模糊的想法命名，就是理解它的开始。", en: "Naming a vague idea is the beginning of understanding it." },
  { zh: "安静地积累，也是一种坚定的前进。", en: "Quiet accumulation is still a determined way forward." },
] as const;

const INSPIRATION_KEY = "inknote-home-inspiration-index";

function nextInspirationIndex(current?: number) {
  const stored = current ?? Number.parseInt(localStorage.getItem(INSPIRATION_KEY) ?? "-1", 10);
  const next = (Number.isFinite(stored) ? stored + 1 : 0) % INSPIRATIONS.length;
  localStorage.setItem(INSPIRATION_KEY, String(next));
  return next;
}

function formatRelativeTime(value: string, locale: "zh-CN" | "en-US") {
  const minutes = Math.max(0, Math.floor((Date.now() - new Date(value).getTime()) / 60_000));
  if (minutes < 1) return locale === "zh-CN" ? "刚刚" : "now";
  if (minutes < 60) return locale === "zh-CN" ? `${minutes}分钟` : `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return locale === "zh-CN" ? `${hours}小时` : `${hours}h`;
  const days = Math.floor(hours / 24);
  return locale === "zh-CN" ? `${days}天` : `${days}d`;
}

function NoteRow({ note, onOpen }: { note: NoteMetadata; onOpen: (id: string) => void }) {
  const locale = useLocale();
  return (
    <button className="workspace-home-note" onClick={() => onOpen(note.id)}>
      <span className="workspace-home-note-icon" aria-hidden="true">
        {note.note_type === "handwriting" ? <PenLine size={15} /> : <FileText size={15} />}
      </span>
      <span className="workspace-home-note-copy">
        <span className="workspace-home-note-title">{note.title || (locale === "zh-CN" ? "无标题" : "Untitled")}</span>
        {note.summary && !note.encrypted ? <span className="workspace-home-note-summary">{note.summary}</span> : null}
      </span>
      {note.encrypted ? <Lock size={12} className="workspace-home-note-lock" /> : null}
      <span className="workspace-home-note-time"><Clock3 size={11} />{formatRelativeTime(note.updated_at, locale)}</span>
      <ArrowUpRight size={13} className="workspace-home-note-arrow" />
    </button>
  );
}

export default function WorkspaceHome() {
  const t = useT();
  const locale = useLocale();
  const { notes, newNote, openNote } = useNoteStore();
  const { setView, openSearchPanel } = useUiStore();
  const [inspirationIndex, setInspirationIndex] = useState(() => nextInspirationIndex());
  const [showWhy, setShowWhy] = useState(false);

  const sortedNotes = useMemo(
    () => [...notes].sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()),
    [notes]
  );
  const recentNotes = sortedNotes.slice(0, 3);
  const reviewNote = sortedNotes.length > 3 ? sortedNotes[sortedNotes.length - 1] : null;
  const inspiration = INSPIRATIONS[inspirationIndex];
  const date = new Intl.DateTimeFormat(locale, { month: "long", day: "numeric", weekday: "long" }).format(new Date());

  return (
    <div className="workspace-home" data-testid="workspace-home">
      <div className="workspace-home-inner">
        <header className="workspace-home-heading">
          <p className="workspace-home-date">{date}</p>
          <button className="workspace-home-search" onClick={openSearchPanel}>
            <Search size={14} /><kbd>⌘K</kbd><span>{t("home.search")}</span>
          </button>
        </header>

        <section className="workspace-home-inspiration" aria-labelledby="daily-inspiration">
          <h1 id="daily-inspiration">{locale === "zh-CN" ? inspiration.zh : inspiration.en}</h1>
          <div className="workspace-home-inspiration-actions">
            <span><Bookmark size={14} />{t("home.offline_curated")}</span>
            <button onClick={() => setInspirationIndex((current) => nextInspirationIndex(current))}>
              <RefreshCw size={14} />{t("home.another")}
            </button>
            <button onClick={() => setShowWhy((shown) => !shown)} aria-expanded={showWhy}>
              <HelpCircle size={14} />{t("home.why")}
            </button>
          </div>
          {showWhy ? <p className="workspace-home-why">{t("home.why_description")}</p> : null}
        </section>

        <section className="workspace-home-actions" aria-label={t("home.quick_actions")}>
          <button onClick={() => newNote()}><FileText size={20} /><span>{t("home.new_text")}</span></button>
          <button onClick={() => newNote("", undefined, "handwriting")}><PenLine size={20} /><span>{t("home.new_handwriting")}</span></button>
          <button onClick={() => setView("capture")}><Globe size={20} /><span>{t("home.capture")}</span></button>
          <button onClick={() => setView("agent")}><Bot size={20} /><span>{t("home.ask_agent")}</span></button>
        </section>

        <div className="workspace-home-columns">
          <section className="workspace-home-section">
            <div className="workspace-home-section-heading">
              <h2>{t("home.continue_work")}</h2>
              {notes.length > 3 ? <button onClick={() => setView("gallery")}>{t("home.view_all")}<ArrowUpRight size={12} /></button> : null}
            </div>
            <div className="workspace-home-note-list">
              {recentNotes.length > 0
                ? recentNotes.map((note) => <NoteRow key={note.id} note={note} onOpen={(id) => void openNote(id)} />)
                : <p className="workspace-home-empty">{t("home.no_recent")}</p>}
            </div>
          </section>

          <section className="workspace-home-section">
            <div className="workspace-home-section-heading"><h2>{t("home.today_review")}</h2></div>
            {reviewNote
              ? <NoteRow note={reviewNote} onOpen={(id) => void openNote(id)} />
              : <p className="workspace-home-empty">{t("home.no_review")}</p>}
          </section>
        </div>
      </div>
    </div>
  );
}
