import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { PenLine, X } from "lucide-react";
import { api } from "./lib/tauri";
import { useT } from "./i18n";

async function closeWindow() {
  await invoke("hide_quick_capture_window");
}

function sanitizeFileStem(input: string): string {
  const cleaned = input
    .replace(/[\\/:*?"<>|]/g, "-")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 80)
    .replace(/[. ]+$/, "");
  return cleaned || "capture";
}

function timeSuffix(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
}

export default function QuickCaptureWindow() {
  const t = useT();
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const titleRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setTimeout(() => titleRef.current?.focus(), 50);
  }, []);

  async function handleSave() {
    const fileTitle = title.trim() || new Date().toLocaleString();
    const content = body.trim().length > 0 ? body : `# ${fileTitle}\n`;
    const stem = sanitizeFileStem(fileTitle);
    setSaving(true);
    setError(null);
    try {
      try {
        await api.createWorkspaceFile(`inbox/${stem}.md`, content);
      } catch (e) {
        if (String(e).includes("exists")) {
          await api.createWorkspaceFile(`inbox/${stem}-${timeSuffix()}.md`, content);
        } else {
          throw e;
        }
      }
      setTitle("");
      setBody("");
      await closeWindow();
    } catch (e) {
      setError(String(e));
      setSaving(false);
    }
  }

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Escape") {
      closeWindow();
      return;
    }
    if (e.key === "Tab" && e.target === titleRef.current) {
      e.preventDefault();
      document.getElementById("qc-body")?.focus();
      return;
    }
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      if (!saving) handleSave();
    }
  }

  return (
    <div
      className="flex h-screen flex-col bg-surface text-on-surface overflow-hidden"
      onKeyDown={handleKeyDown}
    >
      {/* 标题栏（拖拽区域） */}
      <div
        className="flex items-center gap-2 px-4 py-3 border-b border-outline select-none shrink-0"
        data-tauri-drag-region
      >
        <PenLine size={15} className="text-primary shrink-0 pointer-events-none" />
        <span className="text-sm font-medium pointer-events-none">{t("companion.capture.title")}</span>
        <span className="text-xs text-on-surface-variant ml-1 pointer-events-none">→ inbox/</span>
        <button
          onClick={closeWindow}
          className="ml-auto text-on-surface-variant hover:text-on-surface transition-colors"
          tabIndex={-1}
        >
          <X size={15} />
        </button>
      </div>

      {/* 标题输入 */}
      <div className="px-4 pt-3 shrink-0">
        <input
          ref={titleRef}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder={t("companion.capture.title_placeholder")}
          className="w-full bg-transparent text-on-surface placeholder:text-on-surface-variant outline-none text-sm border-b border-outline pb-2"
        />
      </div>

      {/* 正文输入 */}
      <div className="px-4 pt-3 flex-1 min-h-0">
        <textarea
          id="qc-body"
          value={body}
          onChange={(e) => setBody(e.target.value)}
          placeholder={t("companion.capture.body_placeholder")}
          className="w-full h-full bg-transparent text-on-surface placeholder:text-on-surface-variant outline-none text-sm resize-none"
        />
      </div>

      {error && (
        <div className="px-4 pb-1 text-error text-xs shrink-0">{error}</div>
      )}

      {/* 底部操作栏 */}
      <div className="flex items-center justify-between px-4 py-2 border-t border-outline bg-surface-container shrink-0">
        <span className="text-xs text-on-surface-variant">{t("companion.capture.shortcuts")}</span>
        <button
          onClick={handleSave}
          disabled={saving}
          className="px-3 py-1.5 bg-primary text-on-primary text-xs font-medium rounded-lg hover:bg-primary/90 disabled:opacity-50 transition-colors"
        >
          {saving ? t("companion.capture.saving") : t("companion.capture.save")}
        </button>
      </div>
    </div>
  );
}
