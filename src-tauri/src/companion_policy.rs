//! Autonomous goal broker. No endpoint grants human approval.
//! Routine tools inherit normal chat permissions; substantial edits use decisions.
use crate::host_api::HostState;
use crate::state::AppState;
use axum::{extract::State, http::StatusCode, Json};
use rusqlite::{params, Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};
use tauri::Manager;

type ApiError = (StatusCode, String);
fn failure(e: impl ToString) -> ApiError {
    (StatusCode::CONFLICT, e.to_string())
}
pub(super) fn now() -> f64 {
    chrono::Utc::now().timestamp_millis() as f64 / 1000.0
}
pub(super) fn digest(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}
pub(super) fn connect(state: &AppState) -> Result<Connection, String> {
    let conn = Connection::open(state.app_data_dir.join("trilobite-chat/runs.db"))
        .map_err(|e| e.to_string())?;
    conn.busy_timeout(std::time::Duration::from_secs(10))
        .map_err(|e| e.to_string())?;
    conn.execute_batch(
        "CREATE TABLE IF NOT EXISTS companion_goal_broker_actions (
        action_id TEXT PRIMARY KEY, goal_id TEXT NOT NULL, phase_id TEXT NOT NULL,
        policy_version INTEGER NOT NULL, action_json TEXT NOT NULL, status TEXT NOT NULL,
        decision_id TEXT, created_at REAL NOT NULL);",
    )
    .map_err(|e| e.to_string())?;
    Ok(conn)
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct ActionRequest {
    goal_id: String,
    phase_id: String,
    #[serde(default)]
    policy_version: i64,
    node_id: Option<String>,
    run_id: String,
    task_id: Option<String>,
    #[serde(default)]
    goal_version: Option<i64>,
    #[serde(default)]
    control_version: Option<i64>,
    #[serde(default)]
    task_revision: Option<i64>,
    project_id: String,
    #[serde(default)]
    workspace_root: Option<String>,
    tool: String,
    args: Value,
    action_id: String,
}

pub(super) fn current(
    conn: &Connection,
    goal: &str,
    phase: &str,
    version: i64,
    time: f64,
) -> Result<Value, String> {
    let (current_phase, status, phase_status): (String, String, String) = conn.query_row(
        "SELECT g.phase_id,g.status,p.status FROM companion_goals g JOIN companion_goal_phases p ON p.phase_id=g.phase_id WHERE g.goal_id=?",
        [goal], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?))).map_err(|_| "goal_unavailable")?;
    if current_phase != phase || status != "active" || phase_status != "active" {
        return Err("goal_phase_inactive".into());
    }
    let enabled: bool = conn
        .query_row(
            "SELECT enabled FROM companion_desire_state WHERE conversation_id='companion:b:home'",
            [],
            |r| r.get(0),
        )
        .map_err(|_| "autonomy_state_unavailable")?;
    if !enabled {
        return Err("goal_autonomy_stopped".into());
    }
    let policy: Option<(i64, String)> = conn
        .query_row(
            "SELECT version,policy_json FROM companion_goal_policies WHERE goal_id=?",
            [goal],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()
        .map_err(|e| e.to_string())?;
    let (pv, data) = policy.unwrap_or((1, json!({"project_ids":[],"path_prefixes":[],"sources":["project","files","main_runs"],"file_write":"allow","max_tool_calls":500,"expires_at":null}).to_string()));
    if version != 0 && version != pv {
        return Err("policy_version_conflict".into());
    }
    let mut policy: Value = serde_json::from_str(&data).map_err(|_| "invalid_goal_policy")?;
    if policy["expires_at"]
        .as_f64()
        .is_some_and(|expiry| expiry <= time)
    {
        return Err("goal_policy_expired".into());
    }
    policy["version"] = json!(pv);
    Ok(policy)
}

fn contains(values: &Value, value: &str) -> bool {
    values
        .as_array()
        .is_some_and(|xs| xs.iter().any(|x| x.as_str() == Some(value)))
}
fn permitted_project(policy: &Value, pid: &str) -> bool {
    policy["project_ids"]
        .as_array()
        .is_some_and(|xs| xs.is_empty() || contains(&policy["project_ids"], pid))
}
pub(super) fn canonical_target(root: &Path, raw: &str) -> Result<PathBuf, String> {
    let target = if Path::new(raw).is_absolute() {
        PathBuf::from(raw)
    } else {
        root.join(raw)
    };
    // Resolve existing ancestors too, so a new child under a symlink cannot escape.
    let mut cursor = target.clone();
    let mut missing = Vec::new();
    while !cursor.exists() {
        missing.push(cursor.file_name().ok_or("invalid_target")?.to_owned());
        cursor = cursor.parent().ok_or("invalid_target")?.to_path_buf();
    }
    cursor = cursor.canonicalize().map_err(|e| e.to_string())?;
    for part in missing.iter().rev() {
        cursor.push(part);
    }
    if cursor
        .components()
        .any(|p| matches!(p, std::path::Component::ParentDir))
        || !cursor.starts_with(root)
    {
        return Err("goal_path_outside_project".into());
    }
    Ok(cursor)
}
pub(super) fn system_workspace(root: &Path) -> bool {
    root.join("sidecar/tlb_agent").is_dir() && root.join("src-tauri").is_dir()
}
pub(super) fn protected(relative: &Path, write: bool, system_source: bool) -> bool {
    let s = relative.to_string_lossy().replace('\\', "/").to_lowercase();
    if relative.components().any(|c| {
        c.as_os_str().to_str().is_some_and(|s| {
            matches!(
                s,
                ".git"
                    | ".aws"
                    | ".ssh"
                    | ".codex"
                    | ".trilobite"
                    | ".trilobite-dev"
                    | "trilobite-chat"
                    | "companion-backups"
                    | "keychains"
            ) || s == ".env"
                || s.starts_with(".env.")
        })
    }) {
        return true;
    }
    write
        && system_source
        && (s.starts_with(".harness/")
            || s.starts_with("src-tauri/")
            || s.starts_with("crates/")
            || s.starts_with("sidecar/tests/")
            || s.starts_with("sidecar/tlb_agent/core/companion_")
            || [
                "sidecar/tlb_agent/agents/research_agent.py",
                "sidecar/tlb_agent/tools/files.py",
                "sidecar/tlb_agent/core/auth_gate.py",
                "sidecar/tlb_agent/core/approval_policy.py",
                "sidecar/tlb_agent/core/host_client.py",
                "sidecar/tlb_agent/core/chat_run_supervisor.py",
                "sidecar/tlb_agent/core/paths.py",
                "sidecar/tlb_agent/core/settings.py",
            ]
            .contains(&s.as_str())
            || s.contains("companion_goal_")
            || s.contains("research_agent.")
            || s.contains("companion_routes.")
            || s.contains("/tools/__pycache__/files.")
            || s.contains("supervisor")
            || s.contains("generation")
            || s.contains("promotion")
            || s.contains("keychain"))
}

