import { Channel, invoke } from "@tauri-apps/api/core";
import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import { SearchAddon } from "@xterm/addon-search";
import { WebglAddon } from "@xterm/addon-webgl";

export interface SessionInfo {
  session_id: string; title: string; cwd: string;
  control: "human" | "agent"; epoch: number; closed: boolean;
}
export interface TerminalTab {
  info: SessionInfo; term: Terminal; element: HTMLDivElement;
  fit: FitAddon; search: SearchAddon; channel: Channel<ArrayBuffer>;
  webgl?: WebglAddon; renderer: string; seq: number;
  ackTimer?: ReturnType<typeof setTimeout>; input: Promise<void>;
  disposed: boolean; exitCode?: number; resizing?: boolean; resizeVersion?: number;
}

const sessions = new Map<string, TerminalTab>();
const subscribers = new Set<() => void>();
let error = "";
let active = "";
let viewport: HTMLDivElement | null = null;
let creating: Promise<void> | null = null;
let heartbeat: ReturnType<typeof setInterval> | undefined;
let orphans: SessionInfo[] = [];

function notify() { for (const callback of subscribers) callback(); }
function fail(reason: unknown) { error = String(reason); notify(); }

function snapshot(tab: TerminalTab) {
  const buffer = tab.term.buffer.active;
  const first = Math.max(0, buffer.baseY - 50);
  const end = Math.min(buffer.length, buffer.baseY + tab.term.rows);
  const lines: string[] = [];
  let bytes = 0; let truncated = false;
  const encoder = new TextEncoder();
  for (let i = end - 1; i >= first; i--) {
    const line = buffer.getLine(i)?.translateToString(true) ?? "";
    bytes += encoder.encode(line).byteLength;
    if (bytes > 96 * 1024) { truncated = true; break; }
    lines.push(line);
  }
  lines.reverse();
  return {
    applied_seq: tab.seq, cols: tab.term.cols, rows: tab.term.rows,
    cursor_x: Math.min(buffer.cursorX, tab.term.cols - 1), cursor_y: buffer.cursorY,
    alternate: buffer.type === "alternate", lines, truncated,
  };
}

function acknowledge(tab: TerminalTab) {
  if (tab.disposed || tab.resizing) return;
  void invoke("terminal_ack", { sessionId: tab.info.session_id, screen: snapshot(tab) }).catch(fail);
}

function receive(tab: TerminalTab, frame: ArrayBuffer) {
  if (tab.disposed) return;
  const bytes = new Uint8Array(frame);
  if (bytes[0] === 0 && bytes.length >= 9) {
    const seq = Number(new DataView(frame).getBigUint64(1, true));
    if (!Number.isSafeInteger(seq)) { fail("终端输出序号无效，请重新打开会话"); return; }
    tab.term.write(bytes.subarray(9), () => {
      if (tab.disposed) return;
      tab.seq = seq;
      // A fixed deadline, not a resetting debounce: continuous output must ACK.
      if (!tab.ackTimer) tab.ackTimer = setTimeout(() => {
        tab.ackTimer = undefined; acknowledge(tab);
      }, 30);
    });
  } else if (bytes[0] === 1 && bytes.length === 5) {
    tab.exitCode = new DataView(frame).getInt32(1, true);
    tab.info = { ...tab.info, closed: true };
    notify();
  } else if (bytes[0] === 2) {
    fail(new TextDecoder().decode(bytes.subarray(1)));
  } else fail("收到无效的终端数据帧");
}

function fit(tab: TerminalTab) {
  if (tab.disposed || tab.element.offsetWidth === 0) return;
  const dimensions = tab.fit.proposeDimensions();
  if (!dimensions) return;
  const cols = Math.max(2, Math.min(500, dimensions.cols));
  const rows = Math.max(1, Math.min(200, dimensions.rows));
  if (cols === tab.term.cols && rows === tab.term.rows) { acknowledge(tab); return; }
  tab.resizing = true;
  const version = (tab.resizeVersion ?? 0) + 1; tab.resizeVersion = version;
  tab.term.resize(cols, rows);
  void invoke("terminal_resize", { sessionId: tab.info.session_id, cols, rows })
    .then(() => { if (tab.resizeVersion === version) { tab.resizing = false; acknowledge(tab); } }).catch(reason => { tab.resizing = false; fail(reason); });
}

function renderer(tab: TerminalTab) {
  if (tab.webgl || tab.disposed) return;
  try {
    const webgl = new WebglAddon();
    webgl.onContextLoss(() => {
      webgl.dispose(); tab.webgl = undefined; tab.renderer = "默认渲染"; notify();
    });
    tab.term.loadAddon(webgl); tab.webgl = webgl; tab.renderer = "WebGL";
  } catch { tab.renderer = "默认渲染"; }
}

