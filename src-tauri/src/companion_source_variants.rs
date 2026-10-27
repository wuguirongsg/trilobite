//! Host-owned single-change source candidates. A plan is not permission to edit live source.
//! No model-authored commands, activation, credentials, baseline or supervisor mutations.
use crate::{companion_policy as policy, host_api::HostState, state::AppState};
use axum::{extract::State, http::StatusCode, Json};
use rusqlite::{params, Connection};
use serde::Deserialize;
use serde_json::{json, Value};
use std::{
    fs,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    time::{Duration, Instant},
};
use tauri::Manager;

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    operation: String,
    decision_id: String,
    goal_id: String,
    phase_id: String,
    policy_version: i64,
    goal_version: i64,
    control_version: i64,
}

fn schema(conn: &Connection) -> Result<(), String> {
    conn.execute_batch(
        "CREATE TABLE IF NOT EXISTS companion_source_variants (
        generation_id TEXT PRIMARY KEY, plan_id TEXT NOT NULL, attempt INTEGER NOT NULL,
        decision_id TEXT, manifest_json TEXT NOT NULL, status TEXT NOT NULL,
        created_at REAL NOT NULL, updated_at REAL NOT NULL, UNIQUE(plan_id,attempt));
        CREATE TABLE IF NOT EXISTS companion_goal_decision_events (
          seq INTEGER PRIMARY KEY AUTOINCREMENT, decision_id TEXT NOT NULL,
          action TEXT NOT NULL, actor TEXT NOT NULL, detail_json TEXT NOT NULL, created_at REAL NOT NULL);",
    )
    .map_err(|e| e.to_string())?;
    let has_attempt: bool = conn
        .query_row("SELECT EXISTS(SELECT 1 FROM pragma_table_info('companion_source_variants') WHERE name='attempt')", [], |r| r.get(0))
        .map_err(|e| e.to_string())?;
    if !has_attempt {
        // The original seven-column schema made plan_id unique. Rebuild it
        // transactionally so historical records survive and retries can coexist.
        let tx =
            rusqlite::Transaction::new_unchecked(conn, rusqlite::TransactionBehavior::Immediate)
                .map_err(|e| e.to_string())?;
        let still_legacy: bool = tx.query_row("SELECT NOT EXISTS(SELECT 1 FROM pragma_table_info('companion_source_variants') WHERE name='attempt')", [], |r| r.get(0)).map_err(|e| e.to_string())?;
        if still_legacy {
            tx.execute_batch("CREATE TABLE companion_source_variants_migrated (
                generation_id TEXT PRIMARY KEY, plan_id TEXT NOT NULL, attempt INTEGER NOT NULL,
                decision_id TEXT, manifest_json TEXT NOT NULL, status TEXT NOT NULL,
                created_at REAL NOT NULL, updated_at REAL NOT NULL, UNIQUE(plan_id,attempt));
                INSERT INTO companion_source_variants_migrated
                (generation_id,plan_id,attempt,decision_id,manifest_json,status,created_at,updated_at)
                SELECT generation_id,plan_id,1,decision_id,manifest_json,status,created_at,updated_at FROM companion_source_variants;
                DROP TABLE companion_source_variants;
                ALTER TABLE companion_source_variants_migrated RENAME TO companion_source_variants;")
                .map_err(|e| format!("source_variant_migration_failed: {e}"))?;
        }
        tx.commit().map_err(|e| e.to_string())?;
    }
    Ok(())
}
fn event(conn: &Connection, id: &str, action: &str, detail: Value) -> Result<(), String> {
    conn.execute("INSERT INTO companion_goal_decision_events(decision_id,action,actor,detail_json,created_at) VALUES (?,?,'runtime',?,?)",params![id,action,detail.to_string(),policy::now()]).map_err(|e|e.to_string())?;
    Ok(())
}

