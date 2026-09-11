import { useEffect, useRef, useState } from "react";
import { ChevronDown, X } from "lucide-react";
import { FileMentionPicker } from "../agent/FileMentionPicker";

interface FileSelectorProps {
  value?: string | null;
  onChange: (path: string | null) => void;
  placeholder?: string;
  disabled?: boolean;
  className?: string;
  align?: "left" | "right";
}

function fileName(path: string): string {
  return path.split("/").pop() || path;
}

export function FileSelector({
  value,
  onChange,
  placeholder = "选择工作区文件…",
  disabled = false,
  className = "",
  align = "left",
}: FileSelectorProps) {
  const [isOpen, setIsOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!isOpen) return;
    const handleOutsideClick = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setIsOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, [isOpen]);

  const displayLabel = value ? fileName(value) : placeholder;

  return (
    <div ref={containerRef} className="relative w-full">
      <button
        type="button"
        disabled={disabled}
        onClick={() => setIsOpen(!isOpen)}
        className={`w-full text-left flex items-center justify-between transition-colors ${className}`}
      >
        <span className="truncate flex-1">{displayLabel}</span>
        {value ? (
          <span
            onClick={(e) => {
              e.stopPropagation();
              onChange(null);
            }}
            className="p-0.5 rounded hover:bg-surface-container text-on-surface-variant/60 hover:text-error ml-1"
          >
            <X size={12} />
          </span>
        ) : (
          <ChevronDown size={14} className="text-on-surface-variant/50 ml-1" />
        )}
      </button>

      {isOpen && (
        <FileMentionPicker
          className={`absolute top-full mt-1 ${
            align === "right" ? "right-0" : "left-0"
          } w-72 max-h-80 bg-surface-container-lowest border border-outline-variant/30 rounded-xl shadow-lg flex flex-col z-[100]`}
          onSelect={(file) => {
            onChange(file.path);
            setIsOpen(false);
          }}
          onClose={() => setIsOpen(false)}
        />
      )}
    </div>
  );
}
