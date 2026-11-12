import { Send, X } from "lucide-react";
import { useEffect, useRef, useState, type CSSProperties, type FormEvent } from "react";
import { bubbleIdleExpired, type BubbleSide } from "./companionBubbleLayout";
import type { CompanionVoiceMessage } from "./useCompanionVoiceSession";
import type { VoiceAuthRequest } from "../../lib/voice/dialogue";
import { voiceStateMeta, type VoiceSessionState } from "./voiceSession";
import "./companionBubble.css";
import { openVoiceResult } from "../../lib/voice/results";

/** 授权卡片上的按钮：气泡配色随表情变化，内联样式比新增一份样式表更不容易撞色。 */
const authButtonStyle: CSSProperties = {
  flex: 1,
  padding: "4px 8px",
  fontSize: 12,
  lineHeight: 1.6,
  borderRadius: 999,
  border: "1px solid currentColor",
  background: "transparent",
  color: "inherit",
  cursor: "pointer",
};

export interface CompanionBubbleProps {
  /** 气泡相对机器人的方位：决定指针三角朝哪一边。 */
  side: BubbleSide;
  messages: readonly CompanionVoiceMessage[];
  voiceState: VoiceSessionState;
  /** 会话是否已开始。未开始时输入框只给提示，不偷偷开麦克风。 */
  voiceActive: boolean;
  /** 最近一次有新内容的时刻，30 秒空闲倒计时以它为准。 */
  lastActivityAt: number;
  style?: CSSProperties;
  onClose(): void;
  onSend(text: string): void;
  onActivity(): void;
  /** 是否还有更早的一段可以接着聊（REQ-196）。 */
  hasPrevious: boolean;
  /** 接着上一段说：把更早那段的最近轮次接回当前对话。 */
  onResumePrevious(): void;
  /** 待用户点按的授权请求（REQ-204）；有它时气泡不会因空闲自动收起。 */
  authRequest?: VoiceAuthRequest | null;
  /** 回传授权决定。 */
  onAuthDecide?(approved: boolean): void;
}

/**
 * 语音气泡（REQ-173）。
 *
 * 只负责「怎么显示」：位置与尺寸由窗口层算好后以 style 传入，选边、空闲判据都是纯函数。
 * 它和机器人在同一个窗口里，所以不持有任何音频或网络对象——那些都在会话 hook 里。
 */
