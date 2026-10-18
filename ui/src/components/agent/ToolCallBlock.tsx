import { Bot, ChevronDown, Cpu } from "lucide-react";
import { useEffect, useState } from "react";
import { useT, type TFunction } from "../../i18n";
import { AnimatedEllipsis } from "./AnimatedEllipsis";
import { FileDiffView } from "./DiffView";
import { TOOL_ACTION_KEYS, TOOL_ICONS } from "./toolMeta";
import { summarizeToolCalls } from "./streamBlocks";
import type { ToolCall } from "./types";

// ── 可折叠工具调用块 ──────────────────────────────────────────

function SnnOrigin({ count }: { count?: number }) {
  const t = useT();
  return (
    <div className="px-2 pb-2">
      <span
        className="inline-flex max-w-full items-center gap-1 rounded px-1.5 py-0.5 font-sans text-[11px] leading-4 font-medium bg-secondary-container text-[color:var(--ink-on-secondary-container)]"
        title={t("agent.tools.snnSourceHint")}
      >
        <Cpu size={12} aria-hidden="true" className="shrink-0" />
        <span>{count === undefined ? t("agent.tools.snnSource") : t("agent.tools.snnSourceCount", { count })}</span>
      </span>
    </div>
  );
}

function browserTarget(value: unknown): string {
  if (typeof value !== "string" || !value.trim()) return "";
  try {
    const url = new URL(value);
    if (url.protocol !== "http:" && url.protocol !== "https:") return "";
    // Query strings often contain tokens or private search terms; the host and
    // path identify the destination without exposing them in the collapsed card.
    return `${url.host}${url.pathname}`.slice(0, 90);
  } catch {
    return "";
  }
}

function browserAction(input: Record<string, unknown>, t: TFunction): string {
  const action = input.action;
  const target = browserTarget(input.url);
  if ((action === "open" || action === "tab_new") && target) {
    return t("agent.tools.browser.open_target", { target });
  }
  if ((action === "click" || action === "fill") && typeof input.selector === "string" && input.selector.trim()) {
    const key = action === "click" ? "agent.tools.browser.click_target" : "agent.tools.browser.fill_target";
    return t(key, { target: input.selector.trim().slice(0, 72) });
  }
  if (action === "observe") return t("agent.tools.browser.observe");
  if (action === "click") return t("agent.tools.browser.click");
  if (action === "fill") return t("agent.tools.browser.fill");
  if (action === "evaluate") return t("agent.tools.browser.evaluate");
  if (action === "scroll") return t("agent.tools.browser.scroll");
  if (action === "back") return t("agent.tools.browser.back");
  if (action === "forward") return t("agent.tools.browser.forward");
  if (action === "reload") return t("agent.tools.browser.reload");
  if (action === "tab_select") return t("agent.tools.browser.tab_select");
  return t("agent.tools.actions.visible_browser");
}

