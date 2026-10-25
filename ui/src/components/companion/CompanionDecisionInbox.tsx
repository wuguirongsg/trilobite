import { useState } from "react";
import { Inbox } from "lucide-react";
import type { CompanionGoal, CompanionGoalDecision, CompanionGoalMutation } from "./companionMessagesClient";

const STATUS: Record<string, string> = { draft: "B 正在完善方案", plan_accepted: "已同意方案，待隔离验证", pending: "待你决定", approved: "已同意，等待执行", deferred: "已暂缓", rejected: "已拒绝", stale: "已失效", executing: "执行中", completed: "已执行", failed: "执行失败", superseded: "已调整要求" };
const PLAN_REQUEST = "请先补充这项变更的方案：发现了什么具体问题及证据、为什么要改、具体改哪些内容、预期收益、验证步骤和回退方式。说明当前执行链缺少什么。先公开方案并等待意见，不重试这次写入，也不换工具绕过限制；本次仅要求补充方案，不批准修改、启用、发布或重启。";
const EVALUATION_NAMES: Record<string, string> = { fixed_and_targeted_python: "核心聊天、取消与专项测试", fixed_typescript: "界面类型检查", fixed_and_targeted_ui: "界面固定与专项测试", fixed_ui_build: "界面构建" };
const VARIANT_ERRORS: Record<string, string> = {
  source_fixed_parent_baseline_failed: "当前基础版本的测试未通过，B 需要先分析已有问题。此次未应用修改。",
  source_candidate_evaluation_failed: "修改后的测试未通过，B 需要修订方案。此次未应用修改。",
  source_targeted_tests_required: "方案缺少专项测试，B 需要先补齐验证安排。",
  source_evaluation_sandbox_unavailable: "当前环境无法启动隔离评测，B 需要记录并处理环境问题。",
  source_execution_control_changed: "执行期间目标或启停状态发生变化，已停止评测，等待 B 核对。",
};

