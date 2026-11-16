import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { writeText } from "@tauri-apps/plugin-clipboard-manager";
import { open } from "@tauri-apps/plugin-shell";
import { ArrowDownToLine, Check, Copy, FileText, History, Maximize2, Trash2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useT } from "../../i18n";
import { resultKey, resultRequest, type ResultSelection, type VoiceResult, type VoiceResultRef } from "../../lib/voice/results";
import "./voiceResults.css";

interface SourceTurn { role: string; content: string; results?: VoiceResultRef[] }

/**
 * 正文首个标题常常就是文档标题，而窗口顶部已经用同一句话做了标题。
 * 这里只在两者确实相同时剥掉正文那一行——存储的 Markdown 一个字都不改（复制/导出仍取原文），
 * 避免同一屏出现两个同级大标题。
 */
function withoutDuplicateTitle(markdown: string, title?: string): string {
  if (!title) return markdown;
  const body = markdown.replace(/^(\s*\r?\n)+/, "");
  const heading = /^#{1,6}[ \t]+(.+?)[ \t]*$/m.exec(body);
  if (!heading || heading.index !== 0) return markdown;
  const normalize = (value: string) => value.replace(/[*_`~]/g, "").replace(/\s+/g, "").toLowerCase();
  if (normalize(heading[1]) !== normalize(title)) return markdown;
  return body.slice(heading[0].length).replace(/^(\s*\r?\n)+/, "");
}

/** Local documents never resolve relative paths against whichever project is open. */
export function ResultMarkdown({ content }: { content: string }) {
  const t = useT();
  return <ReactMarkdown remarkPlugins={[remarkGfm]} skipHtml components={{
    a: ({ href, children }) => {
      if (href?.startsWith("#")) return <a href={href}>{children}</a>;
      if (!href || !/^https?:\/\//i.test(href)) return <span>{children}</span>;
      return <a href={href} onClick={(event) => { event.preventDefault(); void open(href).catch(console.error); }}>{children}</a>;
    },
    // External images remain explicit links. They are not a snapshot and must
    // not silently contact a server when a user reopens a historical document.
    img: ({ src, alt }) => /^https?:\/\//i.test(src ?? "")
      ? <a href={src} onClick={(event) => { event.preventDefault(); void open(src!).catch(console.error); }}>{t("companion.result_window.image_link", { alt: alt || t("companion.result_window.image") })}</a>
      : <span className="voice-result-image-missing">{t("companion.result_window.image_missing", { alt: alt || t("companion.result_window.image") })}</span>,
  }}>{content}</ReactMarkdown>;
}

export default function VoiceResultWindow() {
  const t = useT();
  const [selection, setSelection] = useState<ResultSelection | null>(null);
  const [document, setDocument] = useState<VoiceResult | null>(null);
  const [results, setResults] = useState<VoiceResultRef[]>([]);
  const [turns, setTurns] = useState<SourceTurn[]>([]);
  const [pending, setPending] = useState<ResultSelection | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [sourceOpen, setSourceOpen] = useState(false);
  const [deleteConfirm, setDeleteConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  const follow = useRef(true);
  const seen = useRef(0);
  useEffect(() => {
    let disposed = false;
    let unlisten: (() => void) | undefined;
    const receive = (value: ResultSelection) => {
      seen.current++;
      if (value.automatic && !follow.current) { setPending(value); return; }
      follow.current = value.automatic !== false;
      setSelection(value); setPending(null); setSourceOpen(false);
    };
    void (async () => {
      unlisten = await listen<ResultSelection>("voice-result-selected", ({ payload }) => { if (!disposed) receive(payload); });
      if (disposed) { unlisten(); return; }
      const revision = seen.current;
      const value = await invoke<ResultSelection | null>("voice_result_selection");
      if (!disposed && revision === seen.current) {
        if (value) receive(value);
        else { setLoading(false); setError(t("companion.result_window.no_selection")); }
      }
    })().catch((cause) => { if (!disposed) { setLoading(false); setError(String(cause)); } });
    return () => { disposed = true; unlisten?.(); };
    // 启动只订阅一次：文案变化不需要重新挂监听。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!selection) return;
    let disposed = false;
    setLoading(true); setError(""); setNotice(""); setDeleteConfirm(false); setDocument(null);
    setTurns([]); setResults([]);
    void resultRequest<VoiceResult>("read", { result_id: selection.result_id, revision: selection.revision })
      .then(async (value) => {
        if (disposed) return;
        setDocument(value); setLoading(false);
        try {
          const source = await resultRequest<{ turns: SourceTurn[] }>("thread", { thread_id: value.thread_id });
          if (!disposed) { setTurns(source.turns); setResults(source.turns.flatMap((turn) => turn.results ?? [])); }
        } catch { if (!disposed) { setResults([value]); setTurns([]); setNotice(t("companion.result_window.source_unreadable")); } }
      })
      .catch((cause) => { if (!disposed) { setLoading(false); setError(String(cause)); } });
    return () => { disposed = true; };
  }, [selection, retry, t]);

  const choose = (value: ResultSelection) => {
    follow.current = false; setSourceOpen(false); setSelection({ ...value, automatic: false });
  };
  const copy = async () => {
    if (!document) return;
    try { await writeText(document.markdown); setNotice(t("companion.result_window.copied")); }
    catch { setNotice(t("companion.result_window.copy_failed")); }
  };
  const download = async () => {
    if (!document) return;
    try {
      const saved = await invoke<boolean>("export_voice_result", { resultId: document.result_id, revision: document.revision });
      setNotice(saved ? t("companion.result_window.exported") : t("companion.result_window.export_canceled"));
    } catch (cause) { setNotice(t("companion.result_window.export_failed", { error: String(cause) })); }
  };
  const remove = async () => {
    if (!document) return;
    setBusy(true);
    try {
      await resultRequest("delete", { result_id: document.result_id, revision: document.revision });
      setRetry((value) => value + 1);
    } catch (cause) { setNotice(String(cause)); }
    finally { setBusy(false); setDeleteConfirm(false); }
  };
  return <div className="voice-results-window">
    <header className="voice-results-toolbar">
      <div className="voice-results-heading"><FileText size={20} /><div><h1>{document?.title ?? t("companion.result_window.default_title")}</h1>
        <p>{loading ? t("companion.result_window.loading") : document?.status === "deleted" ? t("companion.result_window.status_deleted") : document ? t("companion.result_window.status_doc", { revision: document.revision }) : t("companion.result_window.subtitle_fallback")}</p></div></div>
      <div className="voice-results-actions">
        {results.length > 1 && <select className="voice-results-picker" aria-label={t("companion.result_window.picker_aria")} value={selection ? resultKey(selection) : ""}
          onChange={(event) => { const result = results.find((item) => resultKey(item) === event.target.value); if (result) choose(result); }}>
          {!results.length && <option value="">{t("companion.result_window.picker_empty")}</option>}
          {results.map((result) => <option key={`${result.turn_id}:${resultKey(result)}`} value={resultKey(result)}>{t("companion.result_window.option", { title: result.title, revision: result.revision })}</option>)}
        </select>}
        <button type="button" onClick={() => setSourceOpen((value) => !value)} disabled={!turns.length} aria-pressed={sourceOpen}><History size={16} />{t("companion.result_window.source")}</button>
        <button type="button" onClick={() => void copy()} disabled={!document || document.status === "deleted"}><Copy size={16} />{t("companion.result_window.copy")}</button>
        <button type="button" onClick={() => void download()} disabled={!document || document.status === "deleted"}><ArrowDownToLine size={16} />{t("companion.result_window.export")}</button>
        <button type="button" onClick={() => void getCurrentWindow().toggleMaximize()} aria-label={t("companion.result_window.maximize")}><Maximize2 size={16} /></button>
        <button type="button" onClick={() => void getCurrentWindow().hide()} aria-label={t("companion.result_window.hide")}><X size={18} /></button>
      </div>
    </header>
    {pending && <div className="voice-results-notice" role="status">{t("companion.result_window.new_ready")}
      <button type="button" onClick={() => { follow.current = true; setSelection(pending); setPending(null); }}>{t("companion.result_window.view_new")}</button></div>}
    {notice && <div className="voice-results-notice" role="status">{notice}</div>}
    <div className="voice-results-layout">
      {/* 只有一条结果时侧栏没有可切换的东西，只会白占一列宽度；≥2 条才出现。 */}
      {results.length > 1 && <aside className="voice-results-sidebar" aria-label={t("companion.result_window.sidebar_aria")}><h2>{t("companion.result_window.sidebar_title")} <span>{results.length}</span></h2>
        {results.map((result) => <button type="button" key={`${result.turn_id}:${resultKey(result)}`} onClick={() => choose(result)}
          aria-current={selection && resultKey(selection) === resultKey(result) ? "true" : undefined}>
          <span>{result.title}</span><small>{result.status === "deleted" ? t("companion.result_window.item_meta_deleted", { revision: result.revision }) : t("companion.result_window.item_meta_saved", { revision: result.revision })}</small>
        </button>)}
      </aside>}
      <main className="voice-results-content" aria-busy={loading}>
        {loading && <p role="status" className="voice-results-empty">{t("companion.result_window.opening")}</p>}
        {error && <div role="alert" className="voice-results-empty"><p>{error}</p><button type="button" onClick={() => setRetry((value) => value + 1)}>{t("companion.result_window.retry")}</button></div>}
        {!loading && document?.status === "deleted" && <div className="voice-results-empty"><Trash2 size={24} /><h2>{t("companion.result_window.deleted_title")}</h2><p>{t("companion.result_window.deleted_body")}</p></div>}
        {!loading && document?.status === "saved" && (sourceOpen ? <section className="voice-results-source" aria-label={t("companion.result_window.source_aria")}><h2>{t("companion.result_window.source_title")}</h2>
          <p>{t("companion.result_window.source_note")}</p>{turns.map((turn, index) => <div key={index}><strong>{turn.role === "user" ? t("companion.result_window.speaker_me") : t("companion.result_window.speaker_robot")}</strong><p>{turn.content}</p></div>)}
          </section> : <article className="voice-results-document history-rendered workspace-markdown"><ResultMarkdown content={withoutDuplicateTitle(document.markdown, document.title)} /></article>)}
      </main>
    </div>
    <footer className="voice-results-footer"><span><Check size={14} />{t("companion.result_window.footer_note")}</span>
      {deleteConfirm ? <div><span>{t("companion.result_window.delete_confirm")}</span><button type="button" onClick={() => setDeleteConfirm(false)} disabled={busy}>{t("companion.result_window.cancel")}</button>
        <button type="button" className="voice-results-delete" disabled={busy} onClick={() => void remove()}>{busy ? t("companion.result_window.deleting") : t("companion.result_window.confirm_delete")}</button></div>
        : <button type="button" className="voice-results-delete" onClick={() => setDeleteConfirm(true)} disabled={!document || document.status === "deleted"}><Trash2 size={14} />{t("companion.result_window.delete")}</button>}
    </footer>
  </div>;
}
