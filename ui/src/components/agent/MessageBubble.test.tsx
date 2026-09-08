import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MessageBubble } from "./MessageBubble";
import type { Message } from "./types";

function renderReflection(reflection: string): string {
  const message: Message = {
    role: "assistant",
    content: "",
    reflection,
  };
  return renderToStaticMarkup(<MessageBubble msg={message} />);
}

describe("MessageBubble task review", () => {
  it("renders a passed review as a collapsed compact status", () => {
    const html = renderReflection(
      "任务复盘通过：已对照用户目标检查，本轮交付未发现明显缺口。",
    );

    expect(html).toContain("<details");
    expect(html).not.toContain("<details open");
    expect(html).toContain("任务复盘通过");
    expect(html).toContain("本轮交付未发现明显缺口");
  });

  it("keeps an incomplete review expanded", () => {
    const html = renderReflection("任务复盘发现缺口：尚未保存笔记");

    expect(html).not.toContain("<details");
    expect(html).toContain("任务复盘发现缺口");
    expect(html).toContain("尚未保存笔记");
  });
});

describe("MessageBubble deep analysis", () => {
  it("renders the dedicated dynamic plan card instead of the generic tool block", () => {
    const message: Message = {
      role: "assistant",
      content: "分析结论",
      toolCalls: [
        { name: "run_deep_analysis", input: {}, output: "{}", status: "done" },
      ],
      deepAnalysis: [
        {
          runId: "da-visible",
          method: "systems_thinking",
          status: "partial",
          stages: [
            { id: "boundary", title: "划定系统边界", status: "completed" },
            { id: "loops", title: "识别反馈回路", status: "error", error: "阶段超时" },
          ],
          summary: "已完成部分分析",
          stopReason: "stage_timeout",
        },
      ],
    };

    const html = renderToStaticMarkup(<MessageBubble msg={message} />);

    expect(html).toContain("深度分析 · 系统思考");
    expect(html).toContain("划定系统边界");
    expect(html).toContain("部分完成");
    expect(html).not.toContain("run_deep_analysis");
  });

  it("renders supporting lenses badges and lens outputs segregated from primary method", () => {
    const message: Message = {
      role: "assistant",
      content: "分析结论",
      toolCalls: [
        { name: "run_deep_analysis", input: {}, output: "{}", status: "done" },
      ],
      deepAnalysis: [
        {
          runId: "da-lenses",
          method: "critical_thinking",
          methodDisplayName: "批判性思维",
          supportingLenses: ["steelman", "premortem"],
          status: "completed",
          stages: [
            {
              id: "audit",
              title: "主张审查与综合",
              status: "completed",
              lensRequirements: [
                { lens_id: "steelman", hook: "claim_review", instructions: "钢人化" },
                { lens_id: "premortem", hook: "risk_review", instructions: "失败预演" },
              ],
            },
          ],
          summary: "全量论证审查完毕",
          lensOutputs: {
            steelman: {
              strongest_interpretation: "该方案在局部环节提效明确",
              key_counterexamples: ["跨部门协作成为新瓶颈"],
              conclusion_adjustment_space: "应缩小提效范围定义",
            },
            premortem: {
              failure_scenarios: ["系统在极端高并发下发生级联雪崩"],
              hidden_triggers: ["历史遗留锁未设置超时"],
              preventive_safeguards: ["增加读写分离与超时熔断"],
            },
          },
        },
      ],
    };

    const html = renderToStaticMarkup(<MessageBubble msg={message} />);

    expect(html).toContain("深度分析 · 主方法：批判性思维");
    expect(html).toContain("辅助视角：钢人化、失败预演");
    expect(html).toContain("+钢人化");
    expect(html).toContain("+失败预演");
    expect(html).toContain("辅助视角输出");
    expect(html).toContain("钢人化视角");
    expect(html).toContain("最强合理解释：");
    expect(html).toContain("该方案在局部环节提效明确");
    expect(html).toContain("失败预演视角");
    expect(html).toContain("失败情景：");
    expect(html).toContain("系统在极端高并发下发生级联雪崩");
  });
});

describe("MessageBubble inference status", () => {
  it("shows the effective effort and a fallback marker", () => {
    const message: Message = {
      role: "assistant",
      content: "回答",
      inference: {
        provider: "anthropic",
        model: "claude-sonnet-4-6",
        requested_effort: "max",
        effective_effort: "provider_default",
        stream_visibility: "summary",
        warnings: ["不支持 max，已回退"],
      },
    };

    const html = renderToStaticMarkup(<MessageBubble msg={message} />);

    expect(html).toContain("推理：provider_default");
    expect(html).toContain("已回退");
    expect(html).toContain("不支持 max，已回退");
  });

  it("does not label a parameter warning as an effort fallback", () => {
    const message: Message = {
      role: "assistant",
      content: "回答",
      inference: {
        provider: "deepseek",
        model: "deepseek-v4-flash",
        requested_effort: "max",
        effective_effort: "max",
        stream_visibility: "full",
        warnings: ["DeepSeek 深度思考模式下 temperature 由模型管理，已忽略自定义值"],
      },
    };

    const html = renderToStaticMarkup(<MessageBubble msg={message} />);

    expect(html).toContain("推理：max");
    expect(html).toContain("参数提示");
    expect(html).not.toContain("已回退");
  });
});

describe("MessageBubble world grounding", () => {
  it("lists offered observation titles and urls", () => {
    const message: Message = {
      role: "assistant",
      content: "回答",
      worldGrounding: {
        offered: true,
        silent: false,
        facts: [
          {
            summary: "[ai/Hacker News AI] Anthropic proves theorems",
            url: "https://example.com/a",
            topic_id: "ai",
          },
        ],
      },
    };

    const html = renderToStaticMarkup(<MessageBubble msg={message} />);
    expect(html).toContain("当下世界");
    expect(html).toContain("提供了 1 条观察");
    expect(html).toContain("Anthropic proves theorems");
    expect(html).toContain("https://example.com/a");
  });

  it("shows an explicit miss when no collected observation matched", () => {
    const message: Message = {
      role: "assistant",
      content: "回答",
      worldGrounding: {
        offered: false,
        silent: false,
        facts: [],
      },
    };

    const html = renderToStaticMarkup(<MessageBubble msg={message} />);
    expect(html).toContain("当下世界");
    expect(html).toContain("未匹配到相关采集观察");
  });

  it("hides grounding on local tasks", () => {
    const message: Message = {
      role: "assistant",
      content: "回答",
      worldGrounding: {
        offered: false,
        silent: true,
        facts: [],
      },
    };

    const html = renderToStaticMarkup(<MessageBubble msg={message} />);
    expect(html).not.toContain("当下世界");
  });
});

describe("MessageBubble mermaid", () => {
  it("renders a mermaid fence as a diagram slot instead of a raw code block", () => {
    const message: Message = {
      role: "assistant",
      content: "```mermaid\ngraph TD\n  A[基础模型] --> B[垂直 Agent]\n```",
    };
    const html = renderToStaticMarkup(<MessageBubble msg={message} />);
    expect(html).toContain("mermaid");
    expect(html).toContain("渲染中");
    expect(html).not.toContain("```mermaid");
  });
});