fn assess(
    conn: &Connection,
    req: &ActionRequest,
    root: Option<&Path>,
    time: f64,
) -> Result<Value, String> {
    let policy = current(conn, &req.goal_id, &req.phase_id, req.policy_version, time)?;
    if let Some(expected) = req.goal_version {
        let actual: i64 = conn
            .query_row(
                "SELECT version FROM companion_goals WHERE goal_id=?",
                [&req.goal_id],
                |r| r.get(0),
            )
            .map_err(|_| "goal_control_unavailable")?;
        if actual != expected {
            return Err("goal_control_changed".into());
        }
    }
    if let Some(expected) = req.control_version {
        let actual: i64 = conn.query_row("SELECT control_version FROM companion_desire_state WHERE conversation_id='companion:b:home'", [], |r| r.get(0))
            .map_err(|_| "goal_control_unavailable")?;
        if actual != expected {
            return Err("goal_control_changed".into());
        }
    }
    if let (Some(task), Some(expected)) = (&req.task_id, req.task_revision) {
        let actual: i64 = conn
            .query_row(
                "SELECT revision FROM companion_tasks WHERE task_id=?",
                [task],
                |r| r.get(0),
            )
            .map_err(|_| "goal_task_scope_inactive")?;
        if actual != expected {
            return Err("companion_task_control_changed".into());
        }
    }
    if req.args.to_string().len() > 262144 {
        return Err("goal_action_too_large".into());
    }
    let project = req.args["project_id"].as_str().unwrap_or(&req.project_id);
    let project = project.strip_prefix("project:").unwrap_or(project);
    let management: Vec<String> = serde_json::from_str(include_str!(
        "../../sidecar/tlb_agent/core/companion_management_tools.json"
    )).map_err(|_| "invalid_management_tools")?;
    let management_tool = management.iter().any(|name| name == &req.tool);
    if management_tool && req.task_id.is_some() {
        return Err("b_management_tool_requires_b".into());
    }
    if let Some((table, key, id)) = req.task_id.as_deref()
        .map(|id| ("companion_tasks", "task_id", id))
        .or_else(|| req.node_id.as_deref().map(|id| ("companion_goal_nodes", "node_id", id))) {
        // New task modes are persisted by the scheduler. Older schemas remain
        // exclusive; neither model arguments nor a user approval can widen a
        // read-only worker after it was admitted alongside other readers.
        let has_mode: bool = conn.query_row(
            "SELECT EXISTS(SELECT 1 FROM pragma_table_info(?) WHERE name='access_mode')",
            [table], |r| r.get(0),
        ).map_err(|e| e.to_string())?;
        let read_only: bool = has_mode && conn.query_row(
            &format!("SELECT access_mode='read_only' FROM {table} WHERE {key}=?"), [id], |r| r.get(0),
        ).map_err(|_| "goal_task_scope_inactive")?;
        if read_only && !management_tool {
            let allowed: Vec<String> = serde_json::from_str(include_str!(
                "../../sidecar/tlb_agent/core/companion_readonly_tools.json"
            )).map_err(|_| "invalid_read_only_tools")?;
            if !allowed.iter().any(|name| name == &req.tool) {
                return Err("read_only_task_tool_denied".into());
            }
        }
    }
    if let Some(task) = &req.task_id {
        // SQL NULL is an unbound research task, whose workspace data bucket
        // is "default" in Python. It is not a wildcard project grant. Both
        // the run bucket and the requested resource must match the task.
        let valid: bool = conn
            .query_row(
                "SELECT EXISTS(SELECT 1 FROM companion_goal_task_links l \
             JOIN companion_tasks t ON t.task_id=l.task_id \
             WHERE l.task_id=? AND l.goal_id=? AND l.phase_id=? AND l.node_id IS ? \
             AND COALESCE(t.project_id,'default')=? \
             AND COALESCE(t.project_id,'default')=? AND t.status='running')",
                params![
                    task,
                    req.goal_id,
                    req.phase_id,
                    req.node_id,
                    req.project_id,
                    project
                ],
                |r| r.get(0),
            )
            .map_err(|e| e.to_string())?;
        if !valid {
            return Err("goal_task_scope_inactive".into());
        }
    }
    let mut kind = "allow";
    let mut reason = "已授权的只读调查";
    let mut action = json!({"tool":req.tool,"args":req.args,"project_id":project,"path":null,"base_hash":null,"class":"read","supported":true,"policy_version":policy["version"],"node_id":req.node_id});
    let write = matches!(req.tool.as_str(), "edit_file" | "write_file");
    let files = matches!(
        req.tool.as_str(),
        "read_file" | "list_dir" | "search_files" | "edit_file" | "write_file"
    );
    let project_read = matches!(
        req.tool.as_str(),
        "inspect_project"
            | "read_project_file"
            | "get_project_map"
            | "get_project_workspace_summary"
            | "list_project_tasks"
            | "list_project_requirements"
            | "list_dev_logs"
    );
    if files || project_read || req.tool == "switch_project" {
        if !permitted_project(&policy, project) {
            return Err("goal_project_not_allowed".into());
        }
        let goal_project: Option<String> = conn
            .query_row(
                "SELECT project_id FROM companion_goals WHERE goal_id=?",
                [&req.goal_id],
                |r| r.get(0),
            )
            .map_err(|e| e.to_string())?;
        let node_project: Option<String> = if let Some(node) = &req.node_id {
            conn.query_row(
                "SELECT project_id FROM companion_goal_nodes WHERE node_id=? AND phase_id=?",
                params![node, req.phase_id],
                |r| r.get(0),
            )
            .map_err(|_| "goal_node_inactive")?
        } else {
            None
        };
        if goal_project
            .iter()
            .chain(node_project.iter())
            .any(|pid| pid != project)
        {
            return Err("goal_project_scope_mismatch".into());
        }
    }
    if files {
        if !contains(&policy["sources"], "files") {
            return Err("goal_file_source_denied".into());
        }
        let root = root
            .ok_or("goal_project_workspace_required")?
            .canonicalize()
            .map_err(|_| "workspace_unavailable")?;
        if req
            .workspace_root
            .as_deref()
            .is_some_and(|r| Path::new(r) != root)
        {
            return Err("goal_workspace_changed".into());
        }
        let raw = req.args[if req.tool == "search_files" {
            "folder"
        } else {
            "path"
        }]
        .as_str()
        .unwrap_or("");
        let target = canonical_target(&root, raw)?;
        let relative = target
            .strip_prefix(&root)
            .map_err(|_| "goal_path_outside_project")?;
        let self_source = system_workspace(&root);
        if protected(relative, write, self_source) {
            if write && self_source && !protected(relative, false, false) {
                return Err(format!(
                    "自主目标不能直接修改宿主或监督保护区：{}。当前没有可批准的执行入口；请记录具体变更方案，交由开发流程处理，不要换工具绕过。",
                    relative.display()
                ));
            }
            return Err("固定监督或凭据边界不可由自主目标访问或修改".into());
        }
        if !policy["path_prefixes"].as_array().is_some_and(|xs| {
            xs.is_empty()
                || xs
                    .iter()
                    .filter_map(Value::as_str)
                    .any(|p| relative.starts_with(p))
        }) {
            return Err("goal_path_not_allowed".into());
        }
        action["path"] = json!(target.to_string_lossy());
        action["root"] = json!(root.to_string_lossy());
        if write {
            if target.metadata().is_ok_and(|m| m.len() > 2 * 1024 * 1024) {
                return Err("goal_file_too_large".into());
            }
            let hash = if target.is_file() {
                digest(&std::fs::read(&target).map_err(|e| e.to_string())?)
            } else {
                "missing".into()
            };
            if let Some(expected) = req.args["expected_hash"].as_str().filter(|s| !s.is_empty()) {
                if expected.trim_start_matches("sha256:") != hash {
                    return Err("stale_revision".into());
                }
            }
            action["base_hash"] = json!(hash);
            // Equivalent omitted/default arguments and relative/absolute paths
            // must not create another approval for the same concrete operation.
            action["args"]["path"] = json!(target.to_string_lossy());
            let defaults = if req.tool == "edit_file" {
                json!({"content":"","mode":"str_replace","old_str":"","new_str":"","replace_all":false,"anchor":"","position":"after","force":false})
            } else {
                json!({"force":false})
            };
            for (key, value) in defaults.as_object().ok_or("invalid_defaults")? {
                if action["args"].get(key).is_none() {
                    action["args"][key] = value.clone();
                }
            }
            action["args"]["expected_hash"] =
                json!(if hash == "missing" { "" } else { hash.as_str() });
            let relative = relative.to_string_lossy();
            let active_artifact = target.components().any(|c| {
                matches!(
                    c.as_os_str().to_str(),
                    Some(".agents" | "skills" | "prompts" | "tools")
                )
            });
            let system_code = self_source
                && (relative.starts_with("ui/")
                    || relative.starts_with("sidecar/")
                    || !matches!(
                        target.extension().and_then(|x| x.to_str()),
                        Some("md" | "txt" | "csv")
                    ));
            let instructions = matches!(
                target.file_name().and_then(|x| x.to_str()),
                Some("AGENTS.md" | "CLAUDE.md")
            );
            let important = system_code || active_artifact || instructions;
            // The Host's persisted goal source and policy are authoritative.
            // A user development goal already permitting writes must not be
            // converted into a per-file self-evolution approval workflow.
            // `protected` above still freezes supervision and credentials.
            let user_write = policy["file_write"] == "allow"
                && !instructions
                && conn
                    .query_row(
                        "SELECT source='user' FROM companion_goals WHERE goal_id=?",
                        [&req.goal_id],
                        |r| r.get::<_, bool>(0),
                    )
                    .map_err(|_| "goal_source_unavailable")?;
            action["class"] = json!(if self_source && relative.starts_with("ui/") {
                "ui_change"
            } else if important {
                "runtime_change"
            } else {
                "file_write"
            });
            match policy["file_write"].as_str().unwrap_or("ask") {
                "deny" => return Err("goal_file_write_denied".into()),
                "allow" if !important || user_write => {
                    reason = "目标规则允许的限定文件写入";
                }
                _ => {
                    kind = "ask";
                    reason = "修改前需要你同意这一次具体操作";
                }
            }
            if (active_artifact || system_code) && !user_write {
                kind = "ask";
                reason = "自身代码或启用型产物需隔离变体与验证适配；当前仅保存提案";
                action["supported"] = json!(false);
                let source_candidate = self_source
                    && (target.is_file() || (!target.exists() && req.tool == "write_file"))
                    && (relative.starts_with("ui/src/")
                        || (relative.starts_with("sidecar/tlb_agent/")
                            && relative.ends_with(".py")));
                action["preparation"] = json!({"kind":if source_candidate {"source_variant"} else {"proposal_only"},
                    "available":source_candidate && cfg!(target_os="macos") && Path::new("/usr/bin/sandbox-exec").is_file(),
                    "detail":if source_candidate {"可准备单个源码文件的隔离候选（支持新建）；仍需Git基础版本、现有专项测试和可用工具链。应用源码另行批准。"}
                        else {"当前只支持方案讨论；此类变更或启用型产物的实施入口尚未接通。"}});
            }
        }
    } else if project_read {
        if !contains(&policy["sources"], "project") {
            return Err("goal_project_source_denied".into());
        }
        // read_project_file receives another path API; route file content through
        // read_file after switching so the same real-path/secret boundary applies.
        if req.tool == "read_project_file" {
            return Err("请切换项目后用 read_file，统一核对文件范围".into());
        }
    } else {
        // This ledger is not a second tool allowlist. The research runner still
        // applies normal tool approval rules, including external side effects.
        reason = "日常工具沿用会话既有权限，无需目标级重复审批";
        action["class"] = json!("tool");
    }
    // Scope + full args + base version define one non-transferable proposal.
    let fingerprint = digest(
        json!({"goal_id":req.goal_id,"phase_id":req.phase_id,"action":action})
            .to_string()
            .as_bytes(),
    );
    Ok(
        json!({"kind":kind,"reason":reason,"action":action,"fingerprint":fingerprint,"policy_version":policy["version"]}),
    )
}

