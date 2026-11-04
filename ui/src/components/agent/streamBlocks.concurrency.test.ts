import { describe, expect, it } from "vitest";

import { applyToolEnd, applyToolStart } from "./streamBlocks";
import type { StreamBlock, ToolCall } from "./types";

function toolBlocks(blocks: StreamBlock[]): ToolCall[] {
  return blocks.flatMap((block) => (block.type === "tool" ? [block.tool] : []));
}

function start(tool: ToolCall, blocks?: StreamBlock[]): StreamBlock[] {
  return applyToolStart(blocks, tool);
}

describe("并发工具调用的结果配对", () => {
  it("同名并发按调用顺序返回时，每个结果落到自己的卡片", () => {
    let blocks = start({ name: "read_file", callId: "call-a", input: { path: "a.md" }, status: "running" });
    blocks = start({ name: "read_file", callId: "call-b", input: { path: "b.md" }, status: "running" }, blocks);
    blocks = applyToolEnd(blocks, "read_file", "A 的内容", true, undefined, "call-a");
    blocks = applyToolEnd(blocks, "read_file", "B 的内容", true, undefined, "call-b");

    const [first, second] = toolBlocks(blocks);
    expect(first.input.path).toBe("a.md");
    expect(first.output).toBe("A 的内容");
    expect(second.input.path).toBe("b.md");
    expect(second.output).toBe("B 的内容");
  });

  it("同名并发乱序返回时，仍按 callId 精确归位", () => {
    let blocks = start({ name: "read_file", callId: "call-a", input: { path: "a.md" }, status: "running" });
    blocks = start({ name: "read_file", callId: "call-b", input: { path: "b.md" }, status: "running" }, blocks);
    // b 先完成：按名字 + 后进先出会把它写到最后一张卡（a.md）上，callId 不能。
    blocks = applyToolEnd(blocks, "read_file", "B 的内容", true, undefined, "call-b");
    blocks = applyToolEnd(blocks, "read_file", "A 的内容", true, undefined, "call-a");

    const [first, second] = toolBlocks(blocks);
    expect(first.output).toBe("A 的内容");
    expect(second.output).toBe("B 的内容");
  });

  it("不同名并发不会互相占位", () => {
    let blocks = start({ name: "read_file", callId: "call-a", input: { path: "a.md" }, status: "running" });
    blocks = start({ name: "web_search", callId: "call-b", input: { query: "x" }, status: "running" }, blocks);
    blocks = applyToolEnd(blocks, "web_search", "搜索结果", true, undefined, "call-b");
    blocks = applyToolEnd(blocks, "read_file", "A 的内容", true, undefined, "call-a");

    const [first, second] = toolBlocks(blocks);
    expect(first.output).toBe("A 的内容");
    expect(second.output).toBe("搜索结果");
  });

  it("callId 命中不到时退回按名匹配，结果不会丢失", () => {
    let blocks = start({ name: "read_file", input: { path: "a.md" }, status: "running" });
    blocks = applyToolEnd(blocks, "read_file", "A 的内容", true, undefined, "call-unknown");

    const [first] = toolBlocks(blocks);
    expect(first.status).toBe("done");
    expect(first.output).toBe("A 的内容");
  });

  it("旧事件没有 callId 时保持原有按名匹配行为", () => {
    let blocks = start({ name: "read_file", input: { path: "a.md" }, status: "running" });
    blocks = applyToolEnd(blocks, "read_file", "A 的内容");

    const [first] = toolBlocks(blocks);
    expect(first.status).toBe("done");
    expect(first.output).toBe("A 的内容");
  });
});
