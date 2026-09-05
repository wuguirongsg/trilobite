import { useState } from "react";

export interface AttachmentManagerProps {
  attachments: { path: string; name: string; mimeType: string }[];
  onChange: (attachments: { path: string; name: string; mimeType: string }[]) => void;
  disabled?: boolean;
}

// NOTE: This component is no longer used in AgentPanel.
// Attachments are now selected via Tauri's native file dialog which returns paths directly.
export function AttachmentManager(_props: AttachmentManagerProps) {
  return null;
}

export function useDropAttach(
  _onFiles: (files: FileList) => void,
  _disabled?: boolean,
) {
  const [dragOver] = useState(false);
  return {
    dragOver,
    onDragOver: (_e: React.DragEvent) => {},
    onDragLeave: (_e: React.DragEvent) => {},
    onDrop: (_e: React.DragEvent) => {},
  };
}