fn load(conn: &Connection, id: &str) -> Result<Value, String> {
    use rusqlite::OptionalExtension;
    let (data, status, attempt): (String, String, i64) = conn.query_row(
        "SELECT manifest_json,status,attempt FROM companion_source_variants WHERE plan_id=? OR decision_id=? OR generation_id=? ORDER BY attempt DESC,created_at DESC LIMIT 1",
        params![id,id,id], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?))).optional()
        .map_err(|e| format!("source_variant_storage_error: {e}"))?.ok_or("source_variant_not_found")?;
    let mut value: Value = serde_json::from_str(&data).map_err(|e| e.to_string())?;
    value["status"] = json!(status);
    value["attempt"] = json!(attempt);
    Ok(value)
}
fn save(conn: &Connection, manifest: &Value, status: &str) -> Result<(), String> {
    conn.execute("UPDATE companion_source_variants SET manifest_json=?,status=?,updated_at=? WHERE generation_id=?",
        params![manifest.to_string(),status,policy::now(),manifest["generation_id"].as_str()]).map_err(|e| e.to_string())?;
    Ok(())
}
fn decision(conn: &Connection, req: &Request) -> Result<Value, String> {
    let row: (String,String,String,i64,f64) = conn.query_row(
        "SELECT action_json,proposal_json,status,policy_version,expires_at FROM companion_goal_decisions WHERE decision_id=? AND goal_id=? AND phase_id=?",
        params![req.decision_id,req.goal_id,req.phase_id], |r| Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?)))
        .map_err(|_| "source_decision_not_found")?;
    if row.3 != req.policy_version || row.4 <= policy::now() {
        return Err("source_decision_expired_or_policy_changed".into());
    }
    Ok(
        json!({"action":serde_json::from_str::<Value>(&row.0).map_err(|e|e.to_string())?,
        "proposal":serde_json::from_str::<Value>(&row.1).map_err(|e|e.to_string())?,"status":row.2}),
    )
}
fn control(conn: &Connection, req: &Request) -> Result<(), String> {
    policy::current(
        conn,
        &req.goal_id,
        &req.phase_id,
        req.policy_version,
        policy::now(),
    )?;
    let valid: bool = conn.query_row("SELECT EXISTS(SELECT 1 FROM companion_goals g,companion_desire_state d WHERE g.goal_id=? AND g.version=? AND d.conversation_id='companion:b:home' AND d.control_version=?)",
        params![req.goal_id,req.goal_version,req.control_version],|r|r.get(0)).map_err(|e|e.to_string())?;
    if !valid {
        return Err("source_execution_control_changed".into());
    }
    Ok(())
}
fn git(root: &Path, args: &[&str]) -> Result<String, String> {
    let result = Command::new("git")
        .args([
            "--no-pager",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "commit.gpgsign=false",
        ])
        .arg("-C")
        .arg(root)
        .args(args)
        .env_remove("GIT_DIR")
        .env_remove("GIT_WORK_TREE")
        .output()
        .map_err(|e| e.to_string())?;
    if !result.status.success() {
        return Err(format!(
            "git_failed: {}",
            String::from_utf8_lossy(&result.stderr)
        ));
    }
    Ok(String::from_utf8_lossy(&result.stdout)
        .trim_end_matches('\n')
        .to_string())
}
fn hash(path: &Path) -> Result<String, String> {
    match fs::symlink_metadata(path) {
        Ok(m) if m.file_type().is_file() => {
            Ok(policy::digest(&fs::read(path).map_err(|e| e.to_string())?))
        }
        Ok(_) => Err("source_target_not_regular_file".into()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok("missing".into()),
        Err(e) => Err(format!("source_target_unavailable: {e}")),
    }
}
fn relative(root: &Path, action: &Value) -> Result<PathBuf, String> {
    if !policy::system_workspace(root) {
        return Err("source_workspace_required".into());
    }
    let path = action["path"].as_str().ok_or("source_path_required")?;
    let real = policy::canonical_target(root, path)?;
    if real != Path::new(path) {
        return Err("source_path_changed".into());
    }
    let rel = real
        .strip_prefix(root)
        .map_err(|_| "source_outside_workspace")?;
    let name = rel.to_string_lossy();
    if policy::protected(rel, true, true)
        || !((name.starts_with("ui/src/")
            && !name.contains(".test.")
            && !name.contains("/__tests__/"))
            || (name.starts_with("sidecar/tlb_agent/") && name.ends_with(".py")))
    {
        return Err(
            "source_surface_not_evolvable: 仅UI源码和可进化Python；监督/测试/配置不可修改".into(),
        );
    }
    Ok(rel.to_path_buf())
}
fn changed_text(action: &Value, before: &str) -> Result<String, String> {
    let args = &action["args"];
    match action["tool"].as_str() {
        Some("write_file") => args["content"]
            .as_str()
            .map(str::to_string)
            .ok_or("source_content_required".into()),
        Some("edit_file") if args["mode"].as_str().unwrap_or("str_replace") == "str_replace" => {
            let old = args["old_str"]
                .as_str()
                .filter(|s| !s.is_empty())
                .ok_or("source_old_text_required")?;
            let new = args["new_str"].as_str().ok_or("source_new_text_required")?;
            let count = before.matches(old).count();
            if count == 0 || (count != 1 && args["replace_all"] != true) {
                return Err("source_edit_ambiguous_or_stale".into());
            }
            Ok(if args["replace_all"] == true {
                before.replace(old, new)
            } else {
                before.replacen(old, new, 1)
            })
        }
        _ => Err(
            "source_variant_edit_mode_not_supported: 使用精确str_replace或write_file形成新提案"
                .into(),
        ),
    }
}

/// Fixed argv, bounded process group, isolated data root and no inherited Host/LLM tokens.
/// macOS additionally constrains reads/writes and network with an OS sandbox.
fn run_eval(
    conn: &Connection,
    req: &Request,
    cwd: &Path,
    home: &Path,
    program: &Path,
    args: &[String],
    name: &str,
) -> Result<Value, String> {
    control(conn, req)?;
    fs::create_dir_all(home).map_err(|e| e.to_string())?;
    let log = home.join(format!("{}.log", uuid::Uuid::new_v4()));
    let out = fs::File::create(&log).map_err(|e| e.to_string())?;
    let sandbox = Path::new("/usr/bin/sandbox-exec");
    if !cfg!(target_os = "macos") || !sandbox.is_file() {
        return Err(
            "source_evaluation_sandbox_unavailable: 此平台尚无已接入隔离评测器，未运行候选".into(),
        );
    }
    let writable = home.parent().ok_or("variant_home_required")?;
    let profile = home.join("evaluation.sb");
    let quoted = |p: &Path| {
        p.to_string_lossy()
            .replace('\\', "\\\\")
            .replace('"', "\\\"")
    };
    let executable = if program.is_absolute() {
        program.to_path_buf()
    } else {
        std::env::split_paths(&std::env::var_os("PATH").unwrap_or_default())
            .map(|p| p.join(program))
            .find(|p| p.is_file())
            .ok_or("source_evaluation_runtime_missing")?
    };
    let mut readable = vec![
        PathBuf::from("/System"),
        PathBuf::from("/bin"),
        PathBuf::from("/sbin"),
        PathBuf::from("/private/var/db/dyld"),
        PathBuf::from("/usr"),
        PathBuf::from("/Library"),
        PathBuf::from("/opt"),
        PathBuf::from("/dev"),
        writable.to_path_buf(),
    ];
    if let Some(venv) = executable.parent().and_then(Path::parent) {
        readable.push(venv.to_path_buf());
        readable.push(venv.canonicalize().map_err(|e| e.to_string())?);
    }
    if let Some(module) = args.first().filter(|s| s.contains("/node_modules/")) {
        if let Some(modules) = Path::new(module)
            .ancestors()
            .find(|p| p.file_name().is_some_and(|s| s == "node_modules"))
        {
            readable.push(modules.canonicalize().map_err(|e| e.to_string())?);
            if let Some(parent) = modules.parent().and_then(Path::parent) {
                let shared = parent.join("node_modules");
                if shared.is_dir() {
                    readable.push(shared.canonicalize().map_err(|e| e.to_string())?);
                }
            }
        }
    }
    let reads = readable
        .iter()
        .map(|p| format!("(subpath \"{}\")", quoted(p)))
        .collect::<Vec<_>>()
        .join(" ");
    let policy_text=format!("(version 1) (deny default) (allow process* signal sysctl-read file-read-metadata file-map-executable) (allow file-read* {reads} (literal \"/\")) (deny network*) (allow file-write* (subpath \"{}\") (literal \"/dev/null\"))",quoted(home));
    let escaped = cwd
        .to_string_lossy()
        .chars()
        .flat_map(|c| {
            if ".^$|()[]{}*+?\\".contains(c) {
                vec!['\\', c]
            } else {
                vec![c]
            }
        })
        .collect::<String>();
    let config_temporary = format!(
        "(allow file-write* (regex #\"^{}/(vite|vitest).config.ts.timestamp-[a-z0-9-]+.mjs$\"))",
        escaped
    );
    let policy_text = format!("{policy_text} {config_temporary}");
    fs::write(&profile, policy_text).map_err(|e| e.to_string())?;
    let temporary = home.join("tmp");
    fs::create_dir_all(&temporary).map_err(|e| e.to_string())?;
    let mut cmd = Command::new(sandbox);
    cmd.arg("-f")
        .arg(&profile)
        .arg(&executable)
        .args(args)
        .current_dir(cwd)
        .env_clear()
        .env("PATH", std::env::var_os("PATH").unwrap_or_default())
        .env("HOME", home)
        .env("TRILOBITE_DATA_DIR", home)
        .env("TLB_APP_DATA_DIR", home)
        .env("PYTHONPATH", cwd.join("sidecar"))
        .env("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .env("TMPDIR", &temporary)
        .env("CI", "1")
        .stdin(Stdio::null())
        .stdout(out.try_clone().map_err(|e| e.to_string())?)
        .stderr(out);
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
    }
    #[cfg(not(unix))]
    {
        return Err("source_variant_evaluation_platform_unavailable".into());
    }
    let mut child = cmd.spawn().map_err(|e| e.to_string())?;
    let started = Instant::now();
    let result = loop {
        let control_error = control(conn, req).err();
        if control_error.is_some()
            || started.elapsed() > Duration::from_secs(300)
            || fs::metadata(&log).is_ok_and(|m| m.len() > 2 * 1024 * 1024)
        {
            #[cfg(unix)]
            unsafe {
                libc::kill(-(child.id() as i32), libc::SIGKILL);
            }
            let _ = child.kill();
            let _ = child.wait();
            break Err(control_error.unwrap_or_else(|| {
                if fs::metadata(&log).is_ok_and(|m| m.len() > 2 * 1024 * 1024) {
                    "source_evaluation_output_limit".into()
                } else {
                    "source_evaluation_timeout".into()
                }
            }));
        }
        if let Some(status) = child.try_wait().map_err(|e| e.to_string())? {
            // Also reap a test's detached descendants in this owned process group.
            #[cfg(unix)]
            unsafe {
                libc::kill(-(child.id() as i32), libc::SIGKILL);
            }
            break Ok(status);
        }
        std::thread::sleep(Duration::from_millis(100));
    };
    use std::io::Read;
    let mut output = String::new();
    fs::File::open(&log)
        .map_err(|e| e.to_string())?
        .take(65536)
        .read_to_string(&mut output)
        .map_err(|e| e.to_string())?;
    let status = result?;
    Ok(
        json!({"name":name,"argv":args,"ok":status.success(),"exit_code":status.code(),"output":output,"log":log,"elapsed_ms":started.elapsed().as_millis()}),
    )
}
fn evaluations(
    conn: &Connection,
    req: &Request,
    root: &Path,
    work: &Path,
    home: &Path,
    rel: &Path,
    brief: &Value,
) -> Result<Vec<Value>, String> {
    let python = if cfg!(windows) {
        root.join("sidecar/.venv/Scripts/python.exe")
    } else {
        root.join("sidecar/.venv/bin/python")
    };
    let targets = brief["targeted_tests"]
        .as_array()
        .filter(|xs| !xs.is_empty())
        .ok_or("source_targeted_tests_required: 方案必须指明现有专项测试文件")?;
    let py = rel.starts_with("sidecar");
    let mut selected = Vec::new();
    for target in targets {
        let p = target.as_str().ok_or("invalid_source_test")?;
        let relative = Path::new(p);
        if relative.is_absolute()
            || relative
                .components()
                .any(|c| !matches!(c, std::path::Component::Normal(_)))
            || !(if py {
                p.starts_with("sidecar/tests/test_") && p.ends_with(".py")
            } else {
                p.starts_with("ui/src/") && p.contains(".test.")
            })
            || !work.join(p).is_file()
            || work.join(p).is_symlink()
        {
            return Err("source_test_not_in_frozen_parent".into());
        }
        selected.push(p.to_string());
    }
    let mut results = Vec::new();
    if py {
        let mut args = vec![
            "-m".into(),
            "pytest".into(),
            "-q".into(),
            "-o".into(),
            format!("cache_dir={}", home.join("pytest-cache").display()),
            "-p".into(),
            "asyncio".into(),
            "sidecar/tests/test_chat_admission.py".into(),
            "sidecar/tests/test_run_cancellation.py".into(),
        ];
        args.extend(selected);
        results.push(run_eval(
            conn,
            req,
            work,
            home,
            &python,
            &args,
            "fixed_and_targeted_python",
        )?);
    } else {
        // Dependencies are reused; source/config/test files remain frozen in the worktree.
        let modules = root.join("ui/node_modules");
        let link = work.join("ui/node_modules");
        #[cfg(unix)]
        if !link.exists() {
            std::os::unix::fs::symlink(&modules, &link).map_err(|e| e.to_string())?;
        }
        fs::create_dir_all(home).map_err(|e| e.to_string())?;
        #[cfg(unix)]
        if !home.join("node_modules").exists() {
            std::os::unix::fs::symlink(&modules, home.join("node_modules"))
                .map_err(|e| e.to_string())?;
        }
        let test_config = home.join("vitest-host.config.mjs");
        let configuration=format!("import original from {};\nexport default {{...original, cacheDir: {}, server: {{...original.server,host:'127.0.0.1'}}}};\n",json!(work.join("ui/vitest.config.ts")),json!(home.join("vite-cache")));
        fs::write(&test_config, configuration).map_err(|e| e.to_string())?;
        let node = PathBuf::from("node");
        results.push(run_eval(
            conn,
            req,
            &work.join("ui"),
            home,
            &node,
            &[
                modules.join("typescript/bin/tsc").to_string_lossy().into(),
                "--noEmit".into(),
            ],
            "fixed_typescript",
        )?);
        if results.iter().any(|r| r["ok"] != true) {
            return Ok(results);
        }
        let mut args = vec![
            modules.join("vitest/vitest.mjs").to_string_lossy().into(),
            "run".into(),
            "--no-cache".into(),
            "--config".into(),
            test_config.to_string_lossy().into(),
            "src/components/companion/CompanionPresentation.test.tsx".into(),
            "src/components/companion/CompanionGoalPanel.test.tsx".into(),
        ];
        args.extend(
            selected
                .iter()
                .map(|s| s.trim_start_matches("ui/").to_string()),
        );
        results.push(run_eval(
            conn,
            req,
            &work.join("ui"),
            home,
            &node,
            &args,
            "fixed_and_targeted_ui",
        )?);
        if results.iter().any(|r| r["ok"] != true) {
            return Ok(results);
        }
        results.push(run_eval(
            conn,
            req,
            &work.join("ui"),
            home,
            &node,
            &[
                modules.join("vite/bin/vite.js").to_string_lossy().into(),
                "build".into(),
                "--outDir".into(),
                home.join("dist").to_string_lossy().into(),
                "--emptyOutDir".into(),
            ],
            "fixed_ui_build",
        )?);
    }
    Ok(results)
}

fn prepare(conn: &Connection, req: &Request, root: &Path, data: &Path) -> Result<Value, String> {
    let plan = decision(conn, req)?;
    if plan["status"] != "plan_accepted" || plan["action"]["supported"] != false {
        return Err("source_plan_agreement_required".into());
    }
    let mut attempt = 1;
    let mut supersede = None;
    let previous = match load(conn, &req.decision_id) {
        Ok(prior) => Some(prior),
        Err(error) if error == "source_variant_not_found" => None,
        Err(error) => return Err(error),
    };
    if let Some(prior) = previous {
        if req.operation != "retry" {
            return Ok(prior);
        }
        let new_parent = prior["status"] == "validated"
            && prior["parent"].as_str() != Some(git(root, &["rev-parse", "HEAD"])?.as_str());
        if new_parent {
            supersede = Some(prior.clone());
        } else if !matches!(prior["status"].as_str(), Some("failed" | "interrupted"))
            || !prior["application_decision_id"].is_null()
        {
            return Err("source_variant_not_retryable".into());
        }
        attempt = prior["attempt"].as_i64().unwrap_or(1) + 1;
        if attempt > 3 {
            return Err(
                "source_variant_retry_budget_exhausted: 请依据失败证据修订方案，不能重复尝试"
                    .into(),
            );
        }
    }
    let action = &plan["action"];
    let rel = relative(root, action)?;
    if action["base_hash"] == "missing" && action["tool"] != "write_file" {
        return Err("source_new_file_requires_write_file".into());
    }
    if action["root"].as_str() != root.to_str()
        || action["base_hash"].as_str() != Some(hash(&root.join(&rel))?.as_str())
    {
        return Err("source_base_changed".into());
    }
    let relstr = rel.to_str().ok_or("invalid_source_path")?;
    if !git(root, &["status", "--porcelain", "--", relstr])?.is_empty() {
        return Err("source_target_has_uncommitted_changes".into());
    }
    let parent = git(root, &["rev-parse", "HEAD"])?;
    if action["base_hash"] == "missing"
        && !git(
            root,
            &[
                "ls-tree",
                "--full-tree",
                "--name-only",
                &parent,
                "--",
                relstr,
            ],
        )?
        .is_empty()
    {
        return Err("source_parent_contains_target".into());
    }
    let id = crate::generation::next_generation_id();
    let dir = data.join("companion-variants").join(&id);
    let work = dir.join("worktree");
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let manifest = json!({"generation_id":id,"attempt":attempt,"parent":parent,"plan_id":req.decision_id,"goal_id":req.goal_id,
        "phase_id":req.phase_id,"policy_version":req.policy_version,"goal_version":req.goal_version,"control_version":req.control_version,
        "hypothesis":plan["proposal"]["benefit"],"change_set":[relstr],"root":root,"worktree":work,
        "action":action,"proposal":plan["proposal"],"rollback_to":parent,"evaluations":[],"activation":"not_requested"});
    let tx = rusqlite::Transaction::new_unchecked(conn, rusqlite::TransactionBehavior::Immediate)
        .map_err(|e| e.to_string())?;
    let active:bool=tx.query_row("SELECT EXISTS(SELECT 1 FROM companion_source_variants WHERE status IN ('preparing','evaluating'))",[],|r|r.get(0)).map_err(|e|e.to_string())?;
    if active {
        return Err("source_evaluation_busy: 已有候选在评测，记录后下一轮继续".into());
    }
    if let Some(prior) = supersede {
        let changed = tx.execute("UPDATE companion_source_variants SET status='superseded',updated_at=? WHERE generation_id=? AND status='validated'",
            params![policy::now(),prior["generation_id"].as_str()]).map_err(|e|e.to_string())?;
        if changed != 1 {
            return Err("source_variant_control_changed".into());
        }
        tx.execute("UPDATE companion_goal_decisions SET status='stale',version=version+1,note='父提交已更新，旧候选需重新评测和审阅',updated_at=? WHERE decision_id=? AND status IN ('pending','approved')",
            params![policy::now(),prior["application_decision_id"].as_str()]).map_err(|e|e.to_string())?;
        event(
            &tx,
            &req.decision_id,
            "source_parent_rebased",
            json!({"previous_generation":prior["generation_id"],"parent":parent}),
        )?;
    }
    tx.execute(
        "INSERT INTO companion_source_variants (generation_id,plan_id,attempt,decision_id,manifest_json,status,created_at,updated_at) VALUES (?,?,?,NULL,?,'preparing',?,?)",
        params![
            id,
            req.decision_id,
            attempt,
            manifest.to_string(),
            policy::now(),
            policy::now()
        ],
    )
    .map_err(|e| format!("source_variant_storage_error: {e}"))?;
    event(
        &tx,
        &req.decision_id,
        "source_candidate_started",
        json!({"generation_id":id,"attempt":attempt}),
    )?;
    tx.commit().map_err(|e| e.to_string())?;
    load(conn, &req.decision_id)
}

fn finish_prepare(
    conn: &Connection,
    req: &Request,
    root: &Path,
    data: &Path,
    mut manifest: Value,
) -> Result<Value, String> {
    let plan = decision(conn, req)?;
    let action = &plan["action"];
    let rel = relative(root, action)?;
    let relstr = rel.to_str().ok_or("invalid_source_path")?;
    let id = manifest["generation_id"]
        .as_str()
        .ok_or("generation_required")?
        .to_string();
    let parent = manifest["parent"]
        .as_str()
        .ok_or("parent_required")?
        .to_string();
    let dir = data.join("companion-variants").join(&id);
    let work = dir.join("worktree");
    let result = (|| -> Result<(), String> {
        control(conn, req)?;
        git(
            root,
            &[
                "worktree",
                "add",
                "--detach",
                work.to_str().ok_or("invalid_worktree")?,
                &parent,
            ],
        )?;
        let new_file = action["base_hash"] == "missing";
        let before = if new_file {
            String::new()
        } else {
            fs::read_to_string(work.join(&rel)).map_err(|e| e.to_string())?
        };
        if hash(&work.join(&rel))? != action["base_hash"].as_str().unwrap_or("") {
            return Err("source_parent_base_mismatch".into());
        }
        let after = changed_text(action, &before)?;
        if (!new_file && before == after) || after.len() > 2 * 1024 * 1024 {
            return Err("source_empty_or_oversize_change".into());
        }
        manifest["before"] = if new_file { Value::Null } else { json!(before) };
        manifest["after"] = json!(after);
        manifest["candidate_hash"] = json!(policy::digest(after.as_bytes()));
        save(conn, &manifest, "evaluating")?;
        let baseline = evaluations(
            conn,
            req,
            root,
            &work,
            &dir.join("baseline-data"),
            &rel,
            &plan["proposal"],
        )?;
        let base_ok = baseline.iter().all(|e| e["ok"] == true);
        manifest["evaluations"] = json!({"baseline":baseline});
        save(conn, &manifest, "evaluating")?;
        if !base_ok {
            return Err("source_fixed_parent_baseline_failed".into());
        }
        control(conn, req)?;
        if let Some(parent) = work.join(&rel).parent() {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
        fs::write(work.join(&rel), after).map_err(|e| e.to_string())?;
        if new_file {
            // Mark the new file in the isolated index so normal diff and
            // outside-plan checks include it; the live index is untouched.
            git(&work, &["add", "--intent-to-add", "--", relstr])?;
        }
        let candidate = evaluations(
            conn,
            req,
            root,
            &work,
            &dir.join("candidate-data"),
            &rel,
            &plan["proposal"],
        )?;
        let passed = candidate.iter().all(|e| e["ok"] == true);
        manifest["evaluations"]["candidate"] = json!(candidate);
        save(conn, &manifest, "evaluating")?;
        if !passed {
            return Err("source_candidate_evaluation_failed".into());
        }
        let diff = git(&work, &["diff", "--no-ext-diff", "--name-only"])?;
        if diff != relstr
            || hash(&work.join(&rel))? != manifest["candidate_hash"].as_str().unwrap_or("")
        {
            return Err("source_candidate_changed_outside_plan".into());
        }
        manifest["diff"] = json!(git(&work, &["diff", "--no-ext-diff", "--", relstr])?);
        // The candidate is never authority. Recheck every live control after evaluation.
        control(conn, req)?;
        let current_plan = decision(conn, req)?;
        if current_plan["status"] != "plan_accepted"
            || current_plan["proposal"] != manifest["proposal"]
            || git(root, &["rev-parse", "HEAD"])? != parent
            || hash(&root.join(&rel))? != action["base_hash"].as_str().unwrap_or("")
        {
            return Err("source_plan_or_parent_changed".into());
        }
        let application = uuid::Uuid::new_v4().to_string();
        manifest["application_decision_id"] = json!(application);
        let mut approved_action = action.clone();
        approved_action["tool"] = json!("apply_source_variant");
        approved_action["args"] = json!({"generation_id":id});
        approved_action["class"] = json!("source_variant");
        approved_action["supported"] = json!(true);
        let explanation="固定及专项评测通过。仅应用这一文件的已验证源码及必要回退，不主动发布、启用或重启；开发环境监视器可能自动加载源码，生效需核对。";
        let tx =
            rusqlite::Transaction::new_unchecked(conn, rusqlite::TransactionBehavior::Immediate)
                .map_err(|e| e.to_string())?;
        control(&tx, req)?;
        let inserted=tx.execute("INSERT INTO companion_goal_decisions(decision_id,fingerprint,goal_id,phase_id,node_id,task_id,run_id,policy_version,status,reason,action_json,evidence_json,benefit,verification,rollback,expires_at,created_at,updated_at,goal_statement,proposal_json)
            SELECT ?,?,goal_id,phase_id,node_id,NULL,run_id,policy_version,'pending',?,?,evidence_json,benefit,verification,?, ?,?,?,goal_statement,proposal_json FROM companion_goal_decisions WHERE decision_id=? AND status='plan_accepted'",
            params![application,format!("source-application:{id}"),explanation,approved_action.to_string(),
                if new_file { "仅在文件仍匹配候选哈希时，删除本候选新增的文件；保留其他文件及父目录".to_string() }
                else { format!("恢复父代{parent}的同一文件；仅在文件仍匹配候选哈希时回退") },
                policy::now()+86400.0,policy::now(),policy::now(),req.decision_id]).map_err(|e|e.to_string())?;
        if inserted != 1 {
            return Err("source_plan_no_longer_agreed".into());
        }
        tx.execute(
            "UPDATE companion_source_variants SET decision_id=? WHERE generation_id=?",
            params![application, id],
        )
        .map_err(|e| e.to_string())?;
        tx.execute("UPDATE companion_goals SET stage='awaiting_decision',reason=?,next_wake_at=NULL WHERE goal_id=? AND phase_id=?",params![explanation,req.goal_id,req.phase_id]).map_err(|e|e.to_string())?;
        save(&tx, &manifest, "validated")?;
        event(
            &tx,
            &application,
            "proposed",
            json!({"generation_id":id,"kind":"source_application"}),
        )?;
        event(
            &tx,
            &req.decision_id,
            "source_candidate_validated",
            json!({"generation_id":id,"application_decision_id":application}),
        )?;
        tx.commit().map_err(|e| e.to_string())?;
        Ok(())
    })();
    if let Err(error) = result {
        manifest["error"] = json!(error);
        save(conn, &manifest, "failed")?;
        event(
            conn,
            &req.decision_id,
            "source_candidate_failed",
            json!({"generation_id":id,"error":manifest["error"]}),
        )?;
    }
    load(conn, &req.decision_id)
}

fn apply(
    conn: &mut Connection,
    req: &Request,
    root: &Path,
    rollback: bool,
) -> Result<Value, String> {
    let tx = conn
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|e| e.to_string())?;
    control(&tx, req)?;
    let human = decision(&tx, req)?;
    let mut manifest = load(&tx, &req.decision_id)?;
    let wanted = if rollback { "applied" } else { "validated" };
    let done = if rollback { "rolled_back" } else { "applied" };
    if manifest["status"] == done {
        return Ok(manifest);
    }
    if manifest["status"] != wanted
        || human["action"]["tool"] != "apply_source_variant"
        || human["action"]["args"]["generation_id"] != manifest["generation_id"]
        || human["status"] != if rollback { "completed" } else { "approved" }
    {
        return Err("source_application_approval_required".into());
    }
    if manifest["goal_id"] != req.goal_id
        || manifest["phase_id"] != req.phase_id
        || manifest["root"].as_str() != root.to_str()
    {
        return Err("source_variant_scope_mismatch".into());
    }
    if !rollback
        && !git(
            root,
            &[
                "status",
                "--porcelain",
                "--untracked-files=normal",
                "--",
                "ui/src",
                "sidecar/tlb_agent",
            ],
        )?
        .is_empty()
    {
        return Err("source_workspace_has_uncommitted_changes: 当前UI/Python源码与评测父版本不一致，请先核对保存后再准备；不能覆盖用户工作".into());
    }
    if !rollback {
        let parent_status: String = tx
            .query_row(
                "SELECT status FROM companion_goal_decisions WHERE decision_id=?",
                [manifest["plan_id"].as_str()],
                |r| r.get(0),
            )
            .map_err(|e| e.to_string())?;
        if parent_status != "plan_accepted" {
            return Err("source_plan_no_longer_agreed".into());
        }
    }
    let rel = relative(root, &manifest["action"])?;
    if !rollback && git(root, &["rev-parse", "HEAD"])? != manifest["parent"].as_str().unwrap_or("")
    {
        return Err("source_parent_changed: 若目标文件仍匹配原版，对原方案调用retry重新评测；不得回退仓库来迁就旧候选".into());
    }
    let expected = if rollback {
        &manifest["candidate_hash"]
    } else {
        &manifest["action"]["base_hash"]
    };
    if hash(&root.join(&rel))? != expected.as_str().unwrap_or("") {
        return Err("source_live_file_changed: 请核对，不能覆盖后来改动".into());
    }
    let new_file = manifest["action"]["base_hash"] == "missing";
    let content = if rollback && new_file {
        None
    } else {
        Some(
            manifest[if rollback { "before" } else { "after" }]
                .as_str()
                .ok_or("source_candidate_content_missing")?
                .to_string(),
        )
    };
    // Durable intent before touching a live file, so a lost receipt is reconciled, not replayed.
    save(
        &tx,
        &manifest,
        if rollback { "rolling_back" } else { "applying" },
    )?;
    tx.execute(
        "UPDATE companion_goal_decisions SET status='executing' WHERE decision_id=?",
        [&req.decision_id],
    )
    .map_err(|e| e.to_string())?;
    tx.commit().map_err(|e| e.to_string())?;
    // The serialized broker write lease prevents another managed writer during the atomic write.
    let tx = conn
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|e| e.to_string())?;
    control(&tx, req)?;
    let latest = decision(&tx, req)?;
    if latest["status"] != "executing" || hash(&root.join(&rel))? != expected.as_str().unwrap_or("")
    {
        return Err("source_application_changed".into());
    }
    let project = human["action"]["project_id"]
        .as_str()
        .ok_or("source_project_missing")?;
    let leased: bool = tx
        .query_row(
            "SELECT EXISTS(SELECT 1 FROM companion_goal_write_leases WHERE project_id=?)",
            [project],
            |r| r.get(0),
        )
        .map_err(|e| e.to_string())?;
    if leased {
        return Err("source_project_busy".into());
    }
    // The original and candidate remain in the immutable Host manifest, outside source root.
    if rollback && new_file {
        // Remove only the exact candidate we created, after the live hash and
        // canonical path checks above; leave parent directories and other files.
        fs::remove_file(root.join(&rel)).map_err(|e| e.to_string())?;
    } else if new_file {
        use std::io::Write;
        let target = root.join(&rel);
        if let Some(parent) = target.parent() {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
        let mut file = fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&target)
            .map_err(|e| format!("source_create_failed: {e}"))?;
        file.write_all(content.as_ref().unwrap().as_bytes())
            .map_err(|e| e.to_string())?;
        file.sync_all().map_err(|e| e.to_string())?;
    } else {
        trilobite_capability::write_text_create(
            root,
            &rel.to_string_lossy(),
            content.as_ref().unwrap(),
        )
        .map_err(|e| e.to_string())?;
    }
    manifest["activation"] = json!("not_requested");
    save(&tx, &manifest, done)?;
    event(
        &tx,
        &req.decision_id,
        if rollback {
            "source_rolled_back"
        } else {
            "source_applied"
        },
        json!({"generation_id":manifest["generation_id"],"activation":"not_requested"}),
    )?;
    tx.execute("UPDATE companion_goal_decisions SET status='completed',note=?,updated_at=? WHERE decision_id=?",params![if rollback {"已回退源码；未重启"} else {"已应用验证源码；未启用或重启"},policy::now(),req.decision_id]).map_err(|e|e.to_string())?;
    tx.execute("UPDATE companion_goal_decisions SET status='completed' WHERE decision_id=? AND status='plan_accepted'",[manifest["plan_id"].as_str()]).map_err(|e|e.to_string())?;
    tx.commit().map_err(|e| e.to_string())?;
    load(conn, &req.decision_id)
}

