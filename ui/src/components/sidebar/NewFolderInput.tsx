import { FolderPlus } from "lucide-react";
import { useEffect, useRef, useState } from "react";

export function NewFolderInput({
  parentPath,
  onConfirm,
  onCancel,
}: {
  parentPath: string;
  onConfirm: (parentPath: string, name: string) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    console.log("[newFolder] NewFolderInput mounted, parentPath=", parentPath);
    inputRef.current?.focus();
  }, []);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter") {
      e.preventDefault();
      if (name.trim()) {
        console.log("[newFolder] Enter pressed, name=", name.trim());
        onConfirm(parentPath, name.trim());
      }
    }
    if (e.key === "Escape") onCancel();
  };

  return (
    <div className="flex items-center gap-1.5 px-3 py-1.5 mx-1 rounded-lg bg-surface-container border border-primary/30">
      <FolderPlus size={11} className="text-primary/60 flex-shrink-0" />
      <input
        ref={inputRef}
        value={name}
        onChange={(e) => setName(e.target.value)}
        onKeyDown={handleKeyDown}
        onBlur={() => { if (!name.trim()) onCancel(); }}
        placeholder="文件夹名称"
        className="flex-1 min-w-0 text-[12px] bg-transparent outline-none text-on-surface placeholder:text-on-surface-variant/40"
      />
      <button
        onMouseDown={(e) => { e.preventDefault(); if (name.trim()) onConfirm(parentPath, name.trim()); }}
        className="text-primary text-[10px] font-medium flex-shrink-0 hover:opacity-80"
      >
        确认
      </button>
    </div>
  );
}
