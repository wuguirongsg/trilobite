import { FileText, BookOpen, PenLine } from "lucide-react";
import { useState } from "react";
import { useT } from "../i18n";
import type { NoteType, PageMode } from "../types";

type NoteChoice = "single" | "multi" | "handwriting";

interface NewNoteParams {
  pageMode?: PageMode;
  noteType?: NoteType;
}

interface Props {
  folder?: string;
  onConfirm: (params: NewNoteParams) => void;
  onCancel: () => void;
}

export default function NewNoteTypeDialog({ onConfirm, onCancel }: Props) {
  const t = useT();
  const [selected, setSelected] = useState<NoteChoice>("single");

  const options: { value: NoteChoice; icon: React.ReactNode; label: string; desc: string }[] = [
    {
      value: "single",
      icon: <FileText size={22} className="text-on-surface-variant" />,
      label: t("sidebar.new_note_type_single"),
      desc: t("sidebar.new_note_type_single_desc"),
    },
    {
      value: "multi",
      icon: <BookOpen size={22} className="text-primary" />,
      label: t("sidebar.new_note_type_multi"),
      desc: t("sidebar.new_note_type_multi_desc"),
    },
    {
      value: "handwriting",
      icon: <PenLine size={22} className="text-secondary" />,
      label: t("sidebar.new_note_type_handwriting"),
      desc: t("sidebar.new_note_type_handwriting_desc"),
    },
  ];

  const handleConfirm = () => {
    if (selected === "handwriting") {
      onConfirm({ noteType: "handwriting" });
    } else if (selected === "multi") {
      onConfirm({ pageMode: "multi" });
    } else {
      onConfirm({});
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm"
      onClick={(e) => { if (e.target === e.currentTarget) onCancel(); }}
    >
      <div className="bg-surface-container rounded-2xl shadow-2xl w-[400px] p-6 flex flex-col gap-5">
        <h2 className="text-[15px] font-semibold text-on-surface">
          {t("sidebar.new_note_type_title")}
        </h2>

        <div className="flex flex-col gap-3">
          {options.map((opt) => {
            const isSelected = selected === opt.value;
            return (
              <button
                key={opt.value}
                onClick={() => setSelected(opt.value)}
                className={[
                  "flex items-start gap-3 rounded-xl border p-4 text-left transition-colors",
                  isSelected
                    ? "border-primary bg-primary/8"
                    : "border-outline-variant/30 hover:bg-surface-variant/40",
                ].join(" ")}
              >
                <div className="mt-0.5 shrink-0">{opt.icon}</div>
                <div className="flex flex-col gap-0.5">
                  <span className={[
                    "text-[13px] font-medium",
                    isSelected ? "text-primary" : "text-on-surface",
                  ].join(" ")}>
                    {opt.label}
                  </span>
                  <span className="text-[12px] text-on-surface-variant/70 leading-relaxed">
                    {opt.desc}
                  </span>
                </div>
              </button>
            );
          })}
        </div>

        <div className="flex justify-end gap-2">
          <button
            onClick={onCancel}
            className="px-4 py-2 rounded-lg text-[13px] text-on-surface-variant hover:bg-surface-variant/50 transition-colors"
          >
            {t("sidebar.new_note_type_cancel")}
          </button>
          <button
            onClick={handleConfirm}
            className="px-4 py-2 rounded-lg text-[13px] font-medium bg-primary text-on-primary hover:bg-primary/90 transition-colors"
          >
            {t("sidebar.new_note_type_confirm")}
          </button>
        </div>
      </div>
    </div>
  );
}