pub fn recover(state: &AppState) -> Result<(), String> {
    if !state.app_data_dir.join("trilobite-chat/runs.db").is_file() {
        return Ok(());
    }
    let conn = policy::connect(state)?;
    schema(&conn)?;
    recover_db(&conn)
}

fn recover_db(conn: &Connection) -> Result<(), String> {
    let mut stmt=conn.prepare("SELECT generation_id FROM companion_source_variants WHERE status IN ('preparing','evaluating','applying','rolling_back')").map_err(|e|e.to_string())?;
    let ids = stmt
        .query_map([], |r| r.get::<_, String>(0))
        .map_err(|e| e.to_string())?
        .collect::<Result<Vec<_>, _>>()
        .map_err(|e| e.to_string())?;
    for id in ids {
        let mut m = load(&conn, &id)?;
        let path = Path::new(m["action"]["path"].as_str().ok_or("source_path_required")?);
        let actual = hash(path).unwrap_or_default();
        let status = if m["status"] == "applying" && m["candidate_hash"] == actual {
            "applied"
        } else if m["status"] == "rolling_back" && m["action"]["base_hash"] == actual {
            "rolled_back"
        } else {
            "interrupted"
        };
        m["recovery_note"] = json!("Host重启后按真实文件哈希核对；不自动重放修改或评测");
        save(&conn, &m, status)?;
        event(
            conn,
            m["application_decision_id"].as_str().unwrap_or(id.as_str()),
            "source_reconciled",
            json!({"generation_id":m["generation_id"],"status":status}),
        )?;
        conn.execute("UPDATE companion_goal_decisions SET status=?,note='Host重启后已核对源码，未自动重放' WHERE decision_id=? AND status='executing'",
            params![if status=="applied"||status=="rolled_back" {"completed"} else {"failed"},m["application_decision_id"].as_str()]).map_err(|e|e.to_string())?;
    }
    Ok(())
}

