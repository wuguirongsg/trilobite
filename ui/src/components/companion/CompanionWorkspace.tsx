import { Bot, ChevronDown, MessageCircle, Pause, Play, Plus, Send, Wrench, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { activeConvs, bindConversationProject, getConvIndexSync, refreshConvIndex, unbindConversationProject, updateConvTitle } from "../agent/convStorage";
import type { ConvMeta } from "../agent/types";
import { api } from "../../lib/tauri";
import type { ProjectSummary } from "../../types";
import {
  controlCompanionTask, createCompanionBConversation, isBConversation, listCompanionMessages,
  listCompanionTasks, mergeCompanionMessages, submitCompanionUserMessage,
  type CompanionMessage, type CompanionTask,
} from "./companionMessagesClient";
import "./companionWorkspace.css";

const PAGE_SIZE = 500;
const POLL_MS = 1500;
const TASK_STATUS: Record<string, string> = {
  queued: "等待 A 执行", running: "A 正在执行", waiting_for_b: "等待 B 决策",
  waiting_for_user: "等待你的指示", pausing: "停止中 · 当前轮次结束后生效",
  paused: "已停止", completed: "已完成", blocked: "已阻塞",
  interrupted: "执行中断 · 请核对后继续", awaiting_auth: "等待授权",
};

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function timeLabel(seconds: number): string {
  return new Date(seconds * 1000).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
}

function MessageBody({ content }: { content: string }) {
  return <div className="companion-workspace__markdown"><ReactMarkdown remarkPlugins={[remarkGfm]}>{content}</ReactMarkdown></div>;
}

export default function CompanionWorkspace() {
  const [index, setIndex] = useState<ConvMeta[]>(() => getConvIndexSync());
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [messages, setMessages] = useState<CompanionMessage[]>([]);
  const [messageConversationId, setMessageConversationId] = useState<string | null>(null);
  const [tasks, setTasks] = useState<CompanionTask[]>([]);
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [taskMessages, setTaskMessages] = useState<CompanionMessage[]>([]);
  const [taskMessageId, setTaskMessageId] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [sending, setSending] = useState(false);
  const [creating, setCreating] = useState(false);
  const [binding, setBinding] = useState(false);
  const [controllingTaskId, setControllingTaskId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [taskPaneOpen, setTaskPaneOpen] = useState(false);
  const sendAttempt = useRef<{ conversationId: string; content: string; requestId: string } | null>(null);
  const selectedConversation = useRef<string | null>(conversationId);
  selectedConversation.current = conversationId;
  const userCursor = useRef(0);
  const taskCursor = useRef(0);
  const messagePane = useRef<HTMLDivElement>(null);
  const taskMessagePane = useRef<HTMLDivElement>(null);
  const messageAtBottom = useRef(true);
  const taskAtBottom = useRef(true);

  const conversations = useMemo(() => activeConvs(index)
    .filter(isBConversation)
    .sort((a, b) => b.updatedAt - a.updatedAt), [index]);
  const current = conversations.find((conversation) => conversation.id === conversationId);
  const selectedTask = tasks.find((task) => task.task_id === selectedTaskId);
  const visibleMessages = messageConversationId === conversationId ? messages : [];
  const visibleTaskMessages = taskMessageId === selectedTaskId ? taskMessages : [];
  const draft = conversationId ? drafts[conversationId] ?? "" : "";

  useEffect(() => {
    if (messageAtBottom.current && messagePane.current) {
      messagePane.current.scrollTop = messagePane.current.scrollHeight;
    }
  }, [visibleMessages.length, conversationId]);

  useEffect(() => {
    if (taskAtBottom.current && taskMessagePane.current) {
      taskMessagePane.current.scrollTop = taskMessagePane.current.scrollHeight;
    }
  }, [visibleTaskMessages.length, selectedTaskId]);

  useEffect(() => {
    let alive = true;
    const apply = (list: ConvMeta[]) => {
      if (!alive) return;
      setIndex([...list]);
      const available = activeConvs(list).filter(isBConversation);
      setConversationId((selected) =>
        selected && available.some((entry) => entry.id === selected)
          ? selected : available[0]?.id ?? null);
    };
    const onChanged = () => apply(getConvIndexSync());
    window.addEventListener("tlb:conv-index-changed", onChanged);
    void refreshConvIndex().then(apply);
    void api.listProjects().then((items) => {
      if (alive) setProjects(items);
    }).catch(() => {
      if (alive) setProjects([]);
    });
    return () => {
      alive = false;
      window.removeEventListener("tlb:conv-index-changed", onChanged);
    };
  }, []);

  useEffect(() => {
    setMessages([]);
    setMessageConversationId(null);
    setTasks([]);
    setSelectedTaskId(null);
    userCursor.current = 0;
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
    if (!conversationId || !current || current.companionBStarted || binding || sending) return;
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
          <div><strong>我的对话</strong><span>与 B 智能体</span></div>
          <button type="button" className="companion-workspace__icon-button" onClick={() => void createConversation()}
            disabled={creating} aria-label="新建 B 对话" title="新建 B 对话"><Plus size={17} /></button>
        </div>
        <div className="companion-workspace__conversation-list">
          {conversations.length === 0 && <p className="companion-workspace__sidebar-empty">还没有 B 对话。新建后可以直接向 B 提问或委托任务。</p>}
          {conversations.map((conversation) => (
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
            {current && <label className="companion-workspace__project">
              <span>项目</span>
              <select value={current.projectBinding?.projectId ?? ""} disabled={binding || sending || current.companionBStarted}
                onChange={(event) => void changeProject(event.target.value)} aria-label="对话项目">
                <option value="">未绑定</option>
                {projects.map((project) => <option key={project.id} value={project.id}>{project.title}</option>)}
              </select><ChevronDown size={13} aria-hidden="true" />
            </label>}
            <button type="button" className="companion-workspace__task-toggle" onClick={() => setTaskPaneOpen((open) => !open)}
              aria-expanded={taskPaneOpen} aria-controls="companion-task-pane">A 任务 {tasks.length ? `· ${tasks.length}` : ""}</button>
          </div>
        </div>
        {error && <div className="companion-workspace__error" role="alert">{error}<button type="button" onClick={() => setError("")} aria-label="关闭提示"><X size={14} /></button></div>}
        <div className="companion-workspace__messages" aria-live="polite" ref={messagePane}
          onScroll={(event) => { const node = event.currentTarget; messageAtBottom.current = node.scrollHeight - node.scrollTop - node.clientHeight < 80; }}>
          {!current ? <div className="companion-workspace__empty"><Bot size={28} /><h2>从这里和 B 开始</h2><p>新建会话后可以给 B 发消息。B 的回复与交给 A 的任务会分别显示在中栏和右栏。</p><button type="button" onClick={() => void createConversation()}>新建 B 对话</button></div>
            : visibleMessages.length === 0 ? <div className="companion-workspace__empty"><MessageCircle size={27} /><h2>这段对话尚无消息</h2><p>写下问题或任务。B 发给 A 的任务会显示在右侧。</p></div>
              : visibleMessages.map((message) => <article key={message.message_id}
                className={`companion-workspace__bubble ${message.sender === "user" ? "is-user" : "is-b"}`}>
                <div className="companion-workspace__message-meta"><strong>{message.sender === "user" ? "我" : "B"}</strong><time>{timeLabel(message.created_at)}</time></div>
                <MessageBody content={message.content} />
                {message.kind === "scope_changed" && <small>项目绑定已变更</small>}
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
        </div>
      </section>

      <aside id="companion-task-pane" className={`companion-workspace__tasks ${taskPaneOpen ? "is-open" : ""}`} aria-label="B 与 A 的任务对话">
        <div className="companion-workspace__pane-head"><div className="companion-workspace__pane-heading"><span className="companion-workspace__task-icon"><Wrench size={17} /></span><div><strong>B ↔ A</strong><span>任务对话与执行状态</span></div></div>
          <button type="button" className="companion-workspace__close-tasks" onClick={() => setTaskPaneOpen(false)} aria-label="收起 A 任务"><X size={16} /></button>
        </div>
        {!selectedTask ? <div className="companion-workspace__task-empty"><MessageCircle size={25} /><strong>暂无 A 任务</strong><p>B 决定交给 A 后，任务目标和双方消息会出现在这里。</p></div> : <>
          {tasks.length > 1 && <div className="companion-workspace__task-list" aria-label="选择 A 任务">{tasks.map((task) => <button key={task.task_id} type="button" className={task.task_id === selectedTaskId ? "is-active" : ""} onClick={() => setSelectedTaskId(task.task_id)}>{task.objective}</button>)}</div>}
          <div className="companion-workspace__task-summary">
            <div className="companion-workspace__task-controls">
              <span className="companion-workspace__task-status" role="status">{TASK_STATUS[selectedTask.status] ?? selectedTask.status}</span>
              {["queued", "running", "waiting_for_b"].includes(selectedTask.status) &&
                <button type="button" onClick={() => void controlTask("pause")} disabled={!!controllingTaskId} aria-label="停止 A/B 任务"><Pause size={13} />停止</button>}
              {["paused", "interrupted", "awaiting_auth"].includes(selectedTask.status) &&
                <button type="button" onClick={() => void controlTask("resume")} disabled={!!controllingTaskId} aria-label="继续 A/B 任务"><Play size={13} />{selectedTask.status === "interrupted" ? "核对后继续" : "继续"}</button>}
            </div>
            <h2>{selectedTask.objective}</h2><p><strong>完成信号</strong>{selectedTask.success_signal}</p>
            {selectedTask.status === "pausing" && <small>当前 A 轮次仍可能完成工具调用；结束后不会自动开始下一轮。</small>}
            {selectedTask.status === "interrupted" && <small>上次执行可能有未确认的外部结果。继续后 A 会先核对实际状态。</small>}
          </div>
          <div className="companion-workspace__task-messages" ref={taskMessagePane}
            onScroll={(event) => { const node = event.currentTarget; taskAtBottom.current = node.scrollHeight - node.scrollTop - node.clientHeight < 80; }}>
            {visibleTaskMessages.map((message) => <article key={message.message_id} className="companion-workspace__task-message"><div><strong>{message.sender === "agent_a" ? "A" : "B"}</strong><time>{timeLabel(message.created_at)}</time></div><MessageBody content={message.content} /></article>)}
            {visibleTaskMessages.length === 0 && <p className="companion-workspace__task-message-empty">正在读取任务消息…</p>}
          </div>
          <div className="companion-workspace__task-foot">A 与 B 的消息显示在这里；工具调用记录在对应执行轮次中。</div>
        </>}
      </aside>
    </div>
  );
}
