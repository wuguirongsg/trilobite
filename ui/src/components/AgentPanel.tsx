import {
  ArrowDown,
  ArrowUp,
  AtSign,
  Bot,
  Brain,
  Clock,
  FileText,
  Globe,
  Loader2,
  NotebookPen,
  Paperclip,
  Search,
  Settings2,
  Square,
  SquarePen,
  X,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useT, type I18nKey } from "../i18n";
import { getEnabledPluginAgentPrompts } from "../lib/plugin";
import { fetchSkills, getEnabledSkillIds } from "../lib/skill/registry";
import { api, type ActiveLlm, type ReasoningEffort } from "../lib/tauri";
import {
  getLlmCapabilities,
  type InferenceConfigEvent,
  type LlmCapabilities,
  SidecarNotReadyError,
  parseSse,
  postSidecar,
  resolveSidecarPort,
} from "../lib/sidecar";
import { useUiStore } from "../stores/uiStore";
import { useNoteStore } from "../stores/noteStore";
import { genId, makeWelcomeMsg, markConvCompressed, saveConv, toSidecarChatHistory } from "./agent/convStorage";
import { useAgentStore } from "../stores/agentStore"
import {
  bindNewConversationIfNavigatingProject,
  ensureGlobalAgentDefaultUnbound,
  hydrateScopeForConversation,
} from "../lib/projectConversation";
import { useProjectAgentStore } from "../stores/projectAgentStore";
import { AuthDialog } from "./agent/AuthDialog";
import { AttachmentChip } from "./agent/AttachmentChip";
import { MessageBubble } from "./agent/MessageBubble";
import { isNearScrollBottom } from "./agent/autoScroll";
import { applyDeepAnalysisEvent } from "./agent/deepAnalysis";
import { HistoryPanel } from "./agent/HistoryPanel";
import { AutonomyChatNotices, AutonomyDashboard } from "./agent/AutonomyDashboard";
import { open as openFileDialog } from "@tauri-apps/plugin-dialog";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { NoteMentionPicker } from "./agent/NoteMentionPicker";
import {
  ProjectAgentPicker,
  ProjectCapabilityHint,
} from "./agent/ProjectAgentPicker";
import type { AuthRequest, Attachment, Mention, Message } from "./agent/types";

const PAGE_SUGGESTION_KEYS = [
  { Icon: Search, key: "agent.quick_search" as I18nKey },
  { Icon: FileText, key: "agent.quick_pdf" as I18nKey },
  { Icon: NotebookPen, key: "agent.quick_notes" as I18nKey },
  { Icon: Globe, key: "agent.quick_capture" as I18nKey },
];

// 工具调用完成后会改变计划数据的工具名——用于通知已挂载的 PlanCard 重新拉取。
const PLAN_MUTATING_TOOLS = new Set([
  "create_plan",
  "update_plan",
  "mark_step_complete",
  "save_step_artifact",
]);

const EFFORT_LABELS: Record<ReasoningEffort, string> = {
  provider_default: "默认",
  none: "关闭",
  auto: "自动",
  minimal: "最小",
  low: "低",
  medium: "中",
  high: "高",
  xhigh: "超高",
  max: "最大",
};

function ReasoningSelector({
  capabilities,
  value,
  onChange,
  disabled,
}: {
  capabilities: LlmCapabilities | null;
  value: ReasoningEffort;
  onChange: (value: ReasoningEffort) => void;
  disabled: boolean;
}) {
  if (!capabilities?.supported) return null;
  return (
    <label
      className="flex items-center gap-1 rounded-md px-1.5 py-1 text-2xs font-medium text-primary bg-primary/10"
      title={`深度思考 · ${capabilities.model}`}
    >
      <Brain size={13} />
      <select
        value={capabilities.efforts.includes(value) ? value : "provider_default"}
        onChange={(event) => onChange(event.target.value as ReasoningEffort)}
        disabled={disabled}
        className="max-w-[82px] bg-transparent outline-none disabled:opacity-50"
        aria-label="深度思考强度"
      >
        {capabilities.efforts.map((effort) => (
          <option key={effort} value={effort}>{EFFORT_LABELS[effort]}</option>
        ))}
      </select>
    </label>
  );
}

// ── 主组件 ────────────────────────────────────────────────────

const STORAGE_KEY = "inknote-agent-panel-width";
const DEFAULT_WIDTH = 360;
const MIN_WIDTH = 320;
const MAX_WIDTH_PX = 480;
const MAX_WIDTH_VIEWPORT_RATIO = 0.5;

function clampWidth(width: number): number {
  const maxWidth = Math.min(window.innerWidth * MAX_WIDTH_VIEWPORT_RATIO, MAX_WIDTH_PX);
  return Math.round(Math.max(MIN_WIDTH, Math.min(width, maxWidth)));
}

