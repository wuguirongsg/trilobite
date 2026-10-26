/**
 * 把 B 的运行轨迹挑成「值得说出口的几句话」。
 *
 * 为什么不让模型读整份轨迹：播报只要四个节点——开始了、需要你确认、没做成、做完了。
 * 其余工具调用是过程噪音，念出来只会打断对话。所以这里用一条确定的规则，
 * 模型只负责把这些节点说自然（在后端 /narration 里），不负责判断该不该说。
 *
 * 规则必须和后端的契约严格对齐，否则会发出注定被拒的请求：
 *   - start 只在 source_seq === 0 且运行仍在进行时成立；
 *   - done / error / auth_required 要求该 seq 上确实存在同类型的事件，
 *     没有对应事件就不说（后端会返回空，白跑一次合成）。
 */

import type { NarrationKind } from "../../lib/voice/controller";
import type { CompanionRun, CompanionRunEvent } from "./companionMessagesClient";

export interface NarrationCue {
  runId: string;
  sourceSeq: number;
  kind: NarrationKind;
}

/** 只播新鲜运行：窗口一打开就把三天前的历史结果念一遍，是最劝退的体验。 */
export const NARRATION_MAX_AGE_MS = 5 * 60_000;

function newest(events: CompanionRunEvent[], type: string): CompanionRunEvent | undefined {
  for (let index = events.length - 1; index >= 0; index -= 1) {
    if (events[index].type === type) return events[index];
  }
  return undefined;
}

export function narrationCues(
  runs: CompanionRun[],
  events: Record<string, CompanionRunEvent[]>,
  nowMs = Date.now(),
  maxAgeMs = NARRATION_MAX_AGE_MS,
): NarrationCue[] {
  const cues: NarrationCue[] = [];
  for (const run of runs) {
    if (run.lane_kind !== "companion_b") continue;
    const createdAtMs = run.created_at * 1000;
    if (!Number.isFinite(createdAtMs) || nowMs - createdAtMs > maxAgeMs) continue;

    const list = events[run.run_id] ?? [];
    if (run.status === "running") {
      cues.push({ runId: run.run_id, sourceSeq: 0, kind: "start" });
    }

    // 等授权比进度更急：任务卡住时，用户需要马上知道自己在等什么。
    const auth = newest(list, "auth_required");
    if (auth) cues.push({ runId: run.run_id, sourceSeq: auth.seq, kind: "auth_required" });

    if (run.status === "failed" || run.status === "cancelled" || run.status === "interrupted") {
      const failure = newest(list, "error");
      if (failure) cues.push({ runId: run.run_id, sourceSeq: failure.seq, kind: "error" });
    }

    if (run.status === "completed") {
      const finished = newest(list, "done");
      if (finished) cues.push({ runId: run.run_id, sourceSeq: finished.seq, kind: "done" });
    }
  }
  return cues;
}
