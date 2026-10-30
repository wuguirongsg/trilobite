import { invoke } from "@tauri-apps/api/core";
import { MessageCircle, Minimize2, Target, X } from "lucide-react";
import { Suspense, lazy, useCallback, useEffect, useRef, useState } from "react";
import CompanionBubble from "./components/companion/CompanionBubble";
import {
  BUBBLE_SIZE,
  assistantCount,
  bubbleFrame,
  bubbleWindowPosition,
  pickBubbleSide,
  shouldAutoOpen,
  type BubbleFrame,
  type BubbleSide,
  type Size,
} from "./components/companion/companionBubbleLayout";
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

/** 等两帧再动窗口：让 React 先把气泡布局提交上去，否则会看见机器人跑到包围盒中心。 */
function nextFrame(): Promise<void> {
  return new Promise((resolve) => {
    requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
  });
}

/**
 * 窗口形态（REQ-152）：headless 挂件与完整工作台共用同一个窗口，
 * 宿主侧只做尺寸/置顶/最小尺寸约束的切换，不额外开窗。
 * 气泡（REQ-173）是挂件的第三态：窗口临时放大成「机器人 + 气泡」的包围盒。
 */
type WindowMode = "expanded" | "compact";
const MODE_STORAGE_KEY = "companion:window-mode";

/** 宿主返回的屏幕度量：物理像素，机器人矩形在气泡态下仍是进入前的那一块。 */
interface ScreenMetrics {
  robot: { x: number; y: number; width: number; height: number };
  workArea: { x: number; y: number; width: number; height: number };
  scaleFactor: number;
}

