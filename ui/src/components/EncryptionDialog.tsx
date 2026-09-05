import { AlertTriangle, Eye, EyeOff, Lock, LockOpen, ShieldOff } from "lucide-react";
import { useRef, useState } from "react";
import { api } from "../lib/tauri";
import { useT } from "../i18n";
import type { Note, NoteCommitInfo } from "../types";

interface Props {
  mode: "encrypt" | "unlock" | "decrypt";
  noteId: string;
  onClose: () => void;
  onSuccess: (note: Note) => void;
}

export default function EncryptionDialog({ mode, noteId, onClose, onSuccess }: Props) {
  const t = useT();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showPwd, setShowPwd] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [postEncryptCommits, setPostEncryptCommits] = useState<NoteCommitInfo[] | null>(null);
  const [purging, setPurging] = useState(false);
  const [purgeError, setPurgeError] = useState("");
  const [purgedNote, setPurgedNote] = useState<Note | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const CONFIG = {
    encrypt: {
      title: t("encryption.encrypt_title"),
      icon: <Lock size={18} className="text-amber-500" />,
      desc: t("encryption.encrypt_desc"),
      confirmLabel: t("encryption.encrypt_btn"),
      showConfirm: true,
    },
    unlock: {
      title: t("encryption.unlock_title"),
      icon: <LockOpen size={18} className="text-amber-500" />,
      desc: t("encryption.unlock_desc"),
      confirmLabel: t("encryption.unlock_btn"),
      showConfirm: false,
    },
    decrypt: {
      title: t("encryption.decrypt_title"),
      icon: <ShieldOff size={18} className="text-on-surface-variant/60" />,
      desc: t("encryption.decrypt_desc"),
      confirmLabel: t("encryption.decrypt_btn"),
      showConfirm: false,
    },
  };

  const cfg = CONFIG[mode];

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");

    if (mode === "encrypt" && password !== confirm) {
      setError(t("encryption.err_mismatch"));
      return;
    }
    if (password.length < 6) {
      setError(t("encryption.err_too_short"));
      return;
    }

    setLoading(true);
    try {
      if (mode === "encrypt") {
        await api.encryptNote(noteId, password);
        const updated = await api.getNote(noteId);
        const commits = await api.getNoteGitLog(noteId).catch(() => []);
        const plaintextCommits = commits.filter((c) => c.is_plaintext);
        if (plaintextCommits.length > 0) {
          setPurgedNote(updated);
          setPostEncryptCommits(plaintextCommits);
        } else {
          onSuccess(updated);
        }
      } else if (mode === "unlock") {
        const updated = await api.unlockNote(noteId, password);
        onSuccess(updated);
      } else {
        const updated = await api.decryptNote(noteId, password);
        onSuccess(updated);
      }
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e);
      setError(msg.includes("密码错误") || msg.includes("corrupt") ? t("encryption.err_wrong_password") : String(msg));
    } finally {
      setLoading(false);
    }
  };

  const handlePurgeFromDialog = async () => {
    setPurging(true);
    setPurgeError("");
    try {
      await api.purgeNoteGitHistory(noteId);
      onSuccess(purgedNote!);
    } catch (e) {
      setPurgeError(String(e));
      setPurging(false);
    }
  };

  if (postEncryptCommits && postEncryptCommits.length > 0) {
    return (
      <div
        className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm"
        onClick={(e) => { if (e.target === e.currentTarget) onSuccess(purgedNote!); }}
      >
        <div className="bg-surface-container rounded-2xl shadow-2xl w-[400px] p-6 flex flex-col gap-4">
          <div className="flex items-center gap-2">
            <AlertTriangle size={18} className="text-amber-500" />
            <h2 className="text-[15px] font-semibold text-on-surface">{t("encryption.warning_title")}</h2>
          </div>
          <p className="text-[13px] text-on-surface-variant/70 leading-relaxed">
            {t("encryption.warning_desc", { n: postEncryptCommits.length })}
          </p>
          <div className="bg-amber-500/5 border border-amber-500/20 rounded-xl px-3 py-2 max-h-36 overflow-y-auto space-y-1">
            {postEncryptCommits.map((c) => (
              <div key={c.hash} className="flex items-center gap-2 text-xs">
                <span className="font-mono text-on-surface-variant/40 w-12 flex-shrink-0">{c.short_hash}</span>
                <span className="flex-1 truncate text-on-surface/70">{c.message}</span>
              </div>
            ))}
          </div>
          {purgeError && <p className="text-xs text-red-400">{purgeError}</p>}
          <div className="flex justify-end gap-2 mt-1">
            <button
              type="button"
              onClick={() => onSuccess(purgedNote!)}
              className="px-4 py-2 text-[13px] rounded-xl text-on-surface-variant/70 hover:bg-surface-container-high transition-colors"
            >
              {t("encryption.purge_later")}
            </button>
            <button
              onClick={handlePurgeFromDialog}
              disabled={purging}
              className="px-4 py-2 text-[13px] rounded-xl bg-amber-500 text-white font-medium disabled:opacity-50 hover:bg-amber-600 transition-colors"
            >
              {purging ? t("encryption.purging") : t("encryption.purge_now")}
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm"
      onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}
    >
      <div className="bg-surface-container rounded-2xl shadow-2xl w-[380px] p-6 flex flex-col gap-4">
        <div className="flex items-center gap-2">
          {cfg.icon}
          <h2 className="text-[15px] font-semibold text-on-surface">{cfg.title}</h2>
        </div>

        <p className="text-[13px] text-on-surface-variant/70 leading-relaxed">{cfg.desc}</p>

        <form onSubmit={handleSubmit} className="flex flex-col gap-3">
          <div className="relative">
            <input
              ref={inputRef}
              type={showPwd ? "text" : "password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={t("encryption.password_placeholder")}
              autoFocus
              className="w-full bg-surface rounded-xl border border-outline-variant/30 px-4 py-2.5 text-[14px] text-on-surface placeholder:text-on-surface-variant/40 focus:outline-none focus:border-primary/60 pr-10"
            />
            <button
              type="button"
              onClick={() => setShowPwd(!showPwd)}
              className="absolute right-3 top-1/2 -translate-y-1/2 text-on-surface-variant/40 hover:text-on-surface-variant"
            >
              {showPwd ? <EyeOff size={15} /> : <Eye size={15} />}
            </button>
          </div>

          {cfg.showConfirm && (
            <input
              type={showPwd ? "text" : "password"}
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              placeholder={t("encryption.confirm_placeholder")}
              className="w-full bg-surface rounded-xl border border-outline-variant/30 px-4 py-2.5 text-[14px] text-on-surface placeholder:text-on-surface-variant/40 focus:outline-none focus:border-primary/60"
            />
          )}

          {error && (
            <p className="text-[12px] text-red-400">{error}</p>
          )}

          <div className="flex justify-end gap-2 mt-1">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 text-[13px] rounded-xl text-on-surface-variant/70 hover:bg-surface-container-high transition-colors"
            >
              {t("encryption.cancel")}
            </button>
            <button
              type="submit"
              disabled={loading || !password}
              className="px-4 py-2 text-[13px] rounded-xl bg-primary text-on-primary font-medium disabled:opacity-50 hover:bg-primary/90 transition-colors"
            >
              {loading ? t("encryption.processing") : cfg.confirmLabel}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