function changePreview(d: CompanionGoalDecision) {
  const args = d.action.args;
  if (d.action.tool !== "edit_file" && d.action.tool !== "write_file") return null;
  const value = (key: string) => typeof args[key] === "string" ? args[key] as string : "";
  const mode = value("mode") || "str_replace";
  if (d.action.tool === "edit_file" && mode === "str_replace") {
    return { label: "替换文件中的指定内容", before: value("old_str"), after: value("new_str") };
  }
  return { label: d.action.tool === "write_file" ? "写入文件内容" : mode === "insert" ? "插入文件内容" : "更新文件内容",
    before: "", after: value("content") };
}
export function CompanionDecisionInbox({ decisions, goals, query, busy, onDecide }: {
  decisions: CompanionGoalDecision[]; goals: CompanionGoal[]; query: string; busy: boolean;
  onDecide: (payload: CompanionGoalMutation) => Promise<void>;
}) {
  const [all, setAll] = useState(false);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const visible = decisions.filter((d) => (all || ["draft", "pending", "plan_accepted", "approved", "executing", "deferred"].includes(d.status)) &&
    [d.reason, d.benefit, d.action.tool, d.goal_statement, goals.find((g) => g.goal_id === d.goal_id)?.statement].join(" ").toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));
  return <section aria-label="待你决定" className="companion-decisions">
    <div className="companion-goals__toolbar"><h3>待你决定<span>{decisions.filter((d) => d.status === "pending").length} 项待处理</span></h3>
      <label><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />显示已处理记录</label></div>
    <p className="companion-decisions__intro">这里只保留需要你确认的实质变更，例如界面和自身运行代码的调整。日常调查与工具执行由 B 和 A 自行推进；等待决定期间，其他目标可继续。</p>
    {visible.length === 0 && <div className="companion-goals__empty"><Inbox size={28} /><h3>{query ? "没有匹配的决定" : "暂无待处理决定"}</h3><p>需要你的意见时，问题、证据和拟执行操作会保存在这里。</p></div>}
    <div className="companion-decisions__list">{visible.map((d) => {
      const goal = goals.find((g) => g.goal_id === d.goal_id);
      const autoArchived = d.history?.some((entry) => entry.action === "routine_tool_gate_removed");
      const preview = changePreview(d);
      const variant = d.source_variant;
      const file = (d.action.path || String(d.action.args.path || "")).split(/[\\/]/).pop();
      const title = d.action.class === "source_variant" ? `应用已验证修改：${d.proposal?.title || file || "源码变更"}`
        : d.proposal?.title || (preview ? `${preview.label}${file ? `：${file}` : ""}` : `${d.action.tool} 操作`);
      const goalStatement = d.goal_statement || goal?.statement || "历史目标";
      const benefit = d.benefit && d.benefit !== goalStatement ? d.benefit : "尚未说明本次变更的具体收益";
      const verification = d.verification && d.verification !== goal?.success_signal ? d.verification : "尚未提供本次变更的具体验证步骤";
      const note = notes[d.decision_id] ?? "";
      const decide = (action: string) => void onDecide({ operation: "decision", decision_id: d.decision_id, version: d.version, action, note });
      const requestPlan = () => void onDecide({ operation: "decision", decision_id: d.decision_id, version: d.version,
        action: "adjust", note: PLAN_REQUEST + (note.trim() ? `\n用户补充：${note.trim()}` : "") });
      return <article key={d.decision_id} aria-label={`${d.action.tool} 的决定`}>
        <header><div><h3>{title}</h3><p>所属目标：{goalStatement}</p></div><span className="companion-goals__status" data-status={d.status}>{autoArchived ? "已自动归档" : !d.proposal_complete && d.status === "pending" ? "待完善提案" : STATUS[d.status] ?? d.status}</span></header>
        {!d.action.supported && !autoArchived && <p className="companion-decisions__notice">{d.action.preparation?.available === false ? "这项修改尚未执行。当前只能同意方案方向，B 需要先补齐实施条件。" : "这项修改尚未执行。同意方案后，B 可准备隔离候选并验证；应用经过验证的修改会另行征求同意。这里不授权直接写入、发布或重启。"}</p>}
        {!d.action.supported && d.action.preparation && <p role="status">实施能力：{d.action.preparation.available ? d.action.preparation.detail : `当前没有可用的隔离执行入口。${d.action.preparation.detail}`}</p>}
        {d.proposal && <section aria-label="变更方案" className="companion-decisions__brief"><h4>发现的问题</h4><p>{d.proposal.problem}</p><h4>准备怎么改</h4><p>{d.proposal.change}</p></section>}
        {d.status === "draft" && <p role="status">B 尚未补齐方案，将继续调查。你现在无需批准工具执行。</p>}
        <dl><dt>{variant ? "执行条件" : "当前限制"}</dt><dd>{d.reason}</dd><dt>预期收益</dt><dd>{benefit}</dd><dt>操作范围</dt><dd>{d.action.path ?? d.action.project_id ?? "见操作参数"}</dd><dt>验证方式</dt><dd>{verification}</dd><dt>回退与影响</dt><dd>{d.proposal_complete ? d.rollback : "尚未提供本次变更的回退方案；当前未执行修改。"}</dd></dl>
        {preview && <section aria-label="拟修改内容" className="companion-decisions__preview"><h4>拟修改内容</h4>
          {preview.before && <><p>原内容</p><pre>{preview.before}</pre></>}
          <p>拟改为</p><pre>{preview.after || "未提供修改后的内容，请让 B 补充。"}</pre>
        </section>}
        {variant && <section aria-label="隔离验证结果"><h4>隔离候选与验证</h4>
          <p>状态：{({ preparing: "准备工作树", evaluating: "正在评测", validated: "验证通过，等待应用决定", failed: "验证未通过", interrupted: "已中断，需核对", applied: "源码已应用，运行状态需核对", rolled_back: "源码已回退，运行状态需核对" } as Record<string, string>)[variant.status] ?? variant.status}</p>
          <p>候选 {variant.generation_id} · 父版本 {variant.parent.slice(0, 12)}</p>
          {variant.error && <><p role="status">{VARIANT_ERRORS[variant.error.split(":")[0]] ?? "候选准备未完成，B 需要核对执行记录；此次未应用修改。"}</p>
            <details><summary>查看失败记录</summary><pre>{variant.error}</pre></details></>}
          {(["baseline", "candidate"] as const).map((kind) => <div key={kind}>
            {variant.evaluations?.[kind]?.map((evaluation, i) => <details key={i}>
              <summary>{kind === "baseline" ? "父版本" : "候选版本"} · {EVALUATION_NAMES[evaluation.name] ?? evaluation.name} · {evaluation.ok ? "通过" : "未通过"}</summary>
              <pre>{evaluation.output}</pre></details>)}
          </div>)}
          {variant.diff && <details><summary>查看经过验证的文件差异</summary><pre>{variant.diff}</pre></details>}
          <p>本次应用只修改已列出的源码，包含按原版本回退的能力。发布、启用和重启需要另行安排；开发环境的热更新可能自动加载源码。</p>
        </section>}
        <details><summary>查看参数、依据与决定记录</summary><pre>{JSON.stringify(d.action.args, null, 2)}</pre>
          <p>阶段 {d.phase_id} · 规则版本 {d.policy_version}</p>{d.action.base_hash && <code>基础版本：{d.action.base_hash}</code>}
          {d.evidence.length > 0 ? d.evidence.map((ref) => <code key={ref}>{ref}</code>) : <p>尚无可引用依据，需由 B 继续调查。</p>}
          {d.execution_receipt?.rollback_point && <code>原文件副本：{d.execution_receipt.rollback_point}</code>}
          <p>有效至 {new Date(d.expires_at * 1000).toLocaleString()}</p>
          {d.history?.map((entry, i) => <p key={i}>{new Date(entry.created_at * 1000).toLocaleString()} · {entry.actor === "human_host" ? "用户" : "运行系统"} · {entry.action === "routine_tool_gate_removed" ? "日常工具无需重复决定，已自动归档" : STATUS[entry.action] ?? entry.action}</p>)}
        </details>
        {d.note && <p>处理说明：{d.note}</p>}
        {["pending", "deferred", "plan_accepted"].includes(d.status) && <label className="companion-decisions__note">补充要求或处理说明<textarea value={note} rows={2} maxLength={d.action.supported ? 4000 : 4000 - PLAN_REQUEST.length - 8} disabled={busy} onChange={(e) => setNotes({ ...notes, [d.decision_id]: e.target.value })} /></label>}
        <div className="companion-goals__actions">
          {d.status === "pending" && <>{d.proposal_complete
            ? <button type="button" className="companion-goals__primary" disabled={busy} onClick={() => decide(d.action.supported ? "approve" : "accept_plan")}>{d.action.class === "source_variant" ? "批准应用源码（不重启）" : d.action.supported ? "批准这次执行" : "同意方案，准备候选"}</button>
            : <button type="button" className="companion-goals__primary" disabled={busy} onClick={requestPlan}>让 B 补充方案</button>}
            <button type="button" disabled={busy} onClick={() => decide("defer")}>暂缓</button></>}
          {["pending", "deferred", "plan_accepted"].includes(d.status) && <><button type="button" disabled={busy || !note.trim()} onClick={() => decide("adjust")}>调整要求并交回 B</button><button type="button" disabled={busy} onClick={() => decide("reject")}>拒绝</button></>}
          {["plan_accepted", "approved", "executing"].includes(d.status) && <button type="button" disabled={busy} onClick={() => decide("revoke")}>撤销未执行批准</button>}
          {["deferred", "rejected", "failed"].includes(d.status) && <button type="button" disabled={busy} onClick={() => decide("reconsider")}>重新审阅</button>}
        </div>
      </article>;
    })}</div>
  </section>;
}
