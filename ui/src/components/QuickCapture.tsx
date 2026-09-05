import { useEffect, useRef, useState } from "react";
import { PenLine, X } from "lucide-react";
import { api } from "../lib/tauri";
import { useNoteStore } from "../stores/noteStore";

interface QuickCaptureProps {
  open: boolean;
  onClose: () => void;
}

export default function QuickCapture({ open, onClose }: QuickCaptureProps) {
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const titleRef = useRef<HTMLInputElement>(null);

  const { loadNotes } = useNoteStore();

  useEffect(() => {
    if (open) {
      setTitle("");
      setBody("");
      setError(null);
      setTimeout(() => titleRef.current?.focus(), 30);
    }
  }, [open]);

  async function handleSave() {
    const noteTitle = title.trim() || new Date().toLocaleString();
    setSaving(true);
    setError(null);
    try {
      await api.saveNote({
        id: "",
        target_folder: "inbox",
        front_matter: {
          title: noteTitle,
          source_type: "manual",
          auto_generated: false,
          tags: ["inbox"],
        },
        body: body,
      });
      // 刷新笔记列表
      await loadNotes();
      onClose();
    } catch (e) {
      setError(String(e));
    } finally {
      setSaving(false);
    }
  }

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Escape") {
      onClose();
      return;
    }
    // title 输入框：Tab 跳到 body
    if (e.key === "Tab" && e.target === titleRef.current) {
      e.preventDefault();
      document.getElementById("quick-capture-body")?.focus();
      return;
    }
    // body 输入：Cmd+Enter 或 Ctrl+Enter 保存
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      if (!saving) handleSave();
    }
  }

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center pt-[20vh] bg-black/25 backdrop-blur-[2px]"
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
    >
      <div
        className="w-full max-w-lg mx-4 bg-surface border border-outline rounded-2xl shadow-2xl flex flex-col overflow-hidden"
        onKeyDown={handleKeyDown}
      >
        {/* 标题栏 */}
        <div className="flex items-center gap-2 px-4 py-3 border-b border-outline">
          <PenLine size={16} className="text-primary shrink-0" />
          <span className="text-sm font-medium text-on-surface">快速录入</span>
          <span className="text-xs text-on-surface-variant ml-1">→ inbox/</span>
          <button onClick={onClose} className="ml-auto text-on-surface-variant hover:text-on-surface transition-colors">
            <X size={16} />
          </button>
        </div>

        {/* 标题输入 */}
        <div className="px-4 pt-3">
          <input
            ref={titleRef}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="标题（可选，留空自动用时间）"
            className="w-full bg-transparent text-on-surface placeholder:text-on-surface-variant outline-none text-sm border-b border-outline pb-2 mb-3"
          />
        </div>

        {/* 正文输入 */}
        <div className="px-4 pb-3">
          <textarea
            id="quick-capture-body"
            value={body}
            onChange={(e) => setBody(e.target.value)}
            placeholder="记录想法、链接、随手笔记…"
            rows={5}
            className="w-full bg-transparent text-on-surface placeholder:text-on-surface-variant outline-none text-sm resize-none"
          />
        </div>

        {/* 错误 */}
        {error && (
          <div className="px-4 pb-2 text-error text-xs">{error}</div>
        )}

        {/* 底部操作 */}
        <div className="flex items-center justify-between px-4 py-2 border-t border-outline bg-surface-container">
          <span className="text-xs text-on-surface-variant">
            Cmd+Enter 保存 · Esc 关闭 · Tab 切换
          </span>
          <button
            onClick={handleSave}
            disabled={saving}
            className="px-3 py-1.5 bg-primary text-on-primary text-xs font-medium rounded-lg hover:bg-primary/90 disabled:opacity-50 transition-colors"
          >
            {saving ? "保存中…" : "保存"}
          </button>
        </div>
      </div>
    </div>
  );
}