function readStoredWidth(): number {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (!saved) return DEFAULT_WIDTH;
    const parsed = Number(saved);
    if (!Number.isFinite(parsed)) return DEFAULT_WIDTH;
    return clampWidth(parsed);
  } catch {
    return DEFAULT_WIDTH;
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
        localStorage.setItem(STORAGE_KEY, String(finalWidth));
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

export default function AgentPanel({ fullPage = false }: { fullPage?: boolean }) {
  const { toggleAgentPanel, setView, agentPanelMode, setAgentPanelMode } = useUiStore();
  const { width, onResizeStart } = useAgentPanelWidth();
  const t = useT();
  const projectScope = useProjectAgentStore((s) => s.scope);

  const { convId, messages, streaming, setConvId, setMessages, setStreaming } = useAgentStore();
  const notes = useNoteStore((s) => s.notes);
  const loading = streaming;
  const setLoading = setStreaming;
  const [input, setInput] = useState("");
  const [mentions, setMentions] = useState<Mention[]>([]);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [showMentionPicker, setShowMentionPicker] = useState(false);
  const [isDragOver, setIsDragOver] = useState(false);
  const [activeLlm, setActiveLlm] = useState<ActiveLlm | null>(null);
  const [agentOnline, setAgentOnline] = useState(false);
  const [hasCredential, setHasCredential] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [authRequest, setAuthRequest] = useState<AuthRequest | null>(null);
  const [reasoningEffort, setReasoningEffort] = useState<ReasoningEffort>("provider_default");
  const [llmCapabilities, setLlmCapabilities] = useState<LlmCapabilities | null>(null);
  const [loadedSkills, setLoadedSkills] = useState<{ id: string; name: string }[]>([]);
  const [loadedPacks, setLoadedPacks] = useState<{ id: string; name: string }[]>([]);
  const sidecarPortRef = useRef<number | null>(null);
  const activeRunRef = useRef<{ runId: string; port: number; controller: AbortController } | null>(null);
  const stopRequestedRef = useRef(false);

  const messageScrollRef = useRef<HTMLDivElement>(null);
  const shouldAutoScrollRef = useRef(true);
  const [showJumpToLatest, setShowJumpToLatest] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const inputDisabled = loading || !agentOnline || !hasCredential;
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
    setAttachments((prev) => [...prev, ...newAttachments]);
  }

  function handleSelectMention(note: { id: string; title: string }) {
    setInput((prev) => (prev.endsWith("@") ? prev.slice(0, -1) : prev));
    setMentions((prev) => {
      if (prev.some((m) => m.path === note.id)) return prev;
      return [...prev, { path: note.id, title: note.title || note.id }];
    });
    setShowMentionPicker(false);
    setTimeout(() => textareaRef.current?.focus(), 0);
  }

  // 首次挂载时若 store 为空（首次启动），注入欢迎消息
  useEffect(() => {
    if (useAgentStore.getState().messages.length === 0) {
      setMessages([makeWelcomeMsg(t)]);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 非项目页导航时：空对话默认不绑定项目（离开项目页后的残留 binding 应清掉）
  useEffect(() => {
    void ensureGlobalAgentDefaultUnbound();
  }, [fullPage, convId]);

  const scrollToLatest = useCallback((behavior: ScrollBehavior = "smooth") => {
    const container = messageScrollRef.current;
    shouldAutoScrollRef.current = true;
    setShowJumpToLatest(false);
    container?.scrollTo({ top: container.scrollHeight, behavior });
  }, []);

  const handleMessageScroll = useCallback(() => {
    const container = messageScrollRef.current;
    if (!container) return;
    const nearBottom = isNearScrollBottom(container);
    shouldAutoScrollRef.current = nearBottom;
    setShowJumpToLatest(!nearBottom);
  }, []);

  const handleMessageWheel = useCallback((event: React.WheelEvent<HTMLDivElement>) => {
    // Disable following before the browser applies an upward wheel gesture. This
    // prevents an incoming stream chunk from winning the same-frame scroll race.
    if (event.deltaY < 0) {
      shouldAutoScrollRef.current = false;
      setShowJumpToLatest(true);
    }
  }, []);

  useEffect(() => {
    if (!shouldAutoScrollRef.current) return;
    const frame = requestAnimationFrame(() => scrollToLatest("auto"));
    return () => cancelAnimationFrame(frame);
  }, [messages, scrollToLatest]);

  useEffect(() => {
    shouldAutoScrollRef.current = true;
    setShowJumpToLatest(false);
    const frame = requestAnimationFrame(() => scrollToLatest("auto"));
    return () => cancelAnimationFrame(frame);
  }, [convId, scrollToLatest]);

  useEffect(() => {
    const handleDraft = (event: Event) => {
      const detail = (event as CustomEvent<{ text?: string }>).detail;
      const text = detail?.text?.trim();
      if (!text) return;
      setInput(text);
      setTimeout(() => textareaRef.current?.focus(), 0);
    };
    window.addEventListener("inknote:agent-draft", handleDraft);
    return () => window.removeEventListener("inknote:agent-draft", handleDraft);
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function loadStatus() {
      try {
        const active = await api.getActiveLlm();
        const online = await api.pingSidecar().catch(() => false);
        let capabilities: LlmCapabilities | null = null;
        if (online) {
          const port = await resolveSidecarPort().catch(() => null);
          if (port) {
            capabilities = await getLlmCapabilities(port, active.provider, active.model).catch(() => null);
          }
        }
        if (!cancelled) {
          setActiveLlm(active);
          setAgentOnline(online);
          setHasCredential(online);
          setLlmCapabilities(capabilities);
          setReasoningEffort(
            capabilities?.efforts.includes(active.reasoning_effort)
              ? active.reasoning_effort
              : "provider_default",
          );
        }
        const config = await api.getConfig().catch(() => null);
        if (config?.notes_dir) {
          await fetchSkills(config.notes_dir).catch(() => undefined);
        }
      } catch {
        if (!cancelled) {
          setAgentOnline(false);
          setHasCredential(false);
          setLlmCapabilities(null);
        }
      }
    }
    void loadStatus();
    const refresh = () => void loadStatus();
    window.addEventListener("focus", refresh);
    window.addEventListener("inknote:llm-config-changed", refresh);
    return () => {
      cancelled = true;
      window.removeEventListener("focus", refresh);
      window.removeEventListener("inknote:llm-config-changed", refresh);
    };
  }, []);

  // 监听 Tauri 原生拖拽事件获取文件路径；DOM drag 事件不含路径，也不可靠
  useEffect(() => {
    let unlisten: (() => void) | undefined;
    getCurrentWindow().onDragDropEvent((event) => {
      const type = event.payload.type;
      if (type === "enter") {
        if (!inputDisabled) setIsDragOver(true);
      } else if (type === "drop") {
        setIsDragOver(false);
        if (!inputDisabled) {
          const paths: string[] = (event.payload as { paths?: string[] }).paths ?? [];
          if (paths.length > 0) {
            setAttachments((prev) => [
              ...prev,
              ...paths.map((p) => ({
                path: p,
                name: p.split("/").pop() ?? p,
                mimeType: guessMime(p),
              })),
            ]);
          }
        }
      } else if (type === "leave") {
        setIsDragOver(false);
      }
    }).then((fn) => { unlisten = fn; }).catch(() => {});
    return () => unlisten?.();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [inputDisabled]);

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
        setAttachments((prev) => [...prev, ...newAttachments]);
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
        setAttachments((prev) => [...prev, { path, name, mimeType: item.type }]);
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
    await saveConv(convId, messages, t("agent.new_conv"));
    const newId = genId();
    setConvId(newId);
    setMessages([makeWelcomeMsg(t)]);
    setInput("");
    setMentions([]);
    setAttachments([]);
    setShowHistory(false);
    await bindNewConversationIfNavigatingProject(newId);
  }

  async function handleSelectHistory(id: string, msgs: Message[]) {
    await saveConv(convId, messages, t("agent.new_conv"));
    setConvId(id);
    setMessages(msgs);
    setShowHistory(false);
    // 恢复该对话自身 binding，不套用当前页面项目
    hydrateScopeForConversation(id);
  }

  function handleDeleteHistory(deletedId: string) {
    if (deletedId === convId) {
      const newId = genId();
      setConvId(newId);
      setMessages([makeWelcomeMsg(t)]);
      void bindNewConversationIfNavigatingProject(newId);
    }
  }

  async function handleSend() {
    const text = input.trim();
    if (!text || loading) return;

    setLoadedSkills([]);
    setLoadedPacks([]);
    const requestConvId = convId;
    stopRequestedRef.current = false;
    setInput("");
    const pendingMentions = mentions;
    const pendingAttachments = attachments;
    setMentions([]);
    setAttachments([]);
    const userMsg: Message = {
      role: "user",
      content: text,
      mentions: pendingMentions.length ? pendingMentions : undefined,
      attachments: pendingAttachments.length ? pendingAttachments : undefined,
    };
    const baseMessages = [...messages, userMsg];
    let streamMessages: Message[] = baseMessages;

    const syncVisibleMessages = () => {
      if (useAgentStore.getState().convId === requestConvId) {
        setMessages(streamMessages);
      }
    };

    const finishRequest = () => {
      setLoading(false);
      if (useAgentStore.getState().convId === requestConvId) {
        syncVisibleMessages();
      }
    };

    const appendRequestError = (msg: string) => {
      streamMessages = [...baseMessages, { role: "assistant", content: `⚠️ ${msg}` }];
      void saveConv(requestConvId, streamMessages, t("agent.new_conv"));
      finishRequest();
    };

    const updateLastAssistant = (updater: (message: Message) => Message) => {
      const last = streamMessages[streamMessages.length - 1];
      if (last?.role !== "assistant") return;
      streamMessages = [...streamMessages.slice(0, -1), updater(last)];
      syncVisibleMessages();
    };

    const markRequestStopped = () => {
      updateLastAssistant((last) => ({
        ...last,
        content: `${last.content ?? ""}${last.content ? "\n\n" : ""}_已停止执行。_`,
        streaming: false,
      }));
    };

    setMessages(baseMessages);
    setLoading(true);

    let port: number;
    try {
      port = await resolveSidecarPort();
    } catch (e) {
      appendRequestError(
        e instanceof SidecarNotReadyError && e.reason === "no_port"
          ? t("agent.err_no_port")
          : t("agent.err_not_started"),
      );
      return;
    }
    sidecarPortRef.current = port;
    const runId = crypto.randomUUID();
    const controller = new AbortController();
    activeRunRef.current = { runId, port, controller };

    const firstUserMessage = !messages.some((m) => m.role === "user");
    if (firstUserMessage) {
      await saveConv(requestConvId, baseMessages, t("agent.new_conv"));
    }

    const history = toSidecarChatHistory(baseMessages);

    streamMessages = [
      ...baseMessages,
      { role: "assistant", content: "", thought: "", toolCalls: [], streaming: true },
    ];
    syncVisibleMessages();

    let response: Response;
    try {
      response = await postSidecar(port, "/chat", {
      messages: history,
      session_id: requestConvId,
      run_id: runId,
        inference: {
          reasoning_effort: reasoningEffort,
          max_output_tokens: activeLlm?.max_output_tokens ?? null,
          temperature: activeLlm?.temperature ?? null,
        },
        plugin_prompts: getEnabledPluginAgentPrompts(),
        enabled_skills: getEnabledSkillIds(),
        project_id: projectScope?.projectId ?? null,
        chapter_id: projectScope?.chapterId ?? null,
        context_scope: projectScope
          ? {
              project_title: projectScope.projectTitle,
              workspace_path: projectScope.workspacePath ?? undefined,
              workspace_type: projectScope.workspaceType ?? undefined,
              chapter_title: projectScope.chapterTitle ?? undefined,
              material_ids: projectScope.materialIds,
              material_title: projectScope.materialTitle ?? undefined,
              context_ids: projectScope.contextIds,
              task_ids: projectScope.taskIds,
              task_title: projectScope.taskTitle ?? undefined,
            }
          : {},
      }, { signal: controller.signal });
    } catch (e) {
      if (!stopRequestedRef.current) {
        appendRequestError(t("agent.err_connect", { error: String(e) }));
      } else {
        markRequestStopped();
        void saveConv(requestConvId, streamMessages, t("agent.new_conv"));
        setLoading(false);
      }
      if (activeRunRef.current?.runId === runId) activeRunRef.current = null;
      return;
    }

    // 工具调用索引跟踪：保持在 setMessages updater 外部，确保同步读写
    const runningTools = new Map<string, number>();
    let nextToolIdx = 0;

    try {
      for await (const evt of parseSse(response)) {
        if (evt.type === "inference_config") {
          updateLastAssistant((last) => ({
            ...last,
            inference: evt as unknown as InferenceConfigEvent,
          }));
        } else if (evt.type === "token") {
          updateLastAssistant((last) => {
            return { ...last, content: (last.content ?? "") + (evt.content as string) };
          });
        } else if (evt.type === "thought") {
          updateLastAssistant((last) => {
            return { ...last, thought: (last.thought ?? "") + String(evt.content ?? "") };
          });
        } else if (evt.type === "reflection") {
          const kind = String(evt.kind ?? "invariant");
          const text = String(evt.content ?? "");
          const labeled =
            kind === "task_review" && !text.includes("任务复盘")
              ? `任务复盘：${text}`
              : text;
          updateLastAssistant((last) => {
            const prev = last.reflection?.trim() ? `${last.reflection}\n` : "";
            return { ...last, reflection: prev + labeled };
          });
        } else if (String(evt.type).startsWith("deep_analysis_")) {
          updateLastAssistant((last) => ({
            ...last,
            deepAnalysis: applyDeepAnalysisEvent(last.deepAnalysis ?? [], evt),
          }));
        } else if (evt.type === "world_grounding") {
          const facts = Array.isArray(evt.facts)
            ? (evt.facts as Array<{ summary?: unknown; url?: unknown; topic_id?: unknown }>).map((fact) => ({
                summary: String(fact.summary ?? ""),
                url: String(fact.url ?? ""),
                topic_id: String(fact.topic_id ?? ""),
              }))
            : [];
          updateLastAssistant((last) => ({
            ...last,
            worldGrounding: {
              offered: Boolean(evt.offered),
              silent: Boolean(evt.silent),
              facts,
            },
          }));
        } else if (evt.type === "tool_start") {
          // 先在外部同步记录索引，再进 updater
          const toolIdx = nextToolIdx++;
          runningTools.set(evt.name as string, toolIdx);
          const toolInput = (evt.input as Record<string, unknown>) ?? {};
          const toolName = evt.name as string;
          updateLastAssistant((last) => {
            const toolCalls = [...(last.toolCalls ?? [])];
            toolCalls.push({ name: toolName, input: toolInput, status: "running" });
            return { ...last, toolCalls };
          });
        } else if (evt.type === "tool_end") {
          // 先在外部同步读取/删除，再把捕获的 idx 传入 updater
          const mappedIdx = runningTools.get(evt.name as string);
          runningTools.delete(evt.name as string);
          const toolOutput = evt.output as string | undefined;
          const toolName = evt.name as string;
          updateLastAssistant((last) => {
            const toolCalls = [...(last.toolCalls ?? [])];
            const idx =
              mappedIdx !== undefined
                ? mappedIdx
                : toolCalls.reduce(
                    (found, t, i) =>
                      t?.name === toolName && t?.status === "running" ? i : found,
                    -1,
                  );
            if (idx >= 0 && idx < toolCalls.length) {
              toolCalls[idx] = { ...toolCalls[idx], output: toolOutput, status: "done" };
            }
            return { ...last, toolCalls };
          });
          if (PLAN_MUTATING_TOOLS.has(toolName) && toolOutput) {
            try {
              const planId = (JSON.parse(toolOutput) as { plan_id?: unknown }).plan_id;
              if (typeof planId === "string") {
                window.dispatchEvent(new CustomEvent("inknote:plan-updated", { detail: { planId } }));
              }
            } catch {
              // 工具输出非 JSON 或不含 plan_id，忽略
            }
          }
        } else if (evt.type === "auth_required") {
          setAuthRequest({
            requestId: evt.request_id as string,
            name: evt.name as string,
            detail: evt.detail as string,
          });
        } else if (evt.type === "skills_preloaded") {
          const skills = (evt.skills as { id: string; name: string }[]) ?? [];
          setLoadedSkills(skills);
        } else if (evt.type === "skill_loaded") {
          const skillId = evt.skill_id as string;
          const skillName = evt.skill_name as string;
          setLoadedSkills((prev) => {
            if (prev.some((s) => s.id === skillId)) return prev;
            return [...prev, { id: skillId, name: skillName }];
          });
        } else if (evt.type === "tool_packs_loaded") {
          const packs = (evt.packs as { id: string; name: string }[]) ?? [];
          setLoadedPacks((prev) => {
            const map = new Map(prev.map((p) => [p.id, p]));
            for (const p of packs) map.set(p.id, p);
            return [...map.values()];
          });
        } else if (evt.type === "history_compressed") {
          await markConvCompressed(requestConvId);
        } else if (evt.type === "done") {
          updateLastAssistant((last) => {
            return { ...last, streaming: false };
          });
          await saveConv(requestConvId, streamMessages, t("agent.new_conv"));
          finishRequest();
          window.dispatchEvent(new CustomEvent("inknote:notes-changed"));
        } else if (evt.type === "error") {
          appendRequestError((evt.message as string) ?? t("errors.unknown"));
        }
      }
    } catch (e) {
      if (!stopRequestedRef.current) {
        appendRequestError(t("agent.err_chat_failed", { error: String(e) }));
      }
    } finally {
      const last = streamMessages[streamMessages.length - 1];
      if (last?.role === "assistant" && last.streaming) {
        updateLastAssistant((message) => stopRequestedRef.current
          ? {
              ...message,
              content: `${message.content ?? ""}${message.content ? "\n\n" : ""}_已停止执行。_`,
              streaming: false,
            }
          : { ...message, streaming: false });
        void saveConv(requestConvId, streamMessages, t("agent.new_conv"));
      }
      setLoading(false);
      if (activeRunRef.current?.runId === runId) activeRunRef.current = null;
    }
  }

  function handleStop() {
    const activeRun = activeRunRef.current;
    if (!activeRun) return;
    stopRequestedRef.current = true;
    // Abort the browser stream immediately, while the explicit request stops
    // the sidecar task (which may be blocked in an LLM or tool await).
    void postSidecar(activeRun.port, `/runs/${encodeURIComponent(activeRun.runId)}/cancel`, {}).catch(() => undefined);
    activeRun.controller.abort();
    setLoading(false);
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
    setInput(val);
    if (val.endsWith("@")) {
      setShowMentionPicker(true);
    } else if (!val.includes("@")) {
      setShowMentionPicker(false);
    }
    const el = e.target;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 120) + "px";
  }

  // ── fullPage 模式（Agent 导航页）────────────────────────────────
  if (fullPage) {
    const isEmpty = messages.every((m) => m.role === "assistant");
    return (
      <>
        {authRequest && sidecarPortRef.current && (
          <AuthDialog
            auth={authRequest}
            port={sidecarPortRef.current}
            onDone={() => setAuthRequest(null)}
          />
        )}
        <div className="h-full flex flex-col bg-background overflow-hidden">
          {isEmpty ? (
            /* ── 空状态：居中欢迎 UI ── */
            <div className="flex-1 flex flex-col items-center justify-center px-8 gap-8 pb-6 relative">
              {/* 右上角操作按钮 */}
              <div className="absolute top-3 right-3 z-10 flex items-center gap-0.5">
                <button
                  onClick={() => setShowHistory((v) => !v)}
                  className={`p-2 rounded-lg transition-colors ${showHistory ? "bg-primary/10 text-primary" : "text-on-surface-variant/40 hover:bg-surface-container hover:text-on-surface"}`}
                  title={t("agent.history")}
                >
                  <Clock size={14} />
                </button>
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
                <div className="w-14 h-14 rounded-lg bg-primary/10 flex items-center justify-center mx-auto">
                  <Bot size={26} className="text-primary" />
                </div>
                <h1 className="text-[26px] font-bold text-on-surface tracking-tight">
                  {t("agent.greeting")}
                </h1>
                <p className="text-sm text-on-surface-variant/60 max-w-xs mx-auto leading-relaxed">
                  {t("agent.greeting_sub")}
                </p>
                {activeLlm && (
                  <div className="flex items-center justify-center gap-1.5 text-xs text-on-surface-variant/35">
                    <span className={`w-1.5 h-1.5 rounded-full flex-shrink-0 ${agentOnline && hasCredential ? "bg-primary" : "bg-on-surface-variant/25"}`} />
                    {activeLlm.provider} · {activeLlm.model}
                  </div>
                )}
              </div>

              {/* 居中输入框 */}
              <div className="w-full max-w-2xl relative" {...dragHandlers}>
                <ProjectAgentPicker />
                <ProjectCapabilityHint model={activeLlm?.model} />
                {showMentionPicker && (
                  <NoteMentionPicker
                    notes={notes}
                    onSelect={handleSelectMention}
                    onClose={() => setShowMentionPicker(false)}
                  />
                )}
                <div className={`rounded-xl border bg-surface-container-lowest focus-within:border-primary/40 transition-colors duration-200 shadow-[0_12px_36px_rgba(26,28,27,0.045)] ${isDragOver ? "border-primary/60 ring-2 ring-primary/20 border-dashed" : "border-outline-variant/25"}`}
                  onPaste={(e) => void handlePaste(e)}>
                  <textarea
                    ref={textareaRef}
                    className="w-full bg-transparent px-5 pt-4 pb-4 text-sm text-on-surface placeholder:text-on-surface-variant/35 focus:outline-none resize-none leading-relaxed min-h-[96px]"
                    placeholder={t("agent.placeholder_main")}
                    rows={3}
                    value={input}
                    onChange={handleInput}
                    onKeyDown={handleKeyDown}
                    disabled={inputDisabled}
                  />
                  {(mentions.length > 0 || attachments.length > 0) && (
                    <div className="px-5 pb-1 flex flex-wrap gap-1.5">
                      {mentions.map((m, i) => (
                        <button key={`m${i}`} onClick={() => setMentions((p) => p.filter((_, j) => j !== i))} disabled={inputDisabled}
                          className="flex items-center gap-1 px-2 py-0.5 rounded-full bg-primary/15 text-primary text-xs hover:bg-primary/25 transition-colors disabled:opacity-50">
                          <FileText size={11} /><span className="max-w-[140px] truncate">{m.title}</span><X size={10} />
                        </button>
                      ))}
                      {attachments.map((a, i) => (
                        <AttachmentChip
                          key={`a${i}`}
                          attachment={a}
                          removable
                          disabled={inputDisabled}
                          onRemove={() => setAttachments((p) => p.filter((_, j) => j !== i))}
                        />
                      ))}
                    </div>
                  )}
                  <div className="px-4 pb-3 flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <div className="flex items-center gap-0.5">
                        <button type="button" onClick={() => setShowMentionPicker(true)} disabled={inputDisabled}
                          className="p-1.5 rounded-md text-on-surface-variant/50 hover:bg-surface-container hover:text-primary disabled:opacity-30 transition-colors"
                          title="@ 引用笔记">
                          <AtSign size={14} />
                        </button>
                        <button type="button" onClick={() => void handlePickAttachments()} disabled={inputDisabled}
                          className="p-1.5 rounded-md text-on-surface-variant/50 hover:bg-surface-container hover:text-primary disabled:opacity-30 transition-colors"
                          title={t("agent.attach")}>
                          <Paperclip size={14} />
                        </button>
                        <ReasoningSelector
                          capabilities={llmCapabilities}
                          value={reasoningEffort}
                          onChange={setReasoningEffort}
                          disabled={inputDisabled}
                        />
                      </div>
                      <span className="text-xs text-on-surface-variant/30">
                        {!agentOnline || !hasCredential ? (
                          <>{t("agent.config_first_prefix")}{" "}
                            <button onClick={() => setView("settings")} className="text-primary hover:underline">{t("agent.config_llm")}</button>
                            {" "}{t("agent.config_first_suffix")}</>
                        ) : t("agent.hint_enter")}
                      </span>
                    </div>
                    {loading ? (
                      <button onClick={handleStop} title="停止生成" aria-label="停止生成"
                        className="group flex h-9 w-9 items-center justify-center rounded-full border border-outline-variant/25 bg-surface-container-low text-error shadow-[0_1px_2px_rgba(26,28,27,0.06)] transition-all hover:border-error/35 hover:bg-error/10 hover:shadow-[0_3px_10px_rgba(186,26,26,0.12)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-error/30 flex-shrink-0">
                        <Square size={10} fill="currentColor" strokeWidth={0} className="transition-transform group-hover:scale-110" />
                      </button>
                    ) : (
                      <button onClick={() => void handleSend()}
                        disabled={!input.trim() || !agentOnline || !hasCredential}
                        className="p-2 bg-primary rounded-lg text-on-primary hover:opacity-90 disabled:opacity-30 disabled:cursor-not-allowed transition-colors flex-shrink-0">
                        <ArrowUp size={15} />
                      </button>
                    )}
                  </div>
                </div>
              </div>

              {/* 快速建议 */}
              <div className="flex flex-wrap gap-2 justify-center max-w-2xl">
                {PAGE_SUGGESTION_KEYS.map(({ Icon, key }) => (
                  <button
                    key={key}
                    onClick={() => {
                      setInput(t(key));
                      setTimeout(() => textareaRef.current?.focus(), 0);
                    }}
                    className="flex items-center gap-2 px-4 py-2 rounded-lg border border-outline-variant/20 bg-surface-container-lowest text-sm text-on-surface-variant/60 hover:bg-surface-container hover:text-on-surface hover:border-outline-variant/40 transition-colors"
                  >
                    <Icon size={13} />
                    {t(key)}
                  </button>
                ))}
              </div>

              {/* 历史对话覆盖层（相对于本容器，有 relative） */}
              {showHistory && (
                <HistoryPanel
                  currentId={convId}
                  onSelect={handleSelectHistory}
                  onDelete={handleDeleteHistory}
                  onClose={() => setShowHistory(false)}
                />
              )}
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
                  {activeLlm && (
                    <span className="text-[10px] text-on-surface-variant/40 ml-0.5">
                      {activeLlm.provider} · {activeLlm.model}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-0.5">
                  <button
                    onClick={() => setShowHistory((v) => !v)}
                    className={`p-2 rounded-lg transition-colors ${showHistory ? "bg-primary/10 text-primary" : "text-on-surface-variant/40 hover:bg-surface-container hover:text-on-surface"}`}
                    title={t("agent.history")}
                  >
                    <Clock size={14} />
                  </button>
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
                  className="absolute inset-0 overflow-y-auto py-8"
                >
                  <div className="max-w-[820px] mx-auto px-6 space-y-4">
                    <AutonomyChatNotices />
                    {messages.map((msg, i) => (
                      <MessageBubble key={i} msg={msg} />
                    ))}
                  </div>
                </div>
                {showJumpToLatest && !showHistory && (
                  <button
                    type="button"
                    onClick={() => scrollToLatest()}
                    className="absolute bottom-4 left-1/2 z-10 -translate-x-1/2 flex items-center gap-1.5 rounded-full border border-outline-variant/25 bg-surface px-3 py-1.5 text-2xs font-medium text-on-surface-variant shadow-md hover:bg-surface-container"
                  >
                    <ArrowDown size={13} />
                    {t("agent.jump_to_latest")}
                  </button>
                )}
                {showHistory && (
                  <HistoryPanel
                    currentId={convId}
                    onSelect={handleSelectHistory}
                    onDelete={handleDeleteHistory}
                    onClose={() => setShowHistory(false)}
                  />
                )}
              </div>

              {/* 底部输入区 */}
              <div className="px-6 py-4 border-t border-outline-variant/15 bg-background flex-shrink-0">
                <div className="max-w-[820px] mx-auto relative" {...dragHandlers}>
                  <ProjectAgentPicker />
                  <ProjectCapabilityHint model={activeLlm?.model} />
                  {projectScope && (
                    <div className="mb-2 flex flex-wrap items-center gap-1.5">
                      <span className="max-w-full truncate rounded-full border border-primary/15 bg-primary/5 px-2.5 py-1 text-2xs font-medium text-primary">
                        {projectScope.projectTitle}
                      </span>
                      {projectScope.workspaceType && (
                        <span className="rounded-full bg-blue-500/10 border border-blue-500/30 px-2 py-0.5 text-2xs font-mono uppercase text-blue-600 dark:text-blue-400 font-semibold">
                          {projectScope.workspaceType}
                        </span>
                      )}
                      {projectScope.workspacePath && (
                        <span className="max-w-[240px] truncate text-2xs font-mono text-on-surface-variant/50">
                          {projectScope.workspacePath}
                        </span>
                      )}
                    </div>
                  )}
                  {loadedSkills.length > 0 && (
                    <div className="mb-2 flex flex-wrap gap-1.5 items-center">
                      <span className="text-2xs text-on-surface-variant/40">已加载技能</span>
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
                      <span className="text-2xs text-on-surface-variant/40">已加载工具包</span>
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
                    <NoteMentionPicker
                      notes={notes}
                      onSelect={handleSelectMention}
                      onClose={() => setShowMentionPicker(false)}
                    />
                  )}
                  <div className={`rounded-lg bg-surface-container-lowest shadow-[0_8px_24px_rgba(26,28,27,0.035)] focus-within:border-primary/50 transition-colors border ${isDragOver ? "border-primary/60 ring-2 ring-primary/20 border-dashed" : "border-outline-variant/30"}`}
                    onPaste={(e) => void handlePaste(e)}>
                    <textarea
                      ref={textareaRef}
                      className="w-full bg-transparent p-3 pr-12 text-sm text-on-surface placeholder:text-on-surface-variant/40 focus:outline-none resize-none leading-relaxed"
                      placeholder={t("agent.placeholder_agent")}
                      rows={1}
                      value={input}
                      onChange={handleInput}
                      onKeyDown={handleKeyDown}
                      disabled={inputDisabled}
                    />
                    {(mentions.length > 0 || attachments.length > 0) && (
                      <div className="px-3 pb-1 flex flex-wrap gap-1.5">
                        {mentions.map((m, i) => (
                          <button key={`m${i}`} onClick={() => setMentions((p) => p.filter((_, j) => j !== i))} disabled={inputDisabled}
                            className="flex items-center gap-1 px-2 py-0.5 rounded-full bg-primary/15 text-primary text-xs hover:bg-primary/25 transition-colors disabled:opacity-50">
                            <FileText size={11} /><span className="max-w-[140px] truncate">{m.title}</span><X size={10} />
                          </button>
                        ))}
                        {attachments.map((a, i) => (
                          <AttachmentChip
                            key={`a${i}`}
                            attachment={a}
                            removable
                            disabled={inputDisabled}
                            onRemove={() => setAttachments((p) => p.filter((_, j) => j !== i))}
                          />
                        ))}
                      </div>
                    )}
                    <div className="px-3 pb-2 flex items-center justify-between gap-2">
                      <div className="flex items-center gap-0.5">
                        <button type="button" onClick={() => setShowMentionPicker(true)} disabled={inputDisabled}
                          className="p-1.5 rounded-md text-on-surface-variant/50 hover:bg-surface-container hover:text-primary disabled:opacity-30 transition-colors"
                          title="@ 引用笔记">
                          <AtSign size={14} />
                        </button>
                        <button type="button" onClick={() => void handlePickAttachments()} disabled={inputDisabled}
                          className="p-1.5 rounded-md text-on-surface-variant/50 hover:bg-surface-container hover:text-primary disabled:opacity-30 transition-colors"
                          title={t("agent.attach")}>
                          <Paperclip size={14} />
                        </button>
                        <ReasoningSelector
                          capabilities={llmCapabilities}
                          value={reasoningEffort}
                          onChange={setReasoningEffort}
                          disabled={inputDisabled}
                        />
                      </div>
                      {loading ? (
                        <button onClick={handleStop} title="停止生成" aria-label="停止生成"
                          className="group flex h-8 w-8 items-center justify-center rounded-full border border-outline-variant/25 bg-surface-container-low text-error shadow-[0_1px_2px_rgba(26,28,27,0.06)] transition-all hover:border-error/35 hover:bg-error/10 hover:shadow-[0_3px_10px_rgba(186,26,26,0.12)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-error/30 flex-shrink-0">
                          <Square size={9} fill="currentColor" strokeWidth={0} className="transition-transform group-hover:scale-110" />
                        </button>
                      ) : (
                        <button
                          onClick={() => void handleSend()}
                          disabled={!input.trim() || !agentOnline || !hasCredential}
                          className="p-1.5 bg-primary rounded-lg text-on-primary hover:opacity-90 disabled:opacity-30 disabled:cursor-not-allowed transition-all flex-shrink-0"
                        >
                          <ArrowUp size={14} />
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="mt-1.5 px-1 flex items-center justify-between gap-2 text-2xs">
                    <span className="text-on-surface-variant/30">
                      {agentOnline && hasCredential
                        ? t("agent.hint_sidecar")
                        : !hasCredential && activeLlm
                          ? t("agent.api_key_missing", { provider: activeLlm.provider })
                          : t("agent.save_provider_first")}
                    </span>
                    {(!agentOnline || !hasCredential) && (
                      <button onClick={() => setView("settings")} className="text-primary hover:underline">
                        {t("agent.go_settings")}
                      </button>
                    )}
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
    {authRequest && sidecarPortRef.current && (
      <AuthDialog
        auth={authRequest}
        port={sidecarPortRef.current}
        onDone={() => setAuthRequest(null)}
      />
    )}
    <aside
      style={fullPage ? undefined : { width }}
      className={fullPage ? "flex-1 flex flex-col bg-background overflow-hidden" : "relative flex-shrink-0 flex flex-col bg-background border-l border-outline-variant/30 h-full"}
    >
      {!fullPage && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="调整面板宽度"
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
          {agentPanelMode === "chat" && (
            <>
              <button
                onClick={() => setShowHistory((v) => !v)}
                className={`p-2 rounded-lg transition-colors ${
                  showHistory
                    ? "bg-primary/10 text-primary"
                    : "hover:bg-surface-container text-on-surface-variant/40 hover:text-primary"
                }`}
                title={t("agent.history")}
              >
                <Clock size={14} />
              </button>
              <button
                onClick={handleNewConversation}
                className="p-2 rounded-lg hover:bg-surface-container text-on-surface-variant/40 hover:text-primary transition-colors"
                title={t("agent.new_chat")}
              >
                <SquarePen size={14} />
              </button>
            </>
          )}
          <button
            onClick={() => setView("settings")}
            className="p-2 rounded-lg hover:bg-surface-container text-on-surface-variant/40 hover:text-primary transition-colors"
            title={t("agent.config_llm")}
          >
            <Settings2 size={14} />
          </button>
          {!fullPage && (
            <button
              onClick={toggleAgentPanel}
              className="p-2 rounded-lg hover:bg-surface-container text-on-surface-variant/50 hover:text-on-surface transition-colors"
            >
              <X size={16} />
            </button>
          )}
        </div>
      </div>

      {!fullPage && (
        <div className="flex h-9 flex-shrink-0 items-center gap-1 border-b border-outline-variant/20 bg-surface px-3">
          <button
            type="button"
            onClick={() => setAgentPanelMode("chat")}
            className={`flex-1 rounded-md px-2 py-1 text-2xs font-medium transition-colors ${agentPanelMode === "chat" ? "bg-primary/10 text-primary" : "text-on-surface-variant/55 hover:bg-surface-container"}`}
          >
            {t("autonomy.chat_tab")}
          </button>
          <button
            type="button"
            onClick={() => { setShowHistory(false); setAgentPanelMode("autonomy"); }}
            className={`flex-1 rounded-md px-2 py-1 text-2xs font-medium transition-colors ${agentPanelMode === "autonomy" ? "bg-primary/10 text-primary" : "text-on-surface-variant/55 hover:bg-surface-container"}`}
          >
            {t("autonomy.autonomy_tab")}
          </button>
        </div>
      )}

      {projectScope && (fullPage || agentPanelMode === "chat") && (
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

      {/* 对话或自主控制中心 */}
      <div className="flex-1 relative overflow-hidden bg-background bg-cyber-grid">
        {agentPanelMode === "autonomy" && !fullPage ? (
          <AutonomyDashboard />
        ) : (
          <>
            <div
              ref={messageScrollRef}
              onScroll={handleMessageScroll}
              onWheel={handleMessageWheel}
              className="absolute inset-0 overflow-y-auto p-4 space-y-3.5 cyber-scrollbar"
            >
              <AutonomyChatNotices />
              {messages.map((msg, i) => (
                <MessageBubble key={i} msg={msg} />
              ))}
            </div>

            {showJumpToLatest && !showHistory && (
              <button
                type="button"
                onClick={() => scrollToLatest()}
                className="absolute bottom-3 left-1/2 z-10 -translate-x-1/2 flex items-center gap-1.5 rounded-full border border-outline-variant/25 bg-surface px-3 py-1.5 text-2xs font-medium text-on-surface-variant shadow-md hover:bg-surface-container"
              >
                <ArrowDown size={13} />
                {t("agent.jump_to_latest")}
              </button>
            )}

            {showHistory && (
              <HistoryPanel
                currentId={convId}
                onSelect={handleSelectHistory}
                onDelete={handleDeleteHistory}
                onClose={() => setShowHistory(false)}
              />
            )}
          </>
        )}
      </div>

      {/* Input */}
      {(agentPanelMode === "chat" || fullPage) && <div className="p-4 bg-surface border-t border-outline-variant/20 flex-shrink-0">
        <div className="relative" {...dragHandlers}>
          <ProjectAgentPicker />
          <ProjectCapabilityHint model={activeLlm?.model} />
          {loadedSkills.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-1.5 items-center">
              <span className="text-2xs font-mono text-on-surface-variant/40">已加载技能</span>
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
              <span className="text-2xs font-mono text-on-surface-variant/40">已加载工具包</span>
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
            <NoteMentionPicker
              notes={notes}
              onSelect={handleSelectMention}
              onClose={() => setShowMentionPicker(false)}
            />
          )}
          <div className={`rounded-xl shadow-sm bg-surface-container-lowest focus-within:border-primary/50 focus-within:ring-1 focus-within:ring-primary/50 transition-all border ${isDragOver ? "border-primary/60 ring-2 ring-primary/20 border-dashed" : "border-outline-variant/30"}`}
            onPaste={(e) => void handlePaste(e)}>
            <textarea
              ref={textareaRef}
              className="w-full bg-transparent p-3 text-sm text-on-surface placeholder:text-on-surface-variant/40 focus:outline-none resize-none leading-relaxed"
              placeholder="向 Agent 提问或注入突变刺激... (Enter 发送)"
              rows={1}
              value={input}
              onChange={handleInput}
              onKeyDown={handleKeyDown}
              disabled={inputDisabled}
            />
            {(mentions.length > 0 || attachments.length > 0) && (
              <div className="px-2 pb-1 flex flex-wrap gap-1.5">
                {mentions.map((m, i) => (
                  <button key={`m${i}`} onClick={() => setMentions((p) => p.filter((_, j) => j !== i))} disabled={inputDisabled}
                    className="flex items-center gap-1 px-2 py-0.5 rounded-full bg-primary/15 text-primary text-xs hover:bg-primary/25 transition-colors disabled:opacity-50 font-mono">
                    <FileText size={11} /><span className="max-w-[120px] truncate">{m.title}</span><X size={10} />
                  </button>
                ))}
                {attachments.map((a, i) => (
                  <AttachmentChip
                    key={`a${i}`}
                    attachment={a}
                    removable
                    disabled={inputDisabled}
                    maxNameWidth="120px"
                    onRemove={() => setAttachments((p) => p.filter((_, j) => j !== i))}
                  />
                ))}
              </div>
            )}
            <div className="px-2 pb-2 flex items-center justify-between gap-2">
              <div className="flex items-center gap-0.5">
                <button type="button" onClick={() => setShowMentionPicker(true)} disabled={inputDisabled}
                  className="p-1.5 rounded-md text-on-surface-variant/50 hover:bg-surface-container hover:text-primary disabled:opacity-30 transition-colors"
                  title="@ 引用笔记">
                  <AtSign size={14} />
                </button>
                <button type="button" onClick={() => void handlePickAttachments()} disabled={inputDisabled}
                  className="p-1.5 rounded-md text-on-surface-variant/50 hover:bg-surface-container hover:text-primary disabled:opacity-30 transition-colors"
                  title={t("agent.attach")}>
                  <Paperclip size={14} />
                </button>
                <ReasoningSelector
                  capabilities={llmCapabilities}
                  value={reasoningEffort}
                  onChange={setReasoningEffort}
                  disabled={inputDisabled}
                />
              </div>
              <button
                onClick={() => void handleSend()}
                disabled={!input.trim() || loading || !agentOnline || !hasCredential}
                className="px-3 py-1.5 bg-primary text-on-primary rounded font-mono text-xs font-bold flex items-center gap-1.5 hover:opacity-90 disabled:opacity-30 disabled:cursor-not-allowed transition-all flex-shrink-0 glow-green-sm"
              >
                {loading ? (
                  <Loader2 size={13} className="animate-spin" />
                ) : (
                  <>
                    <span className="text-[11px] tracking-wider">EXECUTE</span>
                    <ArrowUp size={13} />
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
        <div className="mt-2 px-1 flex items-center justify-between gap-2 text-2xs font-mono">
          <span className="text-on-surface-variant/40">
            {agentOnline && hasCredential
              ? "Shift+Enter 换行 · Enter 发送 · Sidecar Local Runtime"
              : !hasCredential && activeLlm
                ? t("agent.api_key_missing", { provider: activeLlm.provider })
                : t("agent.save_provider_first")}
          </span>
          {(!agentOnline || !hasCredential) && (
            <button onClick={() => setView("settings")} className="text-primary hover:underline font-sans">
              {t("agent.go_settings")}
            </button>
          )}
        </div>
      </div>}
    </aside>
    </>
  );
}
