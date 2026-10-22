import { Bot, ChevronDown, FolderKanban, MessageCircle, Pause, Play, Plus, Send, Wrench, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { activeConvs, bindConversationProject, getConvIndexSync, refreshConvIndex, unbindConversationProject, updateConvTitle } from "../agent/convStorage";
import type { ConvMeta } from "../agent/types";
import { api } from "../../lib/tauri";
import type { ActiveLlm, ConversationLlmOverride, ReasoningEffort } from "../../lib/tauri";
import { getLlmCapabilities, resolveSidecarPort, type LlmCapabilities } from "../../lib/sidecar";
import type { ProjectSummary } from "../../types";
import { AuthAttentionQueue, type AuthAttentionItem } from "../agent/AuthAttentionQueue";
import { ConversationLlmSelector } from "../agent/ConversationLlmSelector";
import { ConversationApprovalSelector } from "../agent/ConversationApprovalSelector";
import { ReasoningSelector } from "../agent/ReasoningSelector";
import { CompanionRunTrace, unresolvedAuthEvents, useCompanionRunTrace } from "./CompanionRunTrace";
import {
  COMPANION_HOME_ID, controlCompanionDesire, controlCompanionTask, createCompanionBConversation,
  ensureCompanionBHome, getCompanionDesire, isBConversation, listCompanionAReplies, listCompanionMessages,
  listCompanionTasks, mergeCompanionMessages, submitCompanionUserMessage,
  type CompanionDesire, type CompanionMessage, type CompanionTask,
} from "./companionMessagesClient";
import "./companionWorkspace.css";
import { companionReportText } from "./companionReport";

const PAGE_SIZE = 500;
const POLL_MS = 1500;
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

function timeLabel(seconds: number): string {
  return new Date(seconds * 1000).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
}

function MessageBody({ content }: { content: string }) {
  return <div className="companion-workspace__markdown"><ReactMarkdown remarkPlugins={[remarkGfm]}>{content}</ReactMarkdown></div>;
}

function timeline(messages: CompanionMessage[], runs: ReturnType<typeof useCompanionRunTrace>["runs"]) {
  return [
    ...messages.map((message) => ({ type: "message" as const, time: message.created_at, message })),
    ...runs.map((run) => ({ type: "run" as const, time: run.created_at, run })),
  ].sort((a, b) => a.time - b.time || (a.type === b.type ? 0 : a.type === "message" ? -1 : 1));
}

export default function CompanionWorkspace() {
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
  const [taskPaneOpen, setTaskPaneOpen] = useState(false);
  const [activeLlm, setActiveLlm] = useState<ActiveLlm | null>(null);
  const [llmCapabilities, setLlmCapabilities] = useState<LlmCapabilities | null>(null);
  const [reasoningEffort, setReasoningEffort] = useState<ReasoningEffort>("provider_default");
  const [sidecarPort, setSidecarPort] = useState<number | null>(null);
  const [resolvedAuth, setResolvedAuth] = useState<string[]>([]);
  const sendAttempt = useRef<{ conversationId: string; content: string; requestId: string } | null>(null);
  const selectedConversation = useRef<string | null>(conversationId);
  selectedConversation.current = conversationId;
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
  const latestUserMessage = [...visibleMessages].reverse().find((message) => message.sender === "user");
  const needsProjectSelection = Boolean(latestUserMessage && bTrace.runs.some((run) =>
    run.turn_id === `b:${latestUserMessage.message_id}`
      && bTrace.events[run.run_id]?.some((event) => event.type === "project_selection_required")));
  const bTimeline = useMemo(() => timeline([...visibleMessages, ...visibleAReplies], bTrace.runs),
    [visibleMessages, visibleAReplies, bTrace.runs]);
  const aTimeline = useMemo(() => timeline(visibleTaskMessages, aTrace.runs), [visibleTaskMessages, aTrace.runs]);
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
    setDesire(null);
    setDesireLoadError("");
    if (!conversationId || outdatedHost) return;
    let active = true;
    const refresh = async () => {
      try {
        const next = await getCompanionDesire();
        if (active) { setDesire(next); setDesireLoadError(""); }
      } catch (cause) {
        if (!active) return;
        if (isMissingHostCommand(cause)) setOutdatedHost(true);
        else setDesireLoadError(`读取 B 自主状态失败：${errorText(cause)}`);
      }
    };
    void refresh();
    const interval = window.setInterval(() => void refresh(), POLL_MS);
    return () => { active = false; window.clearInterval(interval); };
  }, [conversationId, outdatedHost]);

  async function controlDesire(action: "pause" | "resume") {
    if (controllingDesire) return;
    setControllingDesire(true);
    try {
      setDesire(await controlCompanionDesire(action));
    } catch (cause) {
      setError(`调整 B 自主状态失败：${errorText(cause)}`);
    } finally {
      setControllingDesire(false);
    }
  }

  useEffect(() => {
    setMessages([]);
    setMessageConversationId(null);
    setAReplies([]);
    setReplyConversationId(null);
    setTasks([]);
    setSelectedTaskId(null);
    userCursor.current = 0;
    aReplyCursor.current = 0;
    messageAtBottom.current = true;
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
        setTasks(nextTasks);
        setSelectedTaskId((selected) => selected && nextTasks.some((task) => task.task_id === selected)
          ? selected : nextTasks[0]?.task_id ?? null);
        setError((previous) => previous.startsWith("读取") ? "" : previous);
      } catch (cause) {
        if (active) setError(`读取会话失败：${errorText(cause)}`);
      } finally {
        reading = false;
      }
    };
    void refresh();
    const interval = window.setInterval(() => void refresh(), POLL_MS);
    return () => { active = false; window.clearInterval(interval); };
  }, [conversationId]);

  useEffect(() => {
    setTaskMessages([]);
    setTaskMessageId(null);
    taskCursor.current = 0;
    taskAtBottom.current = true;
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
      } catch (cause) {
        if (active) setError(`读取 A 任务失败：${errorText(cause)}`);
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
    if (!conversationId || !draft.trim() || sending) return;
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
      if (current?.title === "新对话") void updateConvTitle(conversationId, content.slice(0, 30));
      else void refreshConvIndex();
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

  return (
    <div className="companion-workspace">
      <aside className="companion-workspace__sidebar" aria-label="与 B 的会话列表">
        <div className="companion-workspace__sidebar-head">
          <div><strong>我的对话</strong><span>与 B 智能体协作</span></div>
        </div>
        <div className="companion-workspace__conversation-list">
          <button type="button" className="companion-workspace__new-conversation" onClick={() => void createConversation()}
            disabled={creating} aria-label="新建 B 对话"><Plus size={16} /><span>新建对话</span></button>
          {conversations.length === 0 && <p className="companion-workspace__sidebar-empty">还没有 B 对话。新建后可以直接向 B 提问或委托任务。</p>}
          {conversations.some((conversation) => conversation.id === COMPANION_HOME_ID) && <div className="companion-workspace__sidebar-section">自主推进</div>}
          {conversations.filter((conversation) => conversation.id === COMPANION_HOME_ID).map((conversation) => (
            <button key={conversation.id} type="button" title={conversation.title}
              className={`companion-workspace__conversation is-home ${conversation.id === conversationId ? "is-active" : ""}`}
              onClick={() => setConversationId(conversation.id)}>
              <Bot size={16} aria-hidden="true" />
              <span>{conversation.title}</span>
            </button>
          ))}
          {conversations.some((conversation) => conversation.id !== COMPANION_HOME_ID) && <div className="companion-workspace__sidebar-section">对话记录</div>}
          {conversations.filter((conversation) => conversation.id !== COMPANION_HOME_ID).map((conversation) => (
            <button key={conversation.id} type="button" title={conversation.title}
              className={`companion-workspace__conversation ${conversation.id === conversationId ? "is-active" : ""}`}
              onClick={() => setConversationId(conversation.id)}>
              <MessageCircle size={16} aria-hidden="true" />
              <span>{conversation.title}</span>
            </button>
          ))}
        </div>
      </aside>

      <section className="companion-workspace__chat" aria-label="与 B 的对话">
        <div className="companion-workspace__pane-head">
          <div className="companion-workspace__pane-heading"><span className="companion-workspace__avatar"><Bot size={17} /></span>
            <div><strong>B 智能体</strong><span>{current ? current.title : "选择或新建一段对话"}</span></div>
          </div>
          <div className="companion-workspace__head-actions">
            {current && (isHomeConversation ? <span className="companion-workspace__global-scope">全局 · A 按任务选择项目</span> : <label className="companion-workspace__project">
              <span>项目</span>
              <select value={current.projectBinding?.projectId ?? ""} disabled={binding || sending || projectLocked}
                onChange={(event) => void changeProject(event.target.value)} aria-label="对话项目">
                <option value="">无需项目 · 日常对话</option>
                {projects.map((project) => <option key={project.id} value={project.id}>{project.title}</option>)}
              </select><ChevronDown size={13} aria-hidden="true" />
            </label>)}
            <button type="button" className="companion-workspace__task-toggle" onClick={() => setTaskPaneOpen((open) => !open)}
              aria-expanded={taskPaneOpen} aria-controls="companion-task-pane">A 任务 {tasks.length ? `· ${tasks.length}` : ""}</button>
          </div>
        </div>
        {error && <div className="companion-workspace__error" role="alert">{error}<button type="button" onClick={() => setError("")} aria-label="关闭提示"><X size={14} /></button></div>}
        {isHomeConversation && current?.projectBinding && <div className="companion-workspace__project-notice" role="status">
          <FolderKanban size={17} aria-hidden="true" />
          <div><strong>旧版自主会话仍有项目绑定</strong><span>当前绑定项目为 {projects.find((project) => project.id === current.projectBinding?.projectId)?.title ?? current.projectBinding.projectId}。B 可查看已登记项目；新 A 任务会使用 B 为该任务选择的项目。</span></div>
        </div>}
        {bTrace.error && <div className="companion-workspace__error" role="alert">读取 B 执行过程失败：{bTrace.error}</div>}
        {current && <div className="companion-workspace__desire" role="status">
          <div className="companion-workspace__desire-text"><strong>B 的长期欲望 <em>· {outdatedHost || desireLoadError ? "状态未连接" : !desire ? "正在读取" : !desire.enabled ? "已停止" : desire.status === "running" ? "正在推进" : desire.status === "active" ? "等待下一轮" : desire.status === "paused" ? "等待触发" : desire.status === "satisfied" ? "目标已满足" : "暂无目标"}</em></strong>
            <span>{outdatedHost ? OUTDATED_HOST_MESSAGE : desireLoadError || (desire?.statement ? `当前目标：${desire.statement}` : desire ? "B 正在观察已授权的环境；有足够依据时会形成目标。" : "正在连接 B 的自主状态…")}</span>
            {(desire?.why_now || desire?.success_signal || desire?.desire_id || (desire?.pause_reason && desire.pause_reason !== "用户停止")) && <details className="companion-workspace__desire-details"><summary>查看目标依据与状态</summary>
              {desire?.why_now && <small>依据：{desire.why_now}</small>}
              {desire?.success_signal && <small>完成信号：{desire.success_signal}</small>}
              {desire?.desire_id && <small>未满足程度（B 估计）：{Math.round(desire.tension * 100)}%</small>}
              {desire?.pause_reason && desire.pause_reason !== "用户停止" && <small>当前等待：{desire.pause_reason}</small>}
            </details>}
          </div>
          <div className="companion-workspace__desire-actions">
            {conversationId !== COMPANION_HOME_ID && <button type="button" onClick={() => setConversationId(COMPANION_HOME_ID)}>查看自主轨迹</button>}
            {desire && !outdatedHost && !desireLoadError && <button type="button" role="switch" aria-label="B 自主运行" aria-checked={desire.enabled}
              className="companion-workspace__drive-switch" disabled={controllingDesire}
              onClick={() => void controlDesire(desire.enabled ? "pause" : "resume")}>
              <span className="companion-workspace__drive-track" aria-hidden="true" />
              {desire.enabled ? "启用" : "停止"}
            </button>}
          </div>
        </div>}
        {current && !isHomeConversation && !current.projectBinding && needsProjectSelection && <div className="companion-workspace__project-notice" role="status">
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
          {!current ? <div className="companion-workspace__empty"><Bot size={28} /><h2>从这里和 B 开始</h2><p>新建会话后可以给 B 发消息。B 的回复与交给 A 的任务会分别显示在中栏和右栏。</p><button type="button" onClick={() => void createConversation()}>新建 B 对话</button></div>
            : bTimeline.length === 0 ? <div className="companion-workspace__empty"><MessageCircle size={27} /><h2>这段对话尚无消息</h2><p>{isHomeConversation ? "B 会根据已登记项目的线索形成目标；你也可以随时给 B 发消息。" : "写下问题或任务。B 发给 A 的任务会显示在右侧。"}</p></div>
              : bTimeline.map((item) => item.type === "run"
                ? <CompanionRunTrace key={item.run.run_id} run={item.run} events={bTrace.events[item.run.run_id] ?? []} role="B" />
                : <article key={item.message.message_id}
                  className={`companion-workspace__bubble ${item.message.sender === "user" ? "is-user" : item.message.sender === "agent_a" ? "is-a-report" : "is-b"}`}>
                  <div className="companion-workspace__message-meta"><strong>{item.message.sender === "user" ? "我" : item.message.sender === "agent_a" ? "A → B" : "B"}</strong><time>{timeLabel(item.message.created_at)}</time>{item.message.sender === "agent_a" && <span>{A_MESSAGE_KIND[item.message.kind] ?? "任务回复"} · 抄送给你</span>}</div>
                  <MessageBody content={item.message.sender === "agent_a" ? companionReportText(item.message.content) : item.message.content} />
                  {item.message.sender === "agent_a" && item.message.task_id && tasks.some((task) => task.task_id === item.message.task_id) && <button type="button" className="companion-workspace__task-link"
                    onClick={() => { setSelectedTaskId(item.message.task_id); setTaskPaneOpen(true); }}>查看 B ↔ A 完整对话</button>}
                  {item.message.kind === "scope_changed" && <small>项目绑定已变更</small>}
                </article>)}
        </div>
        <div className="companion-workspace__composer">
          <textarea value={draft} disabled={!current || sending} rows={3} placeholder={current ? "给 B 发消息…" : "先新建一段 B 对话"}
            onChange={(event) => conversationId && setDrafts((previous) => ({ ...previous, [conversationId]: event.target.value }))}
            onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void sendMessage(); } }}
            aria-label="给 B 发消息" />
          <div className="companion-workspace__composer-foot"><span>Enter 发送 · Shift+Enter 换行</span>
            <button type="button" onClick={() => void sendMessage()} disabled={!current || !draft.trim() || sending}>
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

      <aside id="companion-task-pane" className={`companion-workspace__tasks ${taskPaneOpen ? "is-open" : ""}`} aria-label="B 与 A 的任务对话">
        <div className="companion-workspace__pane-head"><div className="companion-workspace__pane-heading"><span className="companion-workspace__task-icon"><Wrench size={17} /></span><div><strong>A 执行台</strong><span>B ↔ A · 任务对话与执行状态</span></div></div>
          <button type="button" className="companion-workspace__close-tasks" onClick={() => setTaskPaneOpen(false)} aria-label="收起 A 任务"><X size={16} /></button>
        </div>
        {!selectedTask ? <div className="companion-workspace__task-empty"><MessageCircle size={25} /><strong>暂无 A 任务</strong><p>B 决定交给 A 后，任务目标和双方消息会出现在这里。</p></div> : <>
          {tasks.length > 1 && <div className="companion-workspace__task-list" aria-label="选择 A 任务">{tasks.map((task) => <button key={task.task_id} type="button" className={task.task_id === selectedTaskId ? "is-active" : ""} onClick={() => setSelectedTaskId(task.task_id)}>{task.objective}</button>)}</div>}
          <div className="companion-workspace__task-summary">
            <div className="companion-workspace__task-controls">
              <span className="companion-workspace__task-status" role="status">{TASK_STATUS[selectedTask.status] ?? selectedTask.status}</span>
              {["queued", "running", "waiting_for_b", "waiting_for_user"].includes(selectedTask.status) &&
                <button type="button" onClick={() => void controlTask("pause")} disabled={!!controllingTaskId} aria-label="停止 A/B 任务"><Pause size={13} />停止</button>}
              {["paused", "interrupted", "awaiting_auth"].includes(selectedTask.status) &&
                <button type="button" onClick={() => void controlTask("resume")} disabled={!!controllingTaskId} aria-label="继续 A/B 任务"><Play size={13} />{selectedTask.status === "interrupted" ? "核对后继续" : "继续"}</button>}
            </div>
            <h2>{selectedTask.objective}</h2>
            <p><strong>来源</strong>{selectedTask.origin === "desire" ? "B 主动发起 · 长期目标" : "用户委托"}</p>
            <p><strong>项目</strong>{projects.find((project) => project.id === selectedTask.project_id)?.title ?? selectedTask.project_id ?? "未指定"}</p>
            <p><strong>完成信号</strong>{selectedTask.success_signal}</p>
            {selectedTask.status === "pausing" && <small>当前 A 轮次仍可能完成工具调用；结束后不会自动开始下一轮。</small>}
            {selectedTask.status === "interrupted" && <small>上次执行可能有未确认的外部结果。继续后 A 会先核对实际状态。</small>}
          </div>
          <div className="companion-workspace__task-messages" ref={taskMessagePane}
            onScroll={(event) => { const node = event.currentTarget; taskAtBottom.current = node.scrollHeight - node.scrollTop - node.clientHeight < 80; }}>
            {aTrace.error && <div className="companion-workspace__error" role="alert">读取 A 执行过程失败：{aTrace.error}</div>}
            {aTimeline.map((item) => item.type === "run"
              ? <CompanionRunTrace key={item.run.run_id} run={item.run} events={aTrace.events[item.run.run_id] ?? []} role="A" />
              : <article key={item.message.message_id} className="companion-workspace__task-message"><div><strong>{item.message.sender === "agent_a" ? "A" : "B"}</strong><time>{timeLabel(item.message.created_at)}</time>{item.message.sender === "agent_a" && A_MESSAGE_KIND[item.message.kind] && <span>{A_MESSAGE_KIND[item.message.kind]}</span>}</div><MessageBody content={item.message.sender === "agent_a" ? companionReportText(item.message.content) : item.message.content} /></article>)}
            {aTimeline.length === 0 && <p className="companion-workspace__task-message-empty">正在读取任务消息…</p>}
          </div>
          <div className="companion-workspace__task-foot">这里显示 B 与 A 的消息，以及 A 每轮的思考和工具调用。</div>
        </>}
      </aside>
      <AuthAttentionQueue items={pendingAuth} onResolved={(item) => setResolvedAuth((previous) => [...previous, item.auth.requestId])} />
    </div>
  );
}
