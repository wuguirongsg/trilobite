import { useEffect, useRef, useState } from "react";
import { GitCommit, Loader2, X } from "lucide-react";
import { useT } from "../i18n";
import { useUiStore } from "../stores/uiStore";

function nowTimestamp() {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}`;
}

export function CommitDialog() {
  const { commitDialogOpen, closeCommitDialog, commitAllChanges, gitStatus } =
    useUiStore();
  const [message, setMessage] = useState("");
  const [committing, setCommitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const t = useT();

  const pendingCount = gitStatus
    ? gitStatus.staged + gitStatus.modified + gitStatus.untracked
    : 0;

  useEffect(() => {
    if (commitDialogOpen) {
      setMessage("");
      setError(null);
      setTimeout(() => textareaRef.current?.focus(), 50);
    }
  }, [commitDialogOpen]);

  if (!commitDialogOpen) return null;

  const placeholder = `commit: ${nowTimestamp()}`;

  async function handleCommit() {
    setCommitting(true);
    setError(null);
    try {
      await commitAllChanges(message.trim() || placeholder);
      closeCommitDialog();
    } catch (e) {
      setError(String(e));
    } finally {
      setCommitting(false);
    }
  }

  function handleKeyDown(e: React.KeyboardEvent) {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      handleCommit();
    }
    if (e.key === "Escape") {
      closeCommitDialog();
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 backdrop-blur-[2px]"
      onClick={(e) => { if (e.target === e.currentTarget) closeCommitDialog(); }}
    >
      <div className="w-[440px] bg-surface rounded-2xl shadow-xl border border-outline-variant/20 overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-outline-variant/20">
          <div className="flex items-center gap-2.5">
            <GitCommit size={16} className="text-primary" />
            <span className="text-sm font-semibold text-on-surface">{t("commit.title")}</span>
            {pendingCount > 0 && (
              <span className="text-2xs px-2 py-0.5 rounded-full bg-primary/10 text-primary font-bold">
                {t("commit.files", { count: pendingCount })}
              </span>
            )}
          </div>
          <button
            onClick={closeCommitDialog}
            className="p-1 rounded-md hover:bg-surface-container text-on-surface-variant/50 hover:text-on-surface transition-colors"
          >
            <X size={15} />
          </button>
        </div>

        {/* Body */}
        <div className="px-5 py-4 space-y-3">
          <textarea
            ref={textareaRef}
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={placeholder}
            rows={3}
            className="w-full text-sm font-mono bg-surface-container border border-outline-variant/20 rounded-xl px-3 py-2.5 resize-none placeholder:text-on-surface-variant/30 focus:outline-none focus:border-primary/40 text-on-surface"
          />
          <p className="text-2xs text-on-surface-variant/40">
            {t("commit.hint")}
          </p>
          {error && (
            <p className="text-xs text-error bg-error/5 px-3 py-2 rounded-lg">{error}</p>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-2 px-5 pb-4">
          <button
            onClick={closeCommitDialog}
            className="px-4 py-2 text-sm rounded-lg bg-surface-container text-on-surface-variant hover:bg-surface-container-high transition-colors"
          >
            {t("commit.cancel")}
          </button>
          <button
            onClick={handleCommit}
            disabled={committing}
            className="px-4 py-2 text-sm rounded-lg bg-primary text-on-primary hover:opacity-90 disabled:opacity-50 transition-all flex items-center gap-1.5"
          >
            {committing ? <Loader2 size={14} className="animate-spin" /> : <GitCommit size={14} />}
            {committing ? t("commit.submitting") : t("commit.submit")}
          </button>
        </div>
      </div>
    </div>
  );
}
