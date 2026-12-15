import { invoke } from "@tauri-apps/api/core";
import { Bot, MessageCircle, Minimize2, ScanEye, Target, X } from "lucide-react";
import { ObservationPanel } from "./components/companion/ObservationPanel";
import { useObservationControl } from "./lib/observation/control";
import { createPortal } from "react-dom";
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
import { useT } from "./i18n";
import { useCompanionVoiceSession } from "./components/companion/useCompanionVoiceSession";
import { useCompanionVoiceActivity } from "./components/companion/useCompanionActivity";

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

/**
 * 挂件窗口的宽高比：与宿主 `COMPANION_COMPACT_SIZE`（118×144）保持一致。
 * 挂件态受系统级等比约束，所以这个比例本身就是「窗口还在挂件态」的判据。
 */
const COMPANION_ASPECT = 118 / 144;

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
  /** 壳层文案随界面语言切换（REQ-230）；工作台内部的文案由各自组件负责。 */
  const t = useT();
  /**
   * 页签上移到窗口标题栏：状态放在窗口层，工作台按受控方式消费，
   * 「待你决定 / 待确认」徽标由工作台读账本后回抛（避免窗口层重复取数）。
   */
  const [page, setPage] = useState<"chat" | "goals" | "voice" | "observe">("chat");
  const [observing, setObserving] = useState(false);
  const [goalBadge, setGoalBadge] = useState({ pending: 0, proposed: false });
  const [mode, setMode] = useState<WindowMode>(readStoredMode);
  // 语音会话（REQ-VOICE-FD-1）：轻点机器人开始听，说完一句自动交给 B。
  const voice = useCompanionVoiceSession();
  const toggleVoice = voice.toggle;
  const voiceActive = voice.active;
  useCompanionVoiceActivity(voiceActive);
  /**
   * 打开即听（REQ-292）：语音窗口一出现就进入聆听，不必先点麦克风。
   *
   * 调的是 start(auto) 而不是 toggle：用户手动关过之后 hook 会拒绝自动开启，
   * 所以窗口显隐这种被动事件可以放心重复调用，不会把刚关掉的麦克风又打开。
   */
  const startVoice = voice.start;
  useEffect(() => {
    startVoice(true);
    const onVisible = () => { if (!document.hidden) startVoice(true); };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [startVoice]);
  /**
   * 工作台里的语音浮层（REQ-ROBOT-HEADER）：标题栏左侧的机器人头部负责开/停语音，
   * 转录与授权卡片落在标题栏下方这块浮层里。两者补齐后，「在工作台里说话」
   * 才有状态指示也有结束入口——原先「离开挂件就强停」的理由正在这里被消掉。
   */
  const [voicePanel, setVoicePanel] = useState(false);
  /** 点头部：开/停语音，并把浮层叫出来（语音在跑时用户多半想看说了什么）。 */
  const toggleRobotVoice = useCallback(() => {
    setVoicePanel(true);
    toggleVoice();
  }, [toggleVoice]);

  /**
   * 气泡（REQ-173）：null 表示没有气泡。打开时窗口会放大，关闭时复原成挂件。
   * dismissedRef 记下「关掉那一刻已经说完几条助手回复」，只有这样新的回复才会再把它弹出来。
   */
  const [bubble, setBubble] = useState<BubbleLayout | null>(null);
  /**
   * 气泡布局的真值副本：异步打开要跨两帧 rAF，只有 ref 能在这期间回答
   * 「布局还在不在」。状态与 ref 必须一起写，否则会差一帧。
   */
  const bubbleRef = useRef<BubbleLayout | null>(null);
  const setBubbleLayout = useCallback((next: BubbleLayout | null) => {
    bubbleRef.current = next;
    setBubble(next);
  }, []);
  /** 每次开/关都换一个令牌：在路上的那一次打开发现自己过期就不再去放大窗口。 */
  const dismissedRef = useRef(0);
  const messagesRef = useRef(voice.messages);
  messagesRef.current = voice.messages;
  const touchVoice = voice.touch;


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
    if (mode !== "compact" || bubbleRef.current) return;
    try {
      // 上一版竞态可能把窗口留在放大态（窗口放大了、气泡却没留下）：这里先按挂件复原一次。
      // 不复原的话，下面测到的「机器人矩形」就是那整块放大窗口，机器人只会继续被放大。
      // 挂件态受 118:144 的等比约束，只有异常态才会脱离这个比例。
      const viewportAspect = window.innerWidth / Math.max(1, window.innerHeight);
      if (Math.abs(viewportAspect - COMPANION_ASPECT) > 0.08) {
        await invoke("set_companion_bubble_frame", { frame: null }).catch(() => {});
        await nextFrame();
      }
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
      const layout: BubbleLayout = {
        side: placement.side,
        frame,
        robotSize: { width: robot.width, height: robot.height },
        bubbleSize: placement.size,
      };
      // 打开气泡记为一次用户活动：气泡显隐不再看它，但会话的活动时间仍以它为准。
      touchVoice();
      setBubbleLayout(layout);
      await nextFrame();
      // 这两帧里气泡可能已经被关掉（或又开了一次）：布局不在就不要放大窗口，
      // 否则会留下一块放大的透明窗口，而挂件态的机器人是铺满窗口渲染的——
      // 用户看到的就是「机器人被放大几倍，而且没有气泡」。
      if (bubbleRef.current !== layout) return;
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
      // 窗口可能已经放大了一半（set_size 成功、后面某步失败）：先按挂件复原再撤布局，
      // 不然机器人会被留在一块放大的窗口里。
      await invoke("set_companion_bubble_frame", { frame: null }).catch(() => {});
      setBubbleLayout(null);
    }
  }, [setBubbleLayout, mode, touchVoice]);

  const closeBubble = useCallback(async () => {
    dismissedRef.current = assistantCount(messagesRef.current);
    try {
      // 先缩窗口再撤布局：反过来的话机器人会在大窗口里跳一下位置。
      await invoke("set_companion_bubble_frame", { frame: null });
    } catch (error) {
      console.warn("[companion] 气泡收起失败", error);
    }
    setBubbleLayout(null);
  }, [setBubbleLayout]);

  const enterCompact = useCallback(async () => {
    storeMode("compact");
    // 先换界面再改窗口：反过来的话 1180×780 的布局会被挤进 176px 里闪一帧。
    setMode("compact");
    await applyWindowMode("compact");
  }, []);

  const exitCompact = useCallback(async () => {
    // 会话不再在离开挂件时强停（REQ-ROBOT-HEADER）：工作台标题栏里就有机器人头部
    // 显示聆听/思考/播报，浮层里有转录与结束入口，带进去不再是「隐身录音」。
    // 气泡仍然照收——它是挂件态的布局，跟窗口形态绑在一起。
    if (bubble) await closeBubble();
    storeMode("expanded");
    setMode("expanded");
    await applyWindowMode("expanded");
  }, [bubble, closeBubble]);

  const openObservation = useCallback(async () => {
    await exitCompact();
    setPage("observe");
  }, [exitCompact]);
  const monitoring = useObservationControl(openObservation);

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

  // 授权请求必须被看见（REQ-204）：挂件态下不弹气泡，用户根本没有机会点，
  // 60 秒后它就按未批准超时了——那等于把「没人看见」当成「用户拒绝」。
  useEffect(() => {
    if (!voice.pendingAuth || mode !== "compact" || bubble) return;
    void openBubble();
  }, [voice.pendingAuth, mode, bubble, openBubble]);

  // 工作台态同理（REQ-ROBOT-HEADER）：会话可以带进工作台，授权就必须跟着浮层露面，
  // 否则同样是「没人看见 = 60 秒后按拒绝」。
  useEffect(() => {
    if (!voice.pendingAuth || mode !== "expanded") return;
    setVoicePanel(true);
  }, [voice.pendingAuth, mode]);

  // 气泡只由用户自己收（X / Esc / 切到工作台）：结束会话不收回记录。
  // 语音对话常常是长间隔的，隔一阵没人说话就把刚才的对话收走，用户会以为内容丢了。

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (voicePanel) {
        setVoicePanel(false);
        return;
      }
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
  }, [bubble, mode, closeBubble, exitCompact, voicePanel]);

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

  const monitorNotice = monitoring.notice && createPortal(
    <div role="alert" className="fixed bottom-6 right-6 z-50 max-w-sm rounded-xl border border-outline-variant bg-surface p-4 text-sm text-on-surface shadow-lg">
      <strong>{t("companion.observation.alert")}</strong>
      <p className="my-2">{monitoring.notice.text}</p>
      <button type="button" className="text-primary" onClick={() => void monitoring.dismiss().catch(() => {})}>
        {t("companion.observation.dismiss")}
      </button>
    </div>, document.body);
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
                  voiceProgress={voice.toolProgress}
                  emotion={voice.emotion}
                  speechTone={voice.speechTone}
                  userSpeaking={voice.userSpeaking}
                  voiceActivityAt={voice.lastActivityAt}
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
              style={{
                left: bubble.frame.bubbleInset.x,
                top: bubble.frame.bubbleInset.y,
                width: bubble.bubbleSize.width,
                height: bubble.bubbleSize.height,
              }}
              onClose={() => void closeBubble()}
              onSend={voice.sendText}
              onFilePickerStart={voice.beginFilePicker}
              onFilePickerEnd={voice.endFilePicker}
              onActivity={voice.touch}
              hasPrevious={voice.hasPrevious}
              onResumePrevious={voice.resumePrevious}
              authRequest={voice.pendingAuth}
              onAuthDecide={(approved) => void voice.decideAuth(approved)}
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
                voiceProgress={voice.toolProgress}
                emotion={voice.emotion}
                speechTone={voice.speechTone}
                userSpeaking={voice.userSpeaking}
                voiceActivityAt={voice.lastActivityAt}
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
      {monitorNotice}
      {/* 壳外那圈留白也是窗口的可见落点：拖它同样能移动窗口。 */}
      <div className="companion-frame__drag" data-tauri-drag-region aria-hidden="true" />
      <div className="companion-frame__shell">
        <header
          className="companion-window__header flex h-12 shrink-0 items-center gap-3 border-b border-outline-variant/30 bg-surface px-4 select-none"
          data-tauri-drag-region
        >
          {/* 品牌位就是机器人头部（REQ-ROBOT-HEADER）：同一块屏幕从挂件放大到工作台。
              three 仍按需加载，未就绪时先退回那双 SVG 眼睛，不留空位给用户猜。 */}
          <span className="companion-window__brand-mark companion-window__brand-mark--robot">
            <Suspense fallback={<CompanionEyes />}>
              <CompanionRobot
                variant="head"
                onExpand={() => void enterCompact()}
                onVoice={toggleRobotVoice}
                onShowBubble={() => setVoicePanel(true)}
                voiceState={voice.state}
                voiceProgress={voice.toolProgress}
                emotion={voice.emotion}
                speechTone={voice.speechTone}
                userSpeaking={voice.userSpeaking}
                voiceActivityAt={voice.lastActivityAt}
              />
            </Suspense>
          </span>
          <div className="companion-window__title min-w-0 pointer-events-none">
            <h1 className="text-sm font-semibold">{t("companion.window.title")}</h1>
            {voice.toolProgress && <p className="max-w-[160px] truncate text-[10px] text-on-surface-variant" role="status">{voice.toolProgress.label}</p>}
          </div>
          <span className="companion-window__mode pointer-events-none">{t("companion.window.mode")}</span>
          <nav className="companion-window__nav" aria-label={t("companion.window.nav_label")}>
            <button type="button" aria-current={page === "chat" ? "page" : undefined} onClick={() => setPage("chat")}>
              <MessageCircle size={14} />{t("companion.window.tab_chat")}
            </button>
            <button type="button" aria-current={page === "goals" ? "page" : undefined} onClick={() => setPage("goals")}>
              <Target size={14} />{t("companion.window.tab_goals")}
              {goalBadge.pending > 0 && (
                <span className="companion-window__pending">
                  {t("companion.window.pending_decisions", { count: goalBadge.pending })}
                </span>
              )}
              {goalBadge.proposed && <span className="companion-window__pending">{t("companion.window.pending_confirm")}</span>}
            </button>
            <button type="button" aria-current={page === "voice" ? "page" : undefined} onClick={() => setPage("voice")}>
              <Bot size={14} />{t("companion.window.tab_voice")}
            </button>
            <button type="button" aria-current={page === "observe" ? "page" : undefined} onClick={() => setPage("observe")}>
              <ScanEye size={14} />{t("companion.observation.title")}
              {observing && <span className="h-2 w-2 rounded-full bg-primary" aria-label={t("companion.observation.stop")} />}
            </button>
          </nav>
          <button
            type="button"
            onClick={() => void enterCompact()}
            className="ml-auto rounded-md p-1.5 text-on-surface-variant transition-colors hover:bg-surface-container hover:text-on-surface"
            aria-label={t("companion.window.minimize")}
            title={t("companion.window.minimize")}
          >
            <Minimize2 size={16} />
          </button>
          <button
            type="button"
            onClick={() => void closeWindow()}
            className="rounded-md p-1.5 text-on-surface-variant transition-colors hover:bg-surface-container hover:text-on-surface"
            aria-label={t("companion.window.close")}
          >
            <X size={16} />
          </button>
        </header>
        <div className="min-h-0 flex-1" hidden={page === "observe"}>
          <CompanionWorkspace goalsOpen={page === "goals"} onGoalsOpenChange={(open) => setPage(open ? "goals" : "chat")}
            voiceOpen={page === "voice"} onVoiceOpenChange={(open) => setPage(open ? "voice" : "chat")}
            onGoalBadge={setGoalBadge} />
        </div>
        <ObservationPanel visible={page === "observe"} onActive={setObserving} command={monitoring.command} />
      </div>

      {/* 转录与授权落在标题栏下方的浮层里（REQ-ROBOT-HEADER）：直接复用挂件那份气泡组件，
          消息流、输入框、授权卡片与「接着上一段说」都不必重画一遍。
          用 fixed 而不是 absolute：外壳是 overflow:hidden，绝对定位会被裁掉。 */}
      {voicePanel && (
        <CompanionBubble
          // 浮层在标题栏下方，指针三角朝上指向那一排页签。
          side="down"
          messages={voice.messages}
          voiceState={voice.state}
          voiceActive={voiceActive}
          style={{
            position: "fixed",
            top: 68,
            // 贴左侧：右侧那块「A 执行台」浮层是常驻的，语音浮层压上去两张脸谁也看不清。
            left: 26,
            // 外壳带 z-index:1 自成层叠上下文，浮层必须明确压过它，否则被侧栏盖住。
            zIndex: 30,
            width: "min(340px, calc(100vw - 52px))",
            height: "min(420px, calc(100vh - 100px))",
          }}
          // 三角指回标题栏里的机器人头部（头部左边缘与浮层左边缘同在 ~28px）。
          tailStyle={{ left: 24 }}
          onClose={() => setVoicePanel(false)}
          onSend={voice.sendText}
          onActivity={voice.touch}
          hasPrevious={voice.hasPrevious}
          onResumePrevious={voice.resumePrevious}
          authRequest={voice.pendingAuth}
          onAuthDecide={(approved) => void voice.decideAuth(approved)}
        />
      )}
    </main>
  );
}
