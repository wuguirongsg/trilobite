import { Plus, Send, X } from "lucide-react";
import { useEffect, useRef, useState, type CSSProperties, type FormEvent } from "react";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { open as openFileDialog } from "@tauri-apps/plugin-dialog";
import type { BubbleSide } from "./companionBubbleLayout";
import type { CompanionVoiceMessage } from "./useCompanionVoiceSession";
import type { VoiceAttachment, VoiceAuthRequest } from "../../lib/voice/dialogue";
import { AttachmentChip } from "../agent/AttachmentChip";
import { describePaths, mergeAttachments, type PickedAttachment } from "../../lib/fileAttachments";
import { voiceStateMeta, type VoiceSessionState } from "./voiceSession";
import { useT } from "../../i18n";
import "./companionBubble.css";
import { openVoiceResult } from "../../lib/voice/results";

/** 一轮最多带几份附件：再多模型也读不完，界面也不该变成文件管理器。 */
const MAX_ATTACHMENTS = 5;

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
  style?: CSSProperties;
  /**
   * 指针三角的额外定位（内联覆盖居中）：挂件态的三角永远指向机器人中心，
   * 但工作台浮层是从左上角的头部延伸下来的，三角得跟着挪到那一侧。
   */
  tailStyle?: CSSProperties;
  onClose(): void;
  /** 发一句话；第二参数是本轮附件（REQ-COMP-ATTACH），可以为空。 */
  onSend(text: string, attachments?: VoiceAttachment[]): void;
  /**
   * 系统文件面板要开/关了。面板是独立系统窗口，盖上来时 WebView 会把自己判成
   * 「窗口不可见」，会话层据此会收掉语音——所以进出面板都要告诉它一声。
   */
  onFilePickerStart?(): void;
  onFilePickerEnd?(): void;
  onActivity(): void;
  /** 是否还有更早的一段可以接着聊（REQ-196）。 */
  hasPrevious: boolean;
  /** 接着上一段说：把更早那段的最近轮次接回当前对话。 */
  onResumePrevious(): void;
  /** 待用户点按的授权请求（REQ-204）：选项要摆在气泡里，不能让用户看不见就超时。 */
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
  style,
  tailStyle,
  onClose,
  onSend,
  onFilePickerStart,
  onFilePickerEnd,
  onActivity,
  hasPrevious,
  onResumePrevious,
  authRequest,
  onAuthDecide,
}: CompanionBubbleProps) {
  const t = useT();
  const [draft, setDraft] = useState("");
  const [attachments, setAttachments] = useState<PickedAttachment[]>([]);
  const [attachNotice, setAttachNotice] = useState("");
  const [dragOver, setDragOver] = useState(false);
  const listRef = useRef<HTMLDivElement | null>(null);

  // 未开语音会话时附件入口也一起关掉：后端那时没有可用的回合，收下文件也没处送。
  const canAttach = voiceActive;

  // 新内容进来就贴底：聊天窗口停在中间是最容易看漏一句的位置。
  useEffect(() => {
    const element = listRef.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [messages]);

  // 气泡只由用户自己收（X / Esc / 切到工作台）：语音对话本来就是长间隔的，
  // 隔一阵没人说话就把记录收走，用户会以为内容丢了。

  /** 收下一批路径（选择器与拖拽共用）。超量只提示、不假装收下。 */
  const addPaths = (paths: readonly string[]) => {
    if (!canAttach || paths.length === 0) return;
    const incoming = describePaths(paths);
    if (incoming.length === 0) return;
    const next = mergeAttachments(attachments, incoming, MAX_ATTACHMENTS);
    setAttachments(next);
    setAttachNotice(
      next.length < attachments.length + incoming.length
        ? t("companion.bubble.attach_limit", { count: MAX_ATTACHMENTS })
        : "",
    );
    onActivity();
  };

  const pickAttachments = async () => {
    if (!canAttach) return;
    // 面板一盖上来窗口就会被判成不可见（REQ-COMP-ATTACH）：
    // 会话层要在面板存在的这段时间里豁免「不可见就收会话」，退出前一定还回去。
    onFilePickerStart?.();
    try {
      const selected = await openFileDialog({ multiple: true });
      // 取消时这里是 null：只在真的选了东西时才往气泡里加，
      // 不能因为「打开过面板」就留下空附件位。
      if (selected) addPaths(Array.isArray(selected) ? selected : [selected]);
    } catch {
      // 没有系统文件选择（浏览器预览）时静默收场：绝不能提示「已添加」而其实没加。
    } finally {
      onFilePickerEnd?.();
    }
  };

  const removeAttachment = (index: number) => {
    setAttachments((current) => current.filter((_, position) => position !== index));
    setAttachNotice("");
  };

  // 原生拖拽事件按窗口派发，只有拿到真实文件路径才知道该读哪份文件；
  // DOM 的 drop 事件里没有路径。回调通过 ref 取最新的开关，避免反复重订阅。
  const dragHandlers = useRef({ canAttach, addPaths });
  dragHandlers.current = { canAttach, addPaths };
  useEffect(() => {
    let unlisten: (() => void) | undefined;
    let disposed = false;
    try {
      getCurrentWindow()
        .onDragDropEvent((event) => {
          const payload = event.payload;
          if (payload.type === "enter") {
            if (dragHandlers.current.canAttach) setDragOver(true);
            return;
          }
          if (payload.type === "leave") {
            setDragOver(false);
            return;
          }
          if (payload.type === "drop") {
            setDragOver(false);
            dragHandlers.current.addPaths((payload as { paths?: string[] }).paths ?? []);
          }
        })
        .then((fn) => {
          if (disposed) fn();
          else unlisten = fn;
        })
        .catch(() => undefined);
    } catch {
      // 非 Tauri 宿主（浏览器预览、测试环境）没有窗口对象：拖拽入口整体不存在，
      // 加号选择仍然可用。这里不能抛，否则整个气泡挂不上去。
    }
    return () => {
      disposed = true;
      unlisten?.();
    };
  }, []);

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!voiceActive) return;
    const text = draft.trim();
    if (!text && attachments.length === 0) return;
    const outgoing: VoiceAttachment[] = attachments.map((item) => ({
      path: item.path,
      name: item.name,
      mimeType: item.mimeType,
    }));
    setDraft("");
    setAttachments([]);
    setAttachNotice("");
    onActivity();
    onSend(text, outgoing);
  };

  const status = voiceStateMeta(voiceState, t);

  return (
    <section
      className="companion-bubble"
      data-side={side}
      style={style}
      role="dialog"
      aria-label={t("companion.bubble.dialog_label")}
    >
      <span className="companion-bubble__tail" data-side={side} style={tailStyle} aria-hidden="true" />
      <div className="companion-bubble__inner">
        <header className="companion-bubble__header">
          <span className={`companion-bubble__dot companion-bubble__dot--${voiceActive ? voiceState : "idle"}`} aria-hidden="true" />
          <span className="companion-bubble__title">{t("companion.bubble.title")}</span>
          <span className="companion-bubble__status">{status.label}</span>
          <button
            type="button"
            className="companion-bubble__close"
            onClick={onClose}
            aria-label={t("companion.bubble.close")}
            title={t("companion.bubble.close_title")}
          >
            <X size={13} />
          </button>
        </header>

        {authRequest ? (
          // 授权卡片（REQ-204）：放在消息列表上方，不混进对话正文——
          // 它不是机器人说的话，而是一个必须由人做的决定。
          <div
            role="alertdialog"
            aria-label={t("companion.bubble.auth_label")}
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
            <div style={{ fontWeight: 600 }}>{authRequest.tool || t("companion.bubble.auth_fallback_tool")}</div>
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
            <div style={{ opacity: 0.75 }}>{authRequest.reason || t("companion.bubble.auth_fallback_reason")}</div>
            <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
              <button type="button" onClick={() => onAuthDecide?.(false)} style={authButtonStyle}>
                {t("companion.bubble.deny")}
              </button>
              <button
                type="button"
                onClick={() => onAuthDecide?.(true)}
                style={{ ...authButtonStyle, fontWeight: 600 }}
              >
                {t("companion.bubble.allow_once")}
              </button>
            </div>
          </div>
        ) : null}

        <div className="companion-bubble__list" ref={listRef} aria-live="polite">
          {messages.length === 0 ? (
            <>
              <p className="companion-bubble__empty">
                {voiceActive ? t("companion.bubble.listening_hint") : status.hint}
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
                  {t("companion.bubble.resume_previous")}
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
                {message.text.trim() || t("companion.bubble.empty_text")}
                {message.attachments?.length ? (
                  // 已发出的附件只留名字：内容已经交给后端读过，气泡不用再预览一份。
                  <span className="companion-bubble__row-files">
                    {message.attachments.map((file, fileIndex) => (
                      <span key={`${file.name}-${fileIndex}`} className="companion-bubble__row-file" title={file.name}>
                        {file.name}
                      </span>
                    ))}
                  </span>
                ) : null}
                {message.results?.map((result) => <button key={result.result_id} type="button"
                  onClick={() => void openVoiceResult({ result_id: result.result_id, revision: result.revision }).catch(console.error)}
                  className="companion-bubble__result">{t("companion.bubble.view_result", { title: result.title })}</button>)}
                {message.judgment ? (
                  // 接话判定的可见标记（REQ-195）：判错时用户能直接指认到哪句、哪条规则。
                  // 用内联样式而不是新加样式表：气泡主题随表情变化，多一处配色更容易打架。
                  <span
                    title={t("companion.bubble.judgment_tooltip", {
                      backend: t(
                        message.judgment.backend === "jev"
                          ? "companion.bubble.judgment_backend_jev"
                          : "companion.bubble.judgment_backend_local",
                      ),
                      reason: message.judgment.reason,
                    })}
                    style={{
                      marginLeft: 6,
                      fontSize: 10,
                      opacity: message.judgment.addressed ? 0.5 : 0.75,
                      whiteSpace: "nowrap",
                    }}
                  >
                    {message.judgment.addressed
                      ? t("companion.bubble.judgment_addressed")
                      : t("companion.bubble.judgment_bystander")}
                    {`（${message.judgment.reason}）`}
                  </span>
                ) : null}
              </p>
            ))
          )}
        </div>

        {/* 本轮要发出去的附件（REQ-COMP-ATTACH）：留在发送前，可以逐个撤掉。
            图片直接给缩略图——文件名认不出是哪张截图。 */}
        {attachments.length > 0 ? (
          <div className="companion-bubble__attachments">
            {attachments.map((item, index) => (
              <AttachmentChip
                key={item.path}
                attachment={item}
                removable
                disabled={!canAttach}
                maxNameWidth="120px"
                onRemove={() => removeAttachment(index)}
              />
            ))}
          </div>
        ) : null}
        {attachNotice ? <p className="companion-bubble__attach-notice">{attachNotice}</p> : null}

        <form
          className="companion-bubble__composer"
          data-drop={dragOver ? "active" : "off"}
          onSubmit={submit}
          // 拖进来的文件由原生事件处理；这里只挡掉浏览器默认的「打开这个文件」。
          onDragOver={(event) => event.preventDefault()}
          onDrop={(event) => event.preventDefault()}
        >
          <button
            type="button"
            className="companion-bubble__attach"
            onClick={() => void pickAttachments()}
            disabled={!canAttach}
            aria-label={t("companion.bubble.attach")}
            title={canAttach ? t("companion.bubble.attach_title") : t("companion.bubble.attach_disabled")}
          >
            <Plus size={15} />
          </button>
          <input
            className="companion-bubble__input"
            value={draft}
            onChange={(event) => {
              setDraft(event.target.value);
              onActivity();
            }}
            onFocus={onActivity}
            disabled={!voiceActive}
            placeholder={
              dragOver
                ? t("companion.bubble.drop_hint")
                : voiceActive
                  ? t("companion.bubble.placeholder_active")
                  : t("companion.bubble.placeholder_idle")
            }
            aria-label={t("companion.bubble.input_label")}
            maxLength={2000}
          />
          <button
            type="submit"
            className="companion-bubble__send"
            disabled={!voiceActive || (draft.trim().length === 0 && attachments.length === 0)}
            aria-label={t("companion.bubble.send")}
            title={t("companion.bubble.send")}
          >
            <Send size={14} />
          </button>
        </form>
      </div>
    </section>
  );
}
