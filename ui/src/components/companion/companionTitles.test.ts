import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ConvMeta } from "../agent/types";
import type { CompanionGoal, CompanionMessage } from "./companionMessagesClient";

const mocks = vi.hoisted(() => ({ generate: vi.fn(), messages: vi.fn() }));
vi.mock("../agent/convStorage", () => ({ requestGeneratedTitle: mocks.generate }));
vi.mock("./companionMessagesClient", () => ({ COMPANION_HOME_ID: "companion:b:home", listCompanionMessages: mocks.messages }));
import { companionTitleInput, generateCompanionTitles, invalidateCompanionTitle } from "./companionTitles";

const meta = (extra: Partial<ConvMeta> = {}): ConvMeta => ({ id: "companion:b:titles", owner: "companion", title: "新对话", createdAt: 1, updatedAt: 1, ...extra });
const row = (sender: "user" | "agent_b", content: string, phase_id?: string) => ({ sender, content, phase_id, channel: "user_b" }) as CompanionMessage;

describe("companion content titles", () => {
  beforeEach(() => { vi.clearAllMocks(); invalidateCompanionTitle("companion:b:titles"); });

  it("uses actual user and B dialogue instead of a truncated label", () => {
    const input = companionTitleInput(meta(), [row("user", "分析射电接收机的差异"), row("agent_b", "两者的调谐方式不同")]);
    expect(input?.messages).toEqual([{ role: "user", content: "分析射电接收机的差异" }, { role: "assistant", content: "两者的调谐方式不同" }]);
  });

  it("titles an autonomous session from its goal without requiring a user message", () => {
    const goal = { statement: "基于真实运行问题改进智能体", phase_id: "current" } as CompanionGoal;
    const input = companionTitleInput(meta(), [row("agent_b", "发现恢复状态异常", "current")], goal);
    expect(input?.messages[0]).toEqual({ role: "user", content: goal.statement });
    expect(input?.messages[1].content).toBe("发现恢复状态异常");
    const oldHostFallback = companionTitleInput(meta({ title: goal.statement, titleGenerated: true }), [], goal);
    expect(oldHostFallback?.legacyFallback).toBe(true);
    expect(oldHostFallback?.messages[0].content).toBe(goal.statement);
  });

  it("preserves manual titles and recognizes the old exact first-message fallback", () => {
    const rows = [row("user", "请实现终端客户端并保留审批与取消路径")];
    expect(companionTitleInput(meta({ title: "我的开发记录", titleGenerated: true }), rows)).toBeNull();
    const input = companionTitleInput(meta({ title: rows[0].content.slice(0, 30), titleGenerated: true }), rows);
    expect(input?.legacyFallback).toBe(true);
  });

  it("does not feed old goal phases into the new title", () => {
    const goal = { statement: "新的任务", phase_id: "new" } as CompanionGoal;
    const input = companionTitleInput(meta(), [row("user", "旧目标", "old"), row("agent_b", "新阶段进展", "new")], goal);
    expect(JSON.stringify(input)).not.toContain("旧目标");
    expect(JSON.stringify(input)).toContain("新阶段进展");
  });

  it("backfills the directory, deduplicates checks and retries after a first message", async () => {
    mocks.messages.mockResolvedValue([]);
    const m = meta();
    await generateCompanionTitles([m], [], () => true);
    expect(mocks.generate).not.toHaveBeenCalled();
    mocks.messages.mockResolvedValue([row("user", "研究终端交互")]);
    await generateCompanionTitles([m], [], () => true);
    expect(mocks.messages).toHaveBeenCalledTimes(1);
    invalidateCompanionTitle(m.id);
    await generateCompanionTitles([m], [], () => true);
    expect(mocks.generate).toHaveBeenCalledWith(m.id, [{ role: "user", content: "研究终端交互" }], false);
  });
});
