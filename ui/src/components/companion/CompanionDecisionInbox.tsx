import { useState } from "react";
import { Inbox } from "lucide-react";
import type { CompanionGoal, CompanionGoalDecision, CompanionGoalMutation } from "./companionMessagesClient";

const STATUS: Record<string, string> = { pending: "待你决定", approved: "已同意，等待执行", deferred: "已暂缓", rejected: "已拒绝", stale: "已失效", executing: "执行中", completed: "已执行", failed: "执行失败", superseded: "已调整要求" };
export function CompanionDecisionInbox({ decisions, goals, query, busy, onDecide }: {
  decisions: CompanionGoalDecision[]; goals: CompanionGoal[]; query: string; busy: boolean;
  onDecide: (payload: CompanionGoalMutation) => Promise<void>;
}) {
  const [all, setAll] = useState(false);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const visible = decisions.filter((d) => (all || ["pending", "approved", "executing", "deferred"].includes(d.status)) &&
    [d.reason, d.benefit, d.action.tool, d.goal_statement, goals.find((g) => g.goal_id === d.goal_id)?.statement].join(" ").toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));
  return <section aria-label="待你决定" className="companion-decisions">
    <div className="companion-goals__toolbar"><h3>待你决定<span>{decisions.filter((d) => d.status === "pending").length} 项待处理</span></h3>
      <label><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />显示已处理记录</label></div>
    <p className="companion-decisions__intro">这里只保留需要你确认的实质变更，例如界面和自身运行代码的调整。日常调查与工具执行由 B 和 A 自行推进；等待决定期间，其他目标可继续。</p>
    {visible.length === 0 && <div className="companion-goals__empty"><Inbox size={28} /><h3>{query ? "没有匹配的决定" : "暂无待处理决定"}</h3><p>需要你的意见时，问题、证据和拟执行操作会保存在这里。</p></div>}
    <div className="companion-decisions__list">{visible.map((d) => {
      const goal = goals.find((g) => g.goal_id === d.goal_id);
      const autoArchived = d.history?.some((entry) => entry.action === "routine_tool_gate_removed");
      const note = notes[d.decision_id] ?? "";
      const decide = (action: string) => void onDecide({ operation: "decision", decision_id: d.decision_id, version: d.version, action, note });
      return <article key={d.decision_id} aria-label={`${d.action.tool} 的决定`}>
        <header><div><h3>{d.action.tool} · {d.reason}</h3><p>{d.goal_statement || goal?.statement || "历史目标"}</p></div><span className="companion-goals__status" data-status={d.status}>{autoArchived ? "已自动归档" : STATUS[d.status] ?? d.status}</span></header>
        <dl><dt>预期收益</dt><dd>{d.benefit}</dd><dt>操作范围</dt><dd>{d.action.path ?? d.action.project_id ?? "见操作参数"}</dd><dt>验证方式</dt><dd>{d.verification}</dd><dt>回退与影响</dt><dd>{d.rollback}</dd></dl>
        {!d.action.supported && !autoArchived && <p className="companion-decisions__notice">这项变更尚未具备完整的实施和验证流程。B 需要先补齐方案；你可以提出调整意见或暂缓。</p>}
        <details><summary>查看参数、依据与决定记录</summary><pre>{JSON.stringify(d.action.args, null, 2)}</pre>
          <p>阶段 {d.phase_id} · 规则版本 {d.policy_version}</p>{d.action.base_hash && <code>基础版本：{d.action.base_hash}</code>}
          {d.evidence.length > 0 ? d.evidence.map((ref) => <code key={ref}>{ref}</code>) : <p>尚无可引用的工具证据，不代表已完成调查。</p>}
          {d.execution_receipt?.rollback_point && <code>原文件副本：{d.execution_receipt.rollback_point}</code>}
          <p>有效至 {new Date(d.expires_at * 1000).toLocaleString()}</p>
          {d.history?.map((entry, i) => <p key={i}>{new Date(entry.created_at * 1000).toLocaleString()} · {entry.actor === "human_host" ? "用户" : "运行系统"} · {entry.action === "routine_tool_gate_removed" ? "日常工具无需重复决定，已自动归档" : STATUS[entry.action] ?? entry.action}</p>)}
        </details>
        {d.note && <p>处理说明：{d.note}</p>}
        {["pending", "deferred"].includes(d.status) && <label className="companion-decisions__note">补充要求或处理说明<textarea value={note} rows={2} maxLength={4000} disabled={busy} onChange={(e) => setNotes({ ...notes, [d.decision_id]: e.target.value })} /></label>}
        <div className="companion-goals__actions">
          {d.status === "pending" && <><button type="button" className="companion-goals__primary" disabled={busy || !d.action.supported} onClick={() => decide("approve")}>同意这次</button><button type="button" disabled={busy} onClick={() => decide("defer")}>暂缓</button></>}
          {["pending", "deferred"].includes(d.status) && <><button type="button" disabled={busy || !note.trim()} onClick={() => decide("adjust")}>调整要求并交回 B</button><button type="button" disabled={busy} onClick={() => decide("reject")}>拒绝</button></>}
          {["approved", "executing"].includes(d.status) && <button type="button" disabled={busy} onClick={() => decide("revoke")}>撤销未执行批准</button>}
          {["deferred", "rejected", "failed"].includes(d.status) && <button type="button" disabled={busy} onClick={() => decide("reconsider")}>重新审阅</button>}
        </div>
      </article>;
    })}</div>
  </section>;
}
