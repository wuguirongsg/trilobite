// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CompanionGoalPanel } from "./CompanionGoalPanel";
import { useI18n } from "../../i18n";
import type { CompanionGoalAgenda } from "./companionMessagesClient";

const mutate = vi.hoisted(() => vi.fn());
vi.mock("./companionMessagesClient", () => ({ mutateCompanionGoal: mutate }));
const fixture = (): CompanionGoalAgenda => ({
  revision: "one", observation_count: 3, a_concurrency_limit: 2, queue: { running: 1, queued: 2 },
  goals: [{ goal_id: "g1", source: "user", statement: "提升工具可靠性", success_signal: "复现用例通过",
    status: "proposed", version: 2, priority: 1, project_id: null, reason: "", stage: "plan", nodes: [] },
  { goal_id: "default", source: "default", statement: "根据真实运行改进系统", success_signal: "真实指标改善",
    status: "active", version: 1, priority: -100, project_id: null, stage: "observe", reason: "等待新证据", nodes: [{
      node_id: "n1", goal_id: "default", parent_id: null, depth: 1, title: "修复工具结果丢失", success_signal: "重放不丢失",
      project_id: "p1", status: "evaluating", reason: "A 报告完成，等待 B 验证", task_id: "a1", attempts: 0,
      evidence: ["main-run:r1"], dependencies: [],
    }] }], evaluations: [{ seq: 1, goal_id: "default", node_id: "n1", kind: "evaluating", reason: "等待 B 对照标准验收", run_id: "r2" }],
  issues: [{ issue_id: "issue1", goal_id: "default", title: "工具结果丢失", category: "system", rationale: "真实主对话复现", verification: "重连测试" }],
});

