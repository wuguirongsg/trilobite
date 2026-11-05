import { useEffect, useState } from "react";
import { useVoiceStore } from "../../lib/voice/controller";

/**
 * 语音解说的「电影字幕」：悬浮在输入框上方，不遮挡输入区。
 *
 * - 字幕以输入框整宽为参照居中，锚在输入框上沿之外（`bottom-full`），
 *   因此永远不会压住 textarea 与操作行。
 * - 容器 `pointer-events-none`：浮在消息区上方但不吃点击，滚动/选中照常。
 * - 播报结束保留 220ms 淡出，避免字幕「啪」地消失。
 */
export function NarrationSubtitle({ conversationId }: { conversationId: string }) {
  const owner = useVoiceStore((state) => state.conversationId);
  const speechText = useVoiceStore((state) => state.speechText);
  const live = owner === conversationId ? speechText.trim() : "";
  const [sticky, setSticky] = useState("");
  const [leaving, setLeaving] = useState(false);

  useEffect(() => {
    if (live) {
      setSticky(live);
      setLeaving(false);
      return;
    }
    if (!sticky) return;
    setLeaving(true);
    const timer = setTimeout(() => {
      setSticky("");
      setLeaving(false);
    }, 220);
    return () => clearTimeout(timer);
  }, [live, sticky]);

  const text = live || sticky;
  if (!text) return null;

  return (
    <div
      className="narration-subtitle pointer-events-none absolute inset-x-0 bottom-full z-20 mb-2 flex justify-center px-3"
      data-leaving={live ? "false" : "true"}
      aria-hidden={leaving ? true : undefined}
    >
      <p role="status" aria-live="polite">{text}</p>
    </div>
  );
}
