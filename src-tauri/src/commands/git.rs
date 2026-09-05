use chrono::Local;
use inknote_storage::{GitCommit, GitCred, GitStatus, SyncResult};
use serde::Serialize;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use tauri::State;

use crate::state::AppState;

#[derive(Debug, Clone, Serialize)]
pub struct RemoteInfo {
    pub name: String,
    pub url: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct PushResult {
    pub ok: bool,
    pub message: String,
}

// ──────────────────────────────────────────────────────────────
// 凭证管理
// ──────────────────────────────────────────────────────────────

#[derive(Debug, Clone)]
struct GitCredentialTarget {
    protocol: String,
    host: String,
    username: Option<String>,
}

fn git_credential_target(remote_url: &str) -> Option<GitCredentialTarget> {
    let scheme_end = remote_url.find("://")?;
    let protocol = remote_url[..scheme_end].to_string();
    if protocol != "http" && protocol != "https" {
        return None;
    }

    let rest = &remote_url[scheme_end + 3..];
    let (userinfo, host_path) = match rest.find('@') {
        Some(at) => (Some(&rest[..at]), &rest[at + 1..]),
        None => (None, rest),
    };
    let host_end = host_path
        .find(['/', ':', '?', '#'])
        .unwrap_or(host_path.len());
    let host = host_path[..host_end].trim().to_string();
    if host.is_empty() {
        return None;
    }

    let username = userinfo
        .and_then(|u| u.split(':').next())
        .map(str::trim)
        .filter(|u| !u.is_empty())
        .map(str::to_string);

    Some(GitCredentialTarget {
        protocol,
        host,
        username,
    })
}

fn strip_remote_url_userinfo(remote_url: &str) -> String {
    let Some(scheme_end) = remote_url.find("://") else {
        return remote_url.to_string();
    };
    let protocol = &remote_url[..scheme_end];
    if protocol != "http" && protocol != "https" {
        return remote_url.to_string();
    }

    let rest_start = scheme_end + 3;
    let rest = &remote_url[rest_start..];
    let authority_end = rest.find(['/', '?', '#']).unwrap_or(rest.len());
    let authority = &rest[..authority_end];
    let Some(at) = authority.rfind('@') else {
        return remote_url.to_string();
    };

    let mut cleaned = String::with_capacity(remote_url.len());
    cleaned.push_str(&remote_url[..rest_start]);
    cleaned.push_str(&authority[at + 1..]);
    cleaned.push_str(&rest[authority_end..]);
    cleaned
}

fn git_credential_input(
    target: &GitCredentialTarget,
    username: Option<&str>,
    password: Option<&str>,
) -> String {
    let mut input = format!("protocol={}\nhost={}\n", target.protocol, target.host);
    if let Some(username) = username.or(target.username.as_deref()) {
        input.push_str(&format!("username={username}\n"));
    }
    if let Some(password) = password {
        input.push_str(&format!("password={password}\n"));
    }
    input.push('\n');
    input
}

fn run_git_credential(workdir: &Path, action: &str, input: &str) -> Result<String, String> {
    let mut child = Command::new("git")
        .arg("-C")
        .arg(workdir)
        .arg("credential")
        .arg(action)
        .env("GIT_TERMINAL_PROMPT", "0")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("无法启动 git credential {action}: {e}"))?;

    child
        .stdin
        .as_mut()
        .ok_or_else(|| format!("无法写入 git credential {action} stdin"))?
        .write_all(input.as_bytes())
        .map_err(|e| format!("写入 git credential {action} 失败: {e}"))?;

    let output = child
        .wait_with_output()
        .map_err(|e| format!("等待 git credential {action} 失败: {e}"))?;
    if output.status.success() {
        Ok(String::from_utf8_lossy(&output.stdout).into_owned())
    } else {
        let stderr = String::from_utf8_lossy(&output.stderr).trim().to_string();
        Err(if stderr.is_empty() {
            format!("git credential {action} 失败")
        } else {
            stderr
        })
    }
}

#[cfg(target_os = "macos")]
fn ensure_git_credential_helper(workdir: &Path) -> Result<(), String> {
    let helper = Command::new("git")
        .arg("-C")
        .arg(workdir)
        .args(["config", "--get", "credential.helper"])
        .output()
        .map_err(|e| format!("读取 Git credential.helper 失败: {e}"))?;
    if helper.status.success() && !String::from_utf8_lossy(&helper.stdout).trim().is_empty() {
        return Ok(());
    }

    let has_osxkeychain = Command::new("git")
        .arg("credential-osxkeychain")
        .arg("get")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .is_ok();
    if !has_osxkeychain {
        return Err("未找到 git credential-osxkeychain，请先安装/配置 Git 凭证管理器".into());
    }

    let set = Command::new("git")
        .arg("-C")
        .arg(workdir)
        .args(["config", "credential.helper", "osxkeychain"])
        .output()
        .map_err(|e| format!("配置 Git credential.helper 失败: {e}"))?;
    if set.status.success() {
        Ok(())
    } else {
        Err(String::from_utf8_lossy(&set.stderr).trim().to_string())
    }
}

