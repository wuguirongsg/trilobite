/** L2 提交型交互的纯函数：载荷、幂等键、提交回合 turnId、过期判定。
 *
 * 这里的字符串是与 sidecar 的**跨进程约定**（`tlb_agent/a2ui/action.py`、
 * `a2ui/submission.py`），因此用字面量断言而不是比对本地常量：
 * 两边一旦漂移，症状不是崩溃，而是所有提交被 sidecar 判为"幂等标识与内容不一致"而拒。
 */

import { describe, expect, it } from "vitest";
import {
  A2UI_FORM_VALUE_MAX_CHARS,
  buildActionPayload,
  buildIdempotencyKey,
  buildSubmissionMessage,
  isSnapshotStale,
  latestSurfaceRevisions,
  submissionTurnId,
  submittedActionKeys,
} from "./submit";
import type { StreamBlock } from "../agent/types";

function surfaceBlocks(entries: Array<[string, number]>): StreamBlock[] {
  return entries.map(([surfaceId, revision]) => ({
    type: "ui_surface",
    snapshot: { surfaceId, revision, summary: "", components: [], dataModel: {} },
  }));
}

describe("L2 提交载荷", () => {
  it("幂等键是确定性的：同内容必得同键（否则双击去重必然失效）", () => {
    expect(buildIdempotencyKey("s1", "b1", 3, "choose_plan")).toBe("s1:b1:3:choose_plan");
    expect(buildIdempotencyKey("s1", "b1", 3, "choose_plan")).toBe(
      buildIdempotencyKey("s1", "b1", 3, "choose_plan"),
    );
    // 任一要素不同 → 不同键（这正是"改了修订就是另一次提交"的语义）
    expect(buildIdempotencyKey("s1", "b1", 4, "choose_plan")).not.toBe(
      buildIdempotencyKey("s1", "b1", 3, "choose_plan"),
    );
  });

  it("提交回合的 turnId 由幂等键派生，前缀与 sidecar 一致", () => {
    expect(submissionTurnId("s1:b1:3:choose_plan")).toBe("ui_action:s1:b1:3:choose_plan");
  });

  it("载荷只带结构化字段，并带上派生出的幂等键", () => {
    expect(
      buildActionPayload({
        surfaceId: "s1",
        componentId: "b1",
        revision: 3,
        actionName: "choose_plan",
        context: { plan: "B" },
      }),
    ).toEqual({
      surfaceId: "s1",
      componentId: "b1",
      revision: 3,
      action: { name: "choose_plan", context: { plan: "B" } },
      idempotencyKey: "s1:b1:3:choose_plan",
    });
  });
});

describe("过期判定", () => {
  it("扫描整个对话，取每个 surface 出现过的最新修订", () => {
    const messages = [
      { blocks: surfaceBlocks([["s1", 1]]) },
      { blocks: surfaceBlocks([["s1", 4], ["s2", 2]]) },
      {},
    ];
    expect(latestSurfaceRevisions(messages)).toEqual({ s1: 4, s2: 2 });
  });

  it("修订落后于最新版即过期；没见过的不算过期（交给 sidecar 定夺）", () => {
    expect(isSnapshotStale("s1", 1, { s1: 4 })).toBe(true);
    expect(isSnapshotStale("s1", 4, { s1: 4 })).toBe(false);
    expect(isSnapshotStale("s9", 1, { s1: 4 })).toBe(false);
  });
});


describe("记录消息（按钮提交落进会话的那一条）", () => {
  it("turnId 由幂等键派生；正文只是展示标签，载荷才是给模型的那份", () => {
    const message = buildSubmissionMessage(
      {
        surfaceId: "s1",
        componentId: "b1",
        revision: 3,
        actionName: "choose_plan",
        context: { plan: "B" },
      },
      { messageId: "m1", createdAt: 42 },
    );

    expect(message.turnId).toBe("ui_action:s1:b1:3:choose_plan");
    expect(message.role).toBe("user");
    expect(message.createdAt).toBe(42);
    expect(message.content).toBe("（界面提交）动作：choose_plan");
    expect(message.uiAction?.action).toEqual({ name: "choose_plan", context: { plan: "B" } });
  });
});

describe("已提交判定：从会话记录派生，不依赖模型是否重画界面", () => {
  const record = (surfaceId: string, componentId: string, revision: number, actionName: string) =>
    buildSubmissionMessage(
      { surfaceId, componentId, revision, actionName, context: {} },
      { messageId: `${surfaceId}-${componentId}-${revision}` },
    );

  it("收集记录消息里的幂等键；无关消息与重复项都不影响", () => {
    const keys = submittedActionKeys([
      record("s1", "b1", 3, "choose_plan"),
      {},
      record("s2", "b9", 1, "confirm"),
      record("s1", "b1", 3, "choose_plan"),
    ]);
    expect([...keys].sort()).toEqual(["s1:b1:3:choose_plan", "s2:b9:1:confirm"]);
  });

  it("空对话与畸形条目不抛异常", () => {
    expect(submittedActionKeys([]).size).toBe(0);
    expect(submittedActionKeys([{}, { uiAction: undefined }]).size).toBe(0);
  });
});


describe("表单字段值上限（与 sidecar MAX_CONTEXT_VALUE_LEN 对齐）", () => {
  it("Form 里 TextField 的 maxLength 必须等于提交期上限 200", () => {
    // 前端不钉住上限，用户就能打出"必然被拒"的长度，而错误只发生在提交之后
    expect(A2UI_FORM_VALUE_MAX_CHARS).toBe(200);
  });
});
