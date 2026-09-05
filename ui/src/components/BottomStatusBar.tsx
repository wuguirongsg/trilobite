import { useUiStore } from "../stores/uiStore";
import { useAgentStore } from "../stores/agentStore";
import { useFileStore } from "../stores/fileStore";

export function BottomStatusBar() {
  const gitStatus = useUiStore((s) => s.gitStatus);
  const streaming = useAgentStore((s) => s.streaming);
  const currentFile = useFileStore((s) => s.current);

  const branchName = gitStatus?.branch || "main";
  const fileExt = currentFile?.relativePath.split(".").pop()?.toUpperCase() || "MD";

  return (
    <footer className="h-6 bg-surface-container-lowest/90 border-t border-outline-variant/20 flex items-center justify-between px-3 text-[11px] font-mono text-on-surface-variant/70 z-30 select-none flex-shrink-0">
      <div className="flex items-center space-x-4">
        <div className="flex items-center space-x-1.5 text-primary">
          <span className="w-1.5 h-1.5 rounded-full bg-primary animate-pulse" />
          <span className="font-semibold">EVO_CORE: 0 ERRORS</span>
        </div>
        <div className="flex items-center space-x-1">
          <span className="text-on-surface-variant/40">BRANCH:</span>
          <span className="text-on-surface">{branchName}</span>
        </div>
        <div className="flex items-center space-x-1">
          <span className="text-on-surface-variant/40">ENCODING:</span>
          <span className="text-on-surface">UTF-8</span>
        </div>
        {currentFile && (
          <div className="hidden sm:flex items-center space-x-1">
            <span className="text-on-surface-variant/40">SYNTAX:</span>
            <span className="text-on-surface">{fileExt}</span>
          </div>
        )}
      </div>
      <div className="flex items-center space-x-4">
        <div className="hidden md:flex items-center space-x-1">
          <span className="text-on-surface-variant/40">MEMORY:</span>
          <span className="text-on-surface">412 MB</span>
        </div>
        <div className="hidden sm:flex items-center space-x-1">
          <span className="text-on-surface-variant/40">STATE:</span>
          <span className={streaming ? "text-primary animate-pulse font-bold" : "text-on-surface"}>
            {streaming ? "REASONING..." : "IDLE"}
          </span>
        </div>
        <div className="flex items-center space-x-1.5 text-secondary">
          <span className="w-1.5 h-1.5 rounded-full bg-secondary animate-pulse" />
          <span className="font-semibold">AUTONOMY: LEVEL 2</span>
        </div>
      </div>
    </footer>
  );
}
