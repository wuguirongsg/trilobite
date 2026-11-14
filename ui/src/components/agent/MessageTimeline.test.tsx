import { describe, expect, it, beforeAll } from "vitest";
import { createRef } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MessageTimeline } from "./MessageTimeline";
import type { Message } from "./types";
import { useI18n } from "../../i18n";

// 与 MessageBubble.test 一致：固定中文，使按钮文案断言稳定。
beforeAll(() => {
  useI18n.setState({ locale: "zh-CN" });
});

/** n 轮对话：每轮一条提问 + 一条回答。 */
function conversation(turns: number): Message[] {
  const messages: Message[] = [];
  for (let i = 0; i < turns; i += 1) {
    messages.push({ role: "user", content: `问题${i}`, messageId: `u${i}` });
    messages.push({ role: "assistant", content: `回答${i}`, messageId: `a${i}` });
  }
  return messages;
}

function render(messages: Message[], visibleFromMessageId?: string): string {
  const scrollRef = createRef<HTMLDivElement>();
  return renderToStaticMarkup(
    <MessageTimeline
      messages={messages}
      scrollRef={scrollRef}
      visibleFromMessageId={visibleFromMessageId}
      onExpandEarlier={() => {}}
    />,
  );
}

describe("MessageTimeline", () => {
  it("renders only the most recent turns for a long conversation", () => {
    const html = render(conversation(21));
    expect(html).toContain("问题20");
    expect(html).toContain("问题11");
    // 第 11 轮之前的内容不挂载，但数据仍在 store 里（这里只验证渲染层）
    expect(html).not.toContain("问题10");
    expect(html).not.toContain("问题0");
    expect(html).toContain("显示更早的 10 轮");
  });

  it("leaves a short conversation untouched", () => {
    const html = render(conversation(20));
    expect(html).toContain("问题0");
    expect(html).toContain("问题19");
    expect(html).not.toContain("显示更早");
  });

  it("honours the expanded anchor", () => {
    const html = render(conversation(21), "u0");
    expect(html).toContain("问题0");
    expect(html).not.toContain("显示更早");
  });
});
