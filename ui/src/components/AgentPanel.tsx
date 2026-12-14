import { AgentMascotIcon } from "./AgentMascotIcon";
import {
  ArrowDown,
  ArrowUp,
  Bot,
  FileText,
  Globe,
  NotebookPen,
  PanelRightClose,
  PanelRightOpen,
  Search,
  Settings2,
  Square,
  SquarePen,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useT, type I18nKey } from "../i18n";
import {
  AGENT_PANEL_DEFAULT_WIDTH,
  AGENT_PANEL_WIDTH_KEY,
  clampAgentPanelWidth,
} from "./agentPanelLayout";
import { fetchSkills, getEnabledSkillIds } from "../lib/skill/registry";
import { api, type ActiveLlm, type ReasoningEffort } from "../lib/tauri";
import { resolveBuiltinContextWindow } from "../lib/contextWindowCatalog";
import { resolveConversationReasoningEffort } from "../lib/conversationReasoning";
import { setAgentEffort } from "../lib/agentEditor";
import { providerRequiresApiKey } from "../lib/llmProviders";
import { visibleBrowserControl, visibleBrowserStatus, type VisibleBrowserStatus } from "../lib/visibleBrowser";
import {
  getLlmCapabilities,
  type LlmCapabilities,
  resolveSidecarPort,
} from "../lib/sidecar";
import { useUiStore } from "../stores/uiStore";
import {
  buildSubmissionMessage,
  latestSurfaceRevisions,
  submittedActionKeys,
  useSurfaceActionStore,
  type A2uiSubmitRequest,
} from "./a2ui/submit";
import { getConvIndexSync, makeWelcomeMsg, refreshConvIndex } from "./agent/convStorage";
import { newMessageId } from "./agent/messageIdentity";
import { startNewConversation } from "./agent/conversationActions";
import { useAgentStore } from "../stores/agentStore";
import {
  ensureGlobalAgentDefaultUnbound,
} from "../lib/projectConversation";
import { useProjectAgentStore } from "../stores/projectAgentStore";
import { useThemeStore } from "../stores/themeStore";
import { AuthAttentionQueue, type AuthAttentionItem } from "./agent/AuthAttentionQueue";
import { AttachmentChip } from "./agent/AttachmentChip";
import { PendingSendList } from "./agent/PendingSendList";
import { ComposerToolMenu } from "./agent/ComposerToolMenu";
import { SessionAppsBar } from "./agent/SessionAppsBar";
import { MessageTimeline } from "./agent/MessageTimeline";
import { isNearScrollBottom } from "./agent/autoScroll";
import { ANCHOR_SCROLL_DURATION_MS, anchorTailPadding, resolveAnchorScrollTop } from "./agent/anchorScroll";
import { open as openFileDialog } from "@tauri-apps/plugin-dialog";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { FileMentionPicker } from "./agent/FileMentionPicker";
import {
  ProjectAgentPicker,
  ProjectCapabilityHint,
} from "./agent/ProjectAgentPicker";
import { startChatRun, stopConversationRun, restoreChatRuns } from "./agent/chatRunClient";
import { VoiceControls } from "./agent/VoiceControls";
import { NarrationSubtitle } from "./agent/NarrationSubtitle";
import { ContextUsageMeter } from "./agent/ContextUsageMeter";
import { ConversationNote } from "./agent/ConversationNote";
import { ConversationLlmSelector } from "./agent/ConversationLlmSelector";
import { ConversationApprovalSelector } from "./agent/ConversationApprovalSelector";
import { ReasoningSelector } from "./agent/ReasoningSelector";
import type { PendingSend } from "./agent/pendingSends";
import type { Attachment, Mention, Message } from "./agent/types";

const PAGE_SUGGESTION_KEYS = [
  { Icon: Search, key: "agent.quick_search" as I18nKey },
  { Icon: FileText, key: "agent.quick_pdf" as I18nKey },
  { Icon: NotebookPen, key: "agent.quick_notes" as I18nKey },
  { Icon: Globe, key: "agent.quick_capture" as I18nKey },
];

// ── 主组件 ────────────────────────────────────────────────────

function clampWidth(width: number): number {
  return clampAgentPanelWidth(width, window.innerWidth);
}

function readStoredWidth(): number {
  try {
    const saved = localStorage.getItem(AGENT_PANEL_WIDTH_KEY);
    if (!saved) return AGENT_PANEL_DEFAULT_WIDTH;
    const parsed = Number(saved);
    if (!Number.isFinite(parsed)) return AGENT_PANEL_DEFAULT_WIDTH;
    return clampWidth(parsed);
  } catch {
    return AGENT_PANEL_DEFAULT_WIDTH;
  }
}

function useAgentPanelWidth() {
  const [width, setWidth] = useState(readStoredWidth);

  useEffect(() => {
    const onResize = () => setWidth((current) => clampWidth(current));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const onResizeStart = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    const startX = event.clientX;
    const startWidth = width;

    const onMove = (moveEvent: PointerEvent) => {
      setWidth(clampWidth(startWidth + (startX - moveEvent.clientX)));
    };
    const onUp = (upEvent: PointerEvent) => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      const finalWidth = clampWidth(startWidth + (startX - upEvent.clientX));
      setWidth(finalWidth);
      try {
        localStorage.setItem(AGENT_PANEL_WIDTH_KEY, String(finalWidth));
      } catch {
        // ignore
      }
    };

    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }, [width]);

  return { width, onResizeStart };
}

const EMPTY_MESSAGES: Message[] = [];
const EMPTY_PENDING_SENDS: PendingSend[] = [];
const EMPTY_MENTIONS: Mention[] = [];
const EMPTY_ATTACHMENTS: Attachment[] = [];
const EMPTY_RESOURCES: { id: string; name: string }[] = [];
/** 折叠态露在右边界外的宽度：既是可见提示，也是鼠标热区基准。
    30px = header 的 px-4(16) + 状态点 8px + animate-ping 波纹余量，
    正好把「运行状态光点」完整露出来，用户一眼看出面板收在哪、是否在线。 */
const PANEL_PEEK_PX = 30;

function QueuedNotice({ status }: { status?: string }) {
  const t = useT();
  if (status !== "queued") return null;
  return (
    <div className="mb-2 rounded-lg border border-warning/25 bg-warning/5 px-2.5 py-1.5 text-2xs text-warning">
      {t("agent.panel_more.queued")}
    </div>
  );
}

