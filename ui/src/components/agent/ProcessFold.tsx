import { ChevronDown, ListChecks } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { useT, useI18n, type TFunction } from "../../i18n";
import { shouldRenderToolBlock, summarizeToolCalls } from "./streamBlocks";
import type { StreamBlock, ToolCall } from "./types";

// ── 过程折叠面板 ──────────────────────────────────────────────
//
// 一轮任务完成后，思考 / 工具调用 / 执行旁白属于「过程」：收尾时整段折进一个面板，
// 展开后仍是逐块的原样渲染；最终回答、计划卡、A2UI 界面、授权与绑定等「要人看、
// 要人点」的块一律留在面板外。
//
// 摘要完全由本地数据派生（工具名、次数、关键目标、失败状态），不额外调用模型，
// 因此同一份 blocks 永远得到同一句摘要，历史回看与刷新重连都一致。

const PROCESS_BLOCK_TYPES = new Set<StreamBlock["type"]>(["thought", "tool", "commentary"]);

/** 折入「执行过程」面板的块类型。 */
type FoldedBlock = Extract<StreamBlock, { type: "thought" | "tool" | "commentary" }>;

/** 是否属于可折叠的「过程」块。 */
export function isProcessBlock(block: StreamBlock | undefined): block is FoldedBlock {
  return block != null && PROCESS_BLOCK_TYPES.has(block.type);
}

/**
 * 目标提取的字段优先级：不同工具的「要点」落在不同字段上
 * （read_file 看 path，shell_exec 看 command，web_search 看 query…）。
 */
const TARGET_KEYS = [
  "path",
  "file_path",
  "filepath",
  "note_path",
  "command",
  "url",
  "query",
  "pattern",
  "skill_id",
  "tool_pack_id",
  "name",
  "title",
];

function compactTarget(value: string): string {
  const flat = value.trim().replace(/\s+/g, " ");
  return flat.length > 32 ? `${flat.slice(0, 31)}…` : flat;
}

/** 从工具入参里抽出最多 `limit` 个关键目标，用于「大致做了什么」。 */
export function processTargets(tools: ToolCall[], limit = 3): string[] {
  const targets: string[] = [];
  for (const tool of tools) {
    const input = tool.input ?? {};
    const raw = TARGET_KEYS.map((key) => input[key]).find(
      (value) => typeof value === "string" && value.trim(),
    );
    if (typeof raw !== "string") continue;
    const target = compactTarget(raw);
    if (target.length < 2 || targets.includes(target)) continue;
    targets.push(target);
    if (targets.length >= limit) break;
  }
  return targets;
}

/** 本轮过程的结局：正常 / 出错 / 被停止。出错与停止默认展开，不隐藏失败过程。 */
export type ProcessOutcome = "ok" | "error" | "stopped";

export interface ProcessSummary {
  /** 折入面板的块数量（thinking + tool + commentary）。 */
  blockCount: number;
  toolCount: number;
  failedToolCount: number;
  /** 按工具名聚合，例如 "read_file · search_files ×2"。 */
  tools: string;
  targets: string[];
  outcome: ProcessOutcome;
}

/**
 * 折入面板的块：只算真正会被渲染出来的那些。
 *
 * 与时间线共用同一套可见性规则（`shouldRenderToolBlock`，以及深度分析顶替掉
 * `run_deep_analysis`），否则面板会统计到被计划卡 / 分析卡 / A2UI 界面替换掉的工具调用。
 */
function foldedProcessBlocks(blocks: StreamBlock[], hasDeepAnalysis: boolean): FoldedBlock[] {
  const folded: FoldedBlock[] = [];
  blocks.forEach((block, index) => {
    if (!isProcessBlock(block)) return;
    if (block.type === "tool") {
      if (!shouldRenderToolBlock(blocks, index)) return;
      if (block.tool.name === "run_deep_analysis" && hasDeepAnalysis) return;
    }
    folded.push(block);
  });
  return folded;
}

/**
 * 由消息块派生本轮过程摘要。
 *
 * `content` 用于识别收口时写下的失败痕迹：`error` 事件把正文替换为 `⚠️ …`，
 * 停止与中断则追加「已停止执行 / 运行已中断」的提示语。
 */
export function summarizeProcess(
  blocks: StreamBlock[],
  content = "",
  hasDeepAnalysis = false,
  t: TFunction = useI18n.getState().t,
): ProcessSummary {
  const folded = foldedProcessBlocks(blocks, hasDeepAnalysis);
  const tools = folded
    .filter((block): block is Extract<StreamBlock, { type: "tool" }> => block.type === "tool")
    .map((block) => block.tool);
  const text = content.trim();
  // 与 chatRunClient / ProcessFold 写入的标记文本耦合，必须保持中文原样。
  const stopped = text.includes("已停止执行") || text.includes("运行已中断");
  const failedToolCount = tools.filter((tool) => tool.status === "error").length;
  const errored = failedToolCount > 0 || text.startsWith("⚠️");
  return {
    blockCount: folded.length,
    toolCount: tools.length,
    failedToolCount,
    tools: summarizeToolCalls(tools, t),
    targets: processTargets(tools),
    outcome: stopped ? "stopped" : errored ? "error" : "ok",
  };
}

