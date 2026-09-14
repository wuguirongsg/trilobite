import { describe, expect, it } from "vitest";
import {
  convContentFingerprint,
  convContentUnchanged,
  rememberConvContent,
  toSidecarChatHistory,
} from "./convStorage";
import type { Message } from "./types";

describe("convContentFingerprint", () => {
  it("ignores streaming flags so merely opening a chat is not a content change", () => {
    const stored: Message[] = [{ role: "user", content: "你好" }];
    const opened: Message[] = [{ role: "user", content: "你好", streaming: false }];
    expect(convContentFingerprint(stored)).toBe(convContentFingerprint(opened));
  });

  it("changes when conversational content changes", () => {
    const before: Message[] = [{ role: "user", content: "你好" }];
    const after: Message[] = [
      { role: "user", content: "你好" },
      { role: "assistant", content: "在的" },
    ];
    expect(convContentFingerprint(before)).not.toBe(convContentFingerprint(after));
  });
});

describe("convContentUnchanged", () => {
  it("treats remembered messages as unchanged", () => {
    const messages: Message[] = [{ role: "user", content: "打开但不改" }];
    rememberConvContent("conv-open-only", messages);
    expect(convContentUnchanged("conv-open-only", messages)).toBe(true);
    expect(convContentUnchanged("conv-open-only", [
      ...messages,
      { role: "assistant", content: "新回复" },
    ])).toBe(false);
  });
});

describe("toSidecarChatHistory", () => {
  it("drops the welcome turn and keeps later thought text", () => {
    const messages: Message[] = [
      { role: "assistant", content: "我是 InkAgent，可以帮你搜索资料。" },
      { role: "user", content: "三开关对应三盏灯，怎么一次进门判断？" },
      { role: "assistant", content: "先开一盏灯", thought: "先开 A 等热再开 B" },
    ];

    expect(toSidecarChatHistory(messages)).toEqual([
      {
        role: "user",
        content: "三开关对应三盏灯，怎么一次进门判断？",
        thought: undefined,
        deep_analysis: [],
        mentions: [],
        attachments: [],
      },
      {
        role: "assistant",
        content: "先开一盏灯",
        thought: "先开 A 等热再开 B",
        deep_analysis: [],
        mentions: [],
        attachments: [],
      },
    ]);
  });

  it("replays bounded deep analysis stage conclusions without raw process details", () => {
    const messages: Message[] = [
      { role: "user", content: "分析为什么留存下降" },
      {
        role: "assistant",
        content: "分析完成",
        deepAnalysis: [{
          runId: "da-history",
          method: "systems_thinking",
          methodDisplayName: "系统思考",
          status: "completed",
          summary: "核心问题是激活路径变长。",
          unresolvedQuestions: ["新用户来自哪些渠道？"],
          planningThought: "不应进入历史上下文",
          stages: [{
            id: "frame",
            title: "界定系统",
            status: "completed",
            summary: "主要瓶颈位于首次价值体验之前。",
            evidenceRefs: ["ev-1"],
            assumptions: ["渠道结构没有突变"],
            unknowns: ["分渠道留存"],
            thought: "原始阶段思考不应进入历史上下文",
            interactions: [{
              id: "frame:model:1",
              kind: "model",
              status: "completed",
              thought: "内部模型过程不应进入历史上下文",
            }],
          }],
        }],
      },
    ];

    const history = toSidecarChatHistory(messages);
    expect(history[1].deep_analysis).toEqual([{
      run_id: "da-history",
      method: "systems_thinking",
      method_display_name: "系统思考",
      status: "completed",
      summary: "核心问题是激活路径变长。",
      unresolved_questions: ["新用户来自哪些渠道？"],
      stages: [{
        id: "frame",
        title: "界定系统",
        status: "completed",
        summary: "主要瓶颈位于首次价值体验之前。",
        evidence_refs: ["ev-1"],
        assumptions: ["渠道结构没有突变"],
        unknowns: ["分渠道留存"],
      }],
    }]);
    expect(JSON.stringify(history)).not.toContain("原始阶段思考");
    expect(JSON.stringify(history)).not.toContain("内部模型过程");
  });

  it("does not send blocks or toolCalls to the sidecar", () => {
    const messages: Message[] = [
      { role: "user", content: "开始" },
      {
        role: "assistant",
        content: "请确认",
        thought: "先建计划",
        toolCalls: [{ name: "create_plan", input: {}, output: "{}", status: "done" }],
        blocks: [
          { type: "thought", text: "先建计划" },
          { type: "text", text: "请确认" },
        ],
      },
    ];
    const history = toSidecarChatHistory(messages);
    expect(history[1]).not.toHaveProperty("blocks");
    expect(history[1]).not.toHaveProperty("toolCalls");
    expect(history[1].content).toBe("请确认");
    expect(history[1].thought).toBe("先建计划");
  });
});
