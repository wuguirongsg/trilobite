// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useI18n } from "../../i18n";
import type { SnnStatus } from "../../lib/snn";

const mocks = vi.hoisted(() => ({ fetchSnnStatus: vi.fn(), setSnnLearning: vi.fn(), rollbackSnn: vi.fn(), setSnnEnabled: vi.fn() }));
vi.mock("../../lib/snn", () => mocks);
import { SettingsSnnTab, SnnLearningView } from "./SettingsSnnTab";

const data: SnnStatus = {
  available: true, enabled: true, snn_enabled: true, trainer_ready: true, neurons: 64, input_features: 256,
  generation: 2, samples_total: 1, training_attempts: 2, promotions: 1, active_habits: 1,
  seed_examples: 52, counts: {}, can_rollback: true,
  samples: [{ id: "sample", task: "分析 README.md", created: 1, status: "promoted", active: true, run_id: "run",
    actions: [{ name: "read_file", args: { path: "README.md" } }] }],
  trainings: [{ id: "train", sample_id: "sample", created: 1, finished: 2, status: "promoted", reason: "new_trace_learned_old_replay_retained",
    metrics: { new_before: 1, new_after: 2, new_total: 2, old_before: 50, old_after: 50, old_total: 60 } }],
};
const noop = () => {};
let root: Root | undefined;
let host: HTMLDivElement;
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  useI18n.setState({ locale: "zh-CN" }); vi.resetAllMocks();
  mocks.fetchSnnStatus.mockResolvedValue(data);
  host = document.createElement("div"); document.body.appendChild(host);
});
afterEach(async () => { if (root) await act(async () => root!.unmount()); root = undefined; host.remove(); });
async function mount() { root = createRoot(host); await act(async () => root!.render(<SettingsSnnTab />)); }
async function click(label: string) {
  const button = [...host.querySelectorAll("button")].find(b => b.textContent === label);
  expect(button).toBeDefined(); await act(async () => button!.click());
}
it("shows actual counts, provenance, targets, and validation limits", () => {
  const html = renderToStaticMarkup(<SnnLearningView data={data} onRefresh={noop} onToggle={noop} onRollback={noop} />);
  expect(html).toContain("64"); expect(html).toContain("52"); expect(html).toContain("已启用");
  expect(html).toContain("未经用户确认"); expect(html).toContain("README.md"); expect(html).toContain("不能证明未知场景");
});
it("does not report an inactive old promotion as an active habit", () => {
  const html = renderToStaticMarkup(<SnnLearningView data={{ ...data, samples: [{ ...data.samples![0], active: false }] }} onRefresh={noop} onToggle={noop} onRollback={noop} />);
  expect(html).toContain("已离开当前版本"); expect(html).not.toContain(">已启用<");
});
it("describes queued records as waiting rather than failure", () => {
  const html = renderToStaticMarkup(<SnnLearningView data={{ ...data, trainings: [{ ...data.trainings![0], status: "queued", reason: "", metrics: {} }] }} onRefresh={noop} onToggle={noop} onRollback={noop} />);
  expect(html).toContain("等待前面的训练"); expect(html).not.toContain("训练未完成，原模型继续可用");
});
it("pauses and resumes using the returned persistent state", async () => {
  mocks.setSnnLearning.mockResolvedValueOnce({ ...data, enabled: false }).mockResolvedValueOnce(data);
  await mount(); await click("暂停学习"); expect(mocks.setSnnLearning).toHaveBeenLastCalledWith(false);
  expect(host.textContent).toContain("持续学习已暂停"); await click("继续学习");
  expect(mocks.setSnnLearning).toHaveBeenLastCalledWith(true);
});
it("uses a separate persistent master switch and disables learning controls while off", async () => {
  mocks.setSnnEnabled.mockResolvedValueOnce({ ...data, snn_enabled: false }).mockResolvedValueOnce(data);
  await mount();
  const toggle = () => host.querySelector<HTMLButtonElement>('[role="switch"]')!;
  expect(toggle().getAttribute("aria-checked")).toBe("true");
  await act(async () => toggle().click());
  expect(mocks.setSnnEnabled).toHaveBeenLastCalledWith(false);
  expect(host.textContent).toContain("SNN 已关闭");
  expect([...host.querySelectorAll("button")].find(b => b.textContent === "暂停学习")?.disabled).toBe(true);
  expect(mocks.setSnnLearning).not.toHaveBeenCalled();
  await act(async () => toggle().click());
  expect(mocks.setSnnEnabled).toHaveBeenLastCalledWith(true);
  expect(toggle().getAttribute("aria-checked")).toBe("true");
});
it("requires engine restart when the backend lacks master control", () => {
  const html = renderToStaticMarkup(<SnnLearningView data={{ ...data, snn_enabled: undefined }} onMasterToggle={noop} onRefresh={noop} onToggle={noop} onRollback={noop} />);
  expect(html).toContain("重启智能引擎");
  expect(html).toContain('role="switch"');
});
it("shows evidence exclusion separately from teacher approval and keeps reasons readable", () => {
  const html = renderToStaticMarkup(<SnnLearningView data={{ ...data, evidence_reviews: [{ run_id: "filter-run", created: 1, status: "evaluated", total: 2, kept: 1,
    decisions: [{ id: "snn-1", useful: true, reason: "提供必要定义" }, { id: "snn-2", useful: false, reason: "决策文档与任务无关" }],
  }] }} onRefresh={noop} onToggle={noop} onRollback={noop} />);
  expect(html).toContain("SNN 结果有效性判断"); expect(html).toContain("保留 1 条，剔除 1 条");
  expect(html).toContain("剔除：决策文档与任务无关"); expect(html).toContain("不加入正式分析上下文");
});
it("confirms rollback and reflects the restored model", async () => {
  mocks.rollbackSnn.mockResolvedValue({ ...data, generation: 1, enabled: false, can_rollback: false, active_habits: 0 });
  await mount(); await click("回退上一版"); expect(mocks.rollbackSnn).not.toHaveBeenCalled();
  const dialog = document.querySelector('[role="dialog"]'); expect(dialog).not.toBeNull();
  const confirm = [...dialog!.querySelectorAll("button")].find(b => b.textContent === "回退上一版")!;
  await act(async () => confirm.click()); expect(mocks.rollbackSnn).toHaveBeenCalledOnce();
  expect(host.textContent).toContain("持续学习已暂停");
});
it("distinguishes proposed credit, activated weights, held scenarios and rollback", () => {
  const feedback = [{ run_id: "credit-run", created: 1, status: "queued", active: false, training_id: null,
    decisions: [{ id: "snn-1", reward: -1, reason: "读取了无关决策文档" }, { id: "snn-2", reward: 1, reason: "找到了框架配置" }] }];
  const render = (status: string, active = false) => renderToStaticMarkup(<SnnLearningView data={{ ...data, feedback_ready: true, held_scenarios: 1,
    feedback: [{ ...feedback[0], status, active }] }} onRefresh={noop} onToggle={noop} onRollback={noop} />);
  expect(render("queued")).toContain("等待权重训练");
  expect(render("queued")).toContain("建议处罚 −1：读取了无关决策文档");
  expect(render("queued")).toContain("建议奖励 +1：找到了框架配置");
  expect(render("queued")).toContain("暂缓自主执行的场景：1 个");
  expect(render("promoted", true)).toContain("权重更新已纳入当前版本");
  expect(render("promoted", false)).toContain("权重更新已离开当前版本");
  expect(render("rejected")).toContain("权重未启用");
  expect(render("neutral")).toContain("本轮不调整");
});
it("provides recovery when the engine is unavailable", async () => {
  mocks.fetchSnnStatus.mockRejectedValueOnce(new Error("no_port"));
  await mount(); expect(host.querySelector('[role="alert"]')?.textContent).toContain("智能引擎");
  await click("刷新"); expect(host.textContent).toContain("SNN 学习");
});
it("renders English and unconfigured states", () => {
  useI18n.setState({ locale: "en-US" });
  const html = renderToStaticMarkup(<SnnLearningView data={{ available: false }} onRefresh={noop} onToggle={noop} onRollback={noop} />);
  expect(html).toContain("SNN learning"); expect(html).toContain("not configured");
});
it("explains zero training without treating collection checks as learned habits", () => {
  const html = renderToStaticMarkup(<SnnLearningView data={{ ...data, samples_total: 0, training_attempts: 0, active_habits: 0, samples: [], trainings: [], collection_attempts: 2, collection_skipped: 2,
    collections: [{ run_id: "run-source", created: 1, updated: 2, status: "skipped", reason: "snn_already_executed", tool: "read_file" },
      { run_id: "run-candidate", created: 1, updated: 3, status: "skipped", reason: "candidate_unavailable", tool: "search_files" }],
  }} onRefresh={noop} onToggle={noop} onRollback={noop} />);
  expect(html).toContain("任务尚未形成合格示范");
  expect(html).toContain("已评估 2 轮，2 轮未入队");
  expect(html).toContain("SNN 已预先取证");
  expect(html).toContain("读取范围无法映射");
  expect(html).toContain("仅记录本次版本升级后的任务");
  expect(html).not.toContain(">已启用<");
});
it("keeps model review approval separate from training and activation", () => {
  const html = renderToStaticMarkup(<SnnLearningView data={{ ...data, samples_total: 1, training_attempts: 0, active_habits: 0, samples: [{ ...data.samples![0], active: false, status: "queued", review: { reason: "README 提供了框架证据。", steps: 1 } }], trainings: [],
    review_counts: { approved: 1, rejected: 1 }, reviews: [
      { run_id: "approved", created: 1, finished: 2, status: "approved", reason: "README 提供了框架证据。", assessment: { reason: "README 提供了框架证据。", steps: 1 } },
      { run_id: "rejected", created: 3, finished: 4, status: "rejected", reason: "不必要的重复读取。", assessment: { reason: "不必要的重复读取。", steps: 0 } },
    ],
  }} onRefresh={noop} onToggle={noop} onRollback={noop} />);
  expect(html).toContain("大模型示范审查"); expect(html).toContain("额外审查一次");
  expect(html).toContain("审查通过 1 轮，未通过 1 轮"); expect(html).toContain("不代表已学会或已启用");
  expect(html).toContain("不进入训练"); expect(html).toContain("不必要的重复读取");
  expect(html).toContain("结束后交回大模型"); expect(html).not.toContain(">已启用<");
});
it("explains review timeouts independently of training failures", () => {
  const html = renderToStaticMarkup(<SnnLearningView data={{ ...data, reviews: [{ run_id: "timeout", created: 1, finished: 2, status: "error", reason: "review_timeout", assessment: null }] }} onRefresh={noop} onToggle={noop} onRollback={noop} />);
  expect(html).toContain("审查超时"); expect(html).toContain("后续任务仍可采集");
  expect(html).not.toContain("review_timeout");
});
