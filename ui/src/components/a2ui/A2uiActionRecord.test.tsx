// @vitest-environment jsdom

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MessageBubble } from "../agent/MessageBubble";
import { A2uiActionRecord, formatFieldValue } from "./A2uiActionRecord";
import type { A2uiActionPayload } from "./submit";

// 必须早于模块导入：MessageBubble → ChatMermaid 在导入期就读主题 store，进而调用
// window.matchMedia，而 jsdom 不实现它（vi.hoisted 会被提升到 import 之前执行）。
vi.hoisted(() => {
  if (typeof window !== "undefined" && typeof window.matchMedia !== "function") {
    Object.defineProperty(window, "matchMedia", {
      writable: true,
      value: (query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addEventListener: () => {},
        removeEventListener: () => {},
        addListener: () => {},
        removeListener: () => {},
        dispatchEvent: () => false,
      }),
    });
  }
});

function payloadWith(context: Record<string, unknown>): A2uiActionPayload {
  return {
    surfaceId: "deploy_plan",
    componentId: "b2",
    revision: 3,
    action: { name: "choose_plan", context },
    idempotencyKey: "deploy_plan:b2:3:choose_plan",
  };
}

describe("提交记录卡片", () => {
  it("把动作名与关键字段摊开，并标注 surface 与修订", () => {
    const html = renderToStaticMarkup(
      <A2uiActionRecord payload={payloadWith({ plan: "B", budget: 1200 })} />,
    );

    expect(html).toContain("界面提交");
    expect(html).toContain("choose_plan");
    expect(html).toContain("plan");
    expect(html).toContain("B");
    expect(html).toContain("budget");
    expect(html).toContain("1200");
    expect(html).toContain("rev 3");
    expect(html).toContain("deploy_plan");
    expect(html).toContain("b2");
  });

  it("没有附加字段时给出中性说明，而不是一张空卡片", () => {
    const html = renderToStaticMarkup(<A2uiActionRecord payload={payloadWith({})} />);

    expect(html).toContain("没有附加字段");
    // 动作名仍要在，不然用户只看到一句"没有字段"就不知道点了什么
    expect(html).toContain("choose_plan");
  });

  it("动作名落到 data 属性上，便于测试与排查时定位", () => {
    const html = renderToStaticMarkup(<A2uiActionRecord payload={payloadWith({ plan: "A" })} />);

    expect(html).toContain('data-a2ui-action="choose_plan"');
  });
});

describe("字段值显示", () => {
  it("基本类型直接可读", () => {
    expect(formatFieldValue("B")).toBe("B");
    expect(formatFieldValue(1200)).toBe("1200");
    expect(formatFieldValue(true)).toBe("true");
    expect(formatFieldValue(null)).toBe("—");
  });

  it("复杂值压成有界文本，不撑破卡片", () => {
    const long = { rows: Array.from({ length: 40 }, (_, i) => ({ i, name: `方案${i}` })) };
    const text = formatFieldValue(long);

    expect(text.length).toBeLessThanOrEqual(120);
    expect(text.endsWith("…")).toBe(true);
    expect(text.startsWith("{")).toBe(true);
  });

  it("短对象保留完整 JSON", () => {
    expect(formatFieldValue({ a: 1 })).toBe('{"a":1}');
  });
});

describe("带提交记录的消息气泡", () => {
  it("渲染成卡片，不再同时显示占位标签（同一句话不说两遍）", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "user",
          messageId: "m1",
          turnId: "ui_action:deploy_plan:b2:3:choose_plan",
          content: "（界面提交）动作：choose_plan",
          createdAt: 1700000000000,
          uiAction: payloadWith({ plan: "B" }),
        }}
      />,
    );

    expect(html).toContain("a2ui-action-record");
    expect(html).toContain("界面提交");
    expect(html).toContain("choose_plan");
    expect(html).toContain("plan");
    expect(html).not.toContain("（界面提交）动作：");
  });

  it("普通用户消息不受影响，仍走原来的文本渲染", () => {
    const html = renderToStaticMarkup(
      <MessageBubble
        msg={{
          role: "user",
          messageId: "m2",
          turnId: "t2",
          content: "帮我看下这个方案",
          createdAt: 1700000000000,
        }}
      />,
    );

    expect(html).toContain("帮我看下这个方案");
    expect(html).not.toContain("a2ui-action-record");
  });
});