fn reserve(conn: &Connection, req: &ActionRequest, root: Option<&Path>) -> Result<Value, ApiError> {
    let pid = req.args["project_id"]
        .as_str()
        .unwrap_or(&req.project_id)
        .trim_start_matches("project:");
    let mut receipt = match assess(conn, req, root, now()) {
        Ok(v) => v,
        Err(e) => return Ok(json!({"kind":"deny","reason":e})),
    };
    let pv = receipt["policy_version"]
        .as_i64()
        .ok_or_else(|| failure("invalid_policy"))?;
    let mut decision_id: Option<String> = None;
    if receipt["kind"] == "ask" && receipt["action"]["supported"] == true {
        decision_id = conn.query_row("SELECT decision_id FROM companion_goal_decisions WHERE fingerprint=? AND status='approved' AND expires_at>? AND json_valid(proposal_json) AND length(trim(COALESCE(json_extract(proposal_json,'$.problem'),'')))>0 AND length(trim(COALESCE(json_extract(proposal_json,'$.change'),'')))>0 AND length(trim(COALESCE(json_extract(proposal_json,'$.verification'),'')))>0", params![receipt["fingerprint"].as_str(),now()], |r| r.get(0)).optional().map_err(failure)?;
        if decision_id.is_some() {
            receipt["kind"] = json!("allow");
        }
    }
    if receipt["kind"] != "allow" {
        return Ok(receipt);
    }
    if receipt["action"]["base_hash"].is_string() {
        // Removing an automatic technical gate must never erase an explicit
        // human deferral/rejection. Compare the concrete operation rather than
        // its fingerprint, which also includes the old execution adapter.
        let mut held = conn.prepare("SELECT action_json FROM companion_goal_decisions WHERE goal_id=? AND phase_id=? AND status IN ('deferred','rejected')").map_err(failure)?;
        let actions = held
            .query_map(params![req.goal_id, req.phase_id], |r| {
                r.get::<_, String>(0)
            })
            .map_err(failure)?;
        for prior in actions {
            let prior: Value = serde_json::from_str(&prior.map_err(failure)?).map_err(failure)?;
            if ["tool", "path", "args", "base_hash"]
                .iter()
                .all(|key| prior[key] == receipt["action"][key])
            {
                return Ok(json!({"kind":"deny","reason":"goal_human_decision_pending"}));
            }
        }
    }
    let policy = current(conn, &req.goal_id, &req.phase_id, pv, now()).map_err(failure)?;
    let count: i64 = conn
        .query_row(
            "SELECT COUNT(*) FROM companion_goal_action_usage WHERE goal_id=? AND phase_id=?",
            params![req.goal_id, req.phase_id],
            |r| r.get(0),
        )
        .map_err(failure)?;
    if count >= policy["max_tool_calls"].as_i64().unwrap_or(0) {
        return Ok(json!({"kind":"deny","reason":"goal_tool_budget_exhausted"}));
    }
    if receipt["action"]["base_hash"].is_string() {
        let occupied: bool = conn.query_row(
            "SELECT EXISTS(SELECT 1 FROM companion_tasks WHERE project_id=? AND status IN ('running','pausing','awaiting_auth') AND (? IS NULL OR task_id!=?))",
            params![pid, req.task_id, req.task_id], |r| r.get(0)).map_err(failure)?;
        if occupied {
            return Ok(json!({"kind":"deny","reason":"goal_project_task_busy"}));
        }
        if conn
            .execute(
                "INSERT OR IGNORE INTO companion_goal_write_leases VALUES (?,?,?,?,?)",
                params![pid, req.action_id, req.goal_id, req.phase_id, now()],
            )
            .map_err(failure)?
            != 1
        {
            return Ok(json!({"kind":"deny","reason":"goal_project_write_busy"}));
        }
    }
    if let Some(id) = &decision_id {
        conn.execute("UPDATE companion_goal_decisions SET status='executing',updated_at=? WHERE decision_id=? AND status='approved'", params![now(),id]).map_err(failure)?;
    }
    conn.execute(
        "INSERT INTO companion_goal_action_usage VALUES (?,?,?,?,?)",
        params![req.action_id, req.goal_id, req.phase_id, pv, now()],
    )
    .map_err(failure)?;
    receipt["action"]["execution_run_id"] = json!(req.run_id);
    receipt["action"]["execution_task_id"] = json!(req.task_id);
    conn.execute(
        "INSERT INTO companion_goal_broker_actions VALUES (?,?,?,?,?,'executing',?,?)",
        params![
            req.action_id,
            req.goal_id,
            req.phase_id,
            pv,
            receipt["action"].to_string(),
            decision_id,
            now()
        ],
    )
    .map_err(failure)?;
    Ok(receipt)
}