export default function AgentPanel({ fullPage = false }: { fullPage?: boolean }) {
  const { setView, agentPanelHidden, setAgentPanelHidden } = useUiStore();
  const { width, onResizeStart } = useAgentPanelWidth();
  // 折叠态：面板收到右边界外，鼠标靠近右边界时临时浮出（与左侧对话列表的自动隐藏模式对称）。
  const [panelRevealed, setPanelRevealed] = useState(false);
  // 点「隐藏」时指针还停在面板区域内，若不屏蔽会立刻被判为「靠近」而重新展开。
  const revealSuppressedRef = useRef(false);

  useEffect(() => {
    if (fullPage || !agentPanelHidden) {
      setPanelRevealed(false);
      return;
    }
    const onMouseMove = (event: MouseEvent) => {
      if (revealSuppressedRef.current) {
        // 指针先离开面板覆盖区，才恢复靠边浮出，避免刚隐藏就弹回
        if (event.clientX < window.innerWidth - width - 12) revealSuppressedRef.current = false;
        return;
      }
      setPanelRevealed((revealed) => {
        // 折叠态会露出 PANEL_PEEK_PX，热区比露边再宽一点，避免「鼠标移过去没反应」
        if (event.clientX >= window.innerWidth - PANEL_PEEK_PX - 12) return true;
        if (revealed && event.clientX >= window.innerWidth - width - 8) return true;
        return false;
      });
    };
    document.addEventListener("mousemove", onMouseMove);
    return () => document.removeEventListener("mousemove", onMouseMove);
  }, [fullPage, agentPanelHidden, width]);

  const collapsedToEdge = !fullPage && agentPanelHidden;

  const hidePanelToEdge = useCallback(() => {
    revealSuppressedRef.current = true;
    setPanelRevealed(false);
    setAgentPanelHidden(true);
  }, [setAgentPanelHidden]);
  const t = useT();
  const projectScope = useProjectAgentStore((s) => s.scope);

  const convId = useAgentStore((s) => s.selectedConversationId);
  // 会话索引是模块级缓存，set_conv_llm 后需订阅变更事件才能重读（否则下拉切换不反映）
  const [convIndexTick, setConvIndexTick] = useState(0);
  useEffect(() => {
    const onIndexChanged = () => setConvIndexTick((n) => n + 1);
    window.addEventListener("tlb:conv-index-changed", onIndexChanged);
    return () => window.removeEventListener("tlb:conv-index-changed", onIndexChanged);
  }, []);
  const convLlmOverride = useMemo(
    () => getConvIndexSync().find((c) => c.id === convId)?.llmOverride ?? null,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [convId, convIndexTick],
  );
  const messages = useAgentStore((s) => s.conversationsById[s.selectedConversationId]?.messages) ?? EMPTY_MESSAGES;
  const input = useAgentStore((s) => s.conversationsById[s.selectedConversationId]?.draft.text) ?? "";
  const mentions = useAgentStore((s) => s.conversationsById[s.selectedConversationId]?.draft.mentions) ?? EMPTY_MENTIONS;
  const attachments = useAgentStore((s) => s.conversationsById[s.selectedConversationId]?.draft.attachments) ?? EMPTY_ATTACHMENTS;
  const loadedSkills = useAgentStore((s) => s.conversationsById[s.selectedConversationId]?.loadedSkills) ?? EMPTY_RESOURCES;
  const loadedPacks = useAgentStore((s) => s.conversationsById[s.selectedConversationId]?.loadedPacks) ?? EMPTY_RESOURCES;
  const streaming = useAgentStore((s) => Boolean(s.activeRunByConversation[s.selectedConversationId]));
  const activeRunStatus = useAgentStore((s) => {
    const runId = s.activeRunByConversation[s.selectedConversationId];
    return runId ? s.runsById[runId]?.status : undefined;
  });
  const runsById = useAgentStore((s) => s.runsById);
  const pendingAuthByRun = useAgentStore((s) => s.pendingAuthByRun);
  const setMessages = useAgentStore((s) => s.setMessages);
  const visibleFromMessageId = useAgentStore(
    (s) => s.conversationsById[s.selectedConversationId]?.visibleFromMessageId,
  );
  const setVisibleFromMessageId = useAgentStore((s) => s.setVisibleFromMessageId);
  const setDraft = useAgentStore((s) => s.setDraft);
  const resolvePendingAuth = useAgentStore((s) => s.resolvePendingAuth);
  const updateRun = useAgentStore((s) => s.updateRun);
  const pendingSends = useAgentStore(
    (s) => s.pendingSendsByConversation[s.selectedConversationId],
  ) ?? EMPTY_PENDING_SENDS;
  const enqueuePendingSend = useAgentStore((s) => s.enqueuePendingSend);
  const removePendingSend = useAgentStore((s) => s.removePendingSend);
  // 「立即发送」中断后的说明：不是常驻状态，12 秒后自行消失。
  const [interruptNotice, setInterruptNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!interruptNotice) return;
    const timer = setTimeout(() => setInterruptNotice(null), 12000);
    return () => clearTimeout(timer);
  }, [interruptNotice]);
  const loading = streaming;
  const [showMentionPicker, setShowMentionPicker] = useState(false);
  const [isDragOver, setIsDragOver] = useState(false);
  const [activeLlm, setActiveLlm] = useState<ActiveLlm | null>(null);
  // capabilities（含上下文窗口）要按「当前对话真正使用的模型」取，而不是全局默认。
  const selectedConversationId = useAgentStore((s) => s.selectedConversationId);
  const [agentOnline, setAgentOnline] = useState(false);
  const [hasCredential, setHasCredential] = useState(false);
  const [browserStatus, setBrowserStatus] = useState<VisibleBrowserStatus | null>(null);
  const [browserError, setBrowserError] = useState("");
  const [browserBusy, setBrowserBusy] = useState(false);
  useEffect(() => {
    let active = true;
    setBrowserStatus(null);
    if (!convId) return () => { active = false; };
    const refresh = () => {
      void visibleBrowserStatus(convId).then((status) => {
        if (active) setBrowserStatus(status);
      }).catch(() => {
        if (active) setBrowserStatus(null);
      });
    };
    refresh();
    const timer = window.setInterval(refresh, 4000);
    return () => { active = false; window.clearInterval(timer); };
  }, [convId]);

  async function handleBrowserControl(action: "start" | "takeover" | "return" | "close") {
    setBrowserBusy(true);
    setBrowserError("");
    try {
      const status = await visibleBrowserControl(convId, action);
      setBrowserStatus(status);
      if (action === "takeover") stopConversationRun(convId);
    } catch (error) {
      setBrowserError(String(error));
    } finally {
      setBrowserBusy(false);
    }
  }

  const [reasoningEffort, setReasoningEffort] = useState<ReasoningEffort>("provider_default");
  const reasoningEffortRef = useRef<ReasoningEffort>(reasoningEffort);
  reasoningEffortRef.current = reasoningEffort;
  const [llmCapabilities, setLlmCapabilities] = useState<LlmCapabilities | null>(null);
  const latestContextUsage = useMemo(
    () => [...messages].reverse().find((message) => message.contextUsage)?.contextUsage,
    [messages],
  );
  // 窗口优先取 sidecar 的解析结果（目录 / 探测缓存 / 默认值），本地表只作离线兜底。
  const fallbackWindowTokens =
    llmCapabilities?.context_window_tokens
    ?? resolveBuiltinContextWindow(activeLlm?.provider, activeLlm?.model);
  const fallbackWindowSource = llmCapabilities?.context_window_source ?? null;

  // 当前对话实际将使用的模型：优先对话绑定，无绑定回落全局配置。
  // 消息头/输入区展示这一值，才能让「本对话用什么模型」在对话界面直接可见。
  const effectiveModel = useMemo(
    () =>
      convLlmOverride
        ? { provider: convLlmOverride.provider, model: convLlmOverride.model }
        : activeLlm
          ? { provider: activeLlm.provider, model: activeLlm.model }
          : null,
    [convLlmOverride, activeLlm],
  );

  const conversationTitles = new Map(getConvIndexSync().map((c) => [c.id, c.title]));
  const pendingAuthItems: AuthAttentionItem[] = Object.entries(pendingAuthByRun).flatMap(
    ([runId, requests]) => {
      const run = runsById[runId];
      const port = run?.port;
      if (!run || port == null) return [];
      return requests.map((auth) => ({
        runId,
        conversationId: run.conversationId,
        conversationLabel:
          conversationTitles.get(run.conversationId) ?? run.conversationId.slice(0, 8),
        auth,
        port,
      }));
    },
  );
  function handleAuthResolved(item: AuthAttentionItem) {
    resolvePendingAuth(item.runId, item.auth.requestId);
    updateRun(item.runId, { status: "running" });
  }

  function currentConversationId(): string {
    return useAgentStore.getState().selectedConversationId;
  }

  function addAttachments(newAttachments: Attachment[]) {
    const id = currentConversationId();
    const current = useAgentStore.getState().conversationsById[id]?.draft.attachments ?? [];
    setDraft(id, { attachments: [...current, ...newAttachments] });
  }

  function removeMention(index: number) {
    const id = currentConversationId();
    setDraft(id, { mentions: mentions.filter((_, j) => j !== index) });
  }

  function removeAttachment(index: number) {
    const id = currentConversationId();
    setDraft(id, { attachments: attachments.filter((_, j) => j !== index) });
  }

  const messageScrollRef = useRef<HTMLDivElement>(null);
  const messageContentRef = useRef<HTMLDivElement>(null);
  const shouldAutoScrollRef = useRef(true);
  // 跟随方式：bottom = 贴底（历史回看、用户点「回到最新」）；
  // anchor = 把最新一条工具调用卡钉在视口锚点线上（执行过程中）。
  const followModeRef = useRef<"bottom" | "anchor">("bottom");
  const anchorElementRef = useRef<HTMLElement | null>(null);
  /** 自行驱动的滚动动画句柄（不用原生 smooth，理由见 scrollContainerTo）。 */
  const followAnimRef = useRef<number | null>(null);
  const [showJumpToLatest, setShowJumpToLatest] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // 执行期间不再禁用输入：提交会进待发区，等本回合终态后再发（REQ-178）。
  // 文本草稿始终可编辑；引擎或凭据未就绪时仅拦截发送和依赖引擎的控件。
  const sendDisabled = !agentOnline || !hasCredential;
  // 语音链路仍按「执行期间不可用」处理：它有自己的播报/采集生命周期，
  // 不随待发队列一起放开。
  const voiceDisabled = sendDisabled || loading;
  function guessMime(path: string): string {
    const ext = path.split(".").pop()?.toLowerCase() ?? "";
    const map: Record<string, string> = {
      pdf: "application/pdf",
      docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      doc: "application/msword",
      xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      xls: "application/vnd.ms-excel",
      pptx: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
      ppt: "application/vnd.ms-powerpoint",
      txt: "text/plain", md: "text/markdown", csv: "text/csv",
      json: "application/json", js: "application/javascript", html: "text/html",
      png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg",
      gif: "image/gif", webp: "image/webp", svg: "image/svg+xml",
      // 视频（REQ-330）：保持与 lib/fileAttachments.ts 同一张表，
      // 否则同一个 .mov 在两条入口会得到不同 mime，后端分类就会不一致。
      mp4: "video/mp4", m4v: "video/x-m4v", mov: "video/quicktime",
      webm: "video/webm", mkv: "video/x-matroska", avi: "video/x-msvideo",
      flv: "video/x-flv", wmv: "video/x-ms-wmv", mpg: "video/mpeg",
      mpeg: "video/mpeg", "3gp": "video/3gpp",
    };
    return map[ext] ?? "application/octet-stream";
  }

  async function handlePickAttachments() {
    const selected = await openFileDialog({ multiple: true }).catch(() => null);
    if (!selected) return;
    const paths = Array.isArray(selected) ? selected : [selected];
    const newAttachments: Attachment[] = paths.map((p) => ({
      path: p,
      name: p.split("/").pop() ?? p,
      mimeType: guessMime(p),
    }));
    addAttachments(newAttachments);
  }

  function handleSelectMention(file: { path: string; title: string }) {
    const id = currentConversationId();
    const current = useAgentStore.getState().conversationsById[id]?.draft;
    const text = current?.text ?? "";
    setDraft(id, { text: text.endsWith("@") ? text.slice(0, -1) : text });
    const currentMentions = current?.mentions ?? [];
    if (!currentMentions.some((m) => m.path === file.path)) {
      setDraft(id, {
        mentions: [...currentMentions, { path: file.path, title: file.title || file.path }],
      });
    }
    setShowMentionPicker(false);
    setTimeout(() => textareaRef.current?.focus(), 0);
  }

  // 挂载时恢复上次未完成的运行（页面重挂 / sidecar 重启）
  useEffect(() => {
    void restoreChatRuns(t);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 首次挂载时若 store 为空（首次启动），注入欢迎消息
  useEffect(() => {
    const id = useAgentStore.getState().selectedConversationId;
    const current = useAgentStore.getState().conversationsById[id]?.messages ?? [];
    if (current.length === 0) {
      setMessages(id, [makeWelcomeMsg(t)]);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 非项目页导航时：空对话默认不绑定项目（离开项目页后的残留 binding 应清掉）
  useEffect(() => {
    void ensureGlobalAgentDefaultUnbound();
  }, [fullPage, convId]);

  /**
   * 跟随滚动策略（取代「每次更新都 scrollTo(scrollHeight)」）。
   *
   * - bottom：贴底跟随，用于历史回看与用户主动点「回到最新」。
   * - anchor：把最新一条工具调用卡的**顶边**钉在视口锚点线上（约 40% 高度）。
   *   钉住之后，这条卡下方发生的一切高度变化（展开、流式增量、执行完成后的收折）
   *   都不会改变目标位置，屏幕因此不随收折反复上下跳；只有下一条工具卡出现时
   *   才重新滚一次，把旧内容推上去、新卡送到锚点线。
   *
   * 两种方式都由 `resolveAnchorScrollTop` 统一钳制到 [0, 最大可滚动距离]：
   * 内容不够高时自然落回顶部，内容长到填满锚点线下方时自然过渡回贴底。
   */
  const cancelFollowAnim = useCallback(() => {
    if (followAnimRef.current !== null) {
      cancelAnimationFrame(followAnimRef.current);
      followAnimRef.current = null;
    }
  }, []);

  /**
   * 自己驱动滚动动画，不用原生 `behavior: "smooth"`。
   *
   * 原生 smooth 有两个坑：被逐帧重新触发时会互相打断（锚定跟随恰好是逐帧在算），
   * 以及大跨度跳转期间合成层来不及重绘，表现为对话区一片空白、要等下一次输入
   * 才恢复。自己写的好处是能中途取消，也能在跨度过大时直接落位——瞬移是立即
   * 栅格化的，不会留空白帧。
   */
  const scrollContainerTo = useCallback(
    (container: HTMLDivElement, target: number, animate: boolean) => {
      cancelFollowAnim();
      const from = container.scrollTop;
      const delta = target - from;
      // 跨度超过 1.5 屏就别做动画了：中间过程既看不清也更容易留下空白帧。
      if (!animate || Math.abs(delta) < 2 || Math.abs(delta) > container.clientHeight * 1.5) {
        container.scrollTop = target;
        return;
      }
      const startedAt = performance.now();
      const step = (now: number) => {
        const progress = Math.min(1, (now - startedAt) / ANCHOR_SCROLL_DURATION_MS);
        const eased = 1 - Math.pow(1 - progress, 3);
        container.scrollTop = from + delta * eased;
        followAnimRef.current = progress < 1 ? requestAnimationFrame(step) : null;
      };
      followAnimRef.current = requestAnimationFrame(step);
    },
    [cancelFollowAnim],
  );

  const applyFollowScroll = useCallback(
    (animate = false) => {
      const container = messageScrollRef.current;
      if (!container || !shouldAutoScrollRef.current) return;
      // 容器不可见时（0 高、布局切换中）这里的测量全是失真的，一旦按失真的高度
      // 写了留白或 scrollTop，等它真正可见就是一片空白。宁可这一帧不动。
      if (container.clientHeight <= 0 || container.clientWidth <= 0) return;
      const content = messageContentRef.current ?? container;
      const viewportHeight = container.clientHeight;
      const cards = content.querySelectorAll<HTMLElement>("[data-tool-card]");
      const lastCard = cards.length > 0 ? cards[cards.length - 1]! : null;
      // 已经从 DOM 摘掉的卡（收折后卸载）不能当锚点：它的 rect 全是 0，
      // 会把视口带到内容之外，也就是空白区。
      const anchor = lastCard?.isConnected ? lastCard : null;
      anchorElementRef.current = anchor;

      const currentPad = parseFloat(content.style.paddingBottom || "0") || 0;
      const anchorTop = anchor
        ? anchor.getBoundingClientRect().top -
          container.getBoundingClientRect().top +
          container.scrollTop
        : 0;
      const realHeight = Math.max(0, container.scrollHeight - currentPad);
      const below = anchor ? Math.max(0, realHeight - anchorTop) : 0;

      // 释放条件：锚点下方已经堆了超过一屏的内容，注意力其实已经往下走了，
      // 这时继续钉住会让新输出跑到屏幕外，退回贴底跟随。
      if (followModeRef.current === "anchor" && anchor && below > viewportHeight) {
        followModeRef.current = "bottom";
      }
      const anchorMode = followModeRef.current === "anchor" && Boolean(anchor);

      // 尾部留白只补「锚点线还差多少」，不是固定 60% 视口：多补出来的部分全是
      // 背景色，看起来就是半屏空白。差值太小就不动，避免逐帧改写触发重排。
      const neededPad = anchorMode ? anchorTailPadding(below, viewportHeight) : 0;
      if (Math.abs(neededPad - currentPad) >= 8 || (neededPad === 0 && currentPad !== 0)) {
        content.style.paddingBottom = neededPad > 0 ? `${neededPad}px` : "";
      }

      const contentHeight = container.scrollHeight;
      const target = anchorMode
        ? resolveAnchorScrollTop({ anchorTop, contentHeight, viewportHeight })
        : Math.max(0, contentHeight - viewportHeight);
      container.dataset.followMode = anchorMode ? "anchor" : "bottom";
      if (Math.abs(container.scrollTop - target) < 0.5) return;
      scrollContainerTo(container, target, animate);
    },
    [scrollContainerTo],
  );

  const scrollToLatest = useCallback(
    (behavior: ScrollBehavior = "smooth") => {
      const container = messageScrollRef.current;
      shouldAutoScrollRef.current = true;
      followModeRef.current = "bottom";
      setShowJumpToLatest(false);
      if (messageContentRef.current) messageContentRef.current.style.paddingBottom = "";
      if (!container) return;
      scrollContainerTo(
        container,
        Math.max(0, container.scrollHeight - container.clientHeight),
        behavior !== "auto",
      );
    },
    [scrollContainerTo],
  );

  const stopFollowing = useCallback(() => {
    shouldAutoScrollRef.current = false;
    followModeRef.current = "bottom";
    // 停跟就撤掉尾部留白并掐断动画：留白只为锚定服务，用户主动上滚之后
    // 它只会变成滚动到底部时的一片空白。
    cancelFollowAnim();
    const content = messageContentRef.current;
    if (content) content.style.paddingBottom = "";
    setShowJumpToLatest(true);
  }, [cancelFollowAnim]);

  /**
   * 展开更早的消息（REQ-242）。
   *
   * 先停跟再记锚点：补偿完 scrollTop 之后，跟随逻辑若还在跑会立刻把视口拉回底部，
   * 展开就白做了。视口位移由 MessageTimeline 用它自己的距底距离回写。
   */
  const expandEarlierMessages = useCallback(
    (messageId: string) => {
      stopFollowing();
      setVisibleFromMessageId(convId, messageId);
    },
    [convId, setVisibleFromMessageId, stopFollowing],
  );

  const handleMessageScroll = useCallback(() => {
    const container = messageScrollRef.current;
    if (!container) return;
    // 锚定模式下本来就不在底部，所以这里只承担「滚回接近底部就恢复跟随」；
    // 停跟由明确的上滚意图（滚轮向上 / 拖滚动条）决定。
    if (isNearScrollBottom(container)) {
      shouldAutoScrollRef.current = true;
      setShowJumpToLatest(false);
    }
  }, []);

  const handleMessageWheel = useCallback(
    (event: React.WheelEvent<HTMLDivElement>) => {
      // Disable following before the browser applies an upward wheel gesture. This
      // prevents an incoming stream chunk from winning the same-frame scroll race.
      if (event.deltaY < 0) stopFollowing();
    },
    [stopFollowing],
  );

  const handleMessagePointerDown = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      const container = messageScrollRef.current;
      if (!container) return;
      // 指针落在右侧滚动条热区：接下来可能是拖动滚动条，先停跟，避免被拽回。
      if (event.clientX >= container.getBoundingClientRect().right - 14) stopFollowing();
    },
    [stopFollowing],
  );

  useEffect(() => {
    if (!shouldAutoScrollRef.current) return;
    const content = messageContentRef.current;
    const cards = content ? content.querySelectorAll<HTMLElement>("[data-tool-card]") : [];
    const lastCard = cards.length > 0 ? cards[cards.length - 1]! : null;
    // 出现新的工具卡 = 新锚点：此时才做一次平滑滚动（旧内容上移、新卡落到锚点线）。
    const anchorChanged = Boolean(lastCard) && lastCard !== anchorElementRef.current;
    if (lastCard) anchorElementRef.current = lastCard;
    // 只有真正有工具在执行时才切到锚定模式，历史回看不会被拉离底部。
    if (content?.querySelector('[data-tool-status="running"]')) {
      followModeRef.current = "anchor";
    } else if (!streaming) {
      // 这一轮已经结束：退回贴底，让最终回答停在视口底部（尾部留白也随之撤销）。
      followModeRef.current = "bottom";
    }
    const frame = requestAnimationFrame(() => applyFollowScroll(anchorChanged));
    return () => cancelAnimationFrame(frame);
  }, [messages, streaming, applyFollowScroll]);

  // 内容高度变化（收折过渡、图片加载、Markdown 重排）也要按锚点补位：
  // ResizeObserver 在 layout 之后、paint 之前回调，补位与布局同帧完成，不会看到跳。
  useEffect(() => {
    const content = messageContentRef.current;
    if (!content) return;
    let frame: number | null = null;
    const observer = new ResizeObserver(() => {
      // 不在 RO 回调里直接改样式：那会在被观察的元素上再触发一次尺寸变化
      // （Chrome 会报 ResizeObserver loop），把补位挪到下一帧一次做完。
      if (frame !== null) return;
      frame = requestAnimationFrame(() => {
        frame = null;
        // 动画进行中不抢滚动位置，否则两边逐帧互改，既卡又容易留下空白帧。
        if (followAnimRef.current !== null) return;
        applyFollowScroll(false);
      });
    });
    observer.observe(content);
    return () => {
      if (frame !== null) cancelAnimationFrame(frame);
      observer.disconnect();
    };
  }, [applyFollowScroll, convId, fullPage]);

  useEffect(() => {
    shouldAutoScrollRef.current = true;
    followModeRef.current = "bottom";
    anchorElementRef.current = null;
    cancelFollowAnim();
    setShowJumpToLatest(false);
    const frame = requestAnimationFrame(() => scrollToLatest("auto"));
    return () => cancelAnimationFrame(frame);
  }, [convId, scrollToLatest, cancelFollowAnim]);

  useEffect(() => {
    const handleDraft = (event: Event) => {
      const detail = (event as CustomEvent<{ text?: string }>).detail;
      const text = detail?.text?.trim();
      if (!text) return;
      const id = useAgentStore.getState().selectedConversationId;
      useAgentStore.getState().setDraft(id, { text });
      setTimeout(() => textareaRef.current?.focus(), 0);
    };
    window.addEventListener("tlb:agent-draft", handleDraft);
    return () => window.removeEventListener("tlb:agent-draft", handleDraft);
  }, []);

  useEffect(() => {
    let cancelled = false;
    let statusRequest = 0;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    async function loadStatus() {
      const request = ++statusRequest;
      clearTimeout(retryTimer);
      let online = false;
      const isCurrent = () => !cancelled && request === statusRequest;
      try {
        const active = await api.getActiveLlm();
        online = await api.pingSidecar().catch(() => false);
        // 对话绑定的模型优先：凭据与能力都要按「真正要用的 provider」判定。
        const convLlm =
          getConvIndexSync().find((c) => c.id === selectedConversationId)?.llmOverride ?? null;
        const effectiveProvider = convLlm?.provider || active.provider;
        // 引擎是否在线 ≠ 是否已配置 Key：分开取，避免把“未就绪”误报成“缺 Key”。
        // 本地 / 自托管 provider 不需要 Key，Host 也不会写 api_key_providers 标记，
        // 直接问 has_api_key 会恒为 false，把发送按钮永久锁住。
        const keyed = providerRequiresApiKey(effectiveProvider)
          ? await api.hasApiKey(effectiveProvider).catch(() => false)
          : true;
        if (!isCurrent()) return;
        // 基础就绪状态不等待可选的模型能力请求，避免慢请求把发送一直锁住。
        setActiveLlm(active);
        setAgentOnline(online);
        setHasCredential(keyed);
        let capabilities: LlmCapabilities | null = null;
        if (online) {
          const port = await resolveSidecarPort().catch(() => null);
          if (port) {
            // capabilities 必须按真正要用的模型取，否则切到别的模型后，
            // 上下文窗口仍是上一个模型的值。
            const effectiveModel = convLlm?.model || active.model;
            // 手动窗口与地址都跟着「这个对话要用的模型」走：绑定模型有值就用绑定的，
            // 否则退回全局配置。缺了这两个参数，sidecar 只能给默认 128K 兜底值。
            capabilities = await getLlmCapabilities(port, effectiveProvider, effectiveModel, {
              contextWindowTokens: convLlm?.contextWindowTokens ?? active.context_window_tokens ?? null,
              baseUrl: convLlm?.baseUrl ?? active.base_url ?? null,
            }).catch(() => null);
          }
        }
        if (isCurrent()) {
          setLlmCapabilities(capabilities);
          setReasoningEffort(
            resolveConversationReasoningEffort(convLlm, active, capabilities),
          );
        }
        const config = await api.getConfig().catch(() => null);
        if (config?.notes_dir) {
          await fetchSkills(config.notes_dir).catch(() => undefined);
        }
      } catch {
        online = false;
        if (isCurrent()) {
          setAgentOnline(false);
          setHasCredential(false);
          setLlmCapabilities(null);
        }
      } finally {
        // 引擎延迟启动或恢复后无需切窗/切模型才能重新启用发送。
        if (isCurrent() && !online) retryTimer = setTimeout(() => void loadStatus(), 3000);
      }
    }
    void loadStatus();
    const refresh = () => void loadStatus();
    window.addEventListener("focus", refresh);
    window.addEventListener("tlb:llm-config-changed", refresh);
    // 对话内切换模型只写 conv index，不派发 llm-config-changed，得单独听。
    window.addEventListener("tlb:conv-index-changed", refresh);
    return () => {
      cancelled = true;
      clearTimeout(retryTimer);
      window.removeEventListener("focus", refresh);
      window.removeEventListener("tlb:llm-config-changed", refresh);
      window.removeEventListener("tlb:conv-index-changed", refresh);
    };
  }, [selectedConversationId]);

  // 监听 Tauri 原生拖拽事件获取文件路径；DOM drag 事件不含路径，也不可靠
  useEffect(() => {
    let unlisten: (() => void) | undefined;
    getCurrentWindow().onDragDropEvent((event) => {
      const type = event.payload.type;
      if (type === "enter") {
        if (!sendDisabled) setIsDragOver(true);
      } else if (type === "drop") {
        setIsDragOver(false);
        if (!sendDisabled) {
          const paths: string[] = (event.payload as { paths?: string[] }).paths ?? [];
          if (paths.length > 0) {
            addAttachments(paths.map((p) => ({
              path: p,
              name: p.split("/").pop() ?? p,
              mimeType: guessMime(p),
            })));
          }
        }
      } else if (type === "leave") {
        setIsDragOver(false);
      }
    }).then((fn) => { unlisten = fn; }).catch(() => {});
    return () => unlisten?.();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sendDisabled]);

  async function handlePaste(e: React.ClipboardEvent) {
    // 1. 优先处理文件 URL 列表（Finder 复制粘贴文件）
    const uriList = e.clipboardData.getData("text/uri-list");
    if (uriList) {
      const filePaths = uriList
        .split(/\r?\n/)
        .filter((u) => u.startsWith("file://") && !u.startsWith("#"))
        .map((u) => decodeURIComponent(u.replace(/^file:\/\//, "")));
      if (filePaths.length > 0) {
        e.preventDefault();
        const newAttachments: Attachment[] = filePaths.map((p) => ({
          path: p,
          name: p.split("/").pop() ?? p,
          mimeType: guessMime(p),
        }));
        addAttachments(newAttachments);
        return;
      }
    }
    // 2. 处理剪贴板图片（截图 / Cmd+V 粘贴图）
    const items = Array.from(e.clipboardData.items);
    const imgItems = items.filter((item) => item.type.startsWith("image/"));
    if (imgItems.length === 0) return;
    e.preventDefault();
    for (const item of imgItems) {
      const blob = item.getAsFile();
      if (!blob) continue;
      const ext = item.type.split("/")[1]?.replace("jpeg", "jpg") ?? "png";
      const bytes = Array.from(new Uint8Array(await blob.arrayBuffer()));
      try {
        const path = await api.savePasteImage(bytes, ext);
        const name = `paste-${Date.now()}.${ext}`;
        addAttachments([{ path, name, mimeType: item.type }]);
      } catch {
        // 保存失败时静默忽略
      }
    }
  }

  // 阻止浏览器默认的文件拖拽行为（会打开文件 URL），实际路径由 Tauri 事件处理
  const dragHandlers = {
    onDragOver: (e: React.DragEvent) => e.preventDefault(),
    onDragEnter: (e: React.DragEvent) => e.preventDefault(),
    onDrop: (e: React.DragEvent) => e.preventDefault(),
  };

  async function handleNewConversation() {
    await startNewConversation(t);
  }

  /**
   * 档位选择先更新当前显示，再立即写回当前会话。
   *
   * 只改组件 state 的话，下一次 loadStatus / 切换会话又会从全局默认恢复；
   * 写回的是会话 llmOverride，所以下一次发送以及应用级提交都读得到。
   */
  async function handleReasoningEffortChange(next: ReasoningEffort) {
    const previous = reasoningEffortRef.current;
    reasoningEffortRef.current = next;
    setReasoningEffort(next);
    const result = await setAgentEffort(next, convId);
    if (!result.ok) {
      reasoningEffortRef.current = previous;
      setReasoningEffort(previous);
      return;
    }
    await refreshConvIndex().catch(() => undefined);
    const settled =
      getConvIndexSync().find((c) => c.id === convId)?.llmOverride?.reasoningEffort ?? next;
    reasoningEffortRef.current = settled;
    setReasoningEffort(settled);
  }

  /**
   * 真正发起一轮 run。
   *
   * historyMessages 现读 store，而不是用渲染期的 messages：待发队列在回合
   * 终态后补发时，渲染闭包可能已落后，复用它会漏掉上一轮刚产生的回复。
   */
  async function dispatchMessage(
    payload: { text: string; mentions: Mention[]; attachments: Attachment[] },
    options?: { keepDraft?: boolean; replaceRunId?: string | null },
  ) {
    const text = payload.text.trim();
    if (!text) return;

    const requestConvId = convId;
    const userMsg: Message = {
      role: "user",
      messageId: newMessageId(),
      turnId: newMessageId(),
      content: text,
      createdAt: Date.now(),
      mentions: payload.mentions.length ? payload.mentions : undefined,
      attachments: payload.attachments.length ? payload.attachments : undefined,
    };
    const historyMessages = [
      ...(useAgentStore.getState().conversationsById[requestConvId]?.messages ?? []),
      userMsg,
    ];
    if (!options?.keepDraft) useAgentStore.getState().resetDraft(requestConvId);

    await startChatRun({
      conversationId: requestConvId,
      userMessage: userMsg,
      historyMessages,
      inference: {
        // loadStatus 已按会话档位解析；发送也显式用当前最新档位兜底，
        // 避免用户刚切换便立即发送时，闭包仍停留在上一帧。
        reasoning_effort: reasoningEffortRef.current,
        max_output_tokens: activeLlm?.max_output_tokens ?? null,
        temperature: activeLlm?.temperature ?? null,
        context_window_tokens: activeLlm?.context_window_tokens ?? null,
      },
      enabledSkills: getEnabledSkillIds(),
      projectScope: projectScope ?? null,
      visibleBrowser: Boolean(browserStatus?.open),
      llmOverride: convLlmOverride,
      replaceRunId: options?.replaceRunId ?? null,
      t,
    });
  }

  async function handleSend(overrideText?: string) {
    const text = (overrideText ?? input).trim();
    if (!text || sendDisabled) return;

    const sendMentions = overrideText ? [] : mentions;
    const sendAttachments = overrideText ? [] : attachments;

    // 执行期间不并发第二个回合：先进待发区，当前回合终态后自动补发。
    if (loading) {
      enqueuePendingSend(convId, {
        id: newMessageId(),
        text,
        mentions: sendMentions,
        attachments: sendAttachments,
        createdAt: Date.now(),
      });
      useAgentStore.getState().resetDraft(convId);
      return;
    }

    await dispatchMessage({
      text,
      mentions: sendMentions,
      attachments: sendAttachments,
    });
  }

  /**
   * 待发区「立即发送」。
   *
   * 本回合正在跑时，取消与等待都交给服务端 replace 端点：前端不先 abort，
   * 否则本地立刻判定结束、sidecar 还在收尾，紧接着启动就会撞 conversation_busy。
   * 空闲时就是普通发送；刷新恢复的项也走这条确认路径。
   */
  function sendPendingNow(item: PendingSend) {
    removePendingSend(convId, item.id);
    const activeRunId = useAgentStore.getState().activeRunByConversation[convId];
    if (loading && activeRunId) {
      setInterruptNotice(t("agent.pending_interrupted"));
      void dispatchMessage(
        { text: item.text, mentions: item.mentions, attachments: item.attachments },
        { keepDraft: true, replaceRunId: activeRunId },
      );
      return;
    }
    void dispatchMessage(
      { text: item.text, mentions: item.mentions, attachments: item.attachments },
      { keepDraft: true },
    );
  }

  // 待发队列的自动推进已提升到应用级（lib/agentSubmit.ts，S4）：
  // 它订阅 run 终态、并在离线恢复后重试，组件卸载不再让排队项停摆。
  // 这里只保留「立即发送」——那是用户对某一条的显式动作，必须留在面板里。

  /**
   * L2 提交型交互：宿主侧接住按钮上报的意图。
   *
   * 与手打消息走**同一条路径**（同样的准入、同样的工具审批），差别只有两点：
   * ① 会话里落一条结构化记录（可见记录，不静默改状态）；
   * ② turnId 由幂等键派生 —— 服务端 (conversation_id, turn_id) 去重直接生效，
   *    所以"双击只执行一次"不需要前端另写逻辑，只需别让它拿到随机 turnId。
   */
  const handleSurfaceSubmit = useCallback(
    async (request: A2uiSubmitRequest) => {
      // 开关是权威判据：即使有 surface 绕过了卡片禁用，也不会起 run。
      if (!useThemeStore.getState().a2uiSubmit || loading) return;
      const userMsg = buildSubmissionMessage(request, { messageId: newMessageId() });
      await startChatRun({
        conversationId: convId,
        userMessage: userMsg,
        historyMessages: [...messages, userMsg],
        inference: {
          reasoning_effort: reasoningEffort,
          max_output_tokens: activeLlm?.max_output_tokens ?? null,
          temperature: activeLlm?.temperature ?? null,
          context_window_tokens: activeLlm?.context_window_tokens ?? null,
        },
        enabledSkills: getEnabledSkillIds(),
        projectScope: projectScope ?? null,
        visibleBrowser: Boolean(browserStatus?.open),
        llmOverride: convLlmOverride,
        t,
      });
    },
    [activeLlm, browserStatus?.open, convId, convLlmOverride, loading, messages, projectScope, reasoningEffort, t],
  );

  // 把「提交通道」与「本对话每个 surface 的最新修订」交给 surface 组件：
  // 前者让按钮能点，后者让旧卡片上的按钮自动变灰。
  useEffect(() => {
    useSurfaceActionStore.getState().setSubmit((request) => handleSurfaceSubmit(request));
    return () => useSurfaceActionStore.getState().setSubmit(null);
  }, [handleSurfaceSubmit]);

  useEffect(() => {
    const store = useSurfaceActionStore.getState();
    store.setLatestRevisions(latestSurfaceRevisions(messages));
    // 已提交过的动作同样从会话记录派生：点过的按钮保持禁用，
    // 不依赖模型是否会把界面重画一遍（旧实现只有"被新修订取代"才变灰）。
    store.setSubmittedKeys(submittedActionKeys(messages));
  }, [messages]);

  function handleStop() {
    stopConversationRun(convId);
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Escape" && showMentionPicker) {
      setShowMentionPicker(false);
      return;
    }
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void handleSend();
    }
  }

  function handleInput(e: React.ChangeEvent<HTMLTextAreaElement>) {
    const val = e.target.value;
    setDraft(convId, { text: val });
    if (val.endsWith("@")) {
      setShowMentionPicker(true);
    } else if (!val.includes("@")) {
      setShowMentionPicker(false);
    }
    const el = e.target;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 120) + "px";
  }

  // 会话级「+」工具菜单（REQ-99）：@ 引用、附件、可见浏览器统一入口，三处输入区共用同一定义。
  const composerTools = (
    <ComposerToolMenu
      disabled={sendDisabled}
      onMention={() => setShowMentionPicker(true)}
      onAttach={() => void handlePickAttachments()}
      browser={{
        open: Boolean(browserStatus?.open),
        busy: browserBusy || !convId,
        onStart: () => void handleBrowserControl("start"),
      }}
    />
  );

  // 会话应用条（REQ-99）：位于输入框正上方，运行中的会话级应用在此直接操作。
  const sessionApps = (
    <SessionAppsBar
      browser={{
        status: browserStatus,
        busy: browserBusy || !convId,
        error: browserError,
        onControl: (action) => void handleBrowserControl(action),
      }}
    />
  );

  // ── fullPage 模式（Agent 导航页）────────────────────────────────
  if (fullPage) {
    const isEmpty = messages.every((m) => m.role === "assistant");
    return (
      <>
        <AuthAttentionQueue items={pendingAuthItems} onResolved={handleAuthResolved} />
        <div className="h-full min-w-0 flex-1 flex flex-col bg-background overflow-hidden agent-conversation">
                    {isEmpty ? (
            /* ── 空状态：居中欢迎 UI ── */
            <div className="flex-1 flex flex-col items-center justify-center px-8 gap-8 pb-6 relative">
              {/* 右上角操作按钮 */}
              <div className="absolute top-3 right-3 z-10 flex items-center gap-0.5">
                <button
                  onClick={handleNewConversation}
                  className="p-2 rounded-lg text-on-surface-variant/40 hover:bg-surface-container hover:text-on-surface transition-colors"
                  title={t("agent.new_chat")}
                >
                  <SquarePen size={14} />
                </button>
                <button
                  onClick={() => setView("settings")}
                  className="p-2 rounded-lg text-on-surface-variant/40 hover:bg-surface-container hover:text-on-surface transition-colors"
                  title={t("agent.config_llm")}
                >
                  <Settings2 size={14} />
                </button>
              </div>

              {/* 欢迎区 */}
              <div className="text-center space-y-3">
                <div className="w-14 h-14 flex items-center justify-center mx-auto">
                  <AgentMascotIcon size={48} className="text-[#3fa905]" />
                </div>
                <h1 className="text-[26px] font-bold text-on-surface tracking-tight">
                  {t("agent.greeting")}
                </h1>
                <p className="text-sm text-on-surface-variant/60 max-w-xs mx-auto leading-relaxed">
                  {t("agent.greeting_sub")}
                </p>
                {effectiveModel && (
                  <div className="flex items-center justify-center gap-1.5 text-xs text-on-surface-variant/35">
                    <span className={`w-1.5 h-1.5 rounded-full flex-shrink-0 ${agentOnline && hasCredential ? "bg-primary" : "bg-on-surface-variant/25"}`} />
                    {effectiveModel.provider} · {effectiveModel.model}
                    {convLlmOverride && (
                      <span className="ml-0.5 px-1 py-px rounded-sm bg-primary/10 text-primary/70 text-[10px] font-medium tracking-tight">
                        {t("topbar.conv_model_bound")}
                      </span>
                    )}
                  </div>
                )}
              </div>

              {/* 居中输入框 */}
              <div className="w-full max-w-2xl relative" {...dragHandlers}>
                <ProjectCapabilityHint model={effectiveModel?.model} />
                {showMentionPicker && (
                  <FileMentionPicker
                    onSelect={handleSelectMention}
                    onClose={() => setShowMentionPicker(false)}
                  />
                )}
                <PendingSendList
                  items={pendingSends}
                  onCancel={(id) => removePendingSend(convId, id)}
                  onSendNow={sendPendingNow} notice={interruptNotice}
                />
                {sessionApps}
                <div className={`relative rounded-xl border bg-surface-container-lowest focus-within:border-primary/40 transition-colors duration-200 shadow-[0_12px_36px_rgba(26,28,27,0.045)] ${isDragOver ? "border-primary/60 ring-2 ring-primary/20 border-dashed" : "border-outline-variant/25"}`}
                  onPaste={(e) => void handlePaste(e)}>
                  <NarrationSubtitle conversationId={convId} />
                  <textarea
                    ref={textareaRef}
                    className="w-full bg-transparent px-5 pt-4 pb-4 text-sm text-on-surface placeholder:text-on-surface-variant/35 focus:outline-none resize-none leading-relaxed min-h-[96px]"
                    placeholder={t("agent.placeholder_main")}
                    rows={3}
                    value={input}
                    onChange={handleInput}
                    onKeyDown={handleKeyDown}
                  />
                  {(mentions.length > 0 || attachments.length > 0) && (
                    <div className="px-5 pb-1 flex flex-wrap gap-1.5">
                      {mentions.map((m, i) => (
                        <button key={`m${i}`} onClick={() => removeMention(i)} disabled={sendDisabled}
                          className="flex items-center gap-1 px-2 py-0.5 rounded-full bg-primary/15 text-primary text-xs hover:bg-primary/25 transition-colors disabled:opacity-50">
                          <FileText size={11} /><span className="max-w-[140px] truncate">{m.title}</span><X size={10} />
                        </button>
                      ))}
                      {attachments.map((a, i) => (
                        <AttachmentChip
                          key={`a${i}`}
                          attachment={a}
                          removable
                          disabled={sendDisabled}
                          onRemove={() => removeAttachment(i)}
                        />
                      ))}
                    </div>
                  )}
                  <div className="composer-actions px-4 pb-3 relative flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
                    <div className="flex min-w-0 flex-wrap items-center gap-2">
                      <div className="flex items-center gap-0.5">
                        {composerTools}
                        <ReasoningSelector
                          capabilities={llmCapabilities}
                          value={reasoningEffort}
                          onChange={(next) => void handleReasoningEffortChange(next)}
                          disabled={sendDisabled}
                        />
                        <ProjectAgentPicker compact />
                      </div>
                      {(!agentOnline || !hasCredential) && (
                        <span className="text-xs text-on-surface-variant/30">
                          {!agentOnline ? (
                            <>{t("agent.err_not_started")}</>
                          ) : (
                            <>{t("agent.config_first_prefix")}{" "}
                              <button onClick={() => setView("settings")} className="text-primary hover:underline">{t("agent.config_llm")}</button>
                              {" "}{t("agent.config_first_suffix")}</>
                          )}
                        </span>
                      )}
                    </div>
                    <div className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-1">
                      <ConversationLlmSelector placement="up" />
                <ConversationApprovalSelector placement="up" />
                      <VoiceControls key={convId} conversationId={convId} draft={input} onDraft={(text) => setDraft(convId, { text })} disabled={voiceDisabled} inline />
                      {loading && (
                        <button onClick={handleStop} title={t("agent.panel_more.stop_generating")} aria-label={t("agent.panel_more.stop_generating")}
                          className="group flex h-9 w-9 items-center justify-center rounded-full border border-outline-variant/25 bg-surface-container-low text-error shadow-[0_1px_2px_rgba(26,28,27,0.06)] transition-all hover:border-error/35 hover:bg-error/10 hover:shadow-[0_3px_10px_rgba(186,26,26,0.12)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-error/30 flex-shrink-0">
                          <Square size={10} fill="currentColor" strokeWidth={0} className="transition-transform group-hover:scale-110" />
                        </button>
                      )}
                      <button onClick={() => void handleSend()}
                        disabled={!input.trim() || !agentOnline || !hasCredential}
                        title={loading ? t("agent.pending_queue") : t("agent.send")}
                        aria-label={loading ? t("agent.pending_queue") : t("agent.send")}
                        className={`p-2 rounded-lg text-on-primary hover:opacity-90 disabled:opacity-30 disabled:cursor-not-allowed transition-colors flex-shrink-0 ${loading ? "bg-secondary" : "bg-primary"}`}>
                        <ArrowUp size={15} />
                      </button>
                    </div>
                  </div>
                </div>
              </div>

              {/* 快速建议 */}
              <div className="flex flex-wrap gap-2 justify-center max-w-2xl">
                {PAGE_SUGGESTION_KEYS.map(({ Icon, key }) => (
                  <button
                    key={key}
                    onClick={() => {
                      setDraft(convId, { text: t(key) });
                      setTimeout(() => textareaRef.current?.focus(), 0);
                    }}
                    className="flex items-center gap-2 px-4 py-2 rounded-lg border border-outline-variant/20 bg-surface-container-lowest text-sm text-on-surface-variant/60 hover:bg-surface-container hover:text-on-surface hover:border-outline-variant/40 transition-colors"
                  >
                    <Icon size={13} />
                    {t(key)}
                  </button>
                ))}
              </div>

            </div>
          ) : (
            /* ── 对话状态 ── */
            <>
              {/* 顶部栏 */}
              <div className="h-12 flex items-center justify-between px-6 border-b border-outline-variant/15 flex-shrink-0">
                <div className="flex items-center gap-2">
                  <Bot size={14} className="text-primary" />
                  <span className="text-xs font-bold uppercase tracking-widest text-on-surface-variant/70">
                    {t("agent.brand")}
                  </span>
                  <span className={`w-1.5 h-1.5 rounded-full ${agentOnline && hasCredential ? "bg-primary" : "bg-on-surface-variant/25"}`} />
                  {effectiveModel && (
                    <span className="text-[10px] text-on-surface-variant/40 ml-0.5">
                      {effectiveModel.provider} · {effectiveModel.model}
                      {convLlmOverride && (
                        <span
                          className="ml-1 px-1 py-px rounded-sm bg-primary/10 text-primary/70 text-[10px] font-medium tracking-tight"
                          title={t("topbar.conv_model_tooltip")}
                        >
                          {t("topbar.conv_model_bound")}
                        </span>
                      )}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-0.5">
                  <button
                    onClick={handleNewConversation}
                    className="p-2 rounded-lg text-on-surface-variant/40 hover:bg-surface-container hover:text-on-surface transition-colors"
                    title={t("agent.new_chat")}
                  >
                    <SquarePen size={14} />
                  </button>
                  <button
                    onClick={() => setView("settings")}
                    className="p-2 rounded-lg text-on-surface-variant/40 hover:bg-surface-container hover:text-on-surface transition-colors"
                    title={t("agent.config_llm")}
                  >
                    <Settings2 size={14} />
                  </button>
                </div>
              </div>

              {/* 消息区 */}
              <div className="flex-1 relative overflow-hidden">
                <div
                  ref={messageScrollRef}
                  onScroll={handleMessageScroll}
                  onWheel={handleMessageWheel}
                  onPointerDown={handleMessagePointerDown}
                  className="absolute inset-0 overflow-y-auto py-8"
                  style={{ overflowAnchor: "none" }}
                >
                  <div ref={messageContentRef} className="max-w-[820px] mx-auto px-6 space-y-4">
                    <MessageTimeline
                      messages={messages}
                      scrollRef={messageScrollRef}
                      visibleFromMessageId={visibleFromMessageId}
                      onExpandEarlier={expandEarlierMessages}
                    />
                  </div>
                </div>
                {showJumpToLatest && (
                  <button
                    type="button"
                    onClick={() => scrollToLatest()}
                    className="absolute bottom-4 left-1/2 z-10 -translate-x-1/2 flex items-center gap-1.5 rounded-full border border-outline-variant/25 bg-surface px-3 py-1.5 text-2xs font-medium text-on-surface-variant shadow-md hover:bg-surface-container"
                  >
                    <ArrowDown size={13} />
                    {t("agent.jump_to_latest")}
                  </button>
                )}
              </div>

              {/* 底部输入区 */}
              <div className="px-6 py-4 border-t border-outline-variant/15 bg-background flex-shrink-0">
                <div className="max-w-[820px] mx-auto relative" {...dragHandlers}>
                  <ProjectCapabilityHint model={effectiveModel?.model} />
                  <QueuedNotice status={activeRunStatus} />
                  {loadedSkills.length > 0 && (
                    <div className="mb-2 flex flex-wrap gap-1.5 items-center">
                      <span className="text-2xs text-on-surface-variant/40">{t("agent.panel_more.loaded_skills")}</span>
                      {loadedSkills.map((s) => (
                        <span
                          key={s.id}
                          className="px-1.5 py-0.5 rounded-full bg-primary/10 text-primary text-2xs font-medium"
                        >
                          {s.name}
                        </span>
                      ))}
                    </div>
                  )}
                  {loadedPacks.length > 0 && (
                    <div className="mb-2 flex flex-wrap gap-1.5 items-center">
                      <span className="text-2xs text-on-surface-variant/40">{t("agent.panel_more.loaded_packs")}</span>
                      {loadedPacks.map((p) => (
                        <span
                          key={p.id}
                          className="px-1.5 py-0.5 rounded-full bg-secondary/10 text-secondary text-2xs font-medium"
                        >
                          {p.name}
                        </span>
                      ))}
                    </div>
                  )}
                  {showMentionPicker && (
                    <FileMentionPicker
                      onSelect={handleSelectMention}
                      onClose={() => setShowMentionPicker(false)}
                    />
                  )}
                  <PendingSendList
                    items={pendingSends}
                    onCancel={(id) => removePendingSend(convId, id)}
                    onSendNow={sendPendingNow} notice={interruptNotice}
                    compact
                  />
                  {sessionApps}
                  <div className={`relative rounded-lg bg-surface-container-lowest shadow-[0_8px_24px_rgba(26,28,27,0.035)] focus-within:border-primary/50 transition-colors border ${isDragOver ? "border-primary/60 ring-2 ring-primary/20 border-dashed" : "border-outline-variant/30"}`}
                    onPaste={(e) => void handlePaste(e)}>
                    <NarrationSubtitle conversationId={convId} />
                    <textarea
                      ref={textareaRef}
                      className="w-full bg-transparent p-3 pr-12 text-sm text-on-surface placeholder:text-on-surface-variant/40 focus:outline-none resize-none leading-relaxed"
                      placeholder={t("agent.placeholder_agent")}
                      rows={1}
                      value={input}
                      onChange={handleInput}
                      onKeyDown={handleKeyDown}
                    />
                    {(mentions.length > 0 || attachments.length > 0) && (
                      <div className="px-3 pb-1 flex flex-wrap gap-1.5">
                        {mentions.map((m, i) => (
                          <button key={`m${i}`} onClick={() => removeMention(i)} disabled={sendDisabled}
                            className="flex items-center gap-1 px-2 py-0.5 rounded-full bg-primary/15 text-primary text-xs hover:bg-primary/25 transition-colors disabled:opacity-50">
                            <FileText size={11} /><span className="max-w-[140px] truncate">{m.title}</span><X size={10} />
                          </button>
                        ))}
                        {attachments.map((a, i) => (
                          <AttachmentChip
                            key={`a${i}`}
                            attachment={a}
                            removable
                            disabled={sendDisabled}
                            onRemove={() => removeAttachment(i)}
                          />
                        ))}
                      </div>
                    )}
                    <div className="composer-actions px-3 pb-2 relative flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
                      <div className="flex min-w-0 flex-wrap items-center gap-0.5">
                        {composerTools}
                        <ReasoningSelector
                          capabilities={llmCapabilities}
                          value={reasoningEffort}
                          onChange={(next) => void handleReasoningEffortChange(next)}
                          disabled={sendDisabled}
                        />
                        <ProjectAgentPicker compact />
                        {convId && (
                          <ConversationNote
                            flush
                            popover
                            conversationId={convId}
                            onContinueWithNote={(note) => void handleSend(note)}
                          />
                        )}
                      </div>
                      <div className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-1">
                        <ConversationLlmSelector placement="up" />
                <ConversationApprovalSelector placement="up" />
                        <VoiceControls key={convId} conversationId={convId} draft={input} onDraft={(text) => setDraft(convId, { text })} disabled={voiceDisabled} inline />
                        {loading && (
                          <button onClick={handleStop} title={t("agent.panel_more.stop_generating")} aria-label={t("agent.panel_more.stop_generating")}
                            className="group flex h-8 w-8 items-center justify-center rounded-full border border-outline-variant/25 bg-surface-container-low text-error shadow-[0_1px_2px_rgba(26,28,27,0.06)] transition-all hover:border-error/35 hover:bg-error/10 hover:shadow-[0_3px_10px_rgba(186,26,26,0.12)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-error/30 flex-shrink-0">
                            <Square size={9} fill="currentColor" strokeWidth={0} className="transition-transform group-hover:scale-110" />
                          </button>
                        )}
                        <button
                          onClick={() => void handleSend()}
                          disabled={!input.trim() || !agentOnline || !hasCredential}
                          title={loading ? t("agent.pending_queue") : t("agent.send")}
                          aria-label={loading ? t("agent.pending_queue") : t("agent.send")}
                          className={`p-1.5 rounded-lg text-on-primary hover:opacity-90 disabled:opacity-30 disabled:cursor-not-allowed transition-all flex-shrink-0 ${loading ? "bg-secondary" : "bg-primary"}`}
                        >
                          <ArrowUp size={14} />
                        </button>
                      </div>
                    </div>
                  </div>
                  <div className="mt-1.5 px-1 flex items-center justify-between gap-2 text-2xs">
                    <span className="text-on-surface-variant/30">
                      {!agentOnline
                        ? t("agent.err_not_started")
                        : !hasCredential
                          ? activeLlm
                            ? t("agent.api_key_missing", { provider: activeLlm.provider })
                            : t("agent.save_provider_first")
                          : null}
                    </span>
                    <div className="flex items-center gap-3">
                      <ContextUsageMeter usage={latestContextUsage} fallbackWindowTokens={fallbackWindowTokens} fallbackWindowSource={fallbackWindowSource} />
                      {(!agentOnline || !hasCredential) && (
                        <button onClick={() => setView("settings")} className="text-primary hover:underline">
                          {t("agent.go_settings")}
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              </div>
            </>
          )}
        </div>
      </>
    );
  }

  return (
    <>
    <AuthAttentionQueue items={pendingAuthItems} onResolved={handleAuthResolved} />
    {/* 折叠态 aside 是 absolute 悬浮的，那 PANEL_PEEK_PX 露边会压在编辑器上，
        把编辑器右上角的按钮和右侧内容盖住点不到。这里补一个同宽占位，让主区
        主动让出露边宽度；展开时占位仍在，避免宽度来回抖动。 */}
    {collapsedToEdge && <div aria-hidden className="flex-shrink-0" style={{ width: PANEL_PEEK_PX }} />}
    <aside
      style={
        fullPage
          ? undefined
          : collapsedToEdge
            ? { width, transform: panelRevealed ? undefined : `translateX(calc(100% - ${PANEL_PEEK_PX}px))` }
            : { width }
      }
      className={
        fullPage
          ? "flex-1 flex flex-col bg-background overflow-hidden agent-conversation"
          : collapsedToEdge
            // 折叠态：脱离 flex 流浮在主区之上，靠 transform 收进右边界外，靠边时滑出
            ? "absolute right-0 top-0 bottom-0 z-40 flex flex-col bg-background border-l border-outline-variant/30 shadow-xl transition-transform duration-200 ease-out agent-conversation"
            : "relative flex-shrink-0 flex flex-col bg-background border-l border-outline-variant/30 h-full agent-conversation"
      }
    >
      {collapsedToEdge && !panelRevealed && (
        /* 折叠时留在右边界外的 PANEL_PEEK_PX：宽到能完整露出 header 的运行状态光点，
           再加一条竖把手提示「这里可以拉出来」 */
        <div
          className="pointer-events-none absolute left-0 top-0 bottom-0 z-10 bg-primary/[0.07]"
          style={{ width: PANEL_PEEK_PX }}
        >
          <div className="absolute left-1/2 top-1/2 h-9 w-[3px] -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary/40" />
        </div>
      )}
      {!fullPage && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label={t("agent.panel_more.resize")}
          onPointerDown={onResizeStart}
          className="absolute left-0 top-0 bottom-0 z-20 w-2 -translate-x-1/2 cursor-col-resize group"
        >
          <div className="mx-auto h-full w-px bg-transparent transition-colors group-hover:bg-primary/35 group-active:bg-primary/55" />
        </div>
      )}
      {/* Header */}
      <div className="h-11 flex items-center justify-between px-4 py-2 border-b border-outline-variant/20 bg-surface flex-shrink-0">
        <div className="flex items-center gap-2 min-w-0">
          <div className="relative flex items-center justify-center w-2.5 h-2.5">
            <span
              className={`absolute w-2 h-2 rounded-full ${agentOnline && hasCredential ? "bg-primary animate-ping opacity-75" : "bg-on-surface-variant/25"}`}
            />
            <span
              className={`relative w-2 h-2 rounded-full ${agentOnline && hasCredential ? "bg-primary" : "bg-on-surface-variant/25"}`}
            />
          </div>
          <span className="text-xs font-bold font-mono tracking-wider text-on-surface">
            TRILOBITE RUNTIME
          </span>
          <span className="text-[10px] bg-primary/10 text-primary px-1.5 py-0.5 rounded border border-primary/20 font-mono truncate max-w-[130px]">
            {activeLlm ? activeLlm.model.toUpperCase() : t("agent.no_model")}
          </span>
        </div>
        <div className="flex items-center gap-0.5">
          <button
            onClick={handleNewConversation}
            className="p-2 rounded-lg hover:bg-surface-container text-on-surface-variant/40 hover:text-primary transition-colors"
            title={t("agent.new_chat")}
          >
            <SquarePen size={14} />
          </button>
          {!fullPage && (
            agentPanelHidden ? (
              <button
                onClick={() => setAgentPanelHidden(false)}
                className="p-2 rounded-lg hover:bg-surface-container text-on-surface-variant/50 hover:text-primary transition-colors"
                title={t("agent.panel_more.pin")}
                aria-label={t("agent.panel_more.pin_aria")}
              >
                <PanelRightOpen size={16} />
              </button>
            ) : (
              <button
                onClick={hidePanelToEdge}
                className="p-2 rounded-lg hover:bg-surface-container text-on-surface-variant/50 hover:text-on-surface transition-colors"
                title={t("agent.panel_more.hide")}
                aria-label={t("agent.panel_more.hide_aria")}
              >
                <PanelRightClose size={16} />
              </button>
            )
          )}
        </div>
      </div>

            {projectScope && (
        <div className="flex-shrink-0 border-b border-outline-variant/15 bg-primary/5 px-4 py-3">
          <div className="flex items-center justify-between gap-2">
            <div className="text-2xs font-medium text-primary">{t("agent.project_scope")}</div>
            <div className="text-2xs text-on-surface-variant/45">{t("agent.project_scope_edit")}</div>
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <span className="max-w-full truncate rounded-full border border-primary/15 bg-surface px-2.5 py-1 text-2xs font-medium text-on-surface">
              {projectScope.projectTitle}
            </span>
            {projectScope.workspaceType && (
              <span className="rounded-full bg-blue-500/10 border border-blue-500/30 px-2 py-0.5 text-2xs font-mono uppercase text-blue-600 dark:text-blue-400 font-semibold">
                {projectScope.workspaceType}
              </span>
            )}
            {projectScope.taskTitle && (
              <span className="max-w-full truncate rounded-full bg-surface-container px-2.5 py-1 text-2xs text-on-surface-variant">
                {projectScope.taskTitle}
              </span>
            )}
            {projectScope.materialTitle && (
              <span className="max-w-full truncate rounded-full bg-surface-container px-2.5 py-1 text-2xs text-on-surface-variant">
                {projectScope.materialTitle}
              </span>
            )}
            {projectScope.workspacePath && (
              <span className="max-w-[200px] truncate text-2xs font-mono text-on-surface-variant/50">
                {projectScope.workspacePath}
              </span>
            )}
          </div>
        </div>
      )}

      {/* 对话 */}
      <div className="flex-1 relative overflow-hidden bg-background bg-cyber-grid">
        <div
          ref={messageScrollRef}
          onScroll={handleMessageScroll}
          onWheel={handleMessageWheel}
          onPointerDown={handleMessagePointerDown}
          className="absolute inset-0 overflow-y-auto p-4 cyber-scrollbar"
          style={{ overflowAnchor: "none" }}
        >
          <div ref={messageContentRef} className="space-y-3.5">
            <MessageTimeline
              messages={messages}
              scrollRef={messageScrollRef}
              visibleFromMessageId={visibleFromMessageId}
              onExpandEarlier={expandEarlierMessages}
            />
          </div>
        </div>

        {showJumpToLatest && (
          <button
            type="button"
            onClick={() => scrollToLatest()}
            className="absolute bottom-3 left-1/2 z-10 -translate-x-1/2 flex items-center gap-1.5 rounded-full border border-outline-variant/25 bg-surface px-3 py-1.5 text-2xs font-medium text-on-surface-variant shadow-md hover:bg-surface-container"
          >
            <ArrowDown size={13} />
            {t("agent.jump_to_latest")}
          </button>
        )}
      </div>

      {/* Input */}
      <div className="p-4 bg-surface border-t border-outline-variant/20 flex-shrink-0">
        <div className="relative" {...dragHandlers}>
          <ProjectCapabilityHint model={effectiveModel?.model} />
          <QueuedNotice status={activeRunStatus} />
          {loadedSkills.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-1.5 items-center">
              <span className="text-2xs font-mono text-on-surface-variant/40">{t("agent.panel_more.loaded_skills")}</span>
              {loadedSkills.map((s) => (
                <span
                  key={s.id}
                  className="px-1.5 py-0.5 rounded-full bg-primary/10 text-primary text-2xs font-mono font-medium"
                >
                  {s.name}
                </span>
              ))}
            </div>
          )}
          {loadedPacks.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-1.5 items-center">
              <span className="text-2xs font-mono text-on-surface-variant/40">{t("agent.panel_more.loaded_packs")}</span>
              {loadedPacks.map((p) => (
                <span
                  key={p.id}
                  className="px-1.5 py-0.5 rounded-full bg-secondary/10 text-secondary text-2xs font-mono font-medium"
                >
                  {p.name}
                </span>
              ))}
            </div>
          )}
          {showMentionPicker && (
            <FileMentionPicker
              onSelect={handleSelectMention}
              onClose={() => setShowMentionPicker(false)}
            />
          )}
          <PendingSendList
            items={pendingSends}
            onCancel={(id) => removePendingSend(convId, id)}
            onSendNow={sendPendingNow} notice={interruptNotice}
            compact
          />
          {sessionApps}
          <div className={`relative rounded-xl shadow-sm bg-surface-container-lowest focus-within:border-primary/50 focus-within:ring-1 focus-within:ring-primary/50 transition-all border ${isDragOver ? "border-primary/60 ring-2 ring-primary/20 border-dashed" : "border-outline-variant/30"}`}
            onPaste={(e) => void handlePaste(e)}>
            <NarrationSubtitle conversationId={convId} />
            <textarea
              ref={textareaRef}
              className="w-full bg-transparent p-3 text-sm text-on-surface placeholder:text-on-surface-variant/40 focus:outline-none resize-none leading-relaxed"
              placeholder={t("agent.panel_more.input_placeholder")}
              rows={1}
              value={input}
              onChange={handleInput}
              onKeyDown={handleKeyDown}
            />
            {(mentions.length > 0 || attachments.length > 0) && (
              <div className="px-2 pb-1 flex flex-wrap gap-1.5">
                {mentions.map((m, i) => (
                  <button key={`m${i}`} onClick={() => removeMention(i)} disabled={sendDisabled}
                    className="flex items-center gap-1 px-2 py-0.5 rounded-full bg-primary/15 text-primary text-xs hover:bg-primary/25 transition-colors disabled:opacity-50 font-mono">
                    <FileText size={11} /><span className="max-w-[120px] truncate">{m.title}</span><X size={10} />
                  </button>
                ))}
                {attachments.map((a, i) => (
                  <AttachmentChip
                    key={`a${i}`}
                    attachment={a}
                    removable
                    disabled={sendDisabled}
                    maxNameWidth="120px"
                    onRemove={() => removeAttachment(i)}
                  />
                ))}
              </div>
            )}
            <div className="composer-actions px-2 pb-2 relative flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
              <div className="flex min-w-0 flex-wrap items-center gap-0.5">
                {composerTools}
                <ReasoningSelector
                  capabilities={llmCapabilities}
                  value={reasoningEffort}
                  onChange={(next) => void handleReasoningEffortChange(next)}
                  disabled={sendDisabled}
                />
                <ProjectAgentPicker compact />
                {convId && (
                  <ConversationNote
                    flush
                    popover
                    conversationId={convId}
                    onContinueWithNote={(note) => void handleSend(note)}
                  />
                )}
              </div>
              <div className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-1">
                <ConversationLlmSelector placement="up" />
                <ConversationApprovalSelector placement="up" />
                <VoiceControls key={convId} conversationId={convId} draft={input} onDraft={(text) => setDraft(convId, { text })} disabled={voiceDisabled} inline />
                <button
                  onClick={() => void handleSend()}
                  disabled={!input.trim() || !agentOnline || !hasCredential}
                  title={loading ? t("agent.pending_queue") : t("agent.send")}
                  className={`px-3 py-1.5 text-on-primary rounded font-mono text-xs font-bold flex items-center gap-1.5 hover:opacity-90 disabled:opacity-30 disabled:cursor-not-allowed transition-all flex-shrink-0 ${loading ? "bg-secondary" : "bg-primary glow-green-sm"}`}
                >
                  <span className="composer-execute-label text-[11px] tracking-wider">
                    {loading ? t("agent.pending_queue_short") : "EXECUTE"}
                  </span>
                  <ArrowUp size={13} />
                </button>
              </div>
            </div>
          </div>
        </div>
        <div className="mt-2 px-1 flex items-center justify-between gap-2 text-2xs font-mono">
          <span className="text-on-surface-variant/40">
            {!agentOnline
              ? t("agent.err_not_started")
              : !hasCredential
                ? activeLlm
                  ? t("agent.api_key_missing", { provider: activeLlm.provider })
                  : t("agent.save_provider_first")
                : null}
          </span>
          <div className="flex items-center gap-3">
            <ContextUsageMeter usage={latestContextUsage} fallbackWindowTokens={fallbackWindowTokens} fallbackWindowSource={fallbackWindowSource} />
            {(!agentOnline || !hasCredential) && (
              <button onClick={() => setView("settings")} className="text-primary hover:underline font-sans">
                {t("agent.go_settings")}
              </button>
            )}
          </div>
        </div>
      </div>
    </aside>
    </>
  );
}