#[cfg(not(target_os = "macos"))]
fn ensure_git_credential_helper(workdir: &Path) -> Result<(), String> {
    let helper = Command::new("git")
        .arg("-C")
        .arg(workdir)
        .args(["config", "--get", "credential.helper"])
        .output()
        .map_err(|e| format!("读取 Git credential.helper 失败: {e}"))?;
    if helper.status.success() && !String::from_utf8_lossy(&helper.stdout).trim().is_empty() {
        Ok(())
    } else {
        Err("未配置 Git credential.helper，请先配置系统 Git 凭证管理器".into())
    }
}

fn parse_git_credential_output(output: &str) -> (Option<String>, Option<String>) {
    let mut username = None;
    let mut password = None;
    for line in output.lines() {
        if let Some(value) = line.strip_prefix("username=") {
            username = Some(value.to_string());
        } else if let Some(value) = line.strip_prefix("password=") {
            password = Some(value.to_string());
        }
    }
    (username, password)
}

fn fill_git_credential(
    workdir: &Path,
    target: &GitCredentialTarget,
) -> Result<Option<GitCred>, String> {
    let input = git_credential_input(target, None, None);
    let output = match run_git_credential(workdir, "fill", &input) {
        Ok(output) => output,
        Err(_) => return Ok(None),
    };
    let (username, password) = parse_git_credential_output(&output);
    match (username, password) {
        (Some(username), Some(password)) if !username.is_empty() && !password.is_empty() => {
            Ok(Some(GitCred::HttpsUserPass { username, password }))
        }
        _ => Ok(None),
    }
}

fn remote_context(
    state: &State<'_, AppState>,
    remote_name: &str,
) -> Result<(String, PathBuf), String> {
    let vault = state.vault.lock().unwrap();
    let remote_url = vault
        .git
        .list_remotes()
        .into_iter()
        .find(|(name, _)| name == remote_name)
        .map(|(_, url)| url)
        .ok_or_else(|| format!("未配置 Git remote：{remote_name}"))?;
    let workdir = vault
        .git
        .workdir()
        .ok_or_else(|| "bare repository not supported".to_string())?
        .to_path_buf();
    Ok((remote_url, workdir))
}

fn active_remote_context(state: &State<'_, AppState>) -> Result<(String, PathBuf), String> {
    let remote_name = state.config.read().unwrap().git.remote.clone();
    remote_context(state, &remote_name)
}

/// 设置 Git 凭证
/// kind: "https_token" | "https_userpass" | "ssh_key" | "ssh_agent"
/// value: PAT（https_token）| "username\npassword"（https_userpass）| 路径（ssh_key）| None（ssh_agent）
#[tauri::command]
pub fn git_set_cred(
    kind: String,
    value: Option<String>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let (remote_url, workdir) = active_remote_context(&state)?;
    let target = git_credential_target(&remote_url).ok_or_else(|| {
        "Git credential helper 仅用于 HTTPS Remote；SSH 请使用 SSH Agent".to_string()
    })?;
    ensure_git_credential_helper(&workdir)?;

    let (username, password) = match kind.as_str() {
        "https_token" => {
            let token = value.unwrap_or_default().trim().to_string();
            if token.is_empty() {
                return Err("HTTPS Token 不能为空".into());
            }
            (
                target.username.as_deref().unwrap_or("git").to_string(),
                token,
            )
        }
        "https_userpass" => {
            let raw = value.unwrap_or_default();
            let (username, password) = raw.split_once('\n').unwrap_or((&raw, ""));
            let username = username.trim().to_string();
            if username.is_empty() {
                return Err("用户名不能为空".into());
            }
            if password.is_empty() {
                return Err("密码或访问令牌不能为空".into());
            }
            (username, password.to_string())
        }
        "ssh_agent" | "ssh_key" => {
            return Err(
                "SSH 凭证不需要保存到 Git credential helper，请使用 SSH Agent 或 SSH Remote".into(),
            )
        }
        _ => return Err(format!("未知凭证类型：{kind}")),
    };

    let approve_input = git_credential_input(&target, Some(&username), Some(&password));
    run_git_credential(&workdir, "approve", &approve_input)?;

    match fill_git_credential(&workdir, &target)? {
        Some(GitCred::HttpsUserPass { .. }) => Ok(()),
        _ => {
            Err("Git credential helper 未能读回刚保存的凭证，请检查 credential.helper 配置".into())
        }
    }
}

