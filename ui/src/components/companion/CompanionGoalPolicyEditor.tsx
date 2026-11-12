import { useId, useState } from "react";
import { X } from "lucide-react";
import { useT } from "../../i18n";
import type { ProjectSummary } from "../../types";
import type { CompanionGoal, CompanionGoalMutation, CompanionGoalPolicy } from "./companionMessagesClient";

const INITIAL: CompanionGoalPolicy = { version: 1, project_ids: [], path_prefixes: [], sources: ["project", "files", "main_runs"], file_write: "allow", max_tool_calls: 500, expires_at: null };
export function CompanionGoalPolicyEditor({ goal, projects, busy, onSave, onClose }: {
  goal: CompanionGoal; projects: ProjectSummary[]; busy: boolean;
  onSave: (mutation: CompanionGoalMutation) => Promise<void>; onClose: () => void;
}) {
  const t = useT();
  const id = useId();
  const [policy, setPolicy] = useState<CompanionGoalPolicy>(() => goal.policy ?? INITIAL);
  const [paths, setPaths] = useState(policy.path_prefixes.join("\n"));
  const [expiry, setExpiry] = useState(() => policy.expires_at ? new Date(policy.expires_at * 1000 - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16) : "");
  const toggle = (key: "sources" | "project_ids", value: string) => setPolicy((p) => ({ ...p, [key]: p[key].includes(value) ? p[key].filter((x) => x !== value) : [...p[key], value] }));
  const sources: [string, string][] = [
    ["project", t("companion.goals.policy_source_project")],
    ["files", t("companion.goals.policy_source_files")],
    ["main_runs", t("companion.goals.policy_source_main_runs")],
  ];
  return <form className="companion-goals__editor" aria-label={t("companion.goals.policy_aria")} onSubmit={(event) => {
    event.preventDefault();
    const { version, ...rules } = policy;
    void onSave({ operation: "policy", goal_id: goal.goal_id, version, policy: { ...rules,
      path_prefixes: paths.split("\n").map((s) => s.trim()).filter(Boolean), expires_at: expiry ? new Date(expiry).getTime() / 1000 : null } });
  }}>
    <div className="companion-goals__editor-heading"><h3>{t("companion.goals.policy_title")}</h3><button type="button" aria-label={t("companion.goals.policy_close")} disabled={busy} onClick={onClose}><X size={16} /></button></div>
    <p>{goal.statement}</p>
    <p>{t("companion.goals.policy_note")}</p>
    <label htmlFor={`${id}-write`}>{t("companion.goals.policy_write")}<select id={`${id}-write`} value={policy.file_write} disabled={busy} onChange={(e) => setPolicy({ ...policy, file_write: e.target.value as CompanionGoalPolicy["file_write"] })}>
      <option value="ask">{t("companion.goals.policy_write_ask")}</option><option value="allow">{t("companion.goals.policy_write_allow")}</option><option value="deny">{t("companion.goals.policy_write_deny")}</option>
    </select></label>
    <fieldset disabled={busy}><legend>{t("companion.goals.policy_sources")}</legend><div className="companion-goals__checks">{sources.map(([value, label]) => <label key={value}><input type="checkbox" checked={policy.sources.includes(value)} onChange={() => toggle("sources", value)} />{label}</label>)}</div></fieldset>
    <fieldset disabled={busy}><legend>{t("companion.goals.policy_projects")}</legend><p>{t("companion.goals.policy_projects_hint")}</p>
      <div className="companion-goals__checks">{projects.map((p) => <label key={p.id}><input type="checkbox" checked={policy.project_ids.includes(p.id)} onChange={() => toggle("project_ids", p.id)} />{p.title}</label>)}</div>
      {policy.project_ids.filter((pid) => !projects.some((p) => p.id === pid)).map((pid) => <label key={pid}><input type="checkbox" checked onChange={() => toggle("project_ids", pid)} />{t("companion.goals.policy_project_missing", { id: pid })}</label>)}
    </fieldset>
    <label htmlFor={`${id}-paths`}>{t("companion.goals.policy_paths")}</label>
    <textarea id={`${id}-paths`} rows={2} value={paths} disabled={busy} placeholder={t("companion.goals.policy_paths_placeholder")} onChange={(e) => setPaths(e.target.value)} />
    <div className="companion-goals__fields"><label htmlFor={`${id}-budget`}>{t("companion.goals.policy_budget")}<input id={`${id}-budget`} type="number" min={1} max={10000} required value={policy.max_tool_calls} disabled={busy} onChange={(e) => setPolicy({ ...policy, max_tool_calls: Number(e.target.value) })} /></label>
      <label htmlFor={`${id}-expiry`}>{t("companion.goals.policy_expiry")}<input id={`${id}-expiry`} type="datetime-local" value={expiry} disabled={busy} onChange={(e) => setExpiry(e.target.value)} /></label></div>
    <details><summary>{t("companion.goals.policy_boundaries")}</summary><p>{t("companion.goals.policy_boundaries_body1")}</p>
      <p>{t("companion.goals.policy_boundaries_body2")}</p></details>
    <div className="companion-goals__actions"><button type="submit" className="companion-goals__primary" disabled={busy}>{busy ? t("companion.goals.saving") : t("companion.goals.policy_save")}</button><button type="button" disabled={busy} onClick={onClose}>{t("companion.goals.cancel")}</button></div>
  </form>;
}
