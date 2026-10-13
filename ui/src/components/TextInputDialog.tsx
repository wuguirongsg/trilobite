import { useEffect, useRef } from "react";

type TextInputDialogProps = {
  title: string;
  value: string;
  placeholder?: string;
  confirmLabel: string;
  cancelLabel: string;
  busy?: boolean;
  onChange: (value: string) => void;
  onConfirm: () => void;
  onCancel: () => void;
};

/**
 * In-app single-line text input; prefer over window.prompt, which is unreliable
 * in the Tauri WebView (the prompt panel is not implemented, so it returns null
 * and the caller silently does nothing).
 */
export function TextInputDialog({
  title,
  value,
  placeholder,
  confirmLabel,
  cancelLabel,
  busy = false,
  onChange,
  onConfirm,
  onCancel,
}: TextInputDialogProps) {
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.focus();
    el.select();
  }, []);

  const canConfirm = !busy && value.trim().length > 0;

  return (
    <div
      className="fixed inset-0 z-[400] flex items-center justify-center bg-black/20 p-6 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="text-input-dialog-title"
      onClick={busy ? undefined : onCancel}
    >
      <div
        className="w-full max-w-sm rounded-xl border border-outline-variant/20 bg-surface p-5 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <h3 id="text-input-dialog-title" className="text-base font-semibold text-on-surface">
          {title}
        </h3>
        <input
          ref={inputRef}
          value={value}
          placeholder={placeholder}
          disabled={busy}
          aria-label={title}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              if (canConfirm) onConfirm();
            } else if (e.key === "Escape") {
              e.preventDefault();
              onCancel();
            }
          }}
          className="mt-3 h-9 w-full rounded-lg border border-outline-variant/40 bg-surface-container-lowest px-3 text-sm text-on-surface outline-none focus:border-primary disabled:opacity-50"
        />
        <div className="mt-5 flex justify-end gap-2.5">
          <button
            type="button"
            disabled={busy}
            onClick={onCancel}
            className="h-9 rounded-lg border border-outline-variant/30 px-3.5 text-sm font-medium text-on-surface hover:bg-surface-container disabled:opacity-50"
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            disabled={!canConfirm}
            onClick={onConfirm}
            className="h-9 rounded-lg bg-primary px-3.5 text-sm font-medium text-on-primary hover:opacity-90 disabled:opacity-50"
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