/// 读取已配置的凭证类型（"https_userpass" | ""）
#[tauri::command]
pub fn git_get_cred_kind(state: State<'_, AppState>) -> Result<String, String> {
    let (remote_url, workdir) = active_remote_context(&state)?;
    let Some(target) = git_credential_target(&remote_url) else {
        return Ok("ssh_agent".into());
    };
    Ok(if fill_git_credential(&workdir, &target)?.is_some() {
        "https_userpass".into()
    } else {
        String::new()
    })
}

/// 从 Git credential helper 读取当前凭证
fn load_cred_for_remote(remote_url: &str, workdir: &Path) -> Result<Option<GitCred>, String> {
    let Some(target) = git_credential_target(remote_url) else {
        return Ok(None);
    };
    fill_git_credential(workdir, &target)
}

// ──────────────────────────────────────────────────────────────
// 基础 git 操作
// ──────────────────────────────────────────────────────────────

#[tauri::command]
pub fn git_status(state: State<'_, AppState>) -> Result<GitStatus, String> {
    state
        .vault
        .lock()
        .unwrap()
        .git
        .status()
        .map_err(|e| e.to_string())
}

/// 旧版 git_push — 保留兼容入口
#[tauri::command]
pub fn git_push(state: State<'_, AppState>) -> Result<(), String> {
    let cfg = state.config.read().unwrap();
    let remote = cfg.git.remote.clone();
    let branch = cfg.git.branch.clone();
    drop(cfg);

    let (remote_url, workdir) = remote_context(&state, &remote)?;
    let cred = load_cred_for_remote(&remote_url, &workdir)?;
    let vault = state.vault.lock().unwrap();
    vault
        .git
        .push_with_cred(&remote, &branch, cred.as_ref())
        .map_err(|e| e.to_string())
}

/// 用于 purge 之后强制覆盖远端历史（带 + refspec）
#[tauri::command]
pub fn git_force_push(state: State<'_, AppState>) -> Result<(), String> {
    let cfg = state.config.read().unwrap();
    let remote = cfg.git.remote.clone();
    let branch = cfg.git.branch.clone();
    drop(cfg);

    if remote.is_empty() {
        return Ok(()); // 未配置远端，跳过
    }

    let (remote_url, workdir) = remote_context(&state, &remote)?;
    let cred = load_cred_for_remote(&remote_url, &workdir)?;
    let vault = state.vault.lock().unwrap();
    vault
        .git
        .force_push_with_cred(&remote, &branch, cred.as_ref())
        .map_err(|e| e.to_string())
}

#[tauri::command]
pub fn git_push_to(
    remote: String,
    branch: String,
    state: State<'_, AppState>,
) -> Result<PushResult, String> {
    let (remote_url, workdir) = remote_context(&state, &remote)?;
    let cred = load_cred_for_remote(&remote_url, &workdir)?;
    let vault = state.vault.lock().unwrap();
    vault
        .git
        .push_with_cred(&remote, &branch, cred.as_ref())
        .map(|_| PushResult {
            ok: true,
            message: format!("pushed to {remote}/{branch}"),
        })
        .map_err(|e| e.to_string())
}

#[tauri::command]
pub fn git_set_remote(name: String, url: String, state: State<'_, AppState>) -> Result<(), String> {
    let vault = state.vault.lock().unwrap();
    let git = &vault.git;
    let clean_url = strip_remote_url_userinfo(url.trim());
    match git.add_remote(&name, &clean_url) {
        Ok(()) => Ok(()),
        Err(_) => git.set_remote(&name, &clean_url).map_err(|e| e.to_string()),
    }
}

#[tauri::command]
pub fn git_list_remotes(state: State<'_, AppState>) -> Result<Vec<RemoteInfo>, String> {
    let vault = state.vault.lock().unwrap();
    let remotes = vault
        .git
        .list_remotes()
        .into_iter()
        .map(|(name, url)| {
            let clean_url = strip_remote_url_userinfo(&url);
            if clean_url != url {
                let _ = vault.git.set_remote(&name, &clean_url);
            }
            RemoteInfo {
                name,
                url: clean_url,
            }
        })
        .collect();
    Ok(remotes)
}

/// 是否已配置远端仓库
#[tauri::command]
pub fn git_has_remote(state: State<'_, AppState>) -> bool {
    !state.vault.lock().unwrap().git.list_remotes().is_empty()
}

/// 手动提交所有变更
/// 若 message 为空，自动填充时间戳消息
#[tauri::command]
pub fn git_commit_all(
    message: Option<String>,
    state: State<'_, AppState>,
) -> Result<GitStatus, String> {
    let vault = state.vault.lock().unwrap();
    let workdir = vault
        .git
        .workdir()
        .ok_or_else(|| "bare repository not supported".to_string())?;
    let message = message
        .filter(|m| !m.trim().is_empty())
        .unwrap_or_else(|| format!("commit: {}", Local::now().format("%Y-%m-%d %H:%M")));

    vault
        .git
        .commit_all(&workdir, &message)
        .map_err(|e| e.to_string())?;

    vault.git.status().map_err(|e| e.to_string())
}

