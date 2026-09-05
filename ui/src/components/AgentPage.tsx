import { Bot, Check, CheckCircle, ExternalLink, FileText, Folder, Loader2, Link, XCircle, Zap, Sparkles } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../lib/tauri";
import { SidecarNotReadyError, parseSse, postSidecar, resolveSidecarPort } from "../lib/sidecar";
import { useNoteStore } from "../stores/noteStore";
import { useUiStore } from "../stores/uiStore";
import { useT } from "../i18n";
import type { Note } from "../types";

type StepStatus = "idle" | "active" | "done";
type Mode = "fast" | "ai";
type Phase = "form" | "progress" | "done" | "error";

interface Step {
  label: string;
  status: StepStatus;
}

function StepRow({ label, status }: Step) {
  return (
    <div className="flex items-center gap-3">
      <div className="w-5 h-5 flex items-center justify-center flex-shrink-0">
        {status === "idle" && <div className="w-2 h-2 rounded-full bg-on-surface-variant/20" />}
        {status === "active" && <Loader2 size={14} className="text-primary animate-spin" />}
        {status === "done" && <Check size={14} className="text-primary" />}
      </div>
      <span className={`text-sm transition-colors ${
        status === "active" ? "text-on-surface font-medium"
          : status === "done" ? "text-on-surface"
          : "text-on-surface-variant/40"
      }`}>
        {label}
      </span>
    </div>
  );
}