export const terminalSessions = {
  subscribe(callback: () => void) { subscribers.add(callback); return () => { subscribers.delete(callback); }; },
  state() { return { tabs: [...sessions.values()], active, error, orphans }; },
  clearError() { error = ""; notify(); },
  attach(element: HTMLDivElement) {
    viewport = element;
    for (const tab of sessions.values()) element.appendChild(tab.element);
    if (active) this.activate(active);
    if (!heartbeat) heartbeat = setInterval(() => {
      for (const tab of sessions.values()) acknowledge(tab);
    }, 1000);
    const observer = new ResizeObserver(() => { const tab = sessions.get(active); if (tab) fit(tab); });
    observer.observe(element);
    return () => { observer.disconnect(); viewport = null; };
  },
  async initialize() {
    if (sessions.size > 0) return;
    const existing = await invoke<SessionInfo[]>("terminal_list");
    if (existing.length) { orphans = existing; notify(); return; }
    await this.create();
  },
  async discardOrphans() {
    for (const info of orphans) await invoke("terminal_close", { sessionId: info.session_id });
    orphans = []; notify(); await this.create();
  },
  create() {
    if (creating) return creating;
    creating = this.createLocal().finally(() => { creating = null; });
    return creating;
  },
  async createLocal() {
    if (!viewport) return;
    const term = new Terminal({
      cursorBlink: true, fontSize: 14, lineHeight: 1.25, scrollback: 5000,
      fontFamily: '"SFMono-Regular", Consolas, "Liberation Mono", monospace',
      theme: { background: "#18221f", foreground: "#e2ebe5", cursor: "#b5e0c4", selectionBackground: "#3d5d4c", black: "#18221f", green: "#9ad0a9", brightGreen: "#b5e0c4", red: "#eea09c", brightRed: "#ffb9b2" },
      allowProposedApi: false,
    });
    const element = document.createElement("div"); element.className = "terminal-pane";
    viewport.appendChild(element);
    const fitAddon = new FitAddon(); const search = new SearchAddon();
    term.loadAddon(fitAddon); term.loadAddon(search); term.open(element);
    const channel = new Channel<ArrayBuffer>();
    const pending: ArrayBuffer[] = [];
    let tab: TerminalTab | undefined;
    channel.onmessage = frame => { if (tab) receive(tab, frame); else pending.push(frame); };
    try {
      const info = await invoke<SessionInfo>("terminal_create", { onEvent: channel });
      tab = { info, term, element, fit: fitAddon, search, channel, renderer: "默认渲染", seq: 0, input: Promise.resolve(), disposed: false };
      const current = tab;
      term.onData(data => this.input(current, new TextEncoder().encode(data)));
      term.onBinary(data => this.input(current, Uint8Array.from(data, c => c.charCodeAt(0))));
      sessions.set(info.session_id, tab);
      for (const frame of pending) receive(tab, frame);
      this.activate(info.session_id); notify();
    } catch (reason) { term.dispose(); element.remove(); fail(reason); throw reason; }
  },
  input(tab: TerminalTab, data: Uint8Array) {
    if (tab.info.closed || tab.disposed) return;
    if (data.length > 16384) { fail("单次输入过长，请分段粘贴（最多16KiB）"); return; }
    // Do not wait for a prior input RPC to revoke an Agent's lease.
    if (tab.info.control === "agent") {
      void this.control(tab.info.session_id, "human").catch(fail);
    }
    tab.input = tab.input.then(async () => {
      if (tab.disposed) return;
      tab.info = await invoke<SessionInfo>("terminal_input", { sessionId: tab.info.session_id, data: Array.from(data) });
      notify();
    }).catch(fail);
  },
  activate(id: string) {
    active = id;
    for (const [key, tab] of sessions) {
      tab.element.hidden = key !== id;
      if (key !== id && tab.webgl) { tab.webgl.dispose(); tab.webgl = undefined; tab.renderer = "暂停绘制"; }
    }
    const tab = sessions.get(id);
    if (tab) { renderer(tab); fit(tab); tab.term.focus(); }
    notify();
  },
  async control(id: string, control: "human" | "agent") {
    const tab = sessions.get(id); if (!tab) return;
    tab.info = await invoke<SessionInfo>("terminal_control", { sessionId: id, control });
    acknowledge(tab); notify();
  },
  async close(id: string) {
    const tab = sessions.get(id); if (!tab) return;
    await invoke("terminal_close", { sessionId: id });
    tab.disposed = true; if (tab.ackTimer) clearTimeout(tab.ackTimer);
    tab.webgl?.dispose(); tab.term.dispose(); tab.element.remove(); sessions.delete(id);
    if (active === id) { active = sessions.keys().next().value ?? ""; if (active) this.activate(active); }
    notify();
  },
  search(query: string, backwards = false) {
    const tab = sessions.get(active); if (!tab) return false;
    return backwards ? tab.search.findPrevious(query) : tab.search.findNext(query);
  },
  zoom(delta: number) {
    const tab = sessions.get(active); if (!tab) return;
    tab.term.options.fontSize = delta === 0 ? 14 : Math.min(24, Math.max(10, (tab.term.options.fontSize ?? 14) + delta));
    fit(tab); notify();
  },
};