/// Fetch + Merge + Push 一键同步
#[tauri::command]
pub fn git_sync(state: State<'_, AppState>) -> Result<SyncResult, String> {
    let cfg = state.config.read().unwrap();
    let remote = cfg.git.remote.clone();
    let branch = cfg.git.branch.clone();
    drop(cfg);

    let (remote_url, workdir) = remote_context(&state, &remote)?;
    let cred = load_cred_for_remote(&remote_url, &workdir)?;
    if remote_url.starts_with("http") && cred.is_none() {
        return Err("HTTPS 远端需要认证凭证，请在「设置 → Git & 同步 → 认证凭证」中保存".into());
    }

    let vault = state.vault.lock().unwrap();
    vault
        .git
        .sync(&remote, &branch, cred.as_ref())
        .map_err(|e| e.to_string())
}

#[tauri::command]
pub fn git_log(limit: Option<usize>, offset: Option<usize>, state: State<'_, AppState>) -> Result<Vec<GitCommit>, String> {
    state
        .vault
        .lock()
        .unwrap()
        .git
        .log(limit.unwrap_or(20), offset.unwrap_or(0))
        .map_err(|e| e.to_string())
}

// ──────────────────────────────────────────────────────────────
// 定时器（供 lib.rs 在 setup 时调用）
// ──────────────────────────────────────────────────────────────

pub fn spawn_git_timers(app_handle: tauri::AppHandle) {
    // — 自动提交 timer —
    let handle1 = app_handle.clone();
    tauri::async_runtime::spawn(async move {
        // 首次等待 1 分钟后才开始（避免启动时立即触发）
        tokio::time::sleep(std::time::Duration::from_secs(60)).await;
        loop {
            let interval_min = {
                use tauri::Manager;
                let state = handle1.state::<AppState>();
                let cfg = state.config.read().unwrap();
                cfg.auto_commit_interval_minutes
            };
            if interval_min == 0 {
                tokio::time::sleep(std::time::Duration::from_secs(60)).await;
                continue;
            }
            tokio::time::sleep(std::time::Duration::from_secs(interval_min as u64 * 60)).await;

            use tauri::{Emitter, Manager};
            let committed = {
                let state = handle1.state::<AppState>();
                let vault = state.vault.lock().unwrap();
                if let Some(workdir) = vault.git.workdir() {
                    let msg = format!("auto-save at {}", Local::now().format("%Y-%m-%d %H:%M:%S"));
                    match vault.git.commit_all(&workdir, &msg) {
                        Ok(_) => true,
                        Err(e) => { tracing::warn!("auto-commit failed: {e}"); false }
                    }
                } else {
                    false
                }
            };
            if committed {
                let _ = handle1.emit("inknote:git-committed", ());
            }
        }
    });

    // — 自动推送 timer —
    let handle2 = app_handle;
    tauri::async_runtime::spawn(async move {
        tokio::time::sleep(std::time::Duration::from_secs(120)).await;
        loop {
            let (interval_min, remote, branch, remote_url, workdir) = {
                use tauri::Manager;
                let state = handle2.state::<AppState>();
                let cfg = state.config.read().unwrap();
                let remote = cfg.git.remote.clone();
                let r = (
                    cfg.auto_push_interval_minutes,
                    remote.clone(),
                    cfg.git.branch.clone(),
                    remote_context(&state, &remote).ok(),
                );
                match r.3 {
                    Some((remote_url, workdir)) => (r.0, r.1, r.2, Some(remote_url), Some(workdir)),
                    None => (r.0, r.1, r.2, None, None),
                }
            };
            if interval_min == 0 {
                tokio::time::sleep(std::time::Duration::from_secs(60)).await;
                continue;
            }
            tokio::time::sleep(std::time::Duration::from_secs(interval_min as u64 * 60)).await;

            use tauri::Manager;
            let cred = match (remote_url.as_deref(), workdir.as_deref()) {
                (Some(remote_url), Some(workdir)) => {
                    load_cred_for_remote(remote_url, workdir).unwrap_or(None)
                }
                _ => None,
            };
            let state = handle2.state::<AppState>();
            let vault = state.vault.lock().unwrap();
            if !vault.git.list_remotes().is_empty() {
                if let Err(e) = vault.git.push_with_cred(&remote, &branch, cred.as_ref()) {
                    tracing::warn!("auto-push failed: {e}");
                }
            }
        }
    });
}
