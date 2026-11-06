import { Bot, ChevronDown, ChevronLeft, Compass, FolderKanban, Maximize2, MessageCircle, Minimize2, Minus, Pause, Pencil, Pin, Play, Plus, Send, Target, Trash2, Wrench, X } from "lucide-react";
import { memo, useEffect, useMemo, useRef, useState, type CSSProperties, type MouseEvent, type PointerEvent as ReactPointerEvent } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { activeConvs, bindConversationProject, deleteConv, getConvIndexSync, refreshConvIndex, unbindConversationProject, updateConvTitle } from "../agent/convStorage";
import type { ConvMeta } from "../agent/types";
import { api } from "../../lib/tauri";
import type { ActiveLlm, ConversationLlmOverride, ReasoningEffort } from "../../lib/tauri";
import { getLlmCapabilities, resolveSidecarPort, type LlmCapabilities } from "../../lib/sidecar";
import type { ProjectSummary } from "../../types";
import { ConfirmDialog } from "../ConfirmDialog";
import { TextInputDialog } from "../TextInputDialog";
import { AuthAttentionQueue, type AuthAttentionItem } from "../agent/AuthAttentionQueue";
import { ConversationLlmSelector } from "../agent/ConversationLlmSelector";
import { ConversationApprovalSelector } from "../agent/ConversationApprovalSelector";
import { ReasoningSelector } from "../agent/ReasoningSelector";
import { CompanionRunTrace, unresolvedAuthEvents, useCompanionRunTrace } from "./CompanionRunTrace";
import CompanionVoiceHistory from "./CompanionVoiceHistory";
import { narrationCues } from "./companionNarration";
import { narrateRun } from "../../lib/voice/controller";
import {
  COMPANION_HOME_ID, controlCompanionTask, createCompanionBConversation,
  ensureCompanionBHome, getCompanionDesire, mutateCompanionGoal, isBConversation, listCompanionAReplies, listCompanionMessages,
  listCompanionTasks, mergeCompanionMessages, submitCompanionUserMessage,
  type CompanionDesire, type CompanionMessage, type CompanionRunEvent, type CompanionTask,
} from "./companionMessagesClient";
import "./companionWorkspace.css";
import { describeDesireState } from "./companionStatusText";
import { CompanionGoalPanel } from "./CompanionGoalPanel";
import { companionReportText } from "./companionReport";
import { generateCompanionTitles, invalidateCompanionTitle } from "./companionTitles";
import {
  COMPANION_PANES_KEY, clampSidebarWidth, parsePaneWidths, savePaneWidths,
  type CompanionPaneWidths,
} from "./companionLayout";
import {
  COMPANION_FLOAT_KEY, FLOAT_THUMBNAIL_SCALE, clampFloatState, moveFloat, parseFloatState,
  resizeFloat, saveFloatState, type CompanionFloatState,
} from "./companionFloat";

const PAGE_SIZE = 500;
const POLL_MS = 1500;
/** 左栏（会话列表）是唯一还留在 flex 里的可折叠栏；A 执行台已经浮层化（REQ-143）。 */
type CompanionPaneKey = "sidebar";
/** 折叠后在边界滑出、鼠标移走再收起的延时（REQ-140）。 */
const PEEK_HIDE_DELAY_MS = 2000;
/**
 * 刚点过隐藏按钮后短暂忽略边界热区。
 * 右栏的隐藏按钮本来就贴着窗口右边缘，不设冷却会立刻被鼠标位置重新滑出，
 * 用户看到的就是「点了没反应」。
 */
const EDGE_REVEAL_COOLDOWN_MS = 300;
/**
 * 单栏一次渲染的时间线条目上限。
 *
 * 一轮 B 会话会同时出现消息、A 的抄送与执行轨迹，长历史很容易到几百条；
 * 全量挂载会让滚动帧率掉到个位数。默认只看最近一段，更早的内容随时可以展开。
 */
const TIMELINE_WINDOW = 80;
/** 空事件列表的稳定引用：每次渲染现造 `[]` 会让 memo 化的执行轨迹失去命中。 */
const NO_RUN_EVENTS: CompanionRunEvent[] = [];
const TASK_STATUS: Record<string, string> = {
  queued: "等待 A 执行", running: "A 正在执行", waiting_for_b: "等待 B 决策",
  waiting_for_user: "等待你的指示", pausing: "停止中 · 当前轮次结束后生效",
  paused: "已停止", completed: "已完成", blocked: "已阻塞",
  interrupted: "执行中断 · 请核对后继续", awaiting_auth: "等待授权",
};
const A_MESSAGE_KIND: Record<string, string> = {
  progress: "阶段进展", question: "需要 B 答复", result: "执行结果", blocked: "执行受阻",
};

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function isMissingHostCommand(error: unknown): boolean {
  return /Command (ensure_companion_b_home|get_companion_desire) not found/i.test(errorText(error));
}

const OUTDATED_HOST_MESSAGE = "当前桌面宿主尚未包含 B 自主状态功能。请完全退出并重新启动最新构建的 Trilobite；只刷新界面无法更新宿主。";

/**
 * 折叠一栏时用的样式（REQ-140）。
 *
 * 不能用 `display: none`：被折叠的栏会退出 grid 轨道，后面的列整体左移，
 * 只折叠左栏时聊天区就会被挤进 0 宽的第一列，看起来像右栏也一起坏了。
 * 保留轨道、只裁掉内容，列宽由 CSS 变量归零。
 */
const COLLAPSED_PANE_STYLE: CSSProperties = {
  overflow: "hidden",
  visibility: "hidden",
  pointerEvents: "none",
};

/** 三栏宽度只从 localStorage 读一次；解析与兜底交给 companionLayout 的纯函数（REQ-139）。 */
function readStoredPaneWidths(): CompanionPaneWidths {
  try {
    return parsePaneWidths(localStorage.getItem(COMPANION_PANES_KEY));
  } catch {
    return parsePaneWidths(null);
  }
}


/** A 执行台的浮层几何同样只读一次，解析与兜底交给 companionFloat 的纯函数（REQ-143）。 */
function readStoredFloatState(): CompanionFloatState {
  try {
    return parseFloatState(localStorage.getItem(COMPANION_FLOAT_KEY));
  } catch {
    return parseFloatState(null);
  }
}


function timeLabel(seconds: number): string {
  return new Date(seconds * 1000).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
}

/**
 * 正文用 memo 包住：历史消息的 markdown 解析是纯 CPU 工作，
 * 父级（每 1.5s 一轮状态同步）重渲染时不该重新解析已经稳定的历史内容。
 */
const MessageBody = memo(function MessageBody({ content }: { content: string }) {
  return <div className="companion-workspace__markdown"><ReactMarkdown remarkPlugins={[remarkGfm]}>{content}</ReactMarkdown></div>;
});

function timeline(messages: CompanionMessage[], runs: ReturnType<typeof useCompanionRunTrace>["runs"]) {
  return [
    ...messages.map((message) => ({ type: "message" as const, time: message.created_at, message })),
    ...runs.map((run) => ({ type: "run" as const, time: run.created_at, run })),
  ].sort((a, b) => a.time - b.time || (a.type === b.type ? 0 : a.type === "message" ? -1 : 1));
}

/** 轮询拿到的长期欲望状态：内容等价时保留旧对象，避免整块工作台重渲染。 */
function sameDesire(previous: CompanionDesire | null, next: CompanionDesire): boolean {
  if (!previous) return false;
  return previous.desire_id === next.desire_id
    && previous.statement === next.statement
    && previous.why_now === next.why_now
    && previous.success_signal === next.success_signal
    && previous.status === next.status
    && previous.enabled === next.enabled
    && previous.scheduler_enabled === next.scheduler_enabled
    && previous.tension === next.tension
    && previous.pause_reason === next.pause_reason
    && previous.execution_state === next.execution_state
    && previous.cycle_no === next.cycle_no
    && previous.waiting_task_id === next.waiting_task_id
    && previous.goal_agenda?.revision === next.goal_agenda?.revision
    && previous.updated_at === next.updated_at;
}

/** 任务列表的等价判断：状态没推进就不该产生新的数组引用。 */
function sameTasks(previous: CompanionTask[], next: CompanionTask[]): boolean {
  if (previous.length !== next.length) return false;
  return previous.every((task, index) => {
    const other = next[index];
    return task.task_id === other.task_id && task.status === other.status
      && task.revision === other.revision && task.objective === other.objective && task.title === other.title && task.attempt === other.attempt
      && task.project_id === other.project_id && task.success_signal === other.success_signal;
  });
}