export default function CompanionBubble({
  side,
  messages,
  voiceState,
  voiceActive,
  lastActivityAt,
  style,
  onClose,
  onSend,
  onActivity,
  hasPrevious,
  onResumePrevious,
  authRequest,
  onAuthDecide,
}: CompanionBubbleProps) {
  const [draft, setDraft] = useState("");
  const focusedRef = useRef(false);
  const draftRef = useRef("");
  const listRef = useRef<HTMLDivElement | null>(null);
  draftRef.current = draft;

  // 新内容进来就贴底：聊天窗口停在中间是最容易看漏一句的位置。
  useEffect(() => {
    const element = listRef.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [messages]);

  // 30 秒没有新内容就自己收起来；正在打字或输入框有草稿时不收。
  // 计时器每秒 tick，超时后只关一次——重复调用会让上层重复发窗口命令。
  const closingRef = useRef(false);
  useEffect(() => {
    closingRef.current = false;
    const timer = window.setInterval(() => {
      if (closingRef.current) return;
      // 有待点按的授权时永不自动收起：收起来等于替用户按了「不允许」，
      // 而他可能只是还没看到。
      if (authRequest) return;
      const typing = focusedRef.current || draftRef.current.trim().length > 0;
      if (!bubbleIdleExpired(lastActivityAt, Date.now(), typing)) return;
      closingRef.current = true;
      onClose();
    }, 1000);
    return () => window.clearInterval(timer);
  }, [lastActivityAt, onClose, authRequest]);

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const text = draft.trim();
    if (!text || !voiceActive) return;
    setDraft("");
    onActivity();
    onSend(text);
  };

  const status = voiceStateMeta(voiceState);

  return (
    <section className="companion-bubble" data-side={side} style={style} role="dialog" aria-label="语音对话">
      <span className="companion-bubble__tail" data-side={side} aria-hidden="true" />
      <div className="companion-bubble__inner">
        <header className="companion-bubble__header">
          <span className={`companion-bubble__dot companion-bubble__dot--${voiceActive ? voiceState : "idle"}`} aria-hidden="true" />
          <span className="companion-bubble__title">对话</span>
          <span className="companion-bubble__status">{status.label}</span>
          <button type="button" className="companion-bubble__close" onClick={onClose} aria-label="关闭对话气泡" title="关闭">
            <X size={13} />
          </button>
        </header>

        {authRequest ? (
          // 授权卡片（REQ-204）：放在消息列表上方，不混进对话正文——
          // 它不是机器人说的话，而是一个必须由人做的决定。
          <div
            role="alertdialog"
            aria-label="需要你确认的操作"
            style={{
              margin: "0 8px 8px",
              padding: "8px 10px",
              borderRadius: 10,
              border: "1px solid currentColor",
              background: "rgba(0,0,0,0.06)",
              fontSize: 12,
              lineHeight: 1.5,
            }}
          >
            <div style={{ fontWeight: 600 }}>{authRequest.tool || "需要确认的操作"}</div>
            {authRequest.summary ? (
              <pre
                style={{
                  margin: "4px 0",
                  padding: "4px 6px",
                  borderRadius: 6,
                  background: "rgba(0,0,0,0.08)",
                  fontSize: 11,
                  whiteSpace: "pre-wrap",
                  wordBreak: "break-all",
                  maxHeight: 96,
                  overflow: "auto",
                }}
              >
                {authRequest.summary}
              </pre>
            ) : null}
            <div style={{ opacity: 0.75 }}>{authRequest.reason || "这个操作会执行命令或获取画面"}</div>
            <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
              <button type="button" onClick={() => onAuthDecide?.(false)} style={authButtonStyle}>
                不允许
              </button>
              <button
                type="button"
                onClick={() => onAuthDecide?.(true)}
                style={{ ...authButtonStyle, fontWeight: 600 }}
              >
                允许一次
              </button>
            </div>
          </div>
        ) : null}

        <div className="companion-bubble__list" ref={listRef} aria-live="polite">
          {messages.length === 0 ? (
            <>
              <p className="companion-bubble__empty">
                {voiceActive ? "我在听，说完一句就会回你；也可以在这里打字。" : status.hint}
              </p>
              {hasPrevious ? (
                // 「接着上一段说」（REQ-196）：隔了一段时间再开口，默认是新的一段，
                // 因此给它一个显式入口回去——否则用户只能重述昨天说到哪。
                // 内联样式与接话标记同源考虑：气泡配色随表情变化，少一处样式表更不容易撞色。
                <button
                  type="button"
                  onClick={onResumePrevious}
                  style={{
                    margin: "0 auto 8px",
                    padding: "4px 10px",
                    fontSize: 11,
                    lineHeight: 1.6,
                    borderRadius: 999,
                    border: "1px solid currentColor",
                    background: "transparent",
                    color: "inherit",
                    opacity: 0.75,
                    cursor: "pointer",
                  }}
                >
                  接着上一段说
                </button>
              ) : null}
            </>
          ) : (
            messages.map((message, index) => (
              <p
                // 消息只追加/原地更新，序号足够稳定；同一条助手消息流式更新时不会换 key。
                key={`${message.role}-${index}`}
                className={`companion-bubble__row companion-bubble__row--${message.role}`}
              >
                {message.text.trim() || "……"}
                {message.results?.map((result) => <button key={result.result_id} type="button"
                  onClick={() => void openVoiceResult({ result_id: result.result_id, revision: result.revision }).catch(console.error)}
                  className="companion-bubble__result">查看：{result.title}</button>)}
                {message.judgment ? (
                  // 接话判定的可见标记（REQ-195）：判错时用户能直接指认到哪句、哪条规则。
                  // 用内联样式而不是新加样式表：气泡主题随表情变化，多一处配色更容易打架。
                  <span
                    title={`${message.judgment.backend === "jev" ? "判定模型" : "本地规则"}：${message.judgment.reason}`}
                    style={{
                      marginLeft: 6,
                      fontSize: 10,
                      opacity: message.judgment.addressed ? 0.5 : 0.75,
                      whiteSpace: "nowrap",
                    }}
                  >
                    {message.judgment.addressed ? "· 对你说" : "· 旁听"}
                    {`（${message.judgment.reason}）`}
                  </span>
                ) : null}
              </p>
            ))
          )}
        </div>

        <form className="companion-bubble__composer" onSubmit={submit}>
          <input
            className="companion-bubble__input"
            value={draft}
            onChange={(event) => {
              setDraft(event.target.value);
              onActivity();
            }}
            onFocus={() => {
              focusedRef.current = true;
              onActivity();
            }}
            onBlur={() => { focusedRef.current = false; }}
            disabled={!voiceActive}
            placeholder={voiceActive ? "打字也可以，回车发送" : "轻点机器人开始语音对话"}
            aria-label="输入消息"
            maxLength={2000}
          />
          <button
            type="submit"
            className="companion-bubble__send"
            disabled={!voiceActive || draft.trim().length === 0}
            aria-label="发送"
            title="发送"
          >
            <Send size={14} />
          </button>
        </form>
      </div>
    </section>
  );
}
