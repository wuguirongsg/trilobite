import { convertFileSrc } from "@tauri-apps/api/core";
import { useFileStore } from "../../stores/fileStore";

export function ImagePreview() {
  const current = useFileStore((s) => s.current);
  if (!current?.absolutePath) return null;
  return (
    <div className="h-full w-full flex items-center justify-center bg-surface overflow-auto p-6">
      <img
        src={convertFileSrc(current.absolutePath)}
        alt={current.name}
        className="max-w-full max-h-full object-contain"
      />
    </div>
  );
}