fn public_progress(mut manifest: Value) -> Value {
    if let Some(object) = manifest.as_object_mut() {
        object.remove("before");
        object.remove("after");
    }
    for kind in ["baseline", "candidate"] {
        if let Some(results) = manifest["evaluations"][kind].as_array_mut() {
            for result in results {
                if let Some(output) = result["output"].as_str() {
                    let bounded = output.chars().take(4000).collect::<String>();
                    result["output"] = json!(bounded);
                }
            }
        }
    }
    manifest
}

pub async fn handle(
    State(host): State<HostState>,
    Json(req): Json<Request>,
) -> Result<Json<Value>, (StatusCode, String)> {
    let app = host.app.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let state=app.state::<AppState>();
        let mut conn=policy::connect(&state)?; schema(&conn)?; control(&conn,&req)?;
        let d=decision(&conn,&req)?;
        let root=state.resolve_workspace_root(d["action"]["project_id"].as_str())?.canonicalize().map_err(|e|e.to_string())?;
        match req.operation.as_str() {
            "read"=>load(&conn,&req.decision_id),
            "prepare"|"retry"=>{
                let result=prepare(&conn,&req,&root,&state.app_data_dir)?;
                let claimed=conn.execute("UPDATE companion_source_variants SET status='evaluating' WHERE generation_id=? AND status='preparing'",[result["generation_id"].as_str()]).map_err(|e|e.to_string())?;
                if claimed==1 {
                    let data=state.app_data_dir.clone();
                    let background=req.clone();
                    std::thread::spawn(move || {
                        let result=(|| -> Result<(),String> {
                            let db=Connection::open(data.join("trilobite-chat/runs.db")).map_err(|e|e.to_string())?;
                            db.busy_timeout(Duration::from_secs(10)).map_err(|e|e.to_string())?;
                            let initial=load(&db,&background.decision_id)?;
                            if let Err(error)=finish_prepare(&db,&background,&root,&data,initial.clone()) {
                                let mut failed=initial; failed["error"]=json!(error); save(&db,&failed,"failed")?;
                            }
                            Ok(())
                        })();
                        if let Err(error)=result { tracing::error!("source candidate worker failed: {}",error); }
                    });
                }
                Ok(result)
            },
            "apply"|"rollback"=>{
                let result=apply(&mut conn,&req,&root,req.operation=="rollback");
                if let Err(error)=&result {
                    if let Ok(mut m)=load(&conn,&req.decision_id) {
                        if matches!(m["status"].as_str(),Some("applying"|"rolling_back")) {
                            m["error"]=json!(error);
                            let actual=hash(Path::new(m["action"]["path"].as_str().ok_or("source_path_required")?))?;
                            let settled=if m["status"]=="applying" && m["candidate_hash"]==actual {"applied"}
                                else if m["status"]=="rolling_back" && m["action"]["base_hash"]==actual {"rolled_back"} else {"interrupted"};
                            save(&conn,&m,settled)?;
                            conn.execute("UPDATE companion_goal_decisions SET status=?,note=? WHERE decision_id=? AND status='executing'",params![if settled=="interrupted" {"failed"} else {"completed"},format!("已按真实文件核对：{error}"),req.decision_id]).map_err(|e|e.to_string())?;
                        }
                    }
                }
                result
            },
            _=>Err("source_variant_operation_not_supported: 不能发布、启用或重启".into())
        }
    }).await.map_err(|e|(StatusCode::CONFLICT,e.to_string()))?.map(public_progress).map(Json).map_err(|e|(StatusCode::CONFLICT,e))
}

