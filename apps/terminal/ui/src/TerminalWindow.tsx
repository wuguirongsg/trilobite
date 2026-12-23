import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronUp, CircleHelp, Columns2, Laptop, LoaderCircle, Minus, Plus, Search, SquareTerminal, X } from "lucide-react";
import { terminalSessions } from "./sessions";
import "@xterm/xterm/css/xterm.css";
import "./terminal.css";

export default function TerminalWindow() {
  const [state, setState] = useState(terminalSessions.state);
  const [busy, setBusy] = useState(false);
  const [sidebar, setSidebar] = useState(true);
  const [searching, setSearching] = useState(false);
  const [query, setQuery] = useState("");
  const [found, setFound] = useState(true);
  const [operationError, setOperationError] = useState("");
  const viewport = useRef<HTMLDivElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const current = state.tabs.find(tab => tab.info.session_id === state.active);
  const run = async (action: () => Promise<unknown>) => {
    setBusy(true); setOperationError("");
    try { await action(); } catch (reason) { setOperationError(String(reason)); } finally { setBusy(false); }
  };
  useEffect(() => {
    const unsubscribe = terminalSessions.subscribe(() => setState(terminalSessions.state()));
    const detach = terminalSessions.attach(viewport.current!);
    void terminalSessions.initialize().catch(reason => setOperationError(String(reason)));
    return () => { unsubscribe(); detach(); };
  }, []);
  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey)) return;
      if (event.key.toLowerCase() === "f") { event.preventDefault(); setSearching(true); }
      else if (event.key.toLowerCase() === "t") { event.preventDefault(); void run(() => terminalSessions.create()); }
      else if (["+", "=", "-", "0"].includes(event.key)) {
        event.preventDefault(); terminalSessions.zoom(event.key === "0" ? 0 : event.key === "-" ? -1 : 1);
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, []);
  useEffect(() => { if (searching) searchInput.current?.focus(); }, [searching]);
  const search = (backwards = false) => setFound(!query || terminalSessions.search(query, backwards));

  return <div className={`terminal-app ${sidebar ? "" : "sidebar-hidden"}`}>
    <aside className="terminal-sidebar" aria-label="终端连接">
      <div className="terminal-brand"><SquareTerminal size={21} /><strong>Trilobite 终端</strong></div>
      <button className="terminal-primary" disabled={busy} onClick={() => void run(() => terminalSessions.create())}>
        {busy ? <LoaderCircle size={16} className="terminal-spin" /> : <Plus size={16} />}新建本地终端
      </button>
      <h2>连接</h2>
      <button className="terminal-connection" onClick={() => void run(() => terminalSessions.create())} disabled={busy}>
        <Laptop size={17} /><span>本机<span className="terminal-secondary">系统默认 Shell</span></span><Plus size={14} />
      </button>
      <div className="terminal-coming"><span>远程 SSH</span><span>后续接入</span></div>
      <div className="terminal-sidebar-bottom">
        <CircleHelp size={16} />
        <p>与主智能体对话，操作同一终端。<br />关闭窗口保留会话；关闭标签结束会话。</p>
      </div>
    </aside>
    <main className="terminal-main">
      <header className="terminal-toolbar">
        <button className="terminal-icon" aria-label={sidebar ? "收起连接栏" : "显示连接栏"} title="连接栏" onClick={() => setSidebar(!sidebar)}><Columns2 size={17} /></button>
        <div className="terminal-tabs" role="tablist" aria-label="终端会话">
          {state.tabs.map((tab, i) => <div className={`terminal-tab ${tab.info.session_id === state.active ? "selected" : ""}`} key={tab.info.session_id}>
            <button role="tab" aria-selected={tab.info.session_id === state.active} onClick={() => terminalSessions.activate(tab.info.session_id)}>
              <SquareTerminal size={14} /><span title={tab.info.session_id}>{tab.info.title} · {tab.info.session_id.slice(0, 6)}</span>{tab.info.closed && <span className="terminal-tab-exited">已退出</span>}
            </button>
            <button className="terminal-tab-close" aria-label={`结束终端 ${i + 1}`} title="结束此终端会话" disabled={busy} onClick={() => void run(() => terminalSessions.close(tab.info.session_id))}><X size={13} /></button>
          </div>)}
        </div>
        <button className="terminal-icon" aria-label="新建终端" title="新建终端 · ⌘/Ctrl T" disabled={busy} onClick={() => void run(() => terminalSessions.create())}><Plus size={17} /></button>
        <button className="terminal-icon" aria-label="搜索终端输出" title="搜索 · ⌘/Ctrl F" onClick={() => setSearching(!searching)}><Search size={17} /></button>
      </header>
      {(state.error || operationError) && <div className="terminal-error" role="alert"><span>{operationError || state.error}</span><button className="terminal-icon" aria-label="关闭错误提示" onClick={() => { setOperationError(""); terminalSessions.clearError(); }}><X size={15} /></button></div>}
      {searching && <form className="terminal-search" onSubmit={event => { event.preventDefault(); search(); }}>
        <Search size={15} /><input ref={searchInput} aria-label="搜索内容" placeholder="搜索终端输出" value={query} onChange={event => { setQuery(event.target.value); setFound(true); }} onKeyDown={event => { if (event.key === "Escape") setSearching(false); }} />
        {!found && <span role="status">未找到</span>}
        <button type="button" className="terminal-icon" aria-label="上一个匹配" onClick={() => search(true)}><ChevronUp size={16} /></button>
        <button type="submit" className="terminal-icon" aria-label="下一个匹配"><ChevronDown size={16} /></button>
        <button type="button" className="terminal-icon" aria-label="关闭搜索" onClick={() => setSearching(false)}><X size={15} /></button>
      </form>}
      <div className="terminal-viewport" ref={viewport} />
      {state.tabs.length === 0 && <div className="terminal-empty">
        <SquareTerminal size={34} strokeWidth={1.3} />
        <h1>{state.orphans.length ? "窗口已重新加载" : "打开一个终端"}</h1>
        <p>{state.orphans.length ? "旧会话仍在运行，屏幕状态无法恢复。可以结束旧会话并重新开始。" : "在本机工作，或让主智能体与你共同操作。"}</p>
        <button className="terminal-primary" disabled={busy} onClick={() => void run(() => state.orphans.length ? terminalSessions.discardOrphans() : terminalSessions.create())}>{state.orphans.length ? "结束旧会话并新建" : "新建本地终端"}</button>
      </div>}
      <footer className="terminal-status">
        <div className="terminal-target"><Laptop size={13} /><span title="启动目录，当前路径以 Shell 为准">{current ? `启动于 ${current.info.cwd}` : "本机"}</span></div>
        {current && <><span className="terminal-renderer" title="实际硬件加速情况取决于系统与显卡">{current.renderer}</span><span className={`terminal-owner ${current.info.control === "agent" ? "agent" : ""}`}>{current.info.closed ? `已退出${current.exitCode !== undefined && current.exitCode >= 0 ? ` · ${current.exitCode}` : ""}` : current.info.control === "agent" ? "Agent 操作中" : "用户操作"}</span>
          <button className="terminal-handover" disabled={busy || current.info.closed} onClick={() => void run(() => terminalSessions.control(current.info.session_id, current.info.control === "agent" ? "human" : "agent"))}>{current.info.control === "agent" ? "我来接管" : "交给主智能体"}</button></>}
        <button className="terminal-icon" aria-label="缩小终端字体" onClick={() => terminalSessions.zoom(-1)}><Minus size={13} /></button>
        <button className="terminal-icon" aria-label="放大终端字体" onClick={() => terminalSessions.zoom(1)}><Plus size={13} /></button>
      </footer>
    </main>
  </div>;
}