export default function AgentPage() {
  const t = useT();
  const { openNote } = useNoteStore();
  const { setView } = useUiStore();

  const FAST_STEPS: Step[] = [
    { label: t("capture.steps.fetch_page"), status: "idle" },
    { label: t("capture.steps.extract_text"), status: "idle" },
    { label: t("capture.steps.write_note"), status: "idle" },
    { label: t("capture.steps.git_commit"), status: "idle" },
  ];

  const AI_STEP_MAP: Record<string, string> = {
    fetch: t("capture.steps.ai_fetch"),
    summarize: t("capture.steps.ai_summarize"),
    assemble: t("capture.steps.ai_assemble"),
    save: t("capture.steps.ai_save"),
  };
  const AI_STEP_KEYS = ["fetch", "summarize", "assemble", "save"];

  function makeAiSteps(): Step[] {
    return AI_STEP_KEYS.map((k) => ({ label: AI_STEP_MAP[k], status: "idle" }));
  }

  const [mode, setMode] = useState<Mode>("fast");
  const [ingestMode, setIngestMode] = useState<"summarize" | "preserve">("summarize");
  const [url, setUrl] = useState("");
  const [folder, setFolder] = useState("");
  const [folders, setFolders] = useState<string[]>([]);
  const [phase, setPhase] = useState<Phase>("form");
  const [steps, setSteps] = useState<Step[]>(FAST_STEPS);
  const [result, setResult] = useState<Note | null>(null);
  const [error, setError] = useState<string>("");
  const [tokenBuf, setTokenBuf] = useState("");
  const tokenRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api.listFolders().then(setFolders).catch(() => {});
  }, []);

  useEffect(() => {
    if (tokenRef.current) {
      tokenRef.current.scrollTop = tokenRef.current.scrollHeight;
    }
  }, [tokenBuf]);

  function setStepStatus(index: number, status: StepStatus) {
    setSteps((prev) => prev.map((s, i) => (i === index ? { ...s, status } : s)));
  }

  async function handleFastIngest() {
    if (!url.trim()) return;
    setPhase("progress");
    const fresh = FAST_STEPS.map((s) => ({ ...s }));
    setSteps(fresh);
    setStepStatus(0, "active");
    try {
      const timer1 = setTimeout(() => { setStepStatus(0, "done"); setStepStatus(1, "active"); }, 800);
      const timer2 = setTimeout(() => { setStepStatus(1, "done"); setStepStatus(2, "active"); }, 1600);
      const note = await api.ingestUrl(url.trim(), { folder });
      clearTimeout(timer1);
      clearTimeout(timer2);
      setSteps(FAST_STEPS.map((s) => ({ ...s, status: "done" as StepStatus })));
      setResult(note);
      setPhase("done");
    } catch (e) {
      setError(String(e));
      setPhase("error");
    }
  }

  async function handleAiIngest() {
    if (!url.trim()) return;
    setPhase("progress");
    setSteps(makeAiSteps());
    setTokenBuf("");

    let port: number;
    try {
      port = await resolveSidecarPort();
    } catch (e) {
      setError(
        e instanceof SidecarNotReadyError && e.reason === "no_port"
          ? t("capture.err_no_port")
          : t("capture.err_not_started"),
      );
      setPhase("error");
      return;
    }

    let response: Response;
    try {
      response = await postSidecar(port, "/ingest", {
        source_type: "url",
        source: url.trim(),
        options: { mode: ingestMode },
      });
    } catch (e) {
      setError(t("capture.err_connect", { error: String(e) }));
      setPhase("error");
      return;
    }

    const stepIndex = (key: string) => AI_STEP_KEYS.indexOf(key);

    try {
      for await (const evt of parseSse(response)) {
        if (evt.type === "step") {
          const idx = stepIndex(evt.step as string);
          if (idx >= 0) {
            if (evt.status === "start") setStepStatus(idx, "active");
            if (evt.status === "done") setStepStatus(idx, "done");
          }
        } else if (evt.type === "token") {
          setTokenBuf((prev) => prev + (evt.content as string));
        } else if (evt.type === "error") {
          setError((evt.message as string) ?? t("errors.unknown"));
          setPhase("error");
          return;
        } else if (evt.type === "done") {
          setStepStatus(stepIndex("save"), "active");
          const draft = evt.draft as {
            title: string; summary: string;
            body_markdown: string; source: string;
          };
          const noteInput = {
            id: "",
            target_folder: folder || undefined,
            front_matter: {
              title: draft.title,
              summary: draft.summary,
              tags: [],
              source: draft.source,
              source_type: "webpage" as const,
              auto_generated: true,
            },
            body: draft.body_markdown,
          };
          const saved = await api.saveNote(noteInput);
          setStepStatus(stepIndex("save"), "done");
          setResult(saved);
          setPhase("done");
        }
      }
    } catch (e) {
      setError(t("capture.err_failed", { error: String(e) }));
      setPhase("error");
    }
  }

  function handleSubmit() {
    return mode === "fast" ? handleFastIngest() : handleAiIngest();
  }

  function handleReset() {
    setUrl("");
    setFolder("");
    setPhase("form");
    setSteps(mode === "fast" ? FAST_STEPS.map((s) => ({ ...s })) : makeAiSteps());
    setResult(null);
    setError("");
    setTokenBuf("");
  }

  async function handleOpenResult() {
    if (!result) return;
    await openNote(result.id);
    setView("workspace");
  }

  const activeStep = steps.find((s) => s.status === "active")?.label;

  return (
    <div className="flex flex-col h-full bg-background">
      <div className="flex-1 overflow-y-auto">
        <div className="max-w-[640px] mx-auto px-6 py-10 space-y-8">
          {/* Header */}
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-primary-container flex items-center justify-center">
              <Bot size={16} className="text-on-primary-container" />
            </div>
            <div>
              <h2 className="text-sm font-bold text-on-surface">{t("capture.title")}</h2>
              <p className="text-xs text-on-surface-variant/60">
                {t("capture.subtitle")}
              </p>
            </div>
          </div>

          {/* Mode toggle */}
          {phase === "form" && (
            <div className="flex gap-2 p-1 bg-surface-container rounded-xl">
              <button
                onClick={() => { setMode("fast"); setSteps(FAST_STEPS.map((s) => ({ ...s }))); }}
                className={`flex-1 flex items-center justify-center gap-2 py-2 rounded-lg text-xs font-medium transition-all ${
                  mode === "fast"
                    ? "bg-background shadow-sm text-on-surface"
                    : "text-on-surface-variant/60 hover:text-on-surface"
                }`}
              >
                <Zap size={13} />
                {t("capture.mode_fast")}
              </button>
              <button
                onClick={() => { setMode("ai"); setSteps(makeAiSteps()); }}
                className={`flex-1 flex items-center justify-center gap-2 py-2 rounded-lg text-xs font-medium transition-all ${
                  mode === "ai"
                    ? "bg-background shadow-sm text-on-surface"
                    : "text-on-surface-variant/60 hover:text-on-surface"
                }`}
              >
                <Sparkles size={13} />
                {t("capture.mode_ai")}
              </button>
            </div>
          )}

          {/* Mode description */}
          {phase === "form" && (
            <p className="text-xs text-on-surface-variant/50 -mt-4">
              {mode === "fast" ? t("capture.mode_fast_desc") : t("capture.mode_ai_desc")}
            </p>
          )}

          {/* Form */}
          {phase === "form" && (
            <div className="space-y-5">
              <div className="space-y-2">
                <label className="text-xs font-medium text-on-surface-variant/70 uppercase tracking-wider">
                  {t("capture.url_label")}
                </label>
                <div className="flex items-center gap-2 bg-surface-container-lowest border border-outline-variant/30 rounded-xl px-4 py-3 focus-within:border-primary/50 focus-within:ring-1 focus-within:ring-primary/50 transition-all">
                  <Link size={14} className="text-on-surface-variant/40 flex-shrink-0" />
                  <input
                    className="flex-1 text-sm text-on-surface bg-transparent border-none outline-none placeholder:text-on-surface-variant/30"
                    placeholder="https://example.com/article"
                    value={url}
                    onChange={(e) => setUrl(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
                    autoFocus
                  />
                </div>
              </div>

              <div className="space-y-2">
                <label className="text-xs font-medium text-on-surface-variant/70 uppercase tracking-wider">
                  {t("capture.folder_label")}
                </label>
                <div className="flex items-center gap-2 bg-surface-container-lowest border border-outline-variant/30 rounded-xl px-4 py-3 focus-within:border-primary/50 focus-within:ring-1 focus-within:ring-primary/50 transition-all">
                  <Folder size={14} className="text-on-surface-variant/40 flex-shrink-0" />
                  <select
                    value={folder}
                    onChange={(e) => setFolder(e.target.value)}
                    className="flex-1 text-sm text-on-surface bg-transparent border-none outline-none appearance-none cursor-pointer"
                  >
                    <option value="">{t("capture.folder_root")}</option>
                    {folders.map((f) => (
                      <option key={f} value={f}>{f}</option>
                    ))}
                  </select>
                </div>
              </div>

              {mode === "ai" && (
                <div className="space-y-2">
                  <label className="text-xs font-medium text-on-surface-variant/70 uppercase tracking-wider">
                    {t("capture.ingest_mode_label")}
                  </label>
                  <div className="flex gap-2 p-1 bg-surface-container rounded-xl">
                    <button
                      onClick={() => setIngestMode("summarize")}
                      className={`flex-1 py-2 rounded-lg text-xs font-medium transition-all ${
                        ingestMode === "summarize"
                          ? "bg-background shadow-sm text-on-surface"
                          : "text-on-surface-variant/60 hover:text-on-surface"
                      }`}
                    >
                      {t("capture.ingest_summarize")}
                    </button>
                    <button
                      onClick={() => setIngestMode("preserve")}
                      className={`flex-1 py-2 rounded-lg text-xs font-medium transition-all ${
                        ingestMode === "preserve"
                          ? "bg-background shadow-sm text-on-surface"
                          : "text-on-surface-variant/60 hover:text-on-surface"
                      }`}
                    >
                      {t("capture.ingest_preserve")}
                    </button>
                  </div>
                  <p className="text-xs text-on-surface-variant/40">
                    {ingestMode === "summarize" ? t("capture.ingest_summarize_desc") : t("capture.ingest_preserve_desc")}
                  </p>
                </div>
              )}

              <button
                onClick={handleSubmit}
                disabled={!url.trim()}
                className="w-full py-3 bg-primary text-on-primary rounded-xl text-sm font-medium hover:opacity-90 active:opacity-80 disabled:opacity-30 disabled:cursor-not-allowed transition-all"
              >
                {mode === "fast" ? t("capture.submit_fast") : t("capture.mode_ai")}
              </button>
            </div>
          )}

          {/* Progress */}
          {phase === "progress" && (
            <div className="bg-surface-container-lowest border border-outline-variant/20 rounded-2xl p-6 space-y-5">
              <div className="space-y-1">
                <div className="text-xs font-bold uppercase tracking-widest text-on-surface-variant/50">
                  {t("capture.progress_title")}
                </div>
                <p className="text-sm text-on-surface">
                  {activeStep ?? t("capture.preparing")}
                </p>
              </div>
              <div className="space-y-4">
                {steps.map((step, i) => (
                  <StepRow key={i} {...step} />
                ))}
              </div>
              {mode === "ai" && tokenBuf && (
                <div
                  ref={tokenRef}
                  className="mt-2 max-h-32 overflow-y-auto rounded-lg bg-surface-container p-3 text-xs text-on-surface-variant/70 font-mono leading-relaxed whitespace-pre-wrap"
                >
                  {tokenBuf}
                </div>
              )}
            </div>
          )}

          {/* Done */}
          {phase === "done" && result && (
            <div className="space-y-5">
              <div className="flex items-start gap-3 bg-surface-container-lowest border border-primary/20 rounded-2xl p-5">
                <CheckCircle size={18} className="text-primary flex-shrink-0 mt-0.5" />
                <div className="space-y-2 min-w-0 flex-1">
                  <div className="text-xs font-bold uppercase tracking-widest text-primary">
                    {t("capture.done_title")}
                  </div>
                  <div className="text-sm font-medium text-on-surface truncate">
                    {result.front_matter.title}
                  </div>
                  <div className="flex flex-wrap gap-2 text-2xs text-on-surface-variant/60">
                    <span className="inline-flex items-center gap-1 rounded-full bg-surface-container px-2 py-0.5">
                      <FileText size={11} />
                      {result.id}
                    </span>
                    {result.front_matter.source && (
                      <a
                        className="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2 py-0.5 text-primary"
                        href={result.front_matter.source}
                        title={result.front_matter.source}
                      >
                        <ExternalLink size={11} />
                        {t("capture.done_source")}
                      </a>
                    )}
                  </div>
                  {result.front_matter.summary && (
                    <p className="text-xs text-on-surface-variant/70 leading-relaxed line-clamp-2">
                      {result.front_matter.summary}
                    </p>
                  )}
                  {(result.front_matter.tags ?? []).length > 0 && (
                    <div className="flex flex-wrap gap-1 pt-1">
                      {(result.front_matter.tags ?? []).map((tag) => (
                        <span
                          key={tag}
                          className="px-2 py-0.5 rounded-full bg-primary/10 text-primary text-2xs font-medium"
                        >
                          #{tag}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
              <button
                onClick={handleOpenResult}
                className="w-full py-3 bg-primary text-on-primary rounded-xl text-sm font-medium hover:opacity-90 active:opacity-80 transition-all"
              >
                {t("capture.open_note")}
              </button>
              <button
                onClick={handleReset}
                className="w-full py-3 bg-surface-container border border-outline-variant/30 text-on-surface rounded-xl text-sm font-medium hover:bg-surface-container-high transition-all"
              >
                {t("capture.capture_another")}
              </button>
            </div>
          )}

          {/* Error */}
          {phase === "error" && (
            <div className="space-y-5">
              <div className="flex items-start gap-3 bg-surface-container-lowest border border-error/20 rounded-2xl p-5">
                <XCircle size={18} className="text-error flex-shrink-0 mt-0.5" />
                <div className="space-y-1">
                  <div className="text-xs font-bold uppercase tracking-widest text-error">
                    {t("capture.error_title")}
                  </div>
                  <p className="text-xs text-on-surface-variant/70 leading-relaxed break-all">
                    {error}
                  </p>
                </div>
              </div>
              <button
                onClick={handleReset}
                className="w-full py-3 bg-surface-container border border-outline-variant/30 text-on-surface rounded-xl text-sm font-medium hover:bg-surface-container-high transition-all"
              >
                {t("capture.retry")}
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