/**
 * 面板上那一句话：做了什么 + 涉及的关键目标。
 *
 * 工具部分直接复用 `summarizeToolCalls` 的口径（`read_file ×2 · search_files`，
 * 多个不同工具时自带「N 次工具调用」前缀），避免同一信息写两遍。
 */
export function processSummaryText(summary: ProcessSummary, t: TFunction): string {
  const parts = [summary.toolCount === 0 ? t("agent.process.no_tools") : summary.tools];
  if (summary.targets.length > 0) parts.push(summary.targets.join(" · "));
  return parts.filter(Boolean).join(" · ");
}

const TONE = {
  ok: {
    border: "border-outline-variant/30",
    accent: "text-secondary",
    badge: "border-outline-variant/40 bg-surface-container/60 text-on-surface-variant",
  },
  error: {
    border: "border-red-500/40",
    accent: "text-red-500",
    badge: "border-red-500/30 bg-red-500/10 text-red-500",
  },
  stopped: {
    border: "border-amber-500/40",
    accent: "text-amber-500",
    badge: "border-amber-500/30 bg-amber-500/10 text-amber-500",
  },
} as const;

/**
 * 折叠外壳：默认收起，点击展开。
 *
 * 曾经用原生 `<details>`：展开状态由浏览器维护，但开合只能瞬间切换（内容一帧内
 * 消失/出现），这正是对话时间线上下跳动的来源之一。改为受控 state + .tlb-collapse
 * 高度过渡后，"用户手动展开不被流式追加收回" 由「只在 defaultOpen 翻转时同步」保证。
 */
export function ProcessFold({
  summary,
  summaryText,
  defaultOpen,
  lazy = false,
  children,
}: {
  summary: ProcessSummary;
  /** Presentation-only summary for isolated review traces. */
  summaryText?: string;
  defaultOpen?: boolean;
  /**
   * 收起时不挂载子块（默认挂载，保持主聊天界面既有行为）。
   *
   * 长历史里每轮的工具调用与思考都是重内容：即使面板收起，DOM 仍在文档里，
   * 滚动与重渲染都要为它们付代价。惰性模式只在用户第一次展开时挂载，之后保持挂载
   * （再次收起不卸载，避免反复重挂）。展开状态仍由浏览器维护，流式追加不会把面板收回。
   */
  lazy?: boolean;
  children: ReactNode;
}) {
  const t = useT();
  const [open, setOpen] = useState(Boolean(defaultOpen));
  const [mounted, setMounted] = useState(() => !lazy || Boolean(defaultOpen));

  // 与原生 <details> 的 open 属性语义对齐：defaultOpen 翻转时同步开合。
  // 依赖是布尔值本身，所以在配置稳定时用户手动收起的意图不会被重渲染覆盖。
  useEffect(() => {
    setOpen(Boolean(defaultOpen));
    if (defaultOpen) setMounted(true);
  }, [defaultOpen]);

  const toggleFold = () => {
    setOpen((prev) => {
      if (!prev) setMounted(true);
      return !prev;
    });
  };

  const tone = TONE[summary.outcome];
  const text = summaryText ?? processSummaryText(summary, t);
  const badge =
    summary.outcome === "stopped"
      ? t("agent.process.stopped")
      : summary.outcome === "error"
        ? summary.failedToolCount > 0
          ? t("agent.process.failed", { count: summary.failedToolCount })
          : t("agent.process.error")
        : "";

  return (
    <div
      data-process-fold=""
      className={`tlb-block-in w-full rounded-lg border ${tone.border} bg-surface text-on-surface-variant overflow-hidden font-mono text-xs shadow-sm`}
    >
      <button
        type="button"
        onClick={toggleFold}
        aria-expanded={open}
        className="w-full flex items-center justify-between gap-2 px-3 py-1.5 text-[10px] font-semibold tracking-wider hover:bg-surface-container/60 transition-colors cursor-pointer select-none text-left"
        title={text}
      >
        <span className="flex items-center gap-1.5 min-w-0 flex-1">
          <ListChecks size={12} className={`shrink-0 ${tone.accent}`} />
          <span className={`shrink-0 ${tone.accent}`}>{t("agent.process.label")}</span>
          {badge && (
            <span className={`shrink-0 rounded-full border px-1.5 py-0.5 text-[10px] font-normal ${tone.badge}`}>
              {badge}
            </span>
          )}
          <span className="min-w-0 flex-1 truncate font-normal tracking-normal text-on-surface/70 text-left">
            {text}
          </span>
        </span>
        <ChevronDown
          size={12}
          className={`shrink-0 opacity-70 transition-transform duration-200 ${open ? "rotate-180" : ""}`}
        />
      </button>
      {/* 收起时保留 DOM，只压高度：否则每次开合都重新挂载整组工具卡片，
          观感就是内容闪一下再出现。lazy 模式下首次展开前才真正不挂载。 */}
      <div className="tlb-collapse" data-collapsed={open ? "false" : "true"}>
        <div data-process-body="" className="flex flex-col gap-2 border-t border-outline-variant/20 px-3 pt-2 pb-2">
          {mounted ? children : null}
        </div>
      </div>
    </div>
  );
}
