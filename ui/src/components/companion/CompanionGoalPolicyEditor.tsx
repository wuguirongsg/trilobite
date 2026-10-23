import { useId, useState } from "react";
import { X } from "lucide-react";
import type { ProjectSummary } from "../../types";
import type { CompanionGoal, CompanionGoalMutation, CompanionGoalPolicy } from "./companionMessagesClient";

const INITIAL: CompanionGoalPolicy = { version: 1, project_ids: [], path_prefixes: [], sources: ["project", "files", "main_runs"], file_write: "ask", max_tool_calls: 500, expires_at: null };
export function CompanionGoalPolicyEditor({ goal, projects, busy, onSave, onClose }: {
  goal: CompanionGoal; projects: ProjectSummary[]; busy: boolean;
  onSave: (mutation: CompanionGoalMutation) => Promise<void>; onClose: () => void;
}) {
  const id = useId();
  const [policy, setPolicy] = useState<CompanionGoalPolicy>(() => goal.policy ?? INITIAL);
  const [paths, setPaths] = useState(policy.path_prefixes.join("\n"));
  const [expiry, setExpiry] = useState(() => policy.expires_at ? new Date(policy.expires_at * 1000 - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16) : "");
  const toggle = (key: "sources" | "project_ids", value: string) => setPolicy((p) => ({ ...p, [key]: p[key].includes(value) ? p[key].filter((x) => x !== value) : [...p[key], value] }));
  return <form className="companion-goals__editor" aria-label="目标行动规则" onSubmit={(event) => {
    event.preventDefault();
    const { version, ...rules } = policy;
    void onSave({ operation: "policy", goal_id: goal.goal_id, version, policy: { ...rules,
      path_prefixes: paths.split("\n").map((s) => s.trim()).filter(Boolean), expires_at: expiry ? new Date(expiry).getTime() / 1000 : null } });
  }}>
    <div className="companion-goals__editor-heading"><h3>行动规则</h3><button type="button" aria-label="关闭行动规则" disabled={busy} onClick={onClose}><X size={16} /></button></div>
    <p>{goal.statement}</p>
    <p>规则由 B 和 A 共同遵守。修改规则会使此前待审与未执行批准失效；不会扩大项目本身的权限。</p>
    <label htmlFor={`${id}-write`}>文件写入<select id={`${id}-write`} value={policy.file_write} disabled={busy} onChange={(e) => setPolicy({ ...policy, file_write: e.target.value as CompanionGoalPolicy["file_write"] })}>
      <option value="ask">每次先问我</option><option value="allow">范围内普通文本可自主写入</option><option value="deny">只读，不允许写入</option>
    </select></label>
    <fieldset disabled={busy}><legend>允许读取的来源</legend><div className="companion-goals__checks">{[["project", "项目信息与任务"], ["files", "项目文件"], ["main_runs", "主 Agent 运行证据"]].map(([value, label]) => <label key={value}><input type="checkbox" checked={policy.sources.includes(value)} onChange={() => toggle("sources", value)} />{label}</label>)}</div></fieldset>
    <fieldset disabled={busy}><legend>项目范围</legend><p>不勾选时可在已登记项目中选择；主目标指定的项目仍是上限。</p>
      <div className="companion-goals__checks">{projects.map((p) => <label key={p.id}><input type="checkbox" checked={policy.project_ids.includes(p.id)} onChange={() => toggle("project_ids", p.id)} />{p.title}</label>)}</div>
      {policy.project_ids.filter((pid) => !projects.some((p) => p.id === pid)).map((pid) => <label key={pid}><input type="checkbox" checked onChange={() => toggle("project_ids", pid)} />不可用项目 {pid}</label>)}
    </fieldset>
    <label htmlFor={`${id}-paths`}>路径范围（相对所选项目，每行一个目录或文件）</label>
    <textarea id={`${id}-paths`} rows={2} value={paths} disabled={busy} placeholder="留空表示项目内可访问路径" onChange={(e) => setPaths(e.target.value)} />
    <div className="companion-goals__fields"><label htmlFor={`${id}-budget`}>每阶段工具调用上限<input id={`${id}-budget`} type="number" min={1} max={10000} required value={policy.max_tool_calls} disabled={busy} onChange={(e) => setPolicy({ ...policy, max_tool_calls: Number(e.target.value) })} /></label>
      <label htmlFor={`${id}-expiry`}>规则截止时间<input id={`${id}-expiry`} type="datetime-local" value={expiry} disabled={busy} onChange={(e) => setExpiry(e.target.value)} /></label></div>
    <details><summary>固定边界与当前执行能力</summary><p>界面、运行时代码修改必须先获得本次批准。凭据、监督器、授权规则、评测与晋升、代际回退不能由自主目标修改。</p>
      <p>当前自动执行支持已接入的只读工具和经范围检查的文本写入。自身源码/启用型产物尚需隔离变体与验证流程；通用 shell、Python、安装及外部副作用尚无受限执行适配，会记录为待决定，不能通过“同意”直接放行。费用上限尚未接入，此处只限制工具次数与有效期。</p></details>
    <div className="companion-goals__actions"><button type="submit" className="companion-goals__primary" disabled={busy}>{busy ? "保存中…" : "保存行动规则"}</button><button type="button" disabled={busy} onClick={onClose}>取消</button></div>
  </form>;
}