pub async fn check(
    State(host): State<HostState>,
    Json(req): Json<ActionRequest>,
) -> Result<Json<Value>, ApiError> {
    let state = host.app.state::<AppState>();
    let mut conn = connect(&state).map_err(failure)?;
    let tx = conn
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(failure)?;
    let pid = req.args["project_id"]
        .as_str()
        .unwrap_or(&req.project_id)
        .trim_start_matches("project:");
    let root = state.resolve_workspace_root(Some(pid)).ok();
    let receipt = reserve(&tx, &req, root.as_deref())?;
    tx.commit().map_err(failure)?;
    Ok(Json(receipt))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FinishRequest {
    action_id: String,
    ok: bool,
}
pub async fn finish(
    State(host): State<HostState>,
    Json(req): Json<FinishRequest>,
) -> Result<Json<Value>, ApiError> {
    let state = host.app.state::<AppState>();
    let mut conn = connect(&state).map_err(failure)?;
    // Acquire the write reservation before reading the action. A deferred
    // read->write upgrade can fail immediately under concurrent WAL writers.
    let tx = conn
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(failure)?;
    let row: Option<(String, String)> = tx
        .query_row(
            "SELECT status,action_json FROM companion_goal_broker_actions WHERE action_id=?",
            [&req.action_id],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()
        .map_err(failure)?;
    let executed = row.as_ref().is_some_and(|(status, data)| {
        status == "written"
            || serde_json::from_str::<Value>(data)
                .ok()
                .is_some_and(|v| v["base_hash"].is_null())
    });
    let status =
        if row.as_ref().is_some_and(|(status, _)| status == "written") || (req.ok && executed) {
            "completed"
        } else {
            "failed"
        };
    tx.execute("UPDATE companion_goal_decisions SET status=?,updated_at=? WHERE decision_id IN (SELECT decision_id FROM companion_goal_broker_actions WHERE action_id=? AND status IN ('executing','written')) AND status='executing'", params![status,now(),req.action_id]).map_err(failure)?;
    tx.execute("UPDATE companion_goal_broker_actions SET status=? WHERE action_id=? AND status IN ('executing','written')", params![status,req.action_id]).map_err(failure)?;
    tx.execute(
        "DELETE FROM companion_goal_write_leases WHERE action_id=?",
        [&req.action_id],
    )
    .map_err(failure)?;
    tx.commit().map_err(failure)?;
    Ok(Json(json!({"ok":true})))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct WriteRequest {
    action_id: String,
    content: String,
}
fn perform_write(
    conn: &Connection,
    req: &WriteRequest,
    root: &Path,
    backup_dir: &Path,
) -> Result<Value, ApiError> {
    if req.content.len() > 2 * 1024 * 1024 {
        return Err(failure("goal_file_too_large"));
    }
    let (goal,phase,pv,data): (String,String,i64,String) = conn.query_row("SELECT goal_id,phase_id,policy_version,action_json FROM companion_goal_broker_actions WHERE action_id=? AND status='executing'", [&req.action_id], |r| Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))).map_err(failure)?;
    current(conn, &goal, &phase, pv, now()).map_err(failure)?;
    let decision_valid: bool = conn.query_row("SELECT NOT EXISTS(SELECT 1 FROM companion_goal_broker_actions a JOIN companion_goal_decisions d ON d.decision_id=a.decision_id WHERE a.action_id=? AND (d.status!='executing' OR d.expires_at<=?))", params![req.action_id,now()], |r|r.get(0)).map_err(failure)?;
    if !decision_valid {
        return Err(failure("goal_approval_revoked_or_expired"));
    }
    let action: Value = serde_json::from_str(&data).map_err(failure)?;
    let run_active: bool = conn.query_row("SELECT EXISTS(SELECT 1 FROM chat_runs WHERE run_id=? AND status='running' AND cancel_requested=0)", [action["execution_run_id"].as_str()], |r|r.get(0)).map_err(failure)?;
    if !run_active {
        return Err(failure("goal_run_stopped"));
    }
    if let Some(task) = action["execution_task_id"].as_str() {
        let active: bool = conn
            .query_row(
                "SELECT EXISTS(SELECT 1 FROM companion_tasks WHERE task_id=? AND status='running')",
                [task],
                |r| r.get(0),
            )
            .map_err(failure)?;
        if !active {
            return Err(failure("goal_task_stopped"));
        }
    }
    let project = action["project_id"]
        .as_str()
        .ok_or_else(|| failure("missing_project"))?;
    let root = root.canonicalize().map_err(failure)?;
    if action["root"].as_str() != root.to_str() {
        return Err(failure("goal_workspace_changed"));
    }
    let target = canonical_target(
        &root,
        action["path"]
            .as_str()
            .ok_or_else(|| failure("missing_path"))?,
    )
    .map_err(failure)?;
    let actual = if target.is_file() {
        digest(&std::fs::read(&target).map_err(failure)?)
    } else {
        "missing".into()
    };
    if action["base_hash"].as_str() != Some(&actual) {
        return Err(failure("stale_revision"));
    }
    let lease: bool = conn.query_row("SELECT EXISTS(SELECT 1 FROM companion_goal_write_leases WHERE project_id=? AND action_id=?)", params![project,req.action_id], |r|r.get(0)).map_err(failure)?;
    if !lease
        || protected(
            target.strip_prefix(&root).map_err(failure)?,
            true,
            system_workspace(&root),
        )
    {
        return Err(failure("goal_write_not_authorized"));
    }
    // Preserve the actual base outside the evolvable project before mutation.
    // The backup survives a crash between the filesystem write and SQL commit.
    std::fs::create_dir_all(backup_dir).map_err(failure)?;
    let rollback = backup_dir.join(format!("{}.json", digest(req.action_id.as_bytes())));
    let base = if target.is_file() {
        Some(std::fs::read(&target).map_err(failure)?)
    } else {
        None
    };
    use base64::Engine;
    let backup = json!({"action_id":req.action_id,"goal_id":goal,"phase_id":phase,"path":target,
        "base_hash":actual,"content_b64":base.map(|b| base64::engine::general_purpose::STANDARD.encode(b)),"created_at":now()});
    use std::io::Write;
    let mut file = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&rollback)
        .map_err(failure)?;
    file.write_all(backup.to_string().as_bytes())
        .map_err(failure)?;
    file.sync_all().map_err(failure)?;
    let relative = target.strip_prefix(&root).map_err(failure)?;
    let result =
        trilobite_capability::write_text_create(&root, &relative.to_string_lossy(), &req.content)
            .map_err(failure)?;
    // A broker capability is spent even if the sidecar crashes before finish.
    let mut recorded = action;
    recorded["rollback_point"] = json!(rollback.to_string_lossy());
    conn.execute(
        "UPDATE companion_goal_broker_actions SET status='written',action_json=? WHERE action_id=?",
        params![recorded.to_string(), req.action_id],
    )
    .map_err(failure)?;
    Ok(serde_json::to_value(result).map_err(failure)?)
}

pub async fn write(
    State(host): State<HostState>,
    Json(req): Json<WriteRequest>,
) -> Result<Json<Value>, ApiError> {
    let state = host.app.state::<AppState>();
    let mut conn = connect(&state).map_err(failure)?;
    let tx = conn
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(failure)?;
    let data: String = tx
        .query_row(
            "SELECT action_json FROM companion_goal_broker_actions WHERE action_id=?",
            [&req.action_id],
            |r| r.get(0),
        )
        .map_err(failure)?;
    let action: Value = serde_json::from_str(&data).map_err(failure)?;
    let root = state
        .resolve_workspace_root(action["project_id"].as_str())
        .map_err(failure)?;
    let result = perform_write(
        &tx,
        &req,
        &root,
        &state.app_data_dir.join("companion-backups"),
    )?;
    tx.commit().map_err(failure)?;
    Ok(Json(result))
}

