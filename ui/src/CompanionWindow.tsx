import { invoke } from "@tauri-apps/api/core";
import { MessageCircle, Minimize2, Target, X } from "lucide-react";
import { Suspense, lazy, useCallback, useEffect, useState } from "react";
import CompanionWorkspace from "./components/companion/CompanionWorkspace";
import { useCompanionVoiceSession } from "./components/companion/useCompanionVoiceSession";

/**
 * 3D 挂件按需加载：只有真的收成小机器人时才把 three 拉进来，
 * 工作台模式的打开速度不该被一块几百 KB 的渲染引擎拖慢。
 */
const CompanionRobot = lazy(() => import("./components/companion/CompanionRobot"));

async function closeWindow() {
  await invoke("hide_companion_control_window");
}

/**
 * 窗口形态（REQ-152）：headless 挂件与完整工作台共用同一个窗口，
 * 宿主侧只做尺寸/置顶/最小尺寸约束的切换，不额外开窗。
 */
type WindowMode = "expanded" | "compact";
const MODE_STORAGE_KEY = "companion:window-mode";

/**
 * 展开态的品牌标：桌面挂件是一块「小屏幕」，展开态就是同一块屏幕的放大版，
 * 这里用同款上凸弧双眼把两档形态的视觉语言接起来（REQ-152 视觉延伸）。
 */
function CompanionEyes({ width = 19 }: { width?: number }) {
  return (
    <svg
      className="companion-eyes"
      width={width}
      height={width / 2}
      viewBox="0 0 40 20"
      fill="none"
      aria-hidden="true"
      focusable="false"
    >
      <path d="M3.2 15.2Q11 3.6 18.8 15.2" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" />
      <path d="M21.2 15.2Q29 3.6 36.8 15.2" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" />
    </svg>
  );
}

function readStoredMode(): WindowMode {
  try {
    return window.localStorage.getItem(MODE_STORAGE_KEY) === "compact" ? "compact" : "expanded";
  } catch {
    return "expanded";
  }
}

function storeMode(mode: WindowMode) {
  try {
    window.localStorage.setItem(MODE_STORAGE_KEY, mode);
  } catch {
    // 存储不可用不该挡住形态切换：下次启动回到展开态即可。
  }
}

async function applyWindowMode(mode: WindowMode) {
  try {
    await invoke("set_companion_window_mode", { mode });
  } catch (error) {
    // 宿主未更新时窗口仍能用，只是停在原尺寸；如实留在控制台而不是静默吞掉。
    console.warn("[companion] 窗口形态切换失败", error);
  }
}