describe("CompanionGoalPanel", () => {
  let container: HTMLDivElement; let root: Root;
  const onChange = vi.fn(), onOpenTask = vi.fn();
  beforeEach(() => {
    vi.clearAllMocks();
    // 断言按中文写：jsdom 的 navigator.language 是 en-US，不固定就随环境漂移。
    useI18n.setState({ locale: "zh-CN" });
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container);
    mutate.mockResolvedValue({ goal_agenda: fixture() });
  });
  afterEach(() => { act(() => root.unmount()); container.remove(); });
  async function render(agenda = fixture()) {
    await act(async () => { root.render(<CompanionGoalPanel agenda={agenda} projects={[]} onChange={onChange} onClose={() => {}} onOpenTask={onOpenTask} />); });
  }
  function button(text: string) { return Array.from(container.querySelectorAll("button")).find((b) => b.textContent === text)!; }
  function input(label: string, value: string) {
    const node = Array.from(container.querySelectorAll("label")).find((l) => l.textContent === label)!;
    const field = container.querySelector<HTMLTextAreaElement>(`[id='${node.htmlFor}']`)!;
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  }
  it("marks a goal that claims to be working but has not moved", async () => {
    const agenda = fixture();
    agenda.goals[1].progress = { state: "stalled", waiting_for: { kind: "working", reason: "正在执行已批准的步骤" }, since_progress_seconds: 3600 };
    await render(agenda);
    expect(container.textContent).toContain("停滞 1.0 小时");
    expect(container.querySelector('[data-status="stalled"]')?.getAttribute("title")).toContain("正在执行已批准的步骤");
  });

  it("hides the stall badge for a legitimate wait", async () => {
    const agenda = fixture();
    agenda.goals[1].progress = { state: "legal_wait", waiting_for: { kind: "scheduled", reason: "等待下次自动检查" }, since_progress_seconds: 86400 };
    await render(agenda);
    expect(container.textContent).not.toContain("停滞");
  });

  it("shows accumulated cost so spending is visible per goal", async () => {
    const agenda = fixture();
    agenda.goals[1].cost = { runs: 18, model_calls: 214, input_tokens: 1830000,
      output_tokens: 42000, cache_read_tokens: 0, measured_runs: 18 };
    await render(agenda);
    expect(container.textContent).toContain("已用 214 次模型调用");
    expect(container.textContent).toContain("1,830,000");
    expect(container.textContent).not.toContain("未结算");
  });

  it("admits when only part of the runs have cost data", async () => {
    // 回填与历史缺口并存时，token 之和只是「已知部分」；不标注就会被当成全量。
    const agenda = fixture();
    agenda.goals[1].cost = { runs: 105, model_calls: 60, input_tokens: 500000,
      output_tokens: 12000, cache_read_tokens: 0, measured_runs: 30 };
    await render(agenda);
    expect(container.textContent).toContain("已用 60 次模型调用");
    expect(container.textContent).toContain("仅 30/105 轮有成本数据");
  });

  it("stays quiet for a goal with no runs yet", async () => {
    const agenda = fixture();
    agenda.goals[1].cost = { runs: 0, model_calls: 0, input_tokens: 0,
      output_tokens: 0, cache_read_tokens: 0, measured_runs: 0 };
    await render(agenda);
    expect(container.querySelector('[data-testid="goal-cost"]')).toBeNull();
  });

  it("shows real source, queue, node criteria, provenance and evaluation without editable default root", async () => {
    await render();
    expect(container.textContent).toContain("主 Agent 观察 3 条 · A 运行 1 · 排队 2 · 每目标上限 2");
    expect(container.textContent).toContain("待确认"); expect(container.textContent).toContain("待 B 验收");
    expect(container.textContent).toContain("main-run:r1"); expect(container.textContent).toContain("等待 B 对照标准验收");
    const defaultRoot = Array.from(container.querySelectorAll("article")).find((a) => a.textContent?.includes("系统默认"))!;
    expect(defaultRoot.textContent).not.toContain("编辑"); expect(defaultRoot.textContent).not.toContain("结束目标");
    await act(async () => button("查看 A 任务与执行记录").click());
    expect(onOpenTask).toHaveBeenCalledWith("a1");
  });
  it("confirms a chat proposal using the displayed version", async () => {
    await render();
    await act(async () => { button("确认启用").click(); await Promise.resolve(); });
    expect(mutate).toHaveBeenCalledWith({ operation: "confirm", goal_id: "g1", version: 2 });
    expect(onChange).toHaveBeenCalled();
  });
  it("shows each goal capacity separately from total running tasks", async () => {
    const agenda = fixture();
    agenda.a_concurrency_limit = 6;
    agenda.queue = { running: 7, queued: 2 };
    agenda.goals[1].a_capacity = { limit: 6, running: 3, queued: 2, available: 3, dispatch_slots: 1, waiting_reasons: ["workspace"] };
    await render(agenda);
    expect(container.textContent).toContain("A 运行 7 · 排队 2 · 每目标上限 6");
    expect(container.textContent).toContain("A 在途 3/6 · 排队 2 · 等待共享工作区");
    expect(container.textContent).not.toContain("A 7/6");
  });
  it("controls default and user goals individually even when their details are collapsed", async () => {
    const agenda = fixture();
    agenda.goals[0].status = "paused";
    await render(agenda);
    await act(async () => button("全部收起").click());
    const toggle = (title: string) => container.querySelector<HTMLButtonElement>(`[aria-label='自主推进：${title}']`)!;
    expect(toggle(agenda.goals[0].statement).getAttribute("aria-checked")).toBe("false");
    expect(toggle(agenda.goals[1].statement).getAttribute("aria-checked")).toBe("true");
    await act(async () => toggle(agenda.goals[0].statement).click());
    expect(mutate).toHaveBeenLastCalledWith({ operation: "resume", goal_id: "g1", version: 2 });
    await act(async () => toggle(agenda.goals[1].statement).click());
    expect(mutate).toHaveBeenLastCalledWith({ operation: "pause", goal_id: "default", version: 1 });
  });
  it("creates a user goal with an explicit completion criterion and optional project scope", async () => {
    await render();
    await act(async () => button("新建长期目标").click());
    await act(async () => { input("目标", "改进失败恢复"); input("怎样算完成", "三种失败均能恢复"); });
    await act(async () => { button("保存目标").click(); await Promise.resolve(); });
    expect(mutate).toHaveBeenCalledWith({ operation: "create", statement: "改进失败恢复", success_signal: "三种失败均能恢复", project_id: null, priority: 0 });
  });
  it("keeps unsaved edits on conflict and does not claim success", async () => {
    mutate.mockRejectedValue(new Error("goal_version_conflict"));
    await render();
    await act(async () => button("新建长期目标").click());
    await act(async () => { input("目标", "保留我的编辑"); input("怎样算完成", "通过验证"); });
    await act(async () => { button("保存目标").click(); await Promise.resolve(); });
    expect(container.querySelector("[role='alert']")?.textContent).toContain("goal_version_conflict");
    expect(container.querySelector<HTMLTextAreaElement>("textarea")?.value).toBe("保留我的编辑");
    expect(onChange).not.toHaveBeenCalled();
  });
  it("filters real goals by source, searches subtask titles, and separates archived goals", async () => {
    const agenda = fixture();
    agenda.goals.push({ ...agenda.goals[0], goal_id: "archived", status: "completed", statement: "已验收旧目标" });
    await render(agenda);
    const navButton = (label: string) => Array.from(container.querySelectorAll<HTMLButtonElement>("nav button")).find((b) => b.textContent?.startsWith(label))!;
    expect(container.querySelectorAll("article")).toHaveLength(2);
    await act(async () => navButton("用户目标").click());
    expect(container.querySelectorAll("article")).toHaveLength(1);
    expect(container.querySelector("article")?.textContent).toContain("提升工具可靠性");
    await act(async () => navButton("目标总览").click());
    const search = container.querySelector<HTMLInputElement>("input[type=search]")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(search, "修复工具结果");
      search.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(container.querySelectorAll("article")).toHaveLength(1);
    expect(container.querySelector("article")?.textContent).toContain("根据真实运行改进系统");
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(search, "");
      search.dispatchEvent(new Event("input", { bubbles: true }));
      navButton("历史归档").click();
    });
    expect(container.querySelectorAll("article")).toHaveLength(1);
    expect(container.querySelector("article")?.textContent).toContain("已验收旧目标");
  });
  it("collapses goal details and shows only actionable nodes on the task board", async () => {
    const agenda = fixture();
    agenda.goals[1].nodes.push({ ...agenda.goals[1].nodes[0], node_id: "done", title: "已验收的子任务", status: "completed" });
    await render(agenda);
    await act(async () => button("全部收起").click());
    expect(container.textContent).not.toContain("main-run:r1");
    await act(async () => button("全部展开").click());
    expect(container.textContent).toContain("main-run:r1");
    await act(async () => Array.from(container.querySelectorAll<HTMLButtonElement>("nav button")).find((b) => b.textContent?.startsWith("子任务看板"))!.click());
    expect(container.textContent).not.toContain("已验收的子任务");
    expect(container.querySelectorAll("article")).toHaveLength(1);
    await act(async () => button("查看 A 任务与执行记录").click());
    expect(onOpenTask).toHaveBeenCalledWith("a1");
  });

  it("shows a revised goal's archived phase without replacing its active plan", async () => {
    const agenda = fixture();
    agenda.goals[0].phase_history = [{ phase_id: "old-phase", revision: 1, reason: "目标内容已修订", archived_at: 100,
      snapshot: { goal: { statement: "旧目标", success_signal: "旧标准" }, nodes: [{ node_id: "old-node", title: "旧步骤", status: "completed", task_id: "old-a" }] } }];
    await render(agenda);
    const archive = Array.from(container.querySelectorAll<HTMLButtonElement>("nav button")).find((b) => b.textContent?.startsWith("历史归档"))!;
    await act(async () => archive.click());
    expect(container.textContent).toContain("旧目标");
    expect(container.textContent).toContain("不会自动带入新阶段");
    await act(async () => button("查看历史任务").click());
    expect(onOpenTask).toHaveBeenCalledWith("old-a");
  });

  it("renders an archived phase with an empty snapshot without crashing", async () => {
    const agenda = fixture();
    agenda.goals[0].phase_history = [{ phase_id: "empty-phase", revision: 1, reason: "迁移当前目标", archived_at: 100,
      snapshot: {} }];
    await render(agenda);
    const archive = Array.from(container.querySelectorAll<HTMLButtonElement>("nav button")).find((b) => b.textContent?.startsWith("历史归档"))!;
    await act(async () => archive.click());
    expect(container.textContent).toContain("阶段 1 · 迁移当前目标");
    expect(container.textContent).toContain("该阶段没有保存快照");
  });

  it("shows durable decisions and submits a versioned human approval, never auto approves unsupported tools", async () => {
    const agenda = fixture();
    const decision = { decision_id: "d1", goal_id: "g1", phase_id: "phase1", node_id: "n1", task_id: null,
      status: "pending", proposal_complete: true, version: 3, policy_version: 2, reason: "修改前确认", note: "",
      action: { tool: "edit_file", args: { path: "ui/page.tsx", new_str: "new" }, project_id: "p1", path: "/repo/ui/page.tsx", base_hash: "abc", class: "ui_change", supported: true },
      evidence: ["main-run:real"], benefit: "修复显示错误", verification: "界面回归", rollback: "保留原始文件", created_at: 1, expires_at: 9999999999 };
    agenda.decisions = [decision]; agenda.pending_decision_count = 1;
    await render(agenda);
    await act(async () => Array.from(container.querySelectorAll<HTMLButtonElement>("nav button")).find((b) => b.textContent?.startsWith("待你决定"))!.click());
    expect(container.textContent).toContain("main-run:real"); expect(container.textContent).toContain("修复显示错误");
    await act(async () => button("批准这次执行").click());
    expect(mutate).toHaveBeenCalledWith({ operation: "decision", decision_id: "d1", version: 3, action: "approve", note: "" });
    agenda.decisions = [{ ...decision, proposal_complete: false, action: { ...decision.action, supported: false } }];
    await render(agenda);
    expect(Array.from(container.querySelectorAll("button")).some((b) => b.textContent === "同意这次")).toBe(false);
    expect(container.textContent).toContain("应用经过验证的修改会另行征求同意");
    expect(container.textContent).toContain("待完善提案");
    expect(container.querySelector("[aria-label='拟修改内容']")?.textContent).toContain("new");
    mutate.mockClear();
    await act(async () => button("让 B 补充方案").click());
    expect(mutate).toHaveBeenCalledWith(expect.objectContaining({ decision_id: "d1", version: 3, action: "adjust",
      note: expect.stringContaining("不批准修改") }));
    agenda.decisions = [{ ...decision, action: { ...decision.action, supported: false } }];
    await render(agenda);
    mutate.mockClear();
    await act(async () => button("同意方案，准备候选").click());
    expect(mutate).toHaveBeenCalledWith(expect.objectContaining({ action: "accept_plan", version: 3 }));
    agenda.decisions = [{ ...decision, status: "superseded", note: "日常工具恢复既有权限，已自动归档", history: [
      { action: "routine_tool_gate_removed", actor: "runtime", detail_json: "{}", created_at: 2 },
    ] }];
    agenda.pending_decision_count = 0;
    await render(agenda);
    expect(container.textContent).toContain("暂无待处理决定");
    expect(container.textContent).not.toContain("修改前确认");
    await act(async () => container.querySelector<HTMLInputElement>("input[type=checkbox]")!.click());
    expect(container.textContent).toContain("已自动归档");
    expect(container.textContent).not.toContain("同意这次");
  });

  it("shows a concrete proposed replacement and identifies missing rationale without repeating the goal", async () => {
    const agenda = fixture();
    const goal = agenda.goals[0];
    agenda.decisions = [{ decision_id: "root-proposal", goal_id: goal.goal_id, goal_statement: goal.statement,
      phase_id: "phase", node_id: null, task_id: null, status: "pending", version: 1, policy_version: 1,
      reason: "自身代码需隔离验证", note: "", action: { tool: "edit_file", project_id: "p1", path: "/repo/tools/goal_work.py",
        supported: false, class: "runtime_change", args: { old_str: "append requires summary", new_str: "summary must be <=400 chars" } },
      evidence: [], benefit: goal.statement, verification: goal.success_signal, rollback: "写入前会备份", created_at: 1, expires_at: 9999999999 }];
    agenda.pending_decision_count = 1;
    await render(agenda);
    await act(async () => Array.from(container.querySelectorAll<HTMLButtonElement>("nav button")).find((b) => b.textContent?.startsWith("待你决定"))!.click());
    expect(container.textContent).toContain("替换文件中的指定内容：goal_work.py");
    expect(container.textContent).toContain("尚未说明本次变更的具体收益");
    expect(container.textContent).toContain("尚未提供本次变更的具体验证步骤");
    const preview = container.querySelector("[aria-label='拟修改内容']")!;
    expect(preview.textContent).toContain("append requires summary");
    expect(preview.textContent).toContain("summary must be <=400 chars");
    expect(container.textContent).not.toContain("写入前会备份");
    expect(container.textContent).toContain("当前未执行修改");
  });
  it("shows validated source evidence and keeps application separate from plan agreement", async () => {
    const agenda = fixture();
    agenda.decisions = [{ decision_id: "apply1", goal_id: "g1", phase_id: "phase1", node_id: null, task_id: null,
      status: "pending", version: 2, policy_version: 1, proposal_complete: true,
      proposal: { title: "修复空结果提示", problem: "空结果易被误解成执行失败", change: "增加空结果说明" },
      reason: "验证通过，应用需要另行批准", note: "", action: { tool: "apply_source_variant", args: { generation_id: "gen-1" }, project_id: "p1", class: "source_variant", supported: true },
      source_variant: { generation_id: "gen-1", parent: "abcdef123456789", status: "validated", diff: "+ 明确的空结果说明", evaluations: {
        baseline: [{ name: "fixed", ok: true, output: "9 passed" }], candidate: [{ name: "fixed", ok: true, output: "9 passed" }] } },
      evidence: ["run:r1"], benefit: "避免误解", verification: "空结果回归", rollback: "恢复同一父版文件", created_at: 1, expires_at: 9999999999 }];
    agenda.pending_decision_count = 1;
    await render(agenda);
    await act(async () => Array.from(container.querySelectorAll<HTMLButtonElement>("nav button")).find((b) => b.textContent?.startsWith("待你决定"))!.click());
    expect(container.textContent).toContain("应用已验证修改：修复空结果提示");
    expect(container.querySelector("[aria-label='隔离验证结果']")?.textContent).toContain("父版本 · fixed · 通过");
    expect(container.textContent).toContain("发布、启用和重启需要另行安排");
    await act(async () => button("批准应用源码（不重启）").click());
    expect(mutate).toHaveBeenCalledWith(expect.objectContaining({ decision_id: "apply1", version: 2, action: "approve" }));
  });

  it("saves goal action rules separately from the goal contract", async () => {
    const agenda = fixture();
    agenda.goals[0].status = "active";
    agenda.goals[0].policy = { version: 7, project_ids: [], path_prefixes: ["docs"], sources: ["files"], file_write: "ask", max_tool_calls: 80, expires_at: null };
    await render(agenda);
    await act(async () => button("配置行动规则").click());
    expect(container.querySelector("form[aria-label='目标行动规则']")).not.toBeNull();
    await act(async () => button("保存行动规则").click());
    expect(mutate).toHaveBeenCalledWith({ operation: "policy", goal_id: "g1", version: 7,
      policy: { project_ids: [], path_prefixes: ["docs"], sources: ["files"], file_write: "ask", max_tool_calls: 80, expires_at: null } });
  });

  it("defaults routine file work to autonomous execution while keeping meaningful changes in the inbox", async () => {
    await render();
    await act(async () => button("配置行动规则").click());
    expect(container.querySelector<HTMLSelectElement>("form[aria-label='目标行动规则'] select")?.value).toBe("allow");
    expect(container.textContent).toContain("不额外要求逐项决定");
    await act(async () => button("保存行动规则").click());
    expect(mutate).toHaveBeenCalledWith(expect.objectContaining({ operation: "policy", policy: expect.objectContaining({ file_write: "allow" }) }));
  });

  it("shows persistent fair scheduling admissions and does not equate the ratio with time or fees", async () => {
    const agenda = fixture();
    agenda.scheduling = { user_weight: 3, default_weight: 1, aging_every: 2, lanes: {
      b: { dispatch_seq: 4, user_streak: 0, next_group_when_both_ready: "user",
        totals: { user: { admissions: 3, tool_calls: 6, elapsed_seconds: 12 }, default: { admissions: 1, tool_calls: 2, elapsed_seconds: 4 } },
        last_dispatch: { reason: "系统默认目标最低服务机会", source: "default", status: "completed", wait_turns: 3 } },
      a: { dispatch_seq: 0, user_streak: 0, next_group_when_both_ready: "user", totals: {}, last_dispatch: null },
    } };
    await render(agenda);
    expect(container.textContent).toContain("仅推进已启用的目标");
    expect(container.textContent).not.toContain("没有可推进的用户目标时");
    expect(container.textContent).toContain("用户 3 次 · 系统默认 1 次");
    expect(container.textContent).toContain("系统默认目标最低服务机会");
    expect(container.textContent).toContain("此比例不代表耗时或费用");
    expect(container.textContent).toContain("尚未接纳执行");
  });

});