export function ToolCallBlock({ tc }: { tc: ToolCall }) {
  const t = useT();
  const [expanded, setExpanded] = useState(tc.status !== "done");

  useEffect(() => {
    if (tc.status === "running" || tc.status === "error") setExpanded(true);
    if (tc.status === "done") {
      const t = setTimeout(() => setExpanded(false), 800);
      return () => clearTimeout(t);
    }
  }, [tc.status]);

  const Icon = TOOL_ICONS[tc.name] ?? Bot;
  const isError = tc.status === "error";
  const isDone = tc.status === "done";
  const actionKey = TOOL_ACTION_KEYS[tc.name];
  const action = actionKey ? t(actionKey) : tc.name;
  // 工具自报意图（purpose）：模型在调用参数中填写，仅用于卡片标题展示
  const purpose = typeof tc.input?.purpose === "string" ? tc.input.purpose.trim().slice(0, 120) : "";
  // 标题只显示「这个工具在干什么」：有 purpose 时前缀用途，否则用动作描述。
  // 状态不再拼进标题（由右侧胶囊表达），避免「已完成：xxx 已完成」这类冗余。
  const description = purpose ? `${purpose} · ${action}` : tc.name === "visible_browser" ? browserAction(tc.input ?? {}, t) : action;

  // 文件编辑展示数据（仅前端可见）：标题行显示首个文件路径 + 增删统计
  const files = tc.display?.files ?? [];
  const primaryFile = files[0];
  const totalAdded = files.reduce((sum, f) => sum + f.added, 0);
  const totalRemoved = files.reduce((sum, f) => sum + f.removed, 0);

  return (
    <div className="rounded-lg border border-outline-variant/40 bg-surface text-xs overflow-hidden font-mono shadow-sm hover:border-secondary/50 transition">
      <button
        onClick={() => setExpanded((v) => !v)}
        title={tc.name}
        className="w-full flex items-center gap-2 p-2 hover:bg-surface-container transition-colors text-left"
      >
        <Icon size={13} className={`flex-shrink-0 ${isError ? "text-error" : "text-secondary"}`} />
        <span className="text-[11px] text-on-surface-variant/60 shrink-0 font-semibold">{tc.name}</span>
        {primaryFile ? (
          <>
            <span className="flex-1 text-[11px] text-on-surface truncate font-sans" title={primaryFile.path}>
              {primaryFile.path}
              {files.length > 1 && (
                <span className="text-on-surface-variant/50"> 等 {files.length} 个文件</span>
              )}
            </span>
            <span className="shrink-0 text-[10px] font-mono whitespace-nowrap">
              <span className="text-primary">+{totalAdded}</span>
              {totalRemoved > 0 && <span className="text-error ml-1">-{totalRemoved}</span>}
            </span>
          </>
        ) : (
          <span className="flex-1 text-[11px] text-on-surface truncate font-sans">{description}</span>
        )}
        {isError ? (
          <span className="flex items-center space-x-1 text-error text-[10px] bg-error/10 px-1.5 py-0.5 rounded border border-error/30 font-medium">
            <span>{t("agent.tools.failed")}</span>
          </span>
        ) : isDone ? (
          <span className="flex items-center space-x-1 text-primary text-[10px] bg-primary/10 px-1.5 py-0.5 rounded border border-primary/30 font-medium">
            <span>{t("agent.tools.done")}</span>
          </span>
        ) : (
          <AnimatedEllipsis />
        )}
        <ChevronDown
          size={11}
          className={`text-on-surface-variant/40 transition-transform duration-200 ${expanded ? "rotate-180" : ""}`}
        />
      </button>

      {tc.source === "snn" && <SnnOrigin />}

      {expanded && (
        <div className="border-t border-outline-variant/20 px-3 pb-2.5 pt-2 space-y-2 bg-surface-container-lowest/50">
          {files.length > 0 && (
            <div className="space-y-2">
              {files.map((file, index) => (
                <FileDiffView key={`${file.path}-${index}`} file={file} />
              ))}
            </div>
          )}
          {Object.keys(tc.input ?? {}).length > 0 && (
            <div>
              <div className="text-[9px] font-medium tracking-widest text-on-surface-variant/40 mb-1">
                {t("agent.tools.input")}
              </div>
              <pre className="bg-surface-container rounded p-2 text-[10px] leading-relaxed text-on-surface/80 overflow-x-auto whitespace-pre-wrap break-all max-h-32 font-mono">
                {JSON.stringify(tc.input ?? {}, null, 2)}
              </pre>
            </div>
          )}
          {tc.output !== undefined && (
            <div>
              <div className="text-[9px] font-medium tracking-widest text-on-surface-variant/40 mb-1">
                {t("agent.tools.output")}
              </div>
              <div className="text-[11px] leading-relaxed text-on-surface/80 whitespace-pre-wrap break-words max-h-48 overflow-y-auto font-mono">
                {tc.output}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function ToolCallGroup({ tools, streaming }: { tools: ToolCall[]; streaming?: boolean }) {
  const anyRunning = tools.some((tool) => tool.status === "running");
  const anyError = tools.some((tool) => tool.status === "error");
  const [open, setOpen] = useState(anyRunning || anyError || Boolean(streaming));

  useEffect(() => {
    if (anyRunning || anyError) {
      setOpen(true);
      return;
    }
    if (!streaming) {
      const timeout = setTimeout(() => setOpen(false), 800);
      return () => clearTimeout(timeout);
    }
  }, [anyRunning, anyError, streaming]);

  const summary = summarizeToolCalls(tools);
  const snnCount = tools.filter((tool) => tool.source === "snn").length;

  return (
    <div className="w-full rounded-lg border border-outline-variant/40 bg-surface text-xs overflow-hidden font-mono shadow-sm">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="w-full flex items-center gap-2 p-2 hover:bg-surface-container transition-colors text-left"
      >
        <Bot size={13} className="text-secondary flex-shrink-0" />
        <span className="flex-1 text-[11px] text-on-surface truncate font-sans">
          {summary}
        </span>
        {anyRunning ? (
          <AnimatedEllipsis />
        ) : (
          <span className="text-[10px] text-on-surface-variant/55 shrink-0">{tools.length} 次</span>
        )}
        <ChevronDown
          size={11}
          className={`text-on-surface-variant/40 transition-transform duration-200 ${open ? "rotate-180" : ""}`}
        />
      </button>
      {snnCount > 0 && <SnnOrigin count={snnCount} />}
      <div className={`border-t border-outline-variant/20 p-1.5 space-y-1.5 bg-surface-container-lowest/50 ${open ? "" : "hidden"}`}>
        {tools.map((tool, index) => (
          <ToolCallBlock key={`${tool.name}-${index}`} tc={tool} />
        ))}
      </div>
    </div>
  );
}
