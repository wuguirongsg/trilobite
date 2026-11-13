import { ChevronDown, ChevronUp } from "lucide-react";
import { useEffect, useState } from "react";
import { useT } from "../../i18n";
import { COLLAPSE_UNMOUNT_MS } from "./motion";
import { thoughtPreview } from "./streamBlocks";

export function ThoughtBlock({ thought, streaming }: { thought: string; streaming?: boolean }) {
  const t = useT();
  const [open, setOpen] = useState(Boolean(streaming));
  // 收起态不保留正文：0fr 折叠仍然参与布局，历史里几十个思考块叠起来会明显拖慢
  // 滚动与搜索（原来的 hidden 是完全不参与布局的）。但过渡期间要留着内容撑高度，
  // 所以等收起动画结束再卸载。
  const [mounted, setMounted] = useState(Boolean(streaming));
  const preview = thoughtPreview(thought);

  useEffect(() => {
    setOpen(Boolean(streaming));
  }, [streaming]);

  useEffect(() => {
    if (open) {
      setMounted(true);
      return;
    }
    if (!mounted) return;
    const timer = setTimeout(() => setMounted(false), COLLAPSE_UNMOUNT_MS);
    return () => clearTimeout(timer);
  }, [open, mounted]);

  return (
    <div className="tlb-block-in w-full rounded-lg border border-outline-variant/30 bg-surface text-on-surface-variant overflow-hidden font-mono text-xs shadow-sm">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between gap-2 px-3 py-1.5 text-[10px] font-semibold tracking-wider hover:bg-surface-container/60 transition-colors text-secondary cursor-pointer select-none"
      >
        <div className="flex items-center gap-1.5 min-w-0 flex-1">
          <span aria-hidden="true" className={`shrink-0 text-secondary leading-none ${streaming ? "animate-pulse" : ""}`}>✦</span>
          {!open && preview && (
            <span className="min-w-0 flex-1 font-normal tracking-normal text-on-surface/70 truncate text-left">{preview}</span>
          )}
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <span className="text-[10px] text-on-surface-variant/60">{t("agent.proc.thinking")}</span>
          {open ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
        </div>
      </button>
      {/* 折叠走高度过渡而不是 hidden：hidden 一帧内消失，整段内容会突然塌掉 */}
      <div className="tlb-collapse" data-collapsed={open ? "false" : "true"}>
        {mounted && (
          <div className="px-3 pb-2 text-[11px] leading-relaxed whitespace-pre-wrap max-h-48 overflow-y-auto border-t border-outline-variant/20 pt-1 text-on-surface/80 font-mono cyber-scrollbar">
            {thought}
          </div>
        )}
      </div>
    </div>
  );
}
