import { useCallback, useLayoutEffect, useRef } from "react";
import type { RefObject } from "react";
import { ArrowUp } from "lucide-react";
import { useT } from "../../i18n";
import { MessageBubble } from "./MessageBubble";
import type { Message } from "./types";
import { PAGE_TURNS, earlierWindowStart, windowStartIndex } from "./messageWindow";

/**
 * 对话时间线（REQ-242）。
 *
 * 只渲染最近若干轮，更早的内容收在顶部一个按钮后面。数据仍是全量：这里只是
 * 不把旧消息挂进 DOM，所以发给模型的上下文、导出与复制都不受影响。
 *
 * 之所以不采用「滚到顶自动加载」：用户每滑到顶就会连续触发展开，长会话的 DOM
 * 又会涨回来；而且自动加载会在同一帧里改写 scrollHeight，和 AgentPanel 的锚定
 * 跟随争夺滚动位置。显式点击才能让展开粒度与时机都可控。
 */
export function MessageTimeline({
  messages,
  scrollRef,
  visibleFromMessageId,
  onExpandEarlier,
}: {
  messages: Message[];
  /** 外层滚动容器：展开更早内容时用它做视口补偿。 */
  scrollRef: RefObject<HTMLDivElement>;
  visibleFromMessageId?: string;
  onExpandEarlier: (messageId: string) => void;
}) {
  const t = useT();
  const start = windowStartIndex(messages, visibleFromMessageId);
  // 展开时内容插在视口上方，scrollTop 不变就意味着画面整体下移。
  // 记住「距底部多远」，插入后按新的 scrollHeight 回写，视口就停在原处。
  const pendingRestore = useRef<number | null>(null);

  const expandEarlier = useCallback(() => {
    const container = scrollRef.current;
    if (container) {
      pendingRestore.current = container.scrollHeight - container.scrollTop;
    }
    const anchor = messages[earlierWindowStart(messages, start)];
    if (!anchor?.messageId) {
      pendingRestore.current = null;
      return;
    }
    onExpandEarlier(anchor.messageId);
  }, [messages, start, scrollRef, onExpandEarlier]);

  useLayoutEffect(() => {
    const container = scrollRef.current;
    const keep = pendingRestore.current;
    // 只补偿自己触发的展开；切换会话、尾部追加都不该改写滚动位置。
    if (!container || keep === null) return;
    pendingRestore.current = null;
    container.scrollTop = Math.max(0, container.scrollHeight - keep);
  }, [start, scrollRef]);

  return (
    <>
      {start > 0 && (
        <div className="flex justify-center">
          <button
            type="button"
            onClick={expandEarlier}
            className="flex items-center gap-1.5 rounded-full border border-outline-variant/25 bg-surface px-3 py-1 text-2xs font-medium text-on-surface-variant shadow-sm transition-colors hover:bg-surface-container hover:text-on-surface"
          >
            <ArrowUp size={12} />
            {t("agent.timeline.show_earlier", { turns: PAGE_TURNS })}
            <span className="text-on-surface-variant/40">
              {t("agent.timeline.remaining", { count: start })}
            </span>
          </button>
        </div>
      )}
      {messages.slice(start).map((msg, i) => (
        // key 用 messageId：按索引作 key 时，展开会让整列索引平移，
        // React 会把每一条都当成新节点重挂载，比不截断更卡。
        <MessageBubble key={msg.messageId ?? `window-${start + i}`} msg={msg} />
      ))}
    </>
  );
}