export default function CompanionWorkspace({ goalsOpen: controlledGoalsOpen, onGoalsOpenChange, onGoalBadge,
  voiceOpen: controlledVoiceOpen, onVoiceOpenChange }: {
  /** 页签由独立窗口标题栏承载时改为受控；未传时保持组件内自持（测试与嵌入式使用）。 */
  goalsOpen?: boolean;
  onGoalsOpenChange?: (open: boolean) => void;
  /** 「机器人对话」历史页（REQ-197），同样支持受控/自持。 */
  voiceOpen?: boolean;
  onVoiceOpenChange?: (open: boolean) => void;
  /** 把「待你决定 / 待确认」徽标上抛给标题栏页签。 */
  onGoalBadge?: (badge: { pending: number; proposed: boolean }) => void;
} = {}) {
  const [index, setIndex] = useState<ConvMeta[]>(() => getConvIndexSync());
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [projectListState, setProjectListState] = useState<"loading" | "ready" | "error">("loading");
  const [messages, setMessages] = useState<CompanionMessage[]>([]);
  const [messageConversationId, setMessageConversationId] = useState<string | null>(null);
  const [aReplies, setAReplies] = useState<CompanionMessage[]>([]);
  const [replyConversationId, setReplyConversationId] = useState<string | null>(null);
  const [tasks, setTasks] = useState<CompanionTask[]>([]);
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [taskMessages, setTaskMessages] = useState<CompanionMessage[]>([]);
  const [taskMessageId, setTaskMessageId] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [sending, setSending] = useState(false);
  const [creating, setCreating] = useState(false);
  const [binding, setBinding] = useState(false);
  const [controllingTaskId, setControllingTaskId] = useState<string | null>(null);
  const [desire, setDesire] = useState<CompanionDesire | null>(null);
  const [desireLoadError, setDesireLoadError] = useState("");
  const [outdatedHost, setOutdatedHost] = useState(false);
  const [controllingDesire, setControllingDesire] = useState(false);
  const [error, setError] = useState("");
  const [messageLoadError, setMessageLoadError] = useState("");
  const [taskLoadError, setTaskLoadError] = useState("");
  /**
   * A 执行台浮层的几何与缩略态（REQ-143）：面板不再占 flex 栏位，
   * 位置与尺寸全由这里驱动的内联样式决定。
   */
  const [aFloat, setAFloat] = useState<CompanionFloatState>(readStoredFloatState);
  /** 最小化到 B 头部任务栏：只收起浮层，任务选择与轮询都不丢。 */
  const [aFloatMinimized, setAFloatMinimized] = useState(false);
  const [aFloatResizing, setAFloatResizing] = useState(false);
  /** 缩略态要把内容按 1/scale 排版，得先量出浮层正文区的实际尺寸。 */
  const floatBody = useRef<HTMLDivElement>(null);
  const [floatBodySize, setFloatBodySize] = useState({ width: 0, height: 0 });
  /** 顶部自驱目标条默认只占一行，依据与完成信号按需展开（REQ-139）。 */
  const [desireOpen, setDesireOpen] = useState(false);
  /** A 执行台的任务目标同样只占一行，完整目标与字段按需展开（REQ-142）。 */
  const [taskBriefOpen, setTaskBriefOpen] = useState(false);
  const [localGoalsOpen, setLocalGoalsOpen] = useState(false);
  const [localVoiceOpen, setLocalVoiceOpen] = useState(false);
  const goalsOpen = controlledGoalsOpen ?? localGoalsOpen;
  const voiceOpen = controlledVoiceOpen ?? localVoiceOpen;
  // 三页互斥：标题栏是同一排页签，两页同时可见会变成上下串联的怪布局。
  const setGoalsOpen = (open: boolean) => {
    setLocalGoalsOpen(open);
    if (open) { setLocalVoiceOpen(false); onVoiceOpenChange?.(false); }
    onGoalsOpenChange?.(open);
  };
  const setVoiceOpen = (open: boolean) => {
    setLocalVoiceOpen(open);
    if (open) { setLocalGoalsOpen(false); onGoalsOpenChange?.(false); }
    onVoiceOpenChange?.(open);
  };
  /** 标题栏页签的徽标：由工作台把目标账本里的待办数量上抛，避免窗口层重复取数。 */
  const goalPendingCount = desire?.goal_agenda?.pending_decision_count ?? 0;
  const goalHasProposed = desire?.goal_agenda?.goals.some((goal) => goal.status === "proposed") ?? false;
  useEffect(() => { onGoalBadge?.({ pending: goalPendingCount, proposed: goalHasProposed }); }, [goalPendingCount, goalHasProposed, onGoalBadge]);
  const requestedGoalTask = useRef<string | null>(null);
  /**
   * 左栏的折叠是「模式」而不是一次性动作（REQ-140）：
   * hidden 记用户设置的状态，peek 记鼠标滑到边界时的临时滑出；
   * 折叠 = hidden 且不在 peek，鼠标移开 2 秒后 peek 撤销、回到折叠。
   */
  const [hiddenPanes, setHiddenPanes] = useState<Record<CompanionPaneKey, boolean>>({ sidebar: false });
  const [peekPanes, setPeekPanes] = useState<Record<CompanionPaneKey, boolean>>({ sidebar: false });
  const peekTimers = useRef<Record<CompanionPaneKey, number | null>>({ sidebar: null });
  const edgeCooldown = useRef<Record<CompanionPaneKey, number>>({ sidebar: 0 });
  const sidebarCollapsed = hiddenPanes.sidebar && !peekPanes.sidebar;
  const [paneWidths, setPaneWidths] = useState<CompanionPaneWidths>(readStoredPaneWidths);
  /** 拖拽期间要关掉宽度过渡，否则每帧宽度更新被缓动拖住，手感滞后（REQ-141）。 */
  const [resizing, setResizing] = useState(false);
  const workspacePane = useRef<HTMLDivElement>(null);
  /** 每栏已铺开的时间线条数：> TIMELINE_WINDOW 时说明用户点过「显示更早」。 */
  const [bWindow, setBWindow] = useState(TIMELINE_WINDOW);
  const [aWindow, setAWindow] = useState(TIMELINE_WINDOW);
  /** 重命名/删除走应用内对话框：window.prompt / window.confirm 在 Tauri WebView 不可用。 */
  const [renameTarget, setRenameTarget] = useState<ConvMeta | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<ConvMeta | null>(null);
  const [dialogBusy, setDialogBusy] = useState(false);
  const [activeLlm, setActiveLlm] = useState<ActiveLlm | null>(null);
  const [llmCapabilities, setLlmCapabilities] = useState<LlmCapabilities | null>(null);
  const [reasoningEffort, setReasoningEffort] = useState<ReasoningEffort>("provider_default");
  const [sidecarPort, setSidecarPort] = useState<number | null>(null);
  const [resolvedAuth, setResolvedAuth] = useState<string[]>([]);
  const sendAttempt = useRef<{ conversationId: string; content: string; requestId: string } | null>(null);
  const selectedConversation = useRef<string | null>(conversationId);
  selectedConversation.current = conversationId;
  const selectedGoalOnce = useRef(false);
  const userCursor = useRef(0);
  const aReplyCursor = useRef(0);
  const taskCursor = useRef(0);
  const messagePane = useRef<HTMLDivElement>(null);
  const taskMessagePane = useRef<HTMLDivElement>(null);
  const messageAtBottom = useRef(true);
  const taskAtBottom = useRef(true);

  const conversations = useMemo(() => activeConvs(index)
    .filter(isBConversation)
    .sort((a, b) => (a.id === COMPANION_HOME_ID ? -1 : b.id === COMPANION_HOME_ID ? 1
      : b.updatedAt - a.updatedAt)), [index]);
  const current = conversations.find((conversation) => conversation.id === conversationId);
  const isHomeConversation = conversationId === COMPANION_HOME_ID;
  const isGoalConversation = Boolean(conversationId?.startsWith("companion:b:goal:"));
  const isGlobalConversation = isHomeConversation || isGoalConversation;
  const currentGoal = desire?.goal_agenda?.goals.find((g) => g.conversation_id === conversationId);
  const desireScoped = !isGoalConversation || desire?.conversation_id === conversationId;
  const goalConversations = conversations.filter((c) => desire?.goal_agenda?.goals.some((g) => g.conversation_id === c.id));
  const goalIsArchived = (id: string) => desire?.goal_agenda?.goals.some((g) => g.conversation_id === id && ["ended", "completed"].includes(g.status));
  const legacyOnly = isHomeConversation && Boolean(desire?.goal_agenda?.goals.some((g) => g.conversation_id));
  const selectedTask = tasks.find((task) => task.task_id === selectedTaskId);
  const projectLocked = Boolean(current?.projectBinding && current.companionBStarted);
  const oldUnboundTask = Boolean(current?.projectBinding && selectedTask?.project_id == null
    && selectedTask?.status === "blocked");
  const visibleMessages = messageConversationId === conversationId ? messages : [];
  const visibleAReplies = replyConversationId === conversationId ? aReplies : [];
  const visibleTaskMessages = taskMessageId === selectedTaskId ? taskMessages : [];
  const draft = conversationId ? drafts[conversationId] ?? "" : "";
  const bTrace = useCompanionRunTrace(conversationId, "b");
  const aTrace = useCompanionRunTrace(conversationId, "a", selectedTaskId);
  /**
   * 语音开着时，B 的进展才值得说出口。这里只负责「挑哪个节点」，
   * 怎么说得自然交给后端；挑法写成纯函数（companionNarration）便于单独验证。
   */
  useEffect(() => {
    if (!conversationId) return;
    for (const cue of narrationCues(bTrace.runs, bTrace.events)) {
      void narrateRun(cue.runId, conversationId, cue.sourceSeq, cue.kind, Date.now(), "companion");
    }
  }, [bTrace.runs, bTrace.events, conversationId]);
  const latestUserMessage = [...visibleMessages].reverse().find((message) => message.sender === "user");
  const needsProjectSelection = Boolean(latestUserMessage && bTrace.runs.some((run) =>
    run.turn_id === `b:${latestUserMessage.message_id}`
      && bTrace.events[run.run_id]?.some((event) => event.type === "project_selection_required")));
  const bTimeline = useMemo(() => timeline([...visibleMessages, ...visibleAReplies], bTrace.runs),
    [visibleMessages, visibleAReplies, bTrace.runs]);
  const aTimeline = useMemo(() => timeline(visibleTaskMessages, aTrace.runs), [visibleTaskMessages, aTrace.runs]);
  const bShownTimeline = bTimeline.length > bWindow ? bTimeline.slice(-bWindow) : bTimeline;
  const aShownTimeline = aTimeline.length > aWindow ? aTimeline.slice(-aWindow) : aTimeline;
  /**
   * 顶部自驱目标条的文案（REQ-139）：状态压成一个词、目标一句话，
   * 整条只有一行高；依据、完成信号与"查看自主轨迹"放进展开区。
   */
  const desireState = !desireScoped ? "正在读取"
    : currentGoal?.status === "paused" ? "已停止"
    : currentGoal?.status === "completed" ? "目标已验收"
      : currentGoal?.status === "ended" ? "目标已结束"
    : outdatedHost || desireLoadError ? "状态未连接"
    : describeDesireState(desire);
  const desireLine = outdatedHost ? OUTDATED_HOST_MESSAGE
    : desireLoadError || ((currentGoal?.statement || desire?.statement) ? `当前目标：${currentGoal?.statement ?? desire?.statement}`
      : desire ? "B 正在观察已授权的环境；有足够依据时会形成目标。" : "正在连接 B 的自主状态…");
  const hasDesireDetail = Boolean(desire?.why_now || desire?.success_signal || desire?.desire_id
    || (desire?.pause_reason && desire.pause_reason !== "用户停止") || conversationId !== COMPANION_HOME_ID);
  const effectiveModel = current?.llmOverride
    ? { provider: current.llmOverride.provider, model: current.llmOverride.model }
    : activeLlm ? { provider: activeLlm.provider, model: activeLlm.model } : null;
  const pendingAuth: AuthAttentionItem[] = sidecarPort == null ? [] : [...bTrace.runs, ...aTrace.runs]
    .filter((run) => run.status === "awaiting_auth")
    .flatMap((run) => {
      const events = (run.lane_kind === "companion_a" ? aTrace.events : bTrace.events)[run.run_id] ?? [];
      return unresolvedAuthEvents(events).filter((event) => !resolvedAuth.includes(String(event.request_id)))
        .map((event) => ({
          runId: run.run_id, conversationId: run.conversation_id,
          conversationLabel: `${run.lane_kind === "companion_a" ? "A" : "B"} · ${current?.title ?? "伙伴对话"}`,
          port: sidecarPort,
          auth: { requestId: String(event.request_id), name: String(event.name ?? ""), detail: String(event.detail ?? "") },
        }));
    });

  useEffect(() => {
    // 窗口变窄时把侧栏与浮层都收回到可用范围：拖宽过的侧栏、拖远过的浮层都不该留在可视区外
    // （REQ-139 / REQ-143）。
    const onResize = () => {
      const node = workspacePane.current;
      const width = node?.clientWidth;
      if (!width) return;
      // A 执行台已浮层化，中间对话栏不再被它占用，宽度钳制只需要给侧栏留位置。
      setPaneWidths((current) => {
        const sidebar = clampSidebarWidth(current.sidebar, width, 0);
        return sidebar === current.sidebar ? current : { ...current, sidebar };
      });
      const height = node?.clientHeight || 0;
      if (!height) return;
      setAFloat((current) => {
        const next = clampFloatState(current, width, height);
        const same = next.right === current.right && next.bottom === current.bottom
          && next.width === current.width && next.height === current.height;
        return same ? current : next;
      });
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  useEffect(() => {
    // 缩略态要把内容按 1/scale 排版再缩回，先量出正文区的实际尺寸；
    // 环境没有 ResizeObserver（测试环境）时退回 100%，只是少了「装满」效果。
    const node = floatBody.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const measure = () => setFloatBodySize({ width: node.clientWidth, height: node.clientHeight });
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, [aFloatMinimized]);

  useEffect(() => {
    // 缩略图不可交互，滚不到底部；进来时直接贴底，让缩略图反映最新一轮运行。
    if (!aFloat.thumbnail) return;
    const node = taskMessagePane.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [aFloat.thumbnail, aShownTimeline.length, selectedTaskId]);

  useEffect(() => () => {
    // 卸载时清掉挂起的收起定时器，避免对已卸载组件 setState。
    (["sidebar"] as const).forEach((pane) => {
      const timer = peekTimers.current[pane];
      if (timer !== null) window.clearTimeout(timer);
    });
  }, []);

  useEffect(() => {
    void api.getActiveLlm().then(setActiveLlm).catch(() => setActiveLlm(null));
    void resolveSidecarPort().then(setSidecarPort).catch(() => setSidecarPort(null));
  }, []);

  useEffect(() => {
    setReasoningEffort(current?.llmOverride?.reasoningEffort ?? activeLlm?.reasoning_effort ?? "provider_default");
  }, [conversationId, current?.llmOverride?.reasoningEffort, activeLlm?.reasoning_effort]);

  useEffect(() => {
    let active = true;
    setLlmCapabilities(null);
    if (!effectiveModel) return () => { active = false; };
    void resolveSidecarPort().then((port) => getLlmCapabilities(port, effectiveModel.provider, effectiveModel.model))
      .then((capabilities) => { if (active) setLlmCapabilities(capabilities); })
      .catch(() => { if (active) setLlmCapabilities(null); });
    return () => { active = false; };
  }, [effectiveModel?.provider, effectiveModel?.model]);

  useEffect(() => {
    if (messageAtBottom.current && messagePane.current) {
      messagePane.current.scrollTop = messagePane.current.scrollHeight;
    }
  }, [visibleMessages.length, visibleAReplies.length, bTrace.runs.length,
    bTrace.runs.reduce((sum, run) => sum + run.last_event_seq, 0), conversationId]);

  useEffect(() => {
    if (taskAtBottom.current && taskMessagePane.current) {
      taskMessagePane.current.scrollTop = taskMessagePane.current.scrollHeight;
    }
  }, [visibleTaskMessages.length, aTrace.runs.length, aTrace.runs.reduce((sum, run) => sum + run.last_event_seq, 0), selectedTaskId]);

  async function changeReasoningEffort(value: ReasoningEffort) {
    if (!conversationId || !effectiveModel) return;
    const base: ConversationLlmOverride = current?.llmOverride ?? {
      provider: effectiveModel.provider, model: effectiveModel.model,
      baseUrl: activeLlm?.base_url, maxOutputTokens: activeLlm?.max_output_tokens,
      temperature: activeLlm?.temperature, contextWindowTokens: activeLlm?.context_window_tokens,
      updatedAt: Date.now(),
    };
    setReasoningEffort(value);
    try {
      await api.setConvLlm(conversationId, { ...base, reasoningEffort: value, updatedAt: Date.now() }, "companion");
      await refreshConvIndex();
    } catch (cause) {
      setReasoningEffort(current?.llmOverride?.reasoningEffort ?? activeLlm?.reasoning_effort ?? "provider_default");
      setError(`设置思考深度失败：${errorText(cause)}`);
    }
  }

  useEffect(() => {
    let alive = true;
    const apply = (list: ConvMeta[]) => {
      if (!alive) return;
      setIndex([...list]);
      const available = activeConvs(list).filter(isBConversation);
      setConversationId((selected) =>
        selected && available.some((entry) => entry.id === selected)
          ? selected : (available.find((entry) => entry.id === COMPANION_HOME_ID)?.id
            ?? available[0]?.id ?? null));
    };
    const onChanged = () => apply(getConvIndexSync());
    window.addEventListener("tlb:conv-index-changed", onChanged);
    void ensureCompanionBHome().catch((cause) => {
      if (alive && isMissingHostCommand(cause)) setOutdatedHost(true);
      else if (alive) setError(`初始化 B 自主会话失败：${errorText(cause)}`);
    }).then(() => refreshConvIndex()).then(apply)
      .catch((cause) => { if (alive) setError(`读取 B 会话列表失败：${errorText(cause)}`); });
    void api.listProjects().then((items) => {
      if (alive) { setProjects(items); setProjectListState("ready"); }
    }).catch(() => {
      if (alive) { setProjects([]); setProjectListState("error"); }
    });
    return () => {
      alive = false;
      window.removeEventListener("tlb:conv-index-changed", onChanged);
    };
  }, []);

  useEffect(() => {
    // Keep the shared goal directory visible while the selected goal refreshes.
    setDesireLoadError("");
    if (!conversationId || outdatedHost) return;
    let active = true;
    let reading = false;
    const refresh = async () => {
      if (reading) return;
      reading = true;
      try {
        const next = await getCompanionDesire(isGoalConversation ? conversationId : COMPANION_HOME_ID);
        const needsIndexRefresh = next.goal_agenda?.goals.filter((g) => g.status !== "proposed" && g.conversation_id).some((goal) => {
          const meta = getConvIndexSync().find((entry) => entry.id === goal.conversation_id);
          const seed = [...goal.statement].slice(0, 120).join("");
          return !meta || (meta.autoTitleSource ? meta.autoTitleSource !== seed : !meta.titleGenerated && meta.title !== seed);
        });
        if (needsIndexRefresh) await refreshConvIndex();
        if (active) {
          setDesire((previous) => (sameDesire(previous, next) ? previous : next));
          setDesireLoadError("");
          if (conversationId === COMPANION_HOME_ID && next.goal_agenda?.goals.some((g) => g.conversation_id)) {
            const initial = next.goal_agenda.goals.find((g) => g.source === "default");
            if (!selectedGoalOnce.current && initial?.conversation_id) {
              selectedGoalOnce.current = true;
              setConversationId(initial.conversation_id);
            }
          }
        }
      } catch (cause) {
        if (!active) return;
        if (isMissingHostCommand(cause)) setOutdatedHost(true);
        else setDesireLoadError(`读取 B 自主状态失败：${errorText(cause)}`);
      } finally { reading = false; }
    };
    void refresh();
    const interval = window.setInterval(() => void refresh(), POLL_MS);
    return () => { active = false; window.clearInterval(interval); };
  }, [conversationId, outdatedHost]);

  useEffect(() => {
    let active = true;
    void generateCompanionTitles(index, desire?.goal_agenda?.goals ?? [], () => active);
    return () => { active = false; };
  }, [index, desire?.goal_agenda?.revision]);

  /** 拖拽分栏：pointer 监听挂在 window 上，指针移出窗口也能正常收尾（对齐 AgentPanel 的做法）。 */
  function startPaneResize(event: ReactPointerEvent<HTMLDivElement>) {
    event.preventDefault();
    setResizing(true);
    const startX = event.clientX;
    const startWidth = paneWidths.sidebar;
    const containerWidth = workspacePane.current?.clientWidth || window.innerWidth;
    // A 执行台浮层化后，中间对话栏只受侧栏影响（REQ-143）。
    const widthAt = (clientX: number) => clampSidebarWidth(startWidth + (clientX - startX), containerWidth, 0);
    const onMove = (moveEvent: PointerEvent) =>
      setPaneWidths((current) => ({ ...current, sidebar: widthAt(moveEvent.clientX) }));
    const onUp = (upEvent: PointerEvent) => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      const widths = { ...paneWidths, sidebar: widthAt(upEvent.clientX) };
      setPaneWidths(widths);
      savePaneWidths(widths);
      setResizing(false);
    };
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  function clearPeekTimer(pane: CompanionPaneKey) {
    const timer = peekTimers.current[pane];
    if (timer !== null) {
      window.clearTimeout(timer);
      peekTimers.current[pane] = null;
    }
  }

  /** 折叠是状态：点隐藏按钮后一直保持折叠，直到用户点「固定显示」。 */
  function hidePane(pane: CompanionPaneKey) {
    clearPeekTimer(pane);
    edgeCooldown.current[pane] = Date.now() + EDGE_REVEAL_COOLDOWN_MS;
    setHiddenPanes((current) => (current[pane] ? current : { ...current, [pane]: true }));
    setPeekPanes((current) => (current[pane] ? { ...current, [pane]: false } : current));
  }

  /** 鼠标滑到窗口边界：只临时滑出，不改变隐藏设置。 */
  function peekPane(pane: CompanionPaneKey) {
    if (Date.now() < edgeCooldown.current[pane]) return;
    clearPeekTimer(pane);
    setPeekPanes((current) => (current[pane] ? current : { ...current, [pane]: true }));
  }

  /** 让滑出的那一栏常驻：清掉隐藏设置。 */
  function pinPane(pane: CompanionPaneKey) {
    clearPeekTimer(pane);
    setHiddenPanes((current) => (current[pane] ? { ...current, [pane]: false } : current));
    setPeekPanes((current) => (current[pane] ? { ...current, [pane]: false } : current));
  }

  /**
   * 鼠标离开滑出的面板后延时收起。
   * 鼠标一直停在面板里不触发，所以在里面操作不会被打断。
   */
  function schedulePeekHide(pane: CompanionPaneKey) {
    if (!hiddenPanes[pane]) return;
    clearPeekTimer(pane);
    peekTimers.current[pane] = window.setTimeout(() => {
      peekTimers.current[pane] = null;
      setPeekPanes((current) => (current[pane] ? { ...current, [pane]: false } : current));
    }, PEEK_HIDE_DELAY_MS);
  }

  /** 浮层的可用空间：以工作区为准，而不是整窗——浮层不该盖到窗口标题与页签上。 */
  function floatContainerSize() {
    const node = workspacePane.current;
    return {
      width: node?.clientWidth || window.innerWidth,
      height: node?.clientHeight || window.innerHeight,
    };
  }

  /** 拖动标题栏移动浮层：pointer 挂在 window 上，鼠标移出面板也能收尾。 */
  function startFloatDrag(event: ReactPointerEvent<HTMLDivElement>) {
    // 标题栏里的按钮负责点击，别和拖拽抢同一个指针。
    if ((event.target as HTMLElement).closest("button")) return;
    event.preventDefault();
    const startX = event.clientX;
    const startY = event.clientY;
    const start = aFloat;
    const { width, height } = floatContainerSize();
    const onMove = (moveEvent: PointerEvent) => setAFloat(
      moveFloat(start, moveEvent.clientX - startX, moveEvent.clientY - startY, width, height),
    );
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      setAFloat((current) => { saveFloatState(current); return current; });
    };
    document.body.style.cursor = "grabbing";
    document.body.style.userSelect = "none";
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  /** 拖右下角改尺寸：与移动共用同一套钳制，拖到边缘就停住。 */
  function startFloatResize(event: ReactPointerEvent<HTMLDivElement>) {
    event.preventDefault();
    event.stopPropagation();
    setAFloatResizing(true);
    const startX = event.clientX;
    const startY = event.clientY;
    const start = aFloat;
    const { width, height } = floatContainerSize();
    const onMove = (moveEvent: PointerEvent) => setAFloat(
      resizeFloat(start, moveEvent.clientX - startX, moveEvent.clientY - startY, width, height),
    );
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      setAFloat((current) => { saveFloatState(current); return current; });
      setAFloatResizing(false);
    };
    document.body.style.cursor = "nwse-resize";
    document.body.style.userSelect = "none";
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  /** 缩略 ⇄ 原尺寸：缩略态内容不可交互，放大后才接管点击与滚动。 */
  function setFloatThumbnail(thumbnail: boolean) {
    setAFloat((current) => {
      if (current.thumbnail === thumbnail) return current;
      const next = { ...current, thumbnail };
      saveFloatState(next);
      return next;
    });
  }

  /** 任务栏按钮：恢复浮层并切到该 A 任务（已显示时只切任务）。 */
  function openFloatTask(taskId?: string) {
    if (taskId) setSelectedTaskId(taskId);
    setAFloatMinimized(false);
  }

  async function controlGoal() {
    if (!currentGoal || controllingDesire) return;
    const targetConversation = conversationId!;
    setControllingDesire(true);
    try {
      await mutateCompanionGoal({ operation: currentGoal.status === "active" && desire?.enabled ? "pause" : "resume",
        goal_id: currentGoal.goal_id, version: currentGoal.version });
      const next = await getCompanionDesire(targetConversation);
      if (selectedConversation.current === targetConversation) setDesire(next);
    } catch (cause) { setError(`调整目标失败：${errorText(cause)}`); }
    finally { setControllingDesire(false); }
  }

  useEffect(() => {
    setMessageLoadError("");
    setMessages([]);
    setMessageConversationId(null);
    setAReplies([]);
    setReplyConversationId(null);
    setTasks([]);
    setSelectedTaskId(null);
    userCursor.current = 0;
    aReplyCursor.current = 0;
    messageAtBottom.current = true;
    setBWindow(TIMELINE_WINDOW);
    if (!conversationId) return;
    let active = true;
    let reading = false;
    const refresh = async () => {
      if (reading) return;
      reading = true;
      try {
        const page = await listCompanionMessages({
          conversationId, threadId: `${conversationId}:user-b`,
          afterSeq: userCursor.current, limit: PAGE_SIZE,
        });
        if (!active) return;
        if (page.length) {
          userCursor.current = Math.max(userCursor.current, ...page.map((message) => message.seq));
          setMessages((previous) => mergeCompanionMessages(previous, page));
        }
        setMessageConversationId(conversationId);
        const replyPage = await listCompanionAReplies({
          conversationId, afterCursor: aReplyCursor.current, limit: PAGE_SIZE,
        });
        if (!active) return;
        const replies = replyPage.filter((message) => message.conversation_id === conversationId
          && message.channel === "a_b" && message.sender === "agent_a");
        if (replies.length) {
          aReplyCursor.current = Math.max(aReplyCursor.current,
            ...replies.map((message) => message.conversation_seq ?? 0));
          setAReplies((previous) => {
            const seen = new Set(previous.map((message) => message.message_id));
            return [...previous, ...replies.filter((message) => !seen.has(message.message_id))];
          });
        }
        setReplyConversationId(conversationId);
        const nextTasks = await listCompanionTasks(conversationId);
        if (!active) return;
        setTasks((previous) => (sameTasks(previous, nextTasks) ? previous : nextTasks));
        const goalTask = requestedGoalTask.current;
        if (goalTask && nextTasks.some((task) => task.task_id === goalTask)) requestedGoalTask.current = null;
        setSelectedTaskId((selected) => goalTask && nextTasks.some((task) => task.task_id === goalTask) ? goalTask : selected && nextTasks.some((task) => task.task_id === selected)
          ? selected : nextTasks[0]?.task_id ?? null);
        setMessageLoadError("");
      } catch (cause) {
        if (active) setMessageLoadError(`读取会话失败：${errorText(cause)}`);
      } finally {
        reading = false;
      }
    };
    void refresh();
    const interval = window.setInterval(() => void refresh(), POLL_MS);
    return () => { active = false; window.clearInterval(interval); };
  }, [conversationId]);

  useEffect(() => {
    setTaskLoadError("");
    setTaskMessages([]);
    setTaskMessageId(null);
    taskCursor.current = 0;
    taskAtBottom.current = true;
    setAWindow(TIMELINE_WINDOW);
    if (!conversationId || !selectedTaskId) return;
    let active = true;
    let reading = false;
    const refresh = async () => {
      if (reading) return;
      reading = true;
      try {
        const page = await listCompanionMessages({
          conversationId, threadId: `companion-task:${selectedTaskId}`,
          afterSeq: taskCursor.current, limit: PAGE_SIZE,
        });
        if (!active) return;
        if (page.length) {
          taskCursor.current = Math.max(taskCursor.current, ...page.map((message) => message.seq));
          setTaskMessages((previous) => mergeCompanionMessages(previous, page));
        }
        setTaskMessageId(selectedTaskId);
        setTaskLoadError("");
      } catch (cause) {
        if (active) setTaskLoadError(`读取 A 任务失败：${errorText(cause)}`);
      } finally {
        reading = false;
      }
    };
    void refresh();
    const interval = window.setInterval(() => void refresh(), POLL_MS);
    return () => { active = false; window.clearInterval(interval); };
  }, [conversationId, selectedTaskId]);

  async function createConversation() {
    if (creating) return;
    setCreating(true);
    setError("");
    try {
      const created = await createCompanionBConversation();
      await refreshConvIndex();
      setConversationId(created.id);
    } catch (cause) {
      setError(`新建会话失败：${errorText(cause)}`);
    } finally {
      setCreating(false);
    }
  }

  function startRename(event: MouseEvent, conv: ConvMeta) {
    event.stopPropagation();
    setRenameValue(conv.title);
    setRenameTarget(conv);
  }

  function startDelete(event: MouseEvent, conv: ConvMeta) {
    event.stopPropagation();
    setDeleteTarget(conv);
  }

  async function submitRename() {
    if (!renameTarget || dialogBusy) return;
    const title = renameValue.trim();
    const previousTitle = renameTarget.title;
    if (!title || title === previousTitle) {
      setRenameTarget(null);
      return;
    }
    setDialogBusy(true);
    setError("");
    try {
      const saved = await updateConvTitle(renameTarget.id, title);
      if (!saved) setError(`重命名失败：「${previousTitle}」的标题没有保存，请重试`);
    } finally {
      setDialogBusy(false);
      setRenameTarget(null);
    }
  }

  async function confirmDelete() {
    if (!deleteTarget || dialogBusy) return;
    const target = deleteTarget;
    setDialogBusy(true);
    setError("");
    try {
      const deleted = await deleteConv(target.id);
      if (!deleted) {
        setError(`删除「${target.title}」失败，请稍后重试`);
        return;
      }
      // 索引变更事件会把当前会话切到可用会话；这里兜底，保证消息区不停留在已删会话。
      if (selectedConversation.current === target.id) setConversationId(COMPANION_HOME_ID);
    } finally {
      setDialogBusy(false);
      setDeleteTarget(null);
    }
  }

  /** 展开更早的时间线：先记住视口位置，插入历史后补偿滚动，避免视野被上方内容顶走。 */
  function expandTimeline(pane: HTMLElement | null, grow: () => void) {
    const before = pane?.scrollHeight ?? 0;
    const top = pane?.scrollTop ?? 0;
    grow();
    if (!pane) return;
    window.requestAnimationFrame(() => {
      pane.scrollTop = pane.scrollHeight - before + top;
    });
  }

  async function changeProject(projectId: string) {
    if (!conversationId || !current || projectLocked || binding || sending) return;
    setBinding(true);
    setError("");
    try {
      if (projectId) await bindConversationProject(conversationId, projectId);
      else await unbindConversationProject(conversationId);
    } catch (cause) {
      setError(`切换项目失败：${errorText(cause)}`);
    } finally {
      setBinding(false);
    }
  }

  async function sendMessage() {
    if (!conversationId || !draft.trim() || sending || legacyOnly) return;
    const content = draft.trim();
    const attempt = sendAttempt.current?.conversationId === conversationId
      && sendAttempt.current.content === content
      ? sendAttempt.current
      : { conversationId, content, requestId: crypto.randomUUID() };
    sendAttempt.current = attempt;
    setSending(true);
    setError("");
    try {
      const message = await submitCompanionUserMessage(attempt);
      if (selectedConversation.current === conversationId) {
        userCursor.current = Math.max(userCursor.current, message.seq);
        setMessages((previous) => mergeCompanionMessages(previous, [message]));
        setMessageConversationId(conversationId);
      }
      setDrafts((previous) => ({ ...previous, [conversationId]: "" }));
      sendAttempt.current = null;
      invalidateCompanionTitle(conversationId);
      void refreshConvIndex();
    } catch (cause) {
      setError(`发送失败，可重试：${errorText(cause)}`);
    } finally {
      setSending(false);
    }
  }

  async function controlTask(action: "pause" | "resume") {
    if (!conversationId || !selectedTask || controllingTaskId) return;
    const taskId = selectedTask.task_id;
    setControllingTaskId(taskId);
    setError("");
    try {
      const updated = await controlCompanionTask(conversationId, taskId, action);
      if (selectedConversation.current === conversationId) {
        setTasks((previous) => previous.map((task) => task.task_id === taskId ? updated : task));
      }
    } catch (cause) {
      setError(`${action === "pause" ? "停止" : "继续"}任务失败：${errorText(cause)}`);
    } finally {
      setControllingTaskId(null);
    }
  }

  /** 会话行：标题按钮负责切换，操作按钮浮在行右侧，不挤压标题（REQ-133）。 */
  function renderConversationRow(conv: ConvMeta, home: boolean) {
    const active = conv.id === conversationId;
    const goal = desire?.goal_agenda?.goals.find((g) => g.conversation_id === conv.id);
    const goalStatus = goal?.status !== "active"
      ? ({ paused: "已停止", completed: "已验收", ended: "已结束" } as Record<string, string>)[goal?.status ?? ""]
      : desire?.scheduler_enabled === false ? "已停止"
        : goal.stage === "running" ? "执行中"
          : goal.stage === "awaiting_decision" ? "待你决定"
            : goal.nodes.some((n) => n.status === "running" && n.task_id) ? "等待 A"
              : ["observe", "wait", "resource_wait", "policy_blocked"].includes(goal.stage) ? "等待条件" : "待推进";
    return (
      <div key={conv.id} className={`companion-workspace__conversation-row ${active ? "is-active" : ""}`}>
        <button type="button" title={conv.title}
          className={`companion-workspace__conversation ${home ? "is-home" : ""} ${active ? "is-active" : ""}`}
          onClick={() => setConversationId(conv.id)}>
          <span>{conv.title}</span>
          {home && conv.id !== COMPANION_HOME_ID && <small className="companion-workspace__goal-state">{goalStatus ?? "等待状态"}</small>}
        </button>
        <div className="companion-workspace__conversation-actions">
          {!home && <button type="button" title="重命名会话" aria-label={`重命名「${conv.title}」`}
            onClick={(event) => startRename(event, conv)}><Pencil size={11} /></button>}
          {!home && <button type="button" title="删除会话" aria-label={`删除「${conv.title}」`}
            className="is-danger" onClick={(event) => startDelete(event, conv)}><Trash2 size={11} /></button>}
        </div>
      </div>
    );
  }

  /**
   * 缩略态的 canvas 尺寸：内容按 1/scale 排版，再整体缩回 scale，于是缩略图里装的是整块面板。
   * 还没量到正文区尺寸时不做缩放——宁可显示原尺寸，也不要把内容缩成半个面板。
   */
  const floatScale = aFloat.thumbnail ? FLOAT_THUMBNAIL_SCALE : 1;
  const floatScaled = floatScale !== 1 && floatBodySize.width > 0 && floatBodySize.height > 0;
  const floatCanvasStyle: CSSProperties | undefined = !floatScaled ? undefined : {
    width: floatBodySize.width / floatScale,
    height: floatBodySize.height / floatScale,
    transform: `scale(${floatScale})`,
    transformOrigin: "top left",
  };

  return (
    <div className="companion-shell">
      {controlledGoalsOpen === undefined && <nav className="companion-shell__navigation" aria-label="伙伴工作台页面">
        <button type="button" aria-current={!goalsOpen ? "page" : undefined} onClick={() => setGoalsOpen(false)}><MessageCircle size={15} />协作对话</button>
        <button type="button" aria-current={goalsOpen ? "page" : undefined} onClick={() => setGoalsOpen(true)}><Target size={15} />目标管理
          {goalPendingCount > 0 && <span className="companion-shell__pending">待你决定 {goalPendingCount}</span>}
          {goalHasProposed && <span className="companion-shell__pending">待确认</span>}
        </button>
        <button type="button" aria-current={voiceOpen ? "page" : undefined} onClick={() => setVoiceOpen(true)}><Bot size={15} />机器人对话</button>
      </nav>}
      <div className="companion-shell__page" hidden={!goalsOpen}>
        {desire?.goal_agenda && desireLoadError && <p className="companion-workspace__error" role="alert">{desireLoadError}。当前显示最近一次读取的目标，系统会自动重试。</p>}
        {desire?.goal_agenda ? <CompanionGoalPanel agenda={desire.goal_agenda} projects={projects}
          onChange={(next) => { setDesire(next); void refreshConvIndex(); }} onClose={() => setGoalsOpen(false)}
          onOpenGoal={(id) => { setConversationId(id); setGoalsOpen(false); }} onOpenTask={(taskId) => {
            requestedGoalTask.current = taskId;
            const goal = desire.goal_agenda?.goals.find((g) => g.nodes.some((n) => n.task_id === taskId)
              || g.phase_history?.some((p) => p.snapshot?.nodes?.some((n) => n.task_id === taskId)));
            setConversationId(goal?.conversation_id ?? COMPANION_HOME_ID); setSelectedTaskId(taskId); setAFloatMinimized(false); setGoalsOpen(false);
          }} /> : <section className="companion-shell__loading" aria-label="目标管理状态">
            <h2>目标管理</h2><p role={desireLoadError ? "alert" : "status"}>{desireLoadError || (outdatedHost ? "当前宿主版本暂不支持目标管理，请更新并重启应用。" : "正在读取目标账本…")}</p>
            <button type="button" onClick={() => setGoalsOpen(false)}>返回协作对话</button>
          </section>}
      </div>
      {/* 机器人对话放在目标页之后：既有布局与测试都按「第一个 page 是目标管理」定位。
          只在打开时挂载——隐藏时也挂载会让面板在后台拉一次历史，失败提示还会串到别的页。 */}
      {voiceOpen && (
        <div className="companion-shell__page">
          <CompanionVoiceHistory />
        </div>
      )}
    <div hidden={goalsOpen || voiceOpen} className={`companion-workspace ${resizing ? "is-resizing" : ""}`} ref={workspacePane} style={{
      // 只剩左栏参与 flex 布局：A 执行台浮层化后由内联 right/bottom/width/height 定位（REQ-143）。
      "--companion-sidebar-width": `${sidebarCollapsed ? 0 : paneWidths.sidebar}px`,
    } as CSSProperties}>
      <aside className={`companion-workspace__sidebar ${sidebarCollapsed ? "is-collapsed" : ""}`}
        aria-label="与 B 的会话列表" aria-hidden={sidebarCollapsed || undefined}
        style={sidebarCollapsed ? COLLAPSED_PANE_STYLE : undefined}
        onMouseEnter={() => clearPeekTimer("sidebar")}
        onMouseLeave={() => schedulePeekHide("sidebar")}>
        <div className="companion-workspace__sidebar-head">
          <div><strong>和 B 的对话</strong></div>
          {hiddenPanes.sidebar
            ? <button type="button" className="companion-workspace__collapse-pane" title="固定显示会话列表"
              aria-label="固定显示会话列表" onClick={() => pinPane("sidebar")}><Pin size={13} /></button>
            : <button type="button" className="companion-workspace__collapse-pane" title="隐藏会话列表"
              aria-label="隐藏会话列表" onClick={() => hidePane("sidebar")}><ChevronLeft size={14} /></button>}
        </div>
        <div className="companion-workspace__conversation-list">
          <button type="button" className="companion-workspace__new-conversation" onClick={() => void createConversation()}
            disabled={creating} aria-label="新建 B 对话"><Plus size={13} /><span>新建对话</span></button>
          {conversations.length === 0 && <p className="companion-workspace__sidebar-empty">还没有 B 对话。新建后可以直接向 B 提问或委托任务。</p>}
          {goalConversations.length > 0 && <div className="companion-workspace__sidebar-section">自主推进 · 按目标</div>}
          {goalConversations.filter((c) => !goalIsArchived(c.id)).map((conversation) => renderConversationRow(conversation, true))}
          {goalConversations.some((c) => goalIsArchived(c.id)) && <div className="companion-workspace__sidebar-section">目标历史</div>}
          {goalConversations.filter((c) => goalIsArchived(c.id)).map((conversation) => renderConversationRow(conversation, true))}
          {conversations.filter((c) => c.id === COMPANION_HOME_ID).map((c) => renderConversationRow(
            goalConversations.length ? { ...c, title: "历史自主记录" } : c, true))}
          {conversations.some((conversation) => conversation.id !== COMPANION_HOME_ID && !conversation.id.startsWith("companion:b:goal:")) && <div className="companion-workspace__sidebar-section">对话记录</div>}
          {conversations.filter((conversation) => conversation.id !== COMPANION_HOME_ID && !conversation.id.startsWith("companion:b:goal:"))
            .map((conversation) => renderConversationRow(conversation, false))}
        </div>
      </aside>

      {!sidebarCollapsed && <div className="companion-workspace__pane-resizer is-left" role="separator"
        aria-orientation="vertical" aria-label="拖动调整会话列表宽度" title="拖动调整会话列表宽度"
        onPointerDown={(event) => startPaneResize(event)} />}

      <section className="companion-workspace__chat" aria-label="与 B 的对话">
        <div className="companion-workspace__pane-head">
          <div className="companion-workspace__pane-heading"><span className="companion-workspace__avatar"><Bot size={17} /></span>
            <div><strong>B 智能体</strong><span>{current ? current.title : "选择或新建一段对话"}</span></div>
          </div>
          <div className="companion-workspace__head-actions">
            {/* B 头部 A 任务切换（REQ-143）：任务一多，一排按钮会互相挤压、把头部标题也顶掉，
                改成下拉选择——选中哪个就在浮层里看哪个任务。最小化后下拉仍在，
                旁边补一个展开按钮，所以「收起」不会丢入口。 */}
            {tasks.length > 0 && <label className="companion-workspace__task-select" data-status={selectedTask?.status}
              title={selectedTask ? `A 任务 ${tasks.length} 个 · 当前：${TASK_STATUS[selectedTask.status] ?? selectedTask.status}` : `A 任务 ${tasks.length} 个`}>
              <span className="companion-workspace__task-select-dot" aria-hidden="true" />
              <select aria-label="选择 A 任务" value={selectedTaskId ?? ""}
                onChange={(event) => openFloatTask(event.target.value || undefined)}>
                {!tasks.some((task) => task.task_id === selectedTaskId) && <option value="">选择 A 任务（{tasks.length}）</option>}
                {tasks.map((task) => <option key={task.task_id} value={task.task_id}>{task.title || task.objective}{(task.attempt ?? 1) > 1 ? ` · 第${task.attempt}次尝试` : ""}</option>)}
              </select>
              <ChevronDown size={13} aria-hidden="true" />
            </label>}
            {aFloatMinimized && tasks.length > 0 && <button type="button" className="companion-workspace__task-select-open"
              aria-label="展开 A 执行台" title="展开 A 执行台" onClick={() => openFloatTask()}><Maximize2 size={13} /></button>}
            {current && (isGlobalConversation ? <span className="companion-workspace__global-scope">全局 · A 按任务选择项目</span> : <label className="companion-workspace__project">
              <span>项目</span>
              <select value={current.projectBinding?.projectId ?? ""} disabled={binding || sending || projectLocked}
                onChange={(event) => void changeProject(event.target.value)} aria-label="对话项目">
                <option value="">无需项目 · 日常对话</option>
                {projects.map((project) => <option key={project.id} value={project.id}>{project.title}</option>)}
              </select><ChevronDown size={13} aria-hidden="true" />
            </label>)}
          </div>
        </div>
        {error && <div className="companion-workspace__error" role="alert">{error}<button type="button" onClick={() => setError("")} aria-label="关闭提示"><X size={14} /></button></div>}
        {isHomeConversation && current?.projectBinding && <div className="companion-workspace__project-notice" role="status">
          <FolderKanban size={17} aria-hidden="true" />
          <div><strong>旧版自主会话仍有项目绑定</strong><span>当前绑定项目为 {projects.find((project) => project.id === current.projectBinding?.projectId)?.title ?? current.projectBinding.projectId}。B 可查看已登记项目；新 A 任务会使用 B 为该任务选择的项目。</span></div>
        </div>}
        {(messageLoadError || taskLoadError || bTrace.error || aTrace.error || desireLoadError) && <div className="companion-workspace__connection" role="status">
          <strong>部分状态暂时无法更新，正在自动重连</strong>
          <span>已显示的记录会保留，恢复连接后继续更新。</span>
          <details><summary>查看连接详情</summary>{[messageLoadError, taskLoadError, desireLoadError,
            bTrace.error && `读取 B 执行过程失败：${bTrace.error}`, aTrace.error && `读取 A 执行过程失败：${aTrace.error}`]
            .filter(Boolean).map((text, i) => <p key={i}>{text}</p>)}</details>
        </div>}
        {current && !legacyOnly && <div className={`companion-workspace__desire ${desireOpen ? "is-open" : ""}`} role="status">
          {/* 单行状态条：设计稿只保留"目标一句话 + 状态"，细节收进展开区（REQ-139）。 */}
          <div className="companion-workspace__desire-bar">
            <span className="companion-workspace__desire-icon" aria-hidden="true"><Compass size={13} /></span>
            <strong className="companion-workspace__desire-label">自驱目标</strong>
            <span className="companion-workspace__desire-state">{desireState}</span>
            <span className="companion-workspace__desire-line" title={desireLine}>{desireLine}</span>
            {desire?.goal_agenda && <button type="button" className="companion-workspace__desire-expand"
              onClick={() => setGoalsOpen(true)}>管理目标{desire.goal_agenda.goals.some((g) => g.status === "proposed") ? " · 待确认" : ""}</button>}
            {desire?.desire_id && !desire.goal_agenda && !outdatedHost && !desireLoadError
              && <span className="companion-workspace__desire-tension">未满足 {Math.round(desire.tension * 100)}%</span>}
            {hasDesireDetail && <button type="button" className="companion-workspace__desire-expand"
              aria-expanded={desireOpen} aria-controls="companion-desire-detail"
              onClick={() => setDesireOpen((open) => !open)}>
              <ChevronDown size={13} aria-hidden="true" className={desireOpen ? "is-open" : ""} />
              {desireOpen ? "收起" : "详情"}
            </button>}
            {currentGoal && ["active", "paused"].includes(currentGoal.status) && !outdatedHost && !desireLoadError && <button type="button" role="switch" aria-label="当前目标自主推进" aria-checked={currentGoal.status === "active" && desire?.enabled}
              title="仅控制当前目标；停止会取消该目标正在运行的 B/A 任务，保留进度。"
              className="companion-workspace__drive-switch" disabled={controllingDesire || !desireScoped}
              onClick={() => void controlGoal()}>
              <span className="companion-workspace__drive-track" aria-hidden="true" />
              {controllingDesire ? "处理中…" : currentGoal.status === "active" && desire?.enabled ? "启用" : "停止"}
            </button>}
          </div>
          {desire?.enabled && desire.status !== "running" && desire.pause_reason && <p className="companion-workspace__desire-wait">
            {desire.pause_reason}{desire.execution_state === "scheduled" && desire.next_wake_at != null
              ? `（下次检查：${new Date(desire.next_wake_at * 1000).toLocaleString()}）` : ""}
          </p>}
          {desireOpen && hasDesireDetail && desireScoped && <div className="companion-workspace__desire-detail" id="companion-desire-detail">
            <p><strong>B 的长期欲望</strong><span>{desireState}</span></p>
            {desire?.why_now && <small>依据：{desire.why_now}</small>}
            {desire?.success_signal && <small>完成信号：{desire.success_signal}</small>}
            {desire?.goal_agenda && <small>已接收主智能体运行观察 {desire.goal_agenda.observation_count} 条 · 当前目标已运行 {desire.cycle_no} 轮</small>}
            {currentGoal && <small>开关仅控制当前目标。停止后保留对话、子任务和检查点，仍可与 B 对话。</small>}
            {desire?.desire_id && !desire.goal_agenda && <small>未满足程度（B 估计）：{Math.round(desire.tension * 100)}%</small>}
            {desire?.pause_reason && desire.pause_reason !== "用户停止" && desire.status === "running" && <small>当前等待：{desire.pause_reason}</small>}
            {!isGlobalConversation && <button type="button" onClick={() => setConversationId(COMPANION_HOME_ID)}>查看自主轨迹</button>}
          </div>}
        </div>}
        {current && !isGlobalConversation && !current.projectBinding && needsProjectSelection && <div className="companion-workspace__project-notice" role="status">
          <FolderKanban size={17} aria-hidden="true" />
          <div><strong>这段对话尚未绑定项目</strong><span>讨论普通问题可以继续；读取或修改项目文件前，请先选择项目。绑定从下一条消息开始生效。</span></div>
          {projects.length > 0 ? <select value="" disabled={binding || sending}
            onChange={(event) => void changeProject(event.target.value)} aria-label="为 B 对话选择项目">
            <option value="">选择项目…</option>
            {projects.map((project) => <option key={project.id} value={project.id}>{project.title}</option>)}
          </select> : <span className="companion-workspace__project-unavailable">{projectListState === "loading" ? "正在读取项目…" : projectListState === "error" ? "项目列表读取失败，请重开伙伴窗口后重试" : "暂无可选项目"}</span>}
        </div>}
        {oldUnboundTask && <div className="companion-workspace__project-notice is-followup" role="status">
          <FolderKanban size={17} aria-hidden="true" />
          <div><strong>项目已绑定</strong><span>之前无项目作用域的任务仍保持阻塞。请向 B 重新发送任务要求，新的执行才会使用当前项目。</span></div>
        </div>}
        <div className="companion-workspace__messages" aria-live="polite" ref={messagePane}
          onScroll={(event) => { const node = event.currentTarget; messageAtBottom.current = node.scrollHeight - node.scrollTop - node.clientHeight < 80; }}>
          {!current ? <div className="companion-workspace__empty"><Bot size={28} /><h2>从这里和 B 开始</h2><p>新建会话后可以给 B 发消息。B 的回复在中栏，交给 A 的任务显示在浮层执行台里。</p><button type="button" onClick={() => void createConversation()}>新建 B 对话</button></div>
            : bTimeline.length === 0 ? <div className="companion-workspace__empty"><MessageCircle size={27} /><h2>这段对话尚无消息</h2><p>{isGoalConversation ? "这里记录当前目标的分析和执行。你可以询问进度、补充要求，B 会在条件满足时持续推进。" : isHomeConversation ? "这里保留旧版自主运行记录。新目标的执行与沟通请进入各自的目标会话。" : "写下问题或任务。B 发给 A 的任务会显示在浮层执行台里。"}</p></div>
              : <>
                {bTimeline.length > bShownTimeline.length && <button type="button" className="companion-workspace__earlier"
                  onClick={() => {
                    messageAtBottom.current = false;
                    expandTimeline(messagePane.current, () => setBWindow((count) => count + TIMELINE_WINDOW));
                  }}>显示更早的 {bTimeline.length - bShownTimeline.length} 条</button>}
                {bShownTimeline.map((item) => item.type === "run"
                  ? <CompanionRunTrace key={item.run.run_id} run={item.run} events={bTrace.events[item.run.run_id] ?? NO_RUN_EVENTS} reviews={bTrace.reviews[item.run.run_id]} loading={!bTrace.events[item.run.run_id]} role="B" />
                  : <article key={item.message.message_id}
                    className={`companion-workspace__bubble ${item.message.sender === "user" ? "is-user" : item.message.sender === "agent_a" ? "is-a-report" : "is-b"}`}>
                    <div className="companion-workspace__message-meta"><strong>{item.message.sender === "user" ? "我" : item.message.sender === "agent_a" ? "A → B" : "B"}</strong><time>{timeLabel(item.message.created_at)}</time>{item.message.sender === "agent_a" && <span>{A_MESSAGE_KIND[item.message.kind] ?? "任务回复"} · 抄送给你</span>}</div>
                    <MessageBody content={item.message.sender === "agent_a" ? companionReportText(item.message.content) : item.message.content} />
                    {item.message.sender === "agent_a" && item.message.task_id && tasks.some((task) => task.task_id === item.message.task_id) && <button type="button" className="companion-workspace__task-link"
                      onClick={() => { setSelectedTaskId(item.message.task_id); setAFloatMinimized(false); }}>查看 B ↔ A 完整对话</button>}
                    {item.message.phase_id && currentGoal?.phase_id && item.message.phase_id !== currentGoal.phase_id && <small>历史阶段记录</small>}
                    {item.message.kind === "scope_changed" && <small>项目绑定已变更</small>}
                  </article>)}
              </>}
        </div>
        <div className="companion-workspace__composer">
          <textarea value={draft} disabled={!current || sending || legacyOnly} rows={3} placeholder={legacyOnly ? "历史记录只读，请进入对应目标会话" : current ? "给 B 发消息…" : "先新建一段 B 对话"}
            onChange={(event) => conversationId && setDrafts((previous) => ({ ...previous, [conversationId]: event.target.value }))}
            onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void sendMessage(); } }}
            aria-label="给 B 发消息" />
          <div className="companion-workspace__composer-foot"><span>Enter 发送 · Shift+Enter 换行</span>
            <button type="button" onClick={() => void sendMessage()} disabled={!current || !draft.trim() || sending || legacyOnly}>
              <Send size={15} />{sending ? "发送中" : "发送"}
            </button>
          </div>
          <div className="companion-workspace__composer-settings" aria-label="伙伴智能体模型设置">
            <span className="companion-workspace__settings-label">B / A 共用</span>
            <ReasoningSelector capabilities={llmCapabilities} value={reasoningEffort}
              onChange={(value) => void changeReasoningEffort(value)} disabled={!current || sending} />
            <ConversationLlmSelector placement="up" conversationId={conversationId} owner="companion" />
              <ConversationApprovalSelector
                placement="up"
                conversationId={conversationId}
                owner="companion"
              />
          </div>
        </div>
      </section>

      {/* A 执行台浮层（REQ-143）：不再占固定栏位，浮在 B 对话之上。
          缩略态把整块面板等比缩小，点一下才放大成可交互的原尺寸。 */}
      {!aFloatMinimized && <aside id="companion-task-pane"
        className={`companion-workspace__tasks companion-workspace__a-float ${aFloat.thumbnail ? "is-thumbnail" : ""} ${aFloatResizing ? "is-resizing" : ""}`}
        aria-label="B 与 A 的任务对话"
        style={{ right: aFloat.right, bottom: aFloat.bottom, width: aFloat.width, height: aFloat.height }}>
        <div className="companion-workspace__a-float-head" onPointerDown={startFloatDrag}>
          <span className="companion-workspace__task-icon"><Wrench size={15} /></span>
          <strong>A 执行台</strong>
          <span className="companion-workspace__a-float-state">{selectedTask ? TASK_STATUS[selectedTask.status] ?? selectedTask.status : "暂无 A 任务"}</span>
          <div className="companion-workspace__a-float-actions">
            <button type="button" className="companion-workspace__a-float-thumb"
              aria-pressed={aFloat.thumbnail} title={aFloat.thumbnail ? "放大到原尺寸" : "收成缩略图"}
              aria-label={aFloat.thumbnail ? "放大 A 执行台" : "收成缩略图"}
              onClick={() => setFloatThumbnail(!aFloat.thumbnail)}>
              {aFloat.thumbnail ? <Maximize2 size={13} /> : <Minimize2 size={13} />}
            </button>
            <button type="button" title="最小化到 B 头部任务栏" aria-label="最小化 A 执行台"
              onClick={() => setAFloatMinimized(true)}><Minus size={14} /></button>
          </div>
        </div>
        <div className="companion-workspace__a-float-body" ref={floatBody}
          onClick={aFloat.thumbnail ? () => setFloatThumbnail(false) : undefined}>
          <div className="companion-workspace__a-float-canvas" style={floatCanvasStyle}>
        {!selectedTask ? <div className="companion-workspace__task-empty"><MessageCircle size={25} /><strong>暂无 A 任务</strong><p>B 决定交给 A 后，任务目标和双方消息会出现在这里。</p></div> : <>
          {tasks.length > 1 && <div className="companion-workspace__task-list" aria-label="选择 A 任务">{tasks.map((task) => <button key={task.task_id} type="button" className={task.task_id === selectedTaskId ? "is-active" : ""} onClick={() => setSelectedTaskId(task.task_id)}>{task.title || task.objective}</button>)}</div>}
          <div className={`companion-workspace__task-summary ${taskBriefOpen ? "is-open" : ""}`}>
            {/* 单行任务条：状态 + 目标摘要一行高，完整目标与字段收进展开区（REQ-142）。 */}
            <div className="companion-workspace__task-bar">
              <span className="companion-workspace__task-status" role="status">{TASK_STATUS[selectedTask.status] ?? selectedTask.status}</span>
              <span className="companion-workspace__task-bar-line" title={selectedTask.objective}>{selectedTask.title || selectedTask.objective}</span>
              {["queued", "running", "waiting_for_b", "waiting_for_user"].includes(selectedTask.status) &&
                <button type="button" onClick={() => void controlTask("pause")} disabled={!!controllingTaskId} aria-label="停止 A/B 任务"><Pause size={13} />停止</button>}
              {["paused", "interrupted", "awaiting_auth"].includes(selectedTask.status) &&
                <button type="button" onClick={() => void controlTask("resume")} disabled={!!controllingTaskId} aria-label="继续 A/B 任务"><Play size={13} />{selectedTask.status === "interrupted" ? "核对后继续" : "继续"}</button>}
              <button type="button" className="companion-workspace__task-expand"
                aria-expanded={taskBriefOpen} aria-controls="companion-task-brief"
                onClick={() => setTaskBriefOpen((open) => !open)}>
                <ChevronDown size={13} aria-hidden="true" className={taskBriefOpen ? "is-open" : ""} />
                {taskBriefOpen ? "收起" : "详情"}
              </button>
            </div>
            {taskBriefOpen && <div className="companion-workspace__task-brief" id="companion-task-brief">
              <h2>{selectedTask.title || selectedTask.objective}</h2>
              <p><strong>任务目标</strong>{selectedTask.objective}</p>
              {(selectedTask.attempt ?? 1) > 1 && <p><strong>执行尝试</strong>第 {selectedTask.attempt} 次 · {selectedTask.retry_reason || "核对后重试"}</p>}
              <p><strong>来源</strong>{selectedTask.goal_source === "user" ? "用户长期目标" : selectedTask.goal_source === "default" ? "系统默认目标" : selectedTask.origin === "desire" ? "B 主动发起 · 长期目标" : "用户委托"}</p>
              <p><strong>项目</strong>{projects.find((project) => project.id === selectedTask.project_id)?.title ?? selectedTask.project_id ?? "未指定"}</p>
              <p><strong>完成信号</strong>{selectedTask.success_signal}</p>
              {selectedTask.status === "pausing" && <small>当前 A 轮次仍可能完成工具调用；结束后不会自动开始下一轮。</small>}
              {selectedTask.status === "interrupted" && <small>上次执行可能有未确认的外部结果。继续后 A 会先核对实际状态。</small>}
            </div>}
          </div>
          <div className="companion-workspace__task-messages" ref={taskMessagePane}
            onScroll={(event) => { const node = event.currentTarget; taskAtBottom.current = node.scrollHeight - node.scrollTop - node.clientHeight < 80; }}>
            {aTimeline.length > aShownTimeline.length && <button type="button" className="companion-workspace__earlier"
              onClick={() => {
                taskAtBottom.current = false;
                expandTimeline(taskMessagePane.current, () => setAWindow((count) => count + TIMELINE_WINDOW));
              }}>显示更早的 {aTimeline.length - aShownTimeline.length} 条</button>}
            {aShownTimeline.map((item) => item.type === "run"
              ? <CompanionRunTrace key={item.run.run_id} run={item.run} events={aTrace.events[item.run.run_id] ?? NO_RUN_EVENTS} reviews={aTrace.reviews[item.run.run_id]} loading={!aTrace.events[item.run.run_id]} role="A" />
              : <article key={item.message.message_id} className="companion-workspace__task-message"><div><strong>{item.message.sender === "agent_a" ? "A" : "B"}</strong><time>{timeLabel(item.message.created_at)}</time>{item.message.sender === "agent_a" && A_MESSAGE_KIND[item.message.kind] && <span>{A_MESSAGE_KIND[item.message.kind]}</span>}</div><MessageBody content={item.message.sender === "agent_a" ? companionReportText(item.message.content) : item.message.content} /></article>)}
            {aTimeline.length === 0 && <p className="companion-workspace__task-message-empty">正在读取任务消息…</p>}
          </div>
          <div className="companion-workspace__task-foot">这里显示 B 与 A 的消息，以及 A 每轮的思考和工具调用。</div>
        </>}
          </div>
        </div>
        <div className="companion-workspace__a-float-grip" role="separator" aria-orientation="horizontal"
          aria-label="拖动调整 A 执行台大小" title="拖动调整 A 执行台大小"
          onPointerDown={startFloatResize} />
      </aside>}
      {/* 左栏折叠后只在窗口边界留一条热区：鼠标滑到边界先临时滑出，移开 2 秒再收起（REQ-140）。
          键盘聚焦热区直接固定展开——键盘没有「滑过」这种临时状态。 */}
      {hiddenPanes.sidebar && sidebarCollapsed && <div className="companion-workspace__edge-reveal is-left" role="button" tabIndex={0}
        aria-label="滑出会话列表" title="滑出会话列表"
        onMouseEnter={() => peekPane("sidebar")} onFocus={() => pinPane("sidebar")} />}
      {renameTarget && <TextInputDialog
        title="重命名对话"
        value={renameValue}
        placeholder="给这段对话起个名字"
        confirmLabel="保存"
        cancelLabel="取消"
        busy={dialogBusy}
        onChange={setRenameValue}
        onConfirm={() => void submitRename()}
        onCancel={() => setRenameTarget(null)}
      />}
      {deleteTarget && <ConfirmDialog
        title="删除这段对话？"
        message={`「${deleteTarget.title}」会从对话记录中移除，无法恢复。`}
        confirmLabel="删除"
        cancelLabel="取消"
        busy={dialogBusy}
        onConfirm={() => void confirmDelete()}
        onCancel={() => setDeleteTarget(null)}
      />}
    </div>
      <AuthAttentionQueue items={pendingAuth} onResolved={(item) => setResolvedAuth((previous) => [...previous, item.auth.requestId])} />
    </div>
  );
}
