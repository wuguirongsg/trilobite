import { useEffect, useRef, useState, type FormEvent } from "react";
import { listen } from "@tauri-apps/api/event";
import { ArrowLeft, ArrowRight, Globe, Hand, RotateCw } from "lucide-react";
import { browserClient, normalizeBrowserUrl, type BrowserPageEvent, type ManualAction } from "./browserClient";
import "./browserWorkspace.css";

const isDesktop = () => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
const message = (error: unknown) => error instanceof Error ? error.message : String(error);
const displayUrl = (url: string) => url.startsWith("about:blank") || url.startsWith("trilobite-browser-demo:") ? "" : url;

export default function BrowserWorkspace() {
  const slot = useRef<HTMLDivElement>(null);
  const addressFocused = useRef(false);
  const latestUrl = useRef("");
  const [address, setAddress] = useState("");
  const [title, setTitle] = useState("手动浏览测试页");
  const [ready, setReady] = useState(false);
  const [loading, setLoading] = useState(false);
  const [slow, setSlow] = useState(false);
  const [error, setError] = useState("");
  const [attachError, setAttachError] = useState("");
  const [notice, setNotice] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [fallback, setFallback] = useState<{ reason: string; searched: string[] } | null>(null);

  useEffect(() => {
    if (!isDesktop()) return;
    let disposed = false;
    browserClient
      .status()
      .then((outcome) => {
        if (!disposed && outcome?.backend === "webkit-fallback") {
          setFallback({
            reason: outcome.reason || "未找到 Tbrowser 打包产物 trilobite-cef-c0.app。",
            searched: outcome.searched ?? [],
          });
        }
      })
      .catch(() => undefined);
    return () => { disposed = true; };
  }, []);

  useEffect(() => {
    if (!isDesktop()) return;
    let disposed = false;
    let unlisten: (() => void) | undefined;
    let observer: ResizeObserver | undefined;
    let raf = 0;
    let syncing = false;
    let pending = false;
    const sync = async () => {
      if (disposed || !slot.current) return;
      if (syncing) { pending = true; return; }
      syncing = true;
      const { x, y, width, height } = slot.current.getBoundingClientRect();
      try {
        const url = await browserClient.attach({ x, y, width, height }, window.innerHeight);
        if (!disposed) {
          latestUrl.current = displayUrl(url);
          if (!addressFocused.current) setAddress(latestUrl.current);
          setReady(true);
          setAttachError("");
        }
      } catch (reason) {
        if (!disposed) { setAttachError(message(reason)); setReady(false); }
      } finally {
        syncing = false;
        if (pending && !disposed) { pending = false; void sync(); }
      }
    };
    const schedule = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => void sync());
    };
    void (async () => {
      try {
        unlisten = await listen<BrowserPageEvent>("browser-page-state", ({ payload }) => {
          if (disposed) return;
          if (payload.kind === "notice") setNotice(payload.value);
          else if (payload.kind === "title") setTitle(payload.value || "网页");
          else {
            setLoading(payload.kind === "loading");
            latestUrl.current = displayUrl(payload.value);
            if (!addressFocused.current) setAddress(latestUrl.current);
          }
        });
        if (disposed) { unlisten(); return; }
        observer = new ResizeObserver(schedule);
        if (slot.current) observer.observe(slot.current);
        window.addEventListener("resize", schedule);
        schedule();
      } catch (reason) { if (!disposed) setAttachError(message(reason)); }
    })();
    return () => {
      disposed = true;
      cancelAnimationFrame(raf);
      observer?.disconnect();
      window.removeEventListener("resize", schedule);
      unlisten?.();
      // The native view belongs to the window, not this React mount. Keeping
      // it avoids losing manual input on StrictMode/HMR or a hidden window.
    };
  }, [attempt]);

  useEffect(() => {
    setSlow(false);
    if (!loading) return;
    const timer = window.setTimeout(() => setSlow(true), 20_000);
    return () => window.clearTimeout(timer);
  }, [loading]);

  const act = async (action: ManualAction) => {
    setError(""); setNotice("");
    try { await browserClient.action(action); }
    catch (reason) { setError(message(reason)); }
  };
  const navigate = async (event: FormEvent) => {
    event.preventDefault();
    setError(""); setNotice("");
    try {
      const url = normalizeBrowserUrl(address);
      await browserClient.navigate(url);
      setAddress(url);
    } catch (reason) { setError(message(reason)); }
  };

  return (
    <div className="browser-workspace">
      <header className="browser-toolbar">
        <button type="button" aria-label="后退" title="后退" disabled={!ready} onClick={() => void act("back")}><ArrowLeft size={18} /></button>
        <button type="button" aria-label="前进" title="前进" disabled={!ready} onClick={() => void act("forward")}><ArrowRight size={18} /></button>
        <button type="button" aria-label="刷新" title="刷新" disabled={!ready} onClick={() => void act("reload")}><RotateCw size={17} /></button>
        <form onSubmit={(event) => void navigate(event)} className="browser-address-form">
          <Globe size={16} aria-hidden="true" />
          <input aria-label="网址" placeholder="输入网址，例如 www.1688.com" value={address} spellCheck={false} autoComplete="off"
            onChange={(event) => setAddress(event.target.value)}
            onFocus={() => { addressFocused.current = true; }}
            onBlur={() => { addressFocused.current = false; }} />
          <button type="submit" disabled={!ready}>打开</button>
        </form>
        <button type="button" disabled={!ready} onClick={() => void act("demo")}>测试页</button>
        <span className="browser-control-state"><Hand size={15} aria-hidden="true" />用户操作</span>
      </header>
      {fallback && (
        <div className="browser-notice" role="status">
          <span>
            这是 WebKit 回退视图：{fallback.reason}
            {fallback.searched.length > 0 ? ` 已查找：${fallback.searched[0]}` : ""}
          </span>
        </div>
      )}
      {(error || attachError || notice || slow) && (
        <div className="browser-notice" role={error || attachError ? "alert" : "status"}>
          <span>{error || attachError || notice || "页面仍未完成加载，请检查网络或刷新重试。"}</span>
          {attachError && !ready && isDesktop() && <button type="button" onClick={() => setAttempt((v) => v + 1)}>重试</button>}
        </div>
      )}
      <div className="browser-body">
        <section className="browser-page-column" aria-label="网页区域">
          <div className="browser-page-heading" role="status"><span>{title}</span><span>{loading ? "加载中…" : ready ? "原生网页视图" : "尚未连接"}</span></div>
          <div ref={slot} className="browser-native-slot">
            {!ready && <div className="browser-empty">
              <Globe size={28} aria-hidden="true" />
              <h1>{isDesktop() ? "正在准备浏览器" : "请从 Trilobite 桌面打开"}</h1>
              <p>{isDesktop() ? "网页会直接显示在这里，不是无头画面镜像。" : "网页预览不能创建原生浏览器。请在桌面应用左侧点击浏览器图标。"}</p>
            </div>}
          </div>
        </section>
        <aside className="browser-agent-placeholder" aria-label="Agent 尚未接入">
          <h2>浏览器工作区</h2>
          <p className="browser-prototype-label">手动原型 · 实验功能</p>
          <h3>Agent 尚未接入</h3>
          <p>这一轮只验证正常浏览和手动操作。此窗口没有启动 Agent，也没有把网页内容或输入发送给模型。</p>
          <h3>现在可以做什么</h3>
          <p>输入网址打开网页，直接点击、输入中文和复制粘贴。可先用测试页验证，再浏览目标网站。</p>
          <p>关闭窗口后可从主界面重新打开，当前页面仍保留。退出应用不会保存未提交的表单。</p>
          <h3>首轮边界</h3>
          <p>暂不支持多标签、登录弹窗和下载管理；文件上传未验收。1688 等网站的登录兼容性尚未验证。</p>
          <p>后续才加入 Agent 同页操作、私密登录和随时接管。</p>
        </aside>
      </div>
    </div>
  );
}