interface BubbleLayout {
  side: BubbleSide;
  frame: BubbleFrame;
  robotSize: Size;
  bubbleSize: Size;
}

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
   * 气泡（REQ-173）：null 表示没有气泡。打开时窗口会放大，关闭时复原成挂件。
   * dismissedRef 记下「关掉那一刻已经说完几条助手回复」，只有这样新的回复才会再把它弹出来。
   */
  const [bubble, setBubble] = useState<BubbleLayout | null>(null);
  const dismissedRef = useRef(0);
  const messagesRef = useRef(voice.messages);
  messagesRef.current = voice.messages;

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

  const openBubble = useCallback(async () => {
    if (mode !== "compact") return;
    try {
      const metrics = await invoke<ScreenMetrics>("get_companion_screen_metrics");
      const scale = metrics.scaleFactor > 0 ? metrics.scaleFactor : 1;
      const robot = {
        x: metrics.robot.x / scale,
        y: metrics.robot.y / scale,
        width: metrics.robot.width / scale,
        height: metrics.robot.height / scale,
      };
      const work = {
        x: metrics.workArea.x / scale,
        y: metrics.workArea.y / scale,
        width: metrics.workArea.width / scale,
        height: metrics.workArea.height / scale,
      };
      const placement = pickBubbleSide(robot, BUBBLE_SIZE, work);
      const frame = bubbleFrame(
        { width: robot.width, height: robot.height },
        placement.size,
        placement.side,
      );
      // 位置由机器人的屏幕矩形反推：放大窗口后机器人一格都不该动。
      const position = bubbleWindowPosition(metrics.robot, frame, scale);
      setBubble({
        side: placement.side,
        frame,
        robotSize: { width: robot.width, height: robot.height },
        bubbleSize: placement.size,
      });
      await nextFrame();
      await invoke("set_companion_bubble_frame", {
        frame: {
          width: frame.size.width,
          height: frame.size.height,
          x: position.x,
          y: position.y,
        },
      });
    } catch (error) {
      console.warn("[companion] 气泡打开失败", error);
      // 窗口没放大就别留着气泡：否则机器人会被裁在缩小后的窗口里。
      setBubble(null);
    }
  }, [mode]);

  const closeBubble = useCallback(async () => {
    dismissedRef.current = assistantCount(messagesRef.current);
    try {
      // 先缩窗口再撤布局：反过来的话机器人会在大窗口里跳一下位置。
      await invoke("set_companion_bubble_frame", { frame: null });
    } catch (error) {
      console.warn("[companion] 气泡收起失败", error);
    }
    setBubble(null);
  }, []);

  const enterCompact = useCallback(async () => {
    storeMode("compact");
    // 先换界面再改窗口：反过来的话 1180×780 的布局会被挤进 176px 里闪一帧。
    setMode("compact");
    await applyWindowMode("compact");
  }, []);

  const exitCompact = useCallback(async () => {
    // 工作台里既没有语音指示也没有结束入口：把会话带进去等于隐身录音，
    // 再收回来时又只剩一块麦克风屏幕。离开挂件就把会话收掉。
    if (bubble) await closeBubble();
    if (voiceActive) toggleVoice();
    storeMode("expanded");
    setMode("expanded");
    await applyWindowMode("expanded");
  }, [bubble, closeBubble, voiceActive, toggleVoice]);

  // 进程重启后窗口由宿主按配置创建成展开尺寸，这里把上次的挂件形态补回去。
  useEffect(() => {
    if (readStoredMode() === "compact") void applyWindowMode("compact");
  }, []);

  // 机器人一旦给出回复内容就把气泡弹出来；用户刚关掉时同一条回复不会把它弹回来。
  useEffect(() => {
    if (mode !== "compact" || bubble) return;
    if (!shouldAutoOpen(voice.messages, dismissedRef.current)) return;
    void openBubble();
  }, [voice.messages, mode, bubble, openBubble]);

  // 会话结束（点机器人收掉、切走语音所有权、出错）就收气泡：没有内容可看了。
  useEffect(() => {
    if (bubble && !voiceActive) void closeBubble();
  }, [voiceActive, bubble, closeBubble]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (bubble) {
        void closeBubble();
        return;
      }
      if (mode === "compact") {
        void exitCompact();
      } else {
        void closeWindow();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [bubble, mode, closeBubble, exitCompact]);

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
      <main
        className={
          bubble
            ? "relative h-screen w-screen overflow-hidden bg-transparent text-on-surface"
            : "relative flex h-screen w-screen items-center justify-center overflow-hidden bg-transparent text-on-surface"
        }
      >
        {bubble ? (
          <>
            {/* 机器人按进入气泡前的屏幕位置落到包围盒里，本身尺寸不跟着窗口变。 */}
            <div
              className="relative"
              style={{
                position: "absolute",
                left: bubble.frame.robotInset.x,
                top: bubble.frame.robotInset.y,
                width: bubble.robotSize.width,
                height: bubble.robotSize.height,
              }}
            >
              <Suspense fallback={null}>
                <CompanionRobot
                  onExpand={() => void exitCompact()}
                  onVoice={toggleVoice}
                  onShowBubble={() => void openBubble()}
                  voiceState={voice.state}
                />
              </Suspense>
              {voiceNotice && (
                <div className="companion-voice-badge" role="alert">
                  {voiceNotice}
                </div>
              )}
            </div>
            <CompanionBubble
              side={bubble.side}
              messages={voice.messages}
              voiceState={voice.state}
              voiceActive={voiceActive}
              lastActivityAt={voice.lastActivityAt}
              style={{
                left: bubble.frame.bubbleInset.x,
                top: bubble.frame.bubbleInset.y,
                width: bubble.bubbleSize.width,
                height: bubble.bubbleSize.height,
              }}
              onClose={() => void closeBubble()}
              onSend={voice.sendText}
              onActivity={voice.touch}
            />
          </>
        ) : (
          <>
            <Suspense fallback={null}>
              <CompanionRobot
                onExpand={() => void exitCompact()}
                onVoice={toggleVoice}
                onShowBubble={() => void openBubble()}
                voiceState={voice.state}
              />
            </Suspense>
            {voiceNotice && (
              <div className="companion-voice-badge" role="alert">
                {voiceNotice}
              </div>
            )}
          </>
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