#[cfg(test)]
mod tests {
    use super::*;
    struct Fixture {
        dir: PathBuf,
        root: PathBuf,
        data: PathBuf,
        conn: Connection,
        req: Request,
    }
    impl Fixture {
        fn new() -> Self {
            let dir =
                std::env::temp_dir().join(format!("companion-source-{}", uuid::Uuid::new_v4()));
            let root = dir.join("source");
            let data = dir.join("data");
            for path in [
                root.join("sidecar/tlb_agent/tools"),
                root.join("sidecar/tests"),
                root.join("src-tauri"),
                data.join("trilobite-chat"),
            ] {
                fs::create_dir_all(path).unwrap();
            }
            let root = root.canonicalize().unwrap();
            let data = data.canonicalize().unwrap();
            fs::write(
                root.join("sidecar/tlb_agent/tools/sample.py"),
                "VALUE = 1\n",
            )
            .unwrap();
            fs::write(
                root.join("sidecar/tests/test_chat_admission.py"),
                "def test_fixed_chat():\n    assert True\n",
            )
            .unwrap();
            fs::write(
                root.join("sidecar/tests/test_run_cancellation.py"),
                "def test_fixed_cancel():\n    assert True\n",
            )
            .unwrap();
            fs::write(root.join("sidecar/tests/test_sample.py"),"from tlb_agent.tools.sample import VALUE\ndef test_sample():\n    assert isinstance(VALUE, int) and VALUE > 0\n").unwrap();
            git(&root, &["init"]).unwrap();
            git(&root, &["config", "user.email", "fixture@example.invalid"]).unwrap();
            git(&root, &["config", "user.name", "fixture"]).unwrap();
            git(&root, &["add", "."]).unwrap();
            git(&root, &["commit", "-m", "parent"]).unwrap();
            #[cfg(unix)]
            {
                let repo = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
                std::os::unix::fs::symlink(repo.join("sidecar/.venv"), root.join("sidecar/.venv"))
                    .unwrap();
            }
            let conn = Connection::open(data.join("trilobite-chat/runs.db")).unwrap();
            conn.execute_batch("CREATE TABLE companion_goals(goal_id TEXT PRIMARY KEY,phase_id TEXT,status TEXT,version INTEGER,stage TEXT,reason TEXT,next_wake_at REAL);
                CREATE TABLE companion_goal_phases(phase_id TEXT,status TEXT);
                CREATE TABLE companion_desire_state(conversation_id TEXT,enabled INTEGER,control_version INTEGER);
                CREATE TABLE companion_goal_policies(goal_id TEXT,version INTEGER,policy_json TEXT);
                CREATE TABLE companion_goal_write_leases(project_id TEXT,action_id TEXT);
                CREATE TABLE companion_goal_decisions(decision_id TEXT PRIMARY KEY,fingerprint TEXT UNIQUE,goal_id TEXT,phase_id TEXT,node_id TEXT,task_id TEXT,run_id TEXT,policy_version INTEGER,status TEXT,reason TEXT,action_json TEXT,evidence_json TEXT,benefit TEXT,verification TEXT,rollback TEXT,expires_at REAL,created_at REAL,updated_at REAL,goal_statement TEXT,proposal_json TEXT,note TEXT NOT NULL DEFAULT '',version INTEGER NOT NULL DEFAULT 1);
                INSERT INTO companion_goals VALUES ('g','p','active',1,'execute','',NULL);
                INSERT INTO companion_goal_phases VALUES ('p','active');
                INSERT INTO companion_desire_state VALUES ('companion:b:home',1,1);").unwrap();
            schema(&conn).unwrap();
            let action = json!({"tool":"edit_file","args":{"path":"sidecar/tlb_agent/tools/sample.py","old_str":"VALUE = 1","new_str":"VALUE = 2"},"path":root.join("sidecar/tlb_agent/tools/sample.py"),"root":root,"base_hash":policy::digest(b"VALUE = 1\n"),"supported":false,"project_id":"self","class":"runtime_change"});
            let proposal = json!({"title":"Improve sample","problem":"sample output needs refinement","evidence":["tool:1"],"change":"VALUE 1 to 2","benefit":"clearer output","verification":"existing tests","rollback":"parent version","targeted_tests":["sidecar/tests/test_sample.py"]});
            conn.execute("INSERT INTO companion_goal_decisions(decision_id,fingerprint,goal_id,phase_id,node_id,task_id,run_id,policy_version,status,reason,action_json,evidence_json,benefit,verification,rollback,expires_at,created_at,updated_at,goal_statement,proposal_json) VALUES ('plan','fp','g','p',NULL,NULL,'b',1,'plan_accepted','review',?,'[]','benefit','verification','rollback',?,0,0,'goal',?)",params![action.to_string(),policy::now()+86400.0,proposal.to_string()]).unwrap();
            let req = Request {
                operation: "prepare".into(),
                decision_id: "plan".into(),
                goal_id: "g".into(),
                phase_id: "p".into(),
                policy_version: 1,
                goal_version: 1,
                control_version: 1,
            };
            Self {
                dir,
                root,
                data,
                conn,
                req,
            }
        }
        fn validated(&self) -> Value {
            let initial = prepare(&self.conn, &self.req, &self.root, &self.data).unwrap();
            finish_prepare(&self.conn, &self.req, &self.root, &self.data, initial).unwrap()
        }
        fn approve(&mut self, m: &Value) {
            self.req.decision_id = m["application_decision_id"].as_str().unwrap().into();
            self.conn
                .execute(
                    "UPDATE companion_goal_decisions SET status='approved' WHERE decision_id=?",
                    [&self.req.decision_id],
                )
                .unwrap();
        }
    }
    impl Drop for Fixture {
        fn drop(&mut self) {
            if let Ok(m) = load(&self.conn, "plan") {
                if let Some(work) = m["worktree"].as_str() {
                    let _ = git(&self.root, &["worktree", "remove", "--force", work]);
                }
            }
            let _ = fs::remove_dir_all(&self.dir);
        }
    }
    #[test]
    fn legacy_seven_column_schema_migrates_records_and_permits_retries() {
        let mut f = Fixture::new();
        f.conn
            .execute_batch(
                "DROP TABLE companion_source_variants;
            CREATE TABLE companion_source_variants (
              generation_id TEXT PRIMARY KEY, plan_id TEXT UNIQUE NOT NULL,
              decision_id TEXT, manifest_json TEXT NOT NULL, status TEXT NOT NULL,
              created_at REAL NOT NULL, updated_at REAL NOT NULL);",
            )
            .unwrap();
        let old = json!({"generation_id":"old", "plan_id":"plan", "evidence":"preserved"});
        f.conn
            .execute(
                "INSERT INTO companion_source_variants VALUES ('old','plan',NULL,?,'failed',1,1)",
                [old.to_string()],
            )
            .unwrap();
        schema(&f.conn).unwrap();
        schema(&f.conn).unwrap();
        assert_eq!(load(&f.conn, "plan").unwrap()["evidence"], "preserved");
        f.req.operation = "retry".into();
        let next = prepare(&f.conn, &f.req, &f.root, &f.data).unwrap();
        assert_eq!(next["attempt"], 2);
        assert_eq!(
            f.conn
                .query_row("SELECT count(*) FROM companion_source_variants", [], |r| {
                    r.get::<_, i64>(0)
                })
                .unwrap(),
            2
        );
    }
    #[test]
    fn source_database_errors_are_not_disguised_as_already_claimed() {
        let f = Fixture::new();
        f.conn
            .execute_batch("DROP TABLE companion_source_variants;")
            .unwrap();
        assert!(load(&f.conn, "plan").unwrap_err().contains("storage_error"));
        assert!(prepare(&f.conn, &f.req, &f.root, &f.data)
            .unwrap_err()
            .contains("storage_error"));
    }
    #[cfg(target_os = "macos")]
    #[test]
    fn source_new_file_is_evaluated_then_created_and_rollback_removes_only_it() {
        let mut f = Fixture::new();
        let path = f.root.join("sidecar/tlb_agent/new_package/client.py");
        let mut action = decision(&f.conn, &f.req).unwrap()["action"].clone();
        action["tool"] = json!("write_file");
        action["path"] = json!(path);
        action["base_hash"] = json!("missing");
        action["args"] = json!({"path":path,"content":"VALUE = 2\n"});
        f.conn
            .execute(
                "UPDATE companion_goal_decisions SET action_json=?",
                [action.to_string()],
            )
            .unwrap();
        let candidate = f.validated();
        assert_eq!(candidate["status"], "validated", "{candidate}");
        assert!(candidate["diff"].as_str().unwrap().contains("VALUE = 2"));
        assert!(!path.exists());
        f.approve(&candidate);
        assert_eq!(
            apply(&mut f.conn, &f.req, &f.root, false).unwrap()["status"],
            "applied"
        );
        assert_eq!(fs::read_to_string(&path).unwrap(), "VALUE = 2\n");
        fs::write(&path, "user change\n").unwrap();
        assert!(apply(&mut f.conn, &f.req, &f.root, true)
            .unwrap_err()
            .contains("live_file_changed"));
        fs::write(&path, "VALUE = 2\n").unwrap();
        assert_eq!(
            apply(&mut f.conn, &f.req, &f.root, true).unwrap()["status"],
            "rolled_back"
        );
        assert!(!path.exists());
    }
    #[test]
    fn source_plan_does_not_grant_live_write_and_protected_paths_stay_closed() {
        let mut f = Fixture::new();
        assert!(apply(&mut f.conn, &f.req, &f.root, false).is_err());
        let mut a = decision(&f.conn, &f.req).unwrap()["action"].clone();
        for path in [
            "src-tauri/src/lib.rs",
            "sidecar/tests/test_sample.py",
            "sidecar/tlb_agent/core/companion_goal_decisions.py",
            "sidecar/tlb_agent/core/host_client.py",
            "sidecar/tlb_agent/agents/research_agent.py",
        ] {
            a["path"] = json!(f.root.join(path));
            assert!(relative(&f.root, &a).is_err(), "{path}");
        }
        f.conn
            .execute("UPDATE companion_goal_decisions SET status='pending'", [])
            .unwrap();
        assert!(prepare(&f.conn, &f.req, &f.root, &f.data)
            .unwrap_err()
            .contains("agreement"));
    }
    #[test]
    fn source_stop_scope_and_dirty_target_are_rejected() {
        let mut f = Fixture::new();
        f.req.control_version = 2;
        assert!(control(&f.conn, &f.req).is_err());
        f.req.control_version = 1;
        f.req.phase_id = "other".into();
        assert!(control(&f.conn, &f.req).is_err());
        f.req.phase_id = "p".into();
        fs::write(
            f.root.join("sidecar/tlb_agent/tools/sample.py"),
            "user edit",
        )
        .unwrap();
        assert!(prepare(&f.conn, &f.req, &f.root, &f.data)
            .unwrap_err()
            .contains("base_changed"));
        assert_eq!(
            fs::read_to_string(f.root.join("sidecar/tlb_agent/tools/sample.py")).unwrap(),
            "user edit"
        );
    }
    #[cfg(target_os = "macos")]
    #[test]
    fn source_real_worktree_fixed_evals_then_separate_approval_apply_and_rollback() {
        let mut f = Fixture::new();
        let m = f.validated();
        assert_eq!(m["status"], "validated", "{m}");
        assert_eq!(
            fs::read_to_string(f.root.join("sidecar/tlb_agent/tools/sample.py")).unwrap(),
            "VALUE = 1\n"
        );
        let repeated = prepare(&f.conn, &f.req, &f.root, &f.data).unwrap();
        assert_eq!(repeated["generation_id"], m["generation_id"]);
        f.req.decision_id = m["application_decision_id"].as_str().unwrap().into();
        assert!(apply(&mut f.conn, &f.req, &f.root, false).is_err());
        f.approve(&m);
        f.conn
            .execute(
                "UPDATE companion_goal_decisions SET status='rejected' WHERE decision_id='plan'",
                [],
            )
            .unwrap();
        assert!(apply(&mut f.conn, &f.req, &f.root, false)
            .unwrap_err()
            .contains("no_longer_agreed"));
        f.conn.execute("UPDATE companion_goal_decisions SET status='plan_accepted' WHERE decision_id='plan'",[]).unwrap();
        let applied = apply(&mut f.conn, &f.req, &f.root, false).unwrap();
        assert_eq!(applied["status"], "applied");
        assert_eq!(applied["activation"], "not_requested");
        assert_eq!(
            apply(&mut f.conn, &f.req, &f.root, false).unwrap()["status"],
            "applied"
        );
        let reverted = apply(&mut f.conn, &f.req, &f.root, true).unwrap();
        assert_eq!(reverted["status"], "rolled_back");
        assert_eq!(
            fs::read_to_string(f.root.join("sidecar/tlb_agent/tools/sample.py")).unwrap(),
            "VALUE = 1\n"
        );
    }
    #[cfg(target_os = "macos")]
    #[test]
    fn source_failing_candidate_never_creates_an_application_or_touches_live() {
        let f = Fixture::new();
        let mut a = decision(&f.conn, &f.req).unwrap()["action"].clone();
        a["args"]["new_str"] = json!("VALUE = 'broken'");
        f.conn
            .execute(
                "UPDATE companion_goal_decisions SET action_json=?",
                [a.to_string()],
            )
            .unwrap();
        let m = f.validated();
        assert_eq!(m["status"], "failed");
        assert!(m["application_decision_id"].is_null());
        assert!(m["evaluations"]["candidate"][0]["output"]
            .as_str()
            .unwrap()
            .contains("FAILED"));
        assert_eq!(
            fs::read_to_string(f.root.join("sidecar/tlb_agent/tools/sample.py")).unwrap(),
            "VALUE = 1\n"
        );
    }
    #[cfg(target_os = "macos")]
    #[test]
    fn source_rollback_refuses_later_user_changes() {
        let mut f = Fixture::new();
        let m = f.validated();
        assert_eq!(m["status"], "validated", "{m}");
        f.approve(&m);
        apply(&mut f.conn, &f.req, &f.root, false).unwrap();
        fs::write(
            f.root.join("sidecar/tlb_agent/tools/sample.py"),
            "later user change",
        )
        .unwrap();
        assert!(apply(&mut f.conn, &f.req, &f.root, true)
            .unwrap_err()
            .contains("live_file_changed"));
        assert_eq!(
            fs::read_to_string(f.root.join("sidecar/tlb_agent/tools/sample.py")).unwrap(),
            "later user change"
        );
    }
    #[cfg(target_os = "macos")]
    #[test]
    fn source_eval_sandbox_denies_live_writes_network_and_host_credentials() {
        let f = Fixture::new();
        let home = f.data.join("isolated-test");
        let secret = f.dir.join("secret");
        fs::write(&secret, "private fixture").unwrap();
        let script=format!("import os,socket\nassert 'TLB_HOST_TOKEN' not in os.environ\nfor p in [{:?},{:?}]:\n try:\n  open(p,'w').write('bad')\n  raise AssertionError('write escaped')\n except PermissionError: pass\ntry:\n open({:?}).read()\n raise AssertionError('read escaped')\nexcept PermissionError: pass\ntry:\n socket.create_connection(('127.0.0.1',9),timeout=.1)\n raise AssertionError('network escaped')\nexcept PermissionError: pass\n",f.root.join("sidecar/tlb_agent/tools/sample.py"),secret,secret);
        let result = run_eval(
            &f.conn,
            &f.req,
            &home,
            &home,
            &Path::new(env!("CARGO_MANIFEST_DIR"))
                .parent()
                .unwrap()
                .join("sidecar/.venv/bin/python"),
            &["-c".into(), script],
            "sandbox",
        )
        .unwrap();
        assert_eq!(result["ok"], true, "{result}");
        assert_eq!(fs::read_to_string(secret).unwrap(), "private fixture");
    }
    #[cfg(target_os = "macos")]
    #[test]
    #[ignore = "requires local source checkout and installed Python dependencies; creates only an isolated worktree"]
    fn source_actual_repository_parent_candidate_evaluation() {
        let mut f = Fixture::new();
        f.root = Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .unwrap()
            .canonicalize()
            .unwrap();
        let path = f.root.join("sidecar/tlb_agent/tools/logs.py");
        let before = fs::read_to_string(&path).unwrap();
        let mut d = decision(&f.conn, &f.req).unwrap();
        d["action"]["root"] = json!(f.root);
        d["action"]["path"] = json!(path);
        d["action"]["base_hash"] = json!(policy::digest(before.as_bytes()));
        d["action"]["args"] = json!({"path":path,"old_str":"Read the unified JSONL logs for diagnostics and self-inspection.","new_str":"Read the unified JSONL logs for diagnostics and self-inspection. Preserve the source markers."});
        d["proposal"]["targeted_tests"] = json!(["sidecar/tests/test_logs_tool.py"]);
        f.conn
            .execute(
                "UPDATE companion_goal_decisions SET action_json=?,proposal_json=?",
                params![d["action"].to_string(), d["proposal"].to_string()],
            )
            .unwrap();
        let m = f.validated();
        assert_eq!(
            m["status"],
            "validated",
            "{}",
            serde_json::to_string_pretty(&m).unwrap()
        );
        assert_eq!(fs::read_to_string(path).unwrap(), before);
        println!(
            "actual repository parent/candidate evaluations: {}",
            m["evaluations"]
        );
    }
    #[test]
    fn source_recovery_reconciles_real_hash_and_never_replays_uncertain_write() {
        let f = Fixture::new();
        let mut m = prepare(&f.conn, &f.req, &f.root, &f.data).unwrap();
        m["before"] = json!("VALUE = 1\n");
        m["after"] = json!("VALUE = 2\n");
        m["candidate_hash"] = json!(policy::digest(b"VALUE = 2\n"));
        save(&f.conn, &m, "applying").unwrap();
        fs::write(
            f.root.join("sidecar/tlb_agent/tools/sample.py"),
            "VALUE = 2\n",
        )
        .unwrap();
        recover_db(&f.conn).unwrap();
        assert_eq!(load(&f.conn, "plan").unwrap()["status"], "applied");
        save(&f.conn, &m, "applying").unwrap();
        fs::write(
            f.root.join("sidecar/tlb_agent/tools/sample.py"),
            "unknown external state",
        )
        .unwrap();
        recover_db(&f.conn).unwrap();
        assert_eq!(load(&f.conn, "plan").unwrap()["status"], "interrupted");
        assert_eq!(
            fs::read_to_string(f.root.join("sidecar/tlb_agent/tools/sample.py")).unwrap(),
            "unknown external state"
        );
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn source_running_evaluation_is_cancelled_when_user_stops() {
        let f = Fixture::new();
        let database = f.data.join("trilobite-chat/runs.db");
        let stopper = std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(300));
            let c = Connection::open(database).unwrap();
            c.execute(
                "UPDATE companion_desire_state SET enabled=0,control_version=2",
                [],
            )
            .unwrap();
        });
        let home = f.data.join("stop-test");
        let started = Instant::now();
        let err = run_eval(
            &f.conn,
            &f.req,
            &home,
            &home,
            &Path::new(env!("CARGO_MANIFEST_DIR"))
                .parent()
                .unwrap()
                .join("sidecar/.venv/bin/python"),
            &["-c".into(), "import time; time.sleep(20)".into()],
            "stop",
        )
        .unwrap_err();
        stopper.join().unwrap();
        assert!(err.contains("stopped"));
        assert!(started.elapsed() < Duration::from_secs(5));
    }
    #[test]
    fn source_failed_preparation_retries_are_bounded_and_keep_prior_evidence() {
        let mut f = Fixture::new();
        let m = prepare(&f.conn, &f.req, &f.root, &f.data).unwrap();
        save(&f.conn, &m, "failed").unwrap();
        f.req.operation = "retry".into();
        let second = prepare(&f.conn, &f.req, &f.root, &f.data).unwrap();
        assert_eq!(second["attempt"], 2);
        save(&f.conn, &second, "failed").unwrap();
        let third = prepare(&f.conn, &f.req, &f.root, &f.data).unwrap();
        assert_eq!(third["attempt"], 3);
        save(&f.conn, &third, "failed").unwrap();
        assert!(prepare(&f.conn, &f.req, &f.root, &f.data)
            .unwrap_err()
            .contains("budget_exhausted"));
        let count: i64 = f
            .conn
            .query_row("SELECT COUNT(*) FROM companion_source_variants", [], |r| {
                r.get(0)
            })
            .unwrap();
        assert_eq!(count, 3);
        let forged = json!({"operation":"apply","decision_id":"x","goal_id":"g","phase_id":"p","policy_version":1,"goal_version":1,"control_version":1,"supported":true,"path":"/tmp/escape"});
        assert!(serde_json::from_value::<Request>(forged).is_err());
    }
    #[cfg(target_os = "macos")]
    #[test]
    #[ignore = "requires installed UI toolchain; evaluates an isolated worktree and never applies live source"]
    fn source_actual_repository_ui_candidate_evaluation() {
        let mut f = Fixture::new();
        f.root = Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .unwrap()
            .canonicalize()
            .unwrap();
        let path = f
            .root
            .join("ui/src/components/companion/CompanionGoalPolicyEditor.tsx");
        let before = fs::read_to_string(&path).unwrap();
        let mut d = decision(&f.conn, &f.req).unwrap();
        d["action"]["root"] = json!(f.root);
        d["action"]["path"] = json!(path);
        d["action"]["base_hash"] = json!(policy::digest(before.as_bytes()));
        d["action"]["tool"] = json!("write_file");
        d["action"]["class"] = json!("ui_change");
        d["action"]["args"] =
            json!({"path":path,"content":format!("{before}\n// Isolated evaluation fixture.\n")});
        d["proposal"]["targeted_tests"] =
            json!(["ui/src/components/companion/CompanionGoalPanel.test.tsx"]);
        f.conn
            .execute(
                "UPDATE companion_goal_decisions SET action_json=?,proposal_json=?",
                params![d["action"].to_string(), d["proposal"].to_string()],
            )
            .unwrap();
        let m = f.validated();
        assert_eq!(
            m["status"],
            "validated",
            "{}",
            serde_json::to_string_pretty(&m).unwrap()
        );
        assert_eq!(fs::read_to_string(path).unwrap(), before);
        println!("actual UI parent/candidate evaluations passed");
    }
    #[test]
    fn source_new_parent_can_be_retested_without_reusing_old_application_approval() {
        let mut f = Fixture::new();
        let mut m = prepare(&f.conn, &f.req, &f.root, &f.data).unwrap();
        m["application_decision_id"] = json!("old-application");
        save(&f.conn, &m, "validated").unwrap();
        f.conn.execute("INSERT INTO companion_goal_decisions(decision_id,status) VALUES ('old-application','approved')",[]).unwrap();
        fs::write(
            f.root.join("README.md"),
            "new parent without changing the approved file",
        )
        .unwrap();
        git(&f.root, &["add", "README.md"]).unwrap();
        git(&f.root, &["commit", "-m", "new parent"]).unwrap();
        f.req.operation = "retry".into();
        let next = prepare(&f.conn, &f.req, &f.root, &f.data).unwrap();
        assert_eq!(next["attempt"], 2);
        assert_ne!(next["parent"], m["parent"]);
        let state:(String,i64)=f.conn.query_row("SELECT status,version FROM companion_goal_decisions WHERE decision_id='old-application'",[],|r|Ok((r.get(0)?,r.get(1)?))).unwrap();
        assert_eq!(state, ("stale".into(), 2));
        assert_eq!(
            load(&f.conn, m["generation_id"].as_str().unwrap()).unwrap()["status"],
            "superseded"
        );
    }
}