/** 独立伙伴窗口只呈现新的三方对话工作台；收起时只剩桌面小挂件。 */
export default function CompanionWindow() {
  /**
   * 页签上移到窗口标题栏：状态放在窗口层，工作台按受控方式消费，
   * 「待你决定 / 待确认」徽标由工作台读账本后回抛（避免窗口层重复取数）。
   */
  const [goalsOpen, setGoalsOpen] = useState(false);
  const [goalBadge, setGoalBadge] = useState({ pending: 0, proposed: false });
  const [mode, setMode] = useState<WindowMode>(readStoredMode);
  // 语音会话（REQ-VOICE-FD-1）：轻点机器人开始听，说完一句自动交给 B。
  const voice = useCompanionVoiceSession();
  const toggleVoice = voice.toggle;
  const voiceActive = voice.active;

  /**
   * 语音状态不再用文字徽标常驻：屏幕里的三态图形已经说明了「在听/在想/在说」，
   * 药丸贴在机器人下方既挡住本体、又和屏幕重复。只有出错时才短暂冒出一条——
   * 失败原因不告诉用户的话，他只会觉得「点了没反应」。
   */
  const [voiceNotice, setVoiceNotice] = useState("");
  useEffect(() => {
    if (!voice.error) {
      setVoiceNotice("");
      return;
    }
    setVoiceNotice(voice.error);
    const timer = window.setTimeout(() => setVoiceNotice(""), 4000);
    return () => window.clearTimeout(timer);
  }, [voice.error]);

  const enterCompact = useCallback(async () => {
    storeMode("compact");
    // 先换界面再改窗口：反过来的话 1180×780 的布局会被挤进 176px 里闪一帧。
    setMode("compact");
    await applyWindowMode("compact");
  }, []);

  const exitCompact = useCallback(async () => {
    // 工作台里既没有语音指示也没有结束入口：把会话带进去等于隐身录音，
    // 再收回来时又只剩一块麦克风屏幕。离开挂件就把会话收掉。
    if (voiceActive) toggleVoice();
    storeMode("expanded");
    setMode("expanded");
    await applyWindowMode("expanded");
  }, [voiceActive, toggleVoice]);

  // 进程重启后窗口由宿主按配置创建成展开尺寸，这里把上次的挂件形态补回去。
  useEffect(() => {
    if (readStoredMode() === "compact") void applyWindowMode("compact");
  }, []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (mode === "compact") {
        void exitCompact();
      } else {
        void closeWindow();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mode, exitCompact]);

  // 透明背景：宿主窗口建窗时设了 transparent（macOS），body 的全局底色会把
  // 一块方色板露在圆角外面。挂件态与水晶壳展开态都要撤掉这层底色。
  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("companion-compact", mode === "compact");
    root.classList.toggle("companion-crystal", mode === "expanded");
    return () => {
      root.classList.remove("companion-compact");
      root.classList.remove("companion-crystal");
    };
  }, [mode]);

  if (mode === "compact") {
    return (
      <main className="relative flex h-screen w-screen items-center justify-center overflow-hidden bg-transparent text-on-surface">
        <Suspense fallback={null}>
          <CompanionRobot onExpand={() => void exitCompact()} onVoice={toggleVoice} voiceState={voice.state} />
        </Suspense>
        {voiceNotice && (
          <div className="companion-voice-badge" role="alert">
            {voiceNotice}
          </div>
        )}
      </main>
    );
  }

  return (
    <main className="companion-frame">
      {/* 壳外那圈留白也是窗口的可见落点：拖它同样能移动窗口。 */}
      <div className="companion-frame__drag" data-tauri-drag-region aria-hidden="true" />
      <div className="companion-frame__shell">
        <header
          className="companion-window__header flex h-12 shrink-0 items-center gap-3 border-b border-outline-variant/30 bg-surface px-4 select-none"
          data-tauri-drag-region
        >
          <span className="companion-window__brand-mark pointer-events-none" aria-hidden="true">
            <CompanionEyes />
          </span>
          <div className="companion-window__title min-w-0 pointer-events-none">
            <h1 className="text-sm font-semibold">Trilobite 协作工作台</h1>
          </div>
          <span className="companion-window__mode pointer-events-none">B ↔ A 协作</span>
          <nav className="companion-window__nav" aria-label="伙伴工作台页面">
            <button type="button" aria-current={!goalsOpen ? "page" : undefined} onClick={() => setGoalsOpen(false)}>
              <MessageCircle size={14} />协作对话
            </button>
            <button type="button" aria-current={goalsOpen ? "page" : undefined} onClick={() => setGoalsOpen(true)}>
              <Target size={14} />目标管理
              {goalBadge.pending > 0 && <span className="companion-window__pending">待你决定 {goalBadge.pending}</span>}
              {goalBadge.proposed && <span className="companion-window__pending">待确认</span>}
            </button>
          </nav>
          <button
            type="button"
            onClick={() => void enterCompact()}
            className="ml-auto rounded-md p-1.5 text-on-surface-variant transition-colors hover:bg-surface-container hover:text-on-surface"
            aria-label="最小化为桌面小机器人"
            title="最小化为桌面小机器人"
          >
            <Minimize2 size={16} />
          </button>
          <button
            type="button"
            onClick={() => void closeWindow()}
            className="rounded-md p-1.5 text-on-surface-variant transition-colors hover:bg-surface-container hover:text-on-surface"
            aria-label="关闭伙伴窗口"
          >
            <X size={16} />
          </button>
        </header>
        <div className="min-h-0 flex-1">
          <CompanionWorkspace goalsOpen={goalsOpen} onGoalsOpenChange={setGoalsOpen} onGoalBadge={setGoalBadge} />
        </div>
      </div>
    </main>
  );
}
