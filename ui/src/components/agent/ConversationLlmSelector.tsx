import { ChevronDown, Sparkles } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useT } from "../../i18n";
import { api, type ActiveLlm, type ConversationLlmOverride, type LlmCatalogEntry } from "../../lib/tauri";
import { preserveReasoningEffort } from "../../lib/conversationReasoning";
import { useAgentStore } from "../../stores/agentStore";
import { getConvIndexSync, refreshConvIndex } from "./convStorage";

/**
 * 会话级模型选择器。
 *
 * 原实现内联在应用标题栏（AppTitleBar）；按用户要求移到 Agent 输入区工具栏，
 * 位于语音按钮左侧。作用域仍是「当前会话」——写 api.setConvLlm(selectedConversationId, ...)。
 * placement="up" 时下拉向上展开，供贴近窗口底部的输入区使用。
 */
export function ConversationLlmSelector({
  placement = "down",
  conversationId,
  owner,
}: {
  placement?: "down" | "up";
  conversationId?: string | null;
  owner?: "main_agent" | "companion";
}) {
  const t = useT();
  const agentConversationId = useAgentStore((s) => s.selectedConversationId);
  const selectedConversationId = conversationId === undefined ? agentConversationId : conversationId;
  const [activeLlm, setActiveLlm] = useState<ActiveLlm | null>(null);
  const [llmCatalog, setLlmCatalog] = useState<LlmCatalogEntry[]>([]);
  const [open, setOpen] = useState(false);
  const [convLlm, setConvLlm] = useState<ConversationLlmOverride | null>(null);
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    void api.getActiveLlm().then(setActiveLlm).catch(() => {});
  }, []);

  // 对话级模型目录（下拉数据源）：打开时刷新一次。
  useEffect(() => {
    if (!open) return;
    void api.getLlmCatalog().then(setLlmCatalog).catch(() => setLlmCatalog([]));
  }, [open]);

  // 当前对话的模型绑定：随选择对话与索引变更刷新（同步读取本地索引缓存）。
  useEffect(() => {
    const sync = () => {
      const meta = getConvIndexSync().find((c) => c.id === selectedConversationId);
      setConvLlm(meta?.llmOverride ?? null);
    };
    sync();
    void refreshConvIndex();
    window.addEventListener("tlb:conv-index-changed", sync);
    return () => window.removeEventListener("tlb:conv-index-changed", sync);
  }, [selectedConversationId]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("pointerdown", onDown);
    return () => window.removeEventListener("pointerdown", onDown);
  }, [open]);

  // 该对话生效的模型展示值：绑定优先，其次全局默认。
  const effectiveModel = convLlm?.model || activeLlm?.model || null;

  async function selectConversationLlm(entry: LlmCatalogEntry, model: string) {
    const id = selectedConversationId;
    if (!id) return;
    // 地址与参数挂在模型上：取该模型自己的 profile，而不是 Provider 的那一份。
    const profile = entry.profiles?.[model];
    const override: ConversationLlmOverride = {
      provider: entry.provider,
      model,
      baseUrl: profile?.base_url,
      // 切换模型是会话内操作：用户之前选的档位应尽可能保留，不静默回默认。
      reasoningEffort: preserveReasoningEffort(
        convLlm?.reasoningEffort,
        null,
        profile?.reasoning_effort,
      ),
      maxOutputTokens: profile?.max_output_tokens,
      temperature: profile?.temperature,
      contextWindowTokens: profile?.context_window_tokens,
      updatedAt: Date.now(),
    };
    setConvLlm(override);
    setOpen(false);
    await api.setConvLlm(id, override, owner).catch((e) => console.error("set_conv_llm failed:", e));
    void refreshConvIndex();
  }

  async function clearConversationLlm() {
    const id = selectedConversationId;
    if (!id) return;
    setConvLlm(null);
    setOpen(false);
    await api.setConvLlm(id, null, owner).catch((e) => console.error("set_conv_llm failed:", e));
    void refreshConvIndex();
  }

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        className="flex items-center gap-1 px-1.5 py-1 rounded-md border border-outline-variant/30 bg-surface-container text-xs font-mono hover:border-primary/40 transition disabled:opacity-40 disabled:cursor-not-allowed"
        onClick={() => setOpen((v) => !v)}
        disabled={!selectedConversationId}
        title={t("topbar.llm_title")}
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <Sparkles size={12} className="text-primary shrink-0" />
        <span className="composer-llm-label text-primary font-medium text-[11px] truncate max-w-[110px]">
          {effectiveModel || t("topbar.llm_unknown")}
        </span>
        {convLlm && (
          <span className="text-[10px] px-1 rounded bg-secondary/15 text-secondary border border-secondary/30">
            conv
          </span>
        )}
        <ChevronDown size={11} className="text-on-surface-variant/70 shrink-0" />
      </button>

      {open && (
        <div
          role="menu"
          className={`absolute right-0 z-50 min-w-[240px] max-h-[380px] overflow-y-auto rounded-md border border-outline-variant/40 bg-surface-container shadow-lg py-1 ${
            placement === "up" ? "bottom-full mb-1.5" : "top-full mt-1.5"
          }`}
        >
          <div className="px-2.5 py-1.5 text-[10px] uppercase tracking-wide text-on-surface-variant/60">
            {selectedConversationId ? t("topbar.llm_conv_scope") : t("topbar.llm_no_conv")}
          </div>
          {llmCatalog.length === 0 && (
            <div className="px-2.5 py-2 text-[11px] text-on-surface-variant/60">—</div>
          )}
          {llmCatalog.map((entry) => {
            const disabled = !entry.isLocal && !entry.apiKeyConfigured;
            const savedModels = Object.keys(entry.profiles ?? {});
            const models = entry.models.length ? entry.models : savedModels;
            return (
              <div key={entry.provider} className="py-0.5">
                <div
                  className="mx-1 mb-0.5 px-2.5 py-1 rounded text-[11px] font-mono font-bold text-secondary flex items-center gap-1.5"
                  style={{ backgroundColor: "color-mix(in srgb, var(--ink-secondary) 15%, transparent)" }}
                >
                  <span>{entry.provider}</span>
                  {disabled && (
                    <span className="text-[10px] text-error/80">{t("topbar.llm_no_key")}</span>
                  )}
                </div>
                {models.map((model) => {
                  const selected =
                    convLlm?.provider === entry.provider && convLlm?.model === model;
                  return (
                    <button
                      key={`${entry.provider}:${model}`}
                      type="button"
                      role="menuitemradio"
                      aria-checked={selected}
                      disabled={disabled}
                      className={`w-full text-left px-4 py-1.5 text-[11px] font-mono transition ${
                        disabled
                          ? "text-on-surface-variant/30 cursor-not-allowed"
                          : selected
                            ? "text-primary bg-primary/10"
                            : "text-on-surface hover:bg-surface-container-high"
                      }`}
                      onClick={() => !disabled && void selectConversationLlm(entry, model)}
                    >
                      {selected ? "✓ " : ""}
                      {model}
                    </button>
                  );
                })}
              </div>
            );
          })}
          {convLlm && (
            <button
              type="button"
              className="w-full text-left px-2.5 py-1.5 mt-1 text-[11px] font-mono text-on-surface-variant hover:bg-surface-container-high border-t border-outline-variant/30"
              onClick={() => void clearConversationLlm()}
            >
              {t("topbar.llm_clear")}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