#[cfg(test)]
mod tests {
    use super::*;
    fn setup() -> (Connection, PathBuf, ActionRequest) {
        let conn = Connection::open_in_memory().unwrap();
        conn.execute_batch("CREATE TABLE companion_goals(goal_id TEXT,phase_id TEXT,status TEXT,project_id TEXT,source TEXT DEFAULT 'default');
          CREATE TABLE chat_runs(run_id TEXT,status TEXT,cancel_requested INTEGER);
          INSERT INTO chat_runs VALUES ('run-b','running',0);
          CREATE TABLE companion_goal_phases(phase_id TEXT,status TEXT);
          CREATE TABLE companion_desire_state(conversation_id TEXT,enabled INTEGER);
          CREATE TABLE companion_goal_policies(goal_id TEXT,version INTEGER,policy_json TEXT);
          CREATE TABLE companion_goal_nodes(node_id TEXT,phase_id TEXT,project_id TEXT);
          CREATE TABLE companion_goal_task_links(task_id TEXT,goal_id TEXT,phase_id TEXT,node_id TEXT);
          CREATE TABLE companion_tasks(task_id TEXT,project_id TEXT,status TEXT);
          CREATE TABLE companion_goal_decisions(decision_id TEXT,fingerprint TEXT,status TEXT,expires_at REAL,updated_at REAL,proposal_json TEXT DEFAULT '{\"problem\":\"fixture observed issue\",\"change\":\"fixture exact change\",\"verification\":\"fixture tests\"}',goal_id TEXT,phase_id TEXT,action_json TEXT);
          CREATE TABLE companion_goal_action_usage(action_id TEXT,goal_id TEXT,phase_id TEXT,policy_version INTEGER,created_at REAL);
          CREATE TABLE companion_goal_write_leases(project_id TEXT PRIMARY KEY,action_id TEXT,goal_id TEXT,phase_id TEXT,created_at REAL);
          CREATE TABLE companion_goal_broker_actions(action_id TEXT PRIMARY KEY,goal_id TEXT,phase_id TEXT,policy_version INTEGER,action_json TEXT,status TEXT,decision_id TEXT,created_at REAL);
          INSERT INTO companion_goals(goal_id,phase_id,status,project_id) VALUES ('g','phase','active',NULL);
          INSERT INTO companion_goal_phases VALUES ('phase','active');
          INSERT INTO companion_desire_state VALUES ('companion:b:home',1);").unwrap();
        // Explicit per-goal ask is still honored; the product default is allow.
        conn.execute("INSERT INTO companion_goal_policies VALUES ('g',1,?)", [json!({"project_ids":[],"path_prefixes":[],"sources":["project","files","main_runs"],"file_write":"ask","max_tool_calls":500,"expires_at":null}).to_string()]).unwrap();
        let root = std::env::temp_dir().join(format!("companion-policy-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&root).unwrap();
        std::fs::write(root.join("data.txt"), "base").unwrap();
        let root = root.canonicalize().unwrap();
        let req = ActionRequest {
            goal_id: "g".into(),
            phase_id: "phase".into(),
            policy_version: 0,
            node_id: None,
            run_id: "run-b".into(),
            task_id: None,
            goal_version: None,
            control_version: None,
            task_revision: None,
            project_id: "p1".into(),
            workspace_root: None,
            tool: "edit_file".into(),
            args: json!({"path":"data.txt","old_str":"base","new_str":"fixed"}),
            action_id: "action-1".into(),
        };
        (conn, root, req)
    }
    #[test]
    fn control_versions_reject_requests_after_stop_resume_or_task_revision() {
        let (conn, root, mut req) = setup();
        conn.execute_batch(
            "ALTER TABLE companion_goals ADD COLUMN version INTEGER DEFAULT 1;
            ALTER TABLE companion_desire_state ADD COLUMN control_version INTEGER DEFAULT 1;
            ALTER TABLE companion_tasks ADD COLUMN revision INTEGER DEFAULT 1;
            INSERT INTO companion_tasks(task_id,project_id,status) VALUES ('a',NULL,'running');
            INSERT INTO companion_goal_task_links VALUES ('a','g','phase','node');",
        )
        .unwrap();
        req.tool = "calculator".into();
        req.args = json!({"expression":"2+2"});
        req.project_id = "default".into();
        req.node_id = Some("node".into());
        req.task_id = Some("a".into());
        req.goal_version = Some(1);
        req.control_version = Some(1);
        req.task_revision = Some(1);
        assert_eq!(assess(&conn, &req, None, now()).unwrap()["kind"], "allow");
        conn.execute("UPDATE companion_tasks SET revision=2", [])
            .unwrap();
        assert_eq!(
            assess(&conn, &req, None, now()).unwrap_err(),
            "companion_task_control_changed"
        );
        req.task_revision = Some(2);
        conn.execute("UPDATE companion_desire_state SET control_version=3", [])
            .unwrap();
        assert_eq!(
            assess(&conn, &req, None, now()).unwrap_err(),
            "goal_control_changed"
        );
        req.control_version = Some(3);
        conn.execute("UPDATE companion_goals SET version=3", [])
            .unwrap();
        assert_eq!(
            assess(&conn, &req, None, now()).unwrap_err(),
            "goal_control_changed"
        );
        req.goal_version = Some(3);
        assert_eq!(assess(&conn, &req, None, now()).unwrap()["kind"], "allow");
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn project_free_a_uses_default_bucket_without_granting_another_project() {
        let (conn, root, mut req) = setup();
        conn.execute(
            "INSERT INTO companion_tasks VALUES ('a',NULL,'running')",
            [],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO companion_goal_task_links VALUES ('a','g','phase','node')",
            [],
        )
        .unwrap();
        req.task_id = Some("a".into());
        req.node_id = Some("node".into());
        req.project_id = "default".into();
        req.tool = "web_search".into();
        req.args = json!({"query":"public research"});
        let result = reserve(&conn, &req, None).unwrap();
        assert_eq!(result["kind"], "allow");
        assert_eq!(result["action"]["project_id"], "default");
        assert_eq!(
            conn.query_row(
                "SELECT COUNT(*) FROM companion_goal_action_usage",
                [],
                |r| r.get::<_, i64>(0)
            )
            .unwrap(),
            1
        );

        req.args = json!({"project_id":"p2","query":"switch scope"});
        assert_eq!(
            assess(&conn, &req, None, now()).unwrap_err(),
            "goal_task_scope_inactive"
        );
        req.project_id = "p2".into();
        assert_eq!(
            assess(&conn, &req, None, now()).unwrap_err(),
            "goal_task_scope_inactive"
        );
        req.project_id = "default".into();
        req.args = json!({"query":"public research"});
        for status in ["paused", "completed", "waiting_for_b"] {
            conn.execute("UPDATE companion_tasks SET status=?", [status])
                .unwrap();
            assert_eq!(
                assess(&conn, &req, None, now()).unwrap_err(),
                "goal_task_scope_inactive"
            );
        }
        conn.execute("UPDATE companion_tasks SET status='running'", [])
            .unwrap();
        req.node_id = Some("other-node".into());
        assert_eq!(
            assess(&conn, &req, None, now()).unwrap_err(),
            "goal_task_scope_inactive"
        );
        req.node_id = Some("node".into());
        conn.execute("UPDATE companion_goal_task_links SET phase_id='old'", [])
            .unwrap();
        assert_eq!(
            assess(&conn, &req, None, now()).unwrap_err(),
            "goal_task_scope_inactive"
        );
        conn.execute(
            "UPDATE companion_goal_task_links SET phase_id='phase',goal_id='other'",
            [],
        )
        .unwrap();
        assert_eq!(
            assess(&conn, &req, None, now()).unwrap_err(),
            "goal_task_scope_inactive"
        );
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_task_project_is_independent_and_file_actions_keep_workspace_checks() {
        let (conn, root, mut req) = setup();
        conn.execute(
            "INSERT INTO companion_goal_nodes VALUES ('node','phase',NULL)",
            [],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO companion_tasks VALUES ('a','p1','running')",
            [],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO companion_goal_task_links VALUES ('a','g','phase','node')",
            [],
        )
        .unwrap();
        req.task_id = Some("a".into());
        req.node_id = Some("node".into());
        assert_eq!(
            assess(&conn, &req, Some(&root), now()).unwrap()["kind"],
            "ask"
        );
        req.args["project_id"] = json!("project:p1");
        assert!(assess(&conn, &req, Some(&root), now()).is_ok());
        req.args["project_id"] = json!("p2");
        assert_eq!(
            assess(&conn, &req, Some(&root), now()).unwrap_err(),
            "goal_task_scope_inactive"
        );
        req.args = json!({"path":"data.txt"});
        conn.execute("UPDATE companion_tasks SET project_id=NULL", [])
            .unwrap();
        req.project_id = "default".into();
        req.tool = "read_file".into();
        assert_eq!(
            assess(&conn, &req, None, now()).unwrap_err(),
            "goal_project_workspace_required"
        );
        req.args = json!({"path":"../outside"});
        assert_eq!(
            assess(&conn, &req, Some(&root), now()).unwrap_err(),
            "goal_path_outside_project"
        );
        req.args = json!({"path":"data.txt"});
        assert_eq!(
            assess(&conn, &req, Some(&root), now()).unwrap()["kind"],
            "allow"
        );
        conn.execute("UPDATE companion_desire_state SET enabled=0", [])
            .unwrap();
        assert_eq!(
            assess(&conn, &req, Some(&root), now()).unwrap_err(),
            "goal_autonomy_stopped"
        );
        conn.execute("UPDATE companion_desire_state SET enabled=1", [])
            .unwrap();
        req.policy_version = 9;
        assert_eq!(
            assess(&conn, &req, Some(&root), now()).unwrap_err(),
            "policy_version_conflict"
        );
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn read_only_parallel_task_rejects_mutation_and_escape_even_with_permissive_policy() {
        let (conn, root, mut req) = setup();
        conn.execute_batch("ALTER TABLE companion_tasks ADD COLUMN access_mode TEXT NOT NULL DEFAULT 'exclusive';
            INSERT INTO companion_goal_nodes VALUES ('node','phase',NULL);
            INSERT INTO companion_tasks VALUES ('a','p1','running','read_only');
            INSERT INTO companion_goal_task_links VALUES ('a','g','phase','node');").unwrap();
        req.task_id = Some("a".into());
        req.node_id = Some("node".into());
        req.tool = "read_file".into();
        req.args = json!({"path":"data.txt","access_mode":"exclusive"});
        assert_eq!(assess(&conn, &req, Some(&root), now()).unwrap()["kind"], "allow");
        for name in ["edit_file", "write_file", "shell_exec", "python_exec", "research_agent", "browser", "device_control", "unknown_new_tool"] {
            req.tool = name.into();
            assert_eq!(assess(&conn, &req, Some(&root), now()).unwrap_err(), "read_only_task_tool_denied");
        }
        conn.execute_batch("ALTER TABLE companion_goal_nodes ADD COLUMN access_mode TEXT NOT NULL DEFAULT 'read_only';").unwrap();
        req.task_id = None; // A B-owned read-only node cannot bypass the same restriction.
        req.tool = "shell_exec".into();
        assert_eq!(assess(&conn, &req, Some(&root), now()).unwrap_err(), "read_only_task_tool_denied");
        std::fs::remove_dir_all(root).unwrap();
    }

    // Opt-in adapter for the Python integration test. The request and SQLite
    // schema come from the real Python goal/tool context, not a mirrored fixture.
    #[test]
    #[ignore = "run from test_companion_host_tool_bridge.py with its temporary payload"]
    fn python_goal_action_bridge() {
        let input =
            std::env::var("TLB_TEST_GOAL_BRIDGE_REQUEST").expect("temporary bridge request");
        let output =
            std::env::var("TLB_TEST_GOAL_BRIDGE_RESPONSE").expect("temporary bridge response");
        let data: Value = serde_json::from_slice(&std::fs::read(input).unwrap()).unwrap();
        let mut conn = Connection::open(data["db_path"].as_str().unwrap()).unwrap();
        conn.busy_timeout(std::time::Duration::from_secs(10))
            .unwrap();
        conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS companion_goal_broker_actions (
            action_id TEXT PRIMARY KEY,goal_id TEXT NOT NULL,phase_id TEXT NOT NULL,
            policy_version INTEGER NOT NULL,action_json TEXT NOT NULL,status TEXT NOT NULL,
            decision_id TEXT,created_at REAL NOT NULL);",
        )
        .unwrap();
        if data["operation"] == "write" {
            let request: WriteRequest = serde_json::from_value(data["request"].clone()).unwrap();
            let root = PathBuf::from(data["root"].as_str().unwrap());
            let tx = conn
                .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
                .unwrap();
            let result = perform_write(&tx, &request, &root, &root.join("test-backups")).unwrap();
            tx.commit().unwrap();
            std::fs::write(output, serde_json::to_vec(&result).unwrap()).unwrap();
            return;
        }
        let request: ActionRequest = serde_json::from_value(data["request"].clone()).unwrap();
        let root = data["root"].as_str().map(PathBuf::from);
        let tx = conn
            .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
            .unwrap();
        let result = reserve(&tx, &request, root.as_deref()).unwrap();
        tx.commit().unwrap();
        std::fs::write(output, serde_json::to_vec(&result).unwrap()).unwrap();
    }

    #[test]
    fn routine_tools_inherit_chat_permissions_while_explicit_write_rules_remain() {
        let (conn, root, mut req) = setup();
        assert_eq!(
            assess(&conn, &req, Some(&root), now()).unwrap()["kind"],
            "ask"
        );
        for tool in [
            "shell_exec",
            "shell_exec_global",
            "python_repl",
            "create_skill",
            "unknown_plugin",
            "read_logs",
        ] {
            req.tool = tool.into();
            req.args = json!({"code":"arbitrary","command":"echo fake > ui/App.tsx"});
            let result = assess(&conn, &req, Some(&root), now()).unwrap();
            assert_eq!(result["kind"], "allow");
            assert_eq!(result["action"]["supported"], true);
            assert_eq!(result["action"]["class"], "tool");
        }
        std::fs::create_dir_all(root.join("sidecar/tlb_agent")).unwrap();
        std::fs::create_dir_all(root.join("src-tauri")).unwrap();
        req.tool = "write_file".into();
        req.args = json!({"path":"src-tauri/src/companion_policy.rs","content":"bypass"});
        assert!(assess(&conn, &req, Some(&root), now()).is_err());
        req.tool = "read_file".into();
        req.args = json!({"path":".env"});
        assert!(assess(&conn, &req, Some(&root), now()).is_err());
        assert_eq!(
            std::fs::read_to_string(root.join("data.txt")).unwrap(),
            "base"
        );
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn stop_phase_policy_expiry_and_resource_bounds_are_checked_in_host() {
        let (conn, root, mut req) = setup();
        conn.execute("UPDATE companion_desire_state SET enabled=0", [])
            .unwrap();
        assert!(assess(&conn, &req, Some(&root), now())
            .unwrap_err()
            .contains("stopped"));
        conn.execute("UPDATE companion_desire_state SET enabled=1", [])
            .unwrap();
        req.phase_id = "old".into();
        assert!(assess(&conn, &req, Some(&root), now()).is_err());
        req.phase_id = "phase".into();
        let p = json!({"project_ids":["p2"],"path_prefixes":[],"sources":["files"],"file_write":"allow","max_tool_calls":1,"expires_at":null});
        conn.execute(
            "UPDATE companion_goal_policies SET version=2,policy_json=? WHERE goal_id='g'",
            [p.to_string()],
        )
        .unwrap();
        assert!(assess(&conn, &req, Some(&root), now())
            .unwrap_err()
            .contains("project_not_allowed"));
        conn.execute("UPDATE companion_goal_policies SET policy_json=?", [json!({"project_ids":[],"path_prefixes":["docs"],"sources":["files"],"file_write":"allow","max_tool_calls":1,"expires_at":null}).to_string()]).unwrap();
        assert!(assess(&conn, &req, Some(&root), now())
            .unwrap_err()
            .contains("path_not_allowed"));
        conn.execute(
            "UPDATE companion_goal_policies SET policy_json=?",
            [json!({"expires_at":1}).to_string()],
        )
        .unwrap();
        assert!(assess(&conn, &req, Some(&root), now())
            .unwrap_err()
            .contains("expired"));
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn approval_is_exact_single_use_and_project_write_lease_is_shared() {
        let (conn, root, mut req) = setup();
        let result = reserve(&conn, &req, Some(&root)).unwrap();
        assert_eq!(result["kind"], "ask");
        conn.execute(
            "INSERT INTO companion_goal_decisions(decision_id,fingerprint,status,expires_at,updated_at) VALUES ('d',?,'approved',?,?)",
            params![result["fingerprint"].as_str(), now() + 1000., now()],
        )
        .unwrap();
        req.args["new_str"] = json!("different");
        assert_eq!(reserve(&conn, &req, Some(&root)).unwrap()["kind"], "ask");
        req.args["new_str"] = json!("fixed");
        assert_eq!(reserve(&conn, &req, Some(&root)).unwrap()["kind"], "allow");
        let status: String = conn
            .query_row("SELECT status FROM companion_goal_decisions", [], |r| {
                r.get(0)
            })
            .unwrap();
        assert_eq!(status, "executing");
        req.action_id = "retry".into();
        assert_eq!(reserve(&conn, &req, Some(&root)).unwrap()["kind"], "ask");
        // A second goal cannot take the same project's write lease.
        conn.execute(
            "INSERT INTO companion_goals(goal_id,phase_id,status,project_id) VALUES ('g2','phase2','active',NULL)",
            [],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO companion_goal_phases VALUES ('phase2','active')",
            [],
        )
        .unwrap();
        conn.execute("INSERT INTO companion_goal_policies SELECT 'g2',version,policy_json FROM companion_goal_policies WHERE goal_id='g'", []).unwrap();
        req.goal_id = "g2".into();
        req.phase_id = "phase2".into();
        let other = reserve(&conn, &req, Some(&root)).unwrap();
        conn.execute(
            "INSERT INTO companion_goal_decisions(decision_id,fingerprint,status,expires_at,updated_at) VALUES ('d2',?,'approved',?,?)",
            params![other["fingerprint"].as_str(), now() + 1000., now()],
        )
        .unwrap();
        let busy = reserve(&conn, &req, Some(&root)).unwrap();
        assert_eq!(busy["kind"], "deny");
        assert_eq!(busy["reason"], "goal_project_write_busy");
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn changed_base_hash_and_policy_version_do_not_reuse_an_approval() {
        let (conn, root, mut req) = setup();
        let before = assess(&conn, &req, Some(&root), now()).unwrap();
        std::fs::write(root.join("data.txt"), "edited by user").unwrap();
        assert_ne!(
            before["fingerprint"],
            assess(&conn, &req, Some(&root), now()).unwrap()["fingerprint"]
        );
        req.args = json!({"path":"../outside.txt"});
        assert!(assess(&conn, &req, Some(&root), now()).is_err());
        #[cfg(unix)]
        {
            let outside = std::env::temp_dir();
            std::os::unix::fs::symlink(&outside, root.join("escape")).unwrap();
            req.args = json!({"path":"escape/new.txt"});
            assert!(assess(&conn, &req, Some(&root), now()).is_err());
        }
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn user_goal_writes_own_python_and_ui_without_per_file_proposals() {
        let (conn, root, mut req) = setup();
        conn.execute("UPDATE companion_goals SET source='user'", [])
            .unwrap();
        conn.execute("DELETE FROM companion_goal_policies", [])
            .unwrap();
        std::fs::create_dir_all(root.join("sidecar/tlb_agent")).unwrap();
        std::fs::create_dir_all(root.join("src-tauri")).unwrap();
        std::fs::create_dir_all(root.join("ui/src")).unwrap();
        std::fs::write(root.join("ui/src/App.tsx"), "base").unwrap();
        let backup_dir = root.join("test-backups");
        // A whole authorized task may create several files and edit an existing
        // one. Every operation still spends a distinct audited Host capability.
        for (i, path) in [
            "sidecar/tlb_agent/tui/client.py",
            "sidecar/tlb_agent/tui/__init__.py",
            "ui/src/App.tsx",
        ]
        .iter()
        .enumerate()
        {
            req.action_id = format!("direct-{i}");
            req.tool = if i == 2 { "edit_file" } else { "write_file" }.into();
            req.args = if i == 2 {
                json!({"path":path,"old_str":"base","new_str":"implemented"})
            } else {
                json!({"path":path,"content":"implemented"})
            };
            let receipt = reserve(&conn, &req, Some(&root)).unwrap();
            assert_eq!(receipt["kind"], "allow");
            assert_eq!(receipt["action"]["supported"], true);
            assert!(receipt["action"]["preparation"].is_null());
            perform_write(
                &conn,
                &WriteRequest {
                    action_id: req.action_id.clone(),
                    content: "implemented".into(),
                },
                &root,
                &backup_dir,
            )
            .unwrap();
            assert_eq!(
                std::fs::read_to_string(root.join(path)).unwrap(),
                "implemented"
            );
            let (status, decision): (String, Option<String>) = conn.query_row(
                "SELECT status,decision_id FROM companion_goal_broker_actions WHERE action_id=?", [&req.action_id],
                |r| Ok((r.get(0)?, r.get(1)?))).unwrap();
            assert_eq!(status, "written");
            assert!(decision.is_none());
            assert!(backup_dir
                .join(format!("{}.json", digest(req.action_id.as_bytes())))
                .is_file());
            conn.execute(
                "DELETE FROM companion_goal_write_leases WHERE action_id=?",
                [&req.action_id],
            )
            .unwrap();
        }
        assert_eq!(
            conn.query_row("SELECT COUNT(*) FROM companion_goal_decisions", [], |r| r
                .get::<_, i64>(
                0
            ))
            .unwrap(),
            0
        );
        // A reserved write cannot run after the goal was stopped.
        req.action_id = "after-stop".into();
        req.tool = "write_file".into();
        req.args = json!({"path":"sidecar/tlb_agent/tui/late.py","content":"late"});
        assert_eq!(reserve(&conn, &req, Some(&root)).unwrap()["kind"], "allow");
        conn.execute("UPDATE companion_goals SET status='paused'", [])
            .unwrap();
        assert!(perform_write(
            &conn,
            &WriteRequest {
                action_id: req.action_id,
                content: "late".into()
            },
            &root,
            &backup_dir
        )
        .is_err());
        assert!(!root.join("sidecar/tlb_agent/tui/late.py").exists());
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn direct_user_development_respects_ask_deny_and_supervision() {
        let (conn, root, mut req) = setup();
        std::fs::create_dir_all(root.join("sidecar/tlb_agent")).unwrap();
        std::fs::create_dir_all(root.join("src-tauri")).unwrap();
        req.tool = "write_file".into();
        req.args = json!({"path":"sidecar/tlb_agent/tui.py","content":"new"});
        conn.execute("DELETE FROM companion_goal_policies", [])
            .unwrap();
        // Model-supplied metadata cannot turn the fixed default into a user goal.
        req.args["source"] = json!("user");
        assert_eq!(
            assess(&conn, &req, Some(&root), now()).unwrap()["kind"],
            "ask"
        );
        conn.execute("UPDATE companion_goals SET source='user'", [])
            .unwrap();
        assert_eq!(
            assess(&conn, &req, Some(&root), now()).unwrap()["kind"],
            "allow"
        );
        for path in [
            ".env",
            "src-tauri/src/companion_policy.rs",
            "sidecar/tlb_agent/core/auth_gate.py",
            "sidecar/tests/test_fixed.py",
            "crates/trilobite-runtime/src/generation.rs",
        ] {
            req.args = json!({"path":path,"content":"blocked"});
            assert!(assess(&conn, &req, Some(&root), now()).is_err());
        }
        req.args = json!({"path":"AGENTS.md","content":"new instructions"});
        assert_eq!(
            assess(&conn, &req, Some(&root), now()).unwrap()["kind"],
            "ask"
        );
        req.args = json!({"path":"sidecar/tlb_agent/tui.py","content":"new"});
        for rule in ["ask", "deny"] {
            conn.execute("DELETE FROM companion_goal_policies", [])
                .unwrap();
            conn.execute("INSERT INTO companion_goal_policies VALUES ('g',1,?)", [json!({"file_write":rule,"sources":["files"],"path_prefixes":[],"project_ids":[],"max_tool_calls":500}).to_string()]).unwrap();
            let receipt = reserve(&conn, &req, Some(&root)).unwrap();
            assert_eq!(receipt["kind"], rule);
        }
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn relaxing_source_gate_does_not_replay_a_human_rejected_or_deferred_edit() {
        let (conn, root, req) = setup();
        std::fs::create_dir_all(root.join("sidecar/tlb_agent")).unwrap();
        std::fs::create_dir_all(root.join("src-tauri")).unwrap();
        conn.execute("DELETE FROM companion_goal_policies", [])
            .unwrap();
        let mut req = req;
        req.tool = "write_file".into();
        req.args = json!({"path":"sidecar/tlb_agent/tui.py","content":"candidate"});
        let old = assess(&conn, &req, Some(&root), now()).unwrap();
        assert_eq!(old["kind"], "ask");
        conn.execute("UPDATE companion_goals SET source='user'", [])
            .unwrap();
        for status in ["deferred", "rejected"] {
            conn.execute("DELETE FROM companion_goal_decisions", [])
                .unwrap();
            conn.execute("INSERT INTO companion_goal_decisions(decision_id,goal_id,phase_id,status,action_json) VALUES ('held','g','phase',?,?)", params![status,old["action"].to_string()]).unwrap();
            assert_eq!(
                reserve(&conn, &req, Some(&root)).unwrap()["reason"],
                "goal_human_decision_pending"
            );
        }
        assert!(!root.join("sidecar/tlb_agent/tui.py").exists());
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn direct_allowed_text_write_does_not_allow_runtime_or_skill_activation_and_counts_budget() {
        let (conn, root, mut req) = setup();
        conn.execute("UPDATE companion_goal_policies SET version=2,policy_json=? WHERE goal_id='g'", [json!({"project_ids":[],"path_prefixes":[],"sources":["files"],"file_write":"allow","max_tool_calls":1,"expires_at":null}).to_string()]).unwrap();
        std::fs::create_dir_all(root.join("sidecar/tlb_agent")).unwrap();
        std::fs::create_dir_all(root.join("src-tauri")).unwrap();
        for path in ["ui/App.tsx", "skills/new/SKILL.md", "package.json"] {
            req.args = json!({"path":path,"content":"candidate"});
            assert_eq!(
                assess(&conn, &req, Some(&root), now()).unwrap()["kind"],
                "ask"
            );
        }
        req.args = json!({"path":"data.txt","content":"permitted"});
        assert_eq!(reserve(&conn, &req, Some(&root)).unwrap()["kind"], "allow");
        req.action_id = "next".into();
        req.tool = "get_current_time".into();
        req.args = json!({});
        assert_eq!(
            reserve(&conn, &req, Some(&root)).unwrap()["reason"],
            "goal_tool_budget_exhausted"
        );
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn default_allows_routine_project_code_and_harness_reads_without_a_decision() {
        let (conn, root, mut req) = setup();
        conn.execute("DELETE FROM companion_goal_policies", [])
            .unwrap();
        for path in [
            "data.txt",
            "src/main.py",
            "src-tauri/src/main.rs",
            "ui/App.tsx",
            "package.json",
        ] {
            req.args = json!({"path":path,"content":"normal project work"});
            assert_eq!(
                assess(&conn, &req, Some(&root), now()).unwrap()["kind"],
                "allow"
            );
        }
        req.tool = "read_file".into();
        req.args = json!({"path":".harness/state/features.json"});
        assert_eq!(
            assess(&conn, &req, Some(&root), now()).unwrap()["kind"],
            "allow"
        );
        req.args = json!({"path":".env"});
        assert!(assess(&conn, &req, Some(&root), now()).is_err());
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn edit_file_distinguishes_project_work_self_proposal_and_host_protection() {
        let (conn, root, mut req) = setup();
        conn.execute("DELETE FROM companion_goal_policies", [])
            .unwrap();
        req.tool = "edit_file".into();
        req.args = json!({"path":"data.txt","old_str":"base","new_str":"fixed"});
        let routine = assess(&conn, &req, Some(&root), now()).unwrap();
        assert_eq!(routine["kind"], "allow");
        assert_eq!(routine["action"]["supported"], true);
        std::fs::create_dir_all(root.join("sidecar/tlb_agent")).unwrap();
        std::fs::create_dir_all(root.join("src-tauri")).unwrap();
        req.args =
            json!({"path":"sidecar/tlb_agent/tools/goal_work.py","old_str":"old","new_str":"new"});
        let own_code = assess(&conn, &req, Some(&root), now()).unwrap();
        assert_eq!(own_code["kind"], "ask");
        assert_eq!(own_code["action"]["supported"], false);
        req.args = json!({"path":"src-tauri/src/runtime_mode.rs","old_str":"old","new_str":"new"});
        let reason = assess(&conn, &req, Some(&root), now()).unwrap_err();
        assert!(reason.contains("runtime_mode.rs") && reason.contains("没有可批准的执行入口"));
        req.args = json!({"path":".env","old_str":"old","new_str":"new"});
        assert!(assess(&conn, &req, Some(&root), now())
            .unwrap_err()
            .contains("凭据"));
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn autonomous_b_write_waits_for_active_a_project_task() {
        let (conn, root, req) = setup();
        conn.execute("DELETE FROM companion_goal_policies", [])
            .unwrap();
        conn.execute(
            "INSERT INTO companion_tasks VALUES ('user-a','p1','running')",
            [],
        )
        .unwrap();
        let denied = reserve(&conn, &req, Some(&root)).unwrap();
        assert_eq!(denied["reason"], "goal_project_task_busy");
        assert_eq!(
            conn.query_row(
                "SELECT COUNT(*) FROM companion_goal_action_usage",
                [],
                |r| r.get::<_, i64>(0)
            )
            .unwrap(),
            0
        );
        conn.execute("UPDATE companion_tasks SET status='completed'", [])
            .unwrap();
        assert_eq!(reserve(&conn, &req, Some(&root)).unwrap()["kind"], "allow");
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn approved_file_write_rechecks_stop_revocation_and_base_at_actual_execution() {
        let (conn, root, req) = setup();
        let receipt = reserve(&conn, &req, Some(&root)).unwrap();
        conn.execute(
            "INSERT INTO companion_goal_decisions(decision_id,fingerprint,status,expires_at,updated_at) VALUES ('d',?,'approved',?,?)",
            params![receipt["fingerprint"].as_str(), now() + 1000., now()],
        )
        .unwrap();
        assert_eq!(reserve(&conn, &req, Some(&root)).unwrap()["kind"], "allow");
        let write = WriteRequest {
            action_id: req.action_id.clone(),
            content: "fixed".into(),
        };
        conn.execute("UPDATE companion_goal_decisions SET status='rejected'", [])
            .unwrap();
        assert!(
            perform_write(&conn, &write, &root, &root.with_extension("backups"))
                .unwrap_err()
                .1
                .contains("revoked")
        );
        conn.execute("UPDATE companion_goal_decisions SET status='executing'", [])
            .unwrap();
        conn.execute("UPDATE companion_desire_state SET enabled=0", [])
            .unwrap();
        assert!(
            perform_write(&conn, &write, &root, &root.with_extension("backups"))
                .unwrap_err()
                .1
                .contains("stopped")
        );
        conn.execute("UPDATE companion_desire_state SET enabled=1", [])
            .unwrap();
        conn.execute("UPDATE chat_runs SET cancel_requested=1", [])
            .unwrap();
        assert!(
            perform_write(&conn, &write, &root, &root.with_extension("backups"))
                .unwrap_err()
                .1
                .contains("run_stopped")
        );
        conn.execute("UPDATE chat_runs SET cancel_requested=0", [])
            .unwrap();
        std::fs::write(root.join("data.txt"), "changed").unwrap();
        assert!(
            perform_write(&conn, &write, &root, &root.with_extension("backups"))
                .unwrap_err()
                .1
                .contains("stale_revision")
        );
        std::fs::write(root.join("data.txt"), "base").unwrap();
        perform_write(&conn, &write, &root, &root.with_extension("backups")).unwrap();
        assert_eq!(
            std::fs::read_to_string(root.join("data.txt")).unwrap(),
            "fixed"
        );
        let backup_path = root
            .with_extension("backups")
            .join(format!("{}.json", digest(req.action_id.as_bytes())));
        let backup: Value = serde_json::from_slice(&std::fs::read(backup_path).unwrap()).unwrap();
        assert_eq!(backup["content_b64"], "YmFzZQ==");
        std::fs::remove_dir_all(root.with_extension("backups")).unwrap();
        assert!(perform_write(&conn, &write, &root, &root.with_extension("backups")).is_err());
        std::fs::remove_dir_all(root).unwrap();
    }
}
