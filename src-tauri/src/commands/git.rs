use chrono::Local;
use trilobite_capability::{GitCommit, GitCred, GitFileDiff, GitStatus, GitStorage, SyncResult};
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

fn project_remote_context(
    state: &State<'_, AppState>,
    project_id: Option<&str>,
) -> Result<(String, PathBuf), String> {
    if project_id.is_none() {
        let remote_name = state.config.read().unwrap().git.remote.clone();
        return remote_context(state, &remote_name);
    }
    with_project_git(state, project_id, |git, root| {
        let (remote, _) = git.sync_config().map_err(|e| e.to_string())?;
        let url = git.list_remotes().into_iter()
            .find(|(name, _)| name == &remote)
            .map(|(_, url)| url)
            .ok_or_else(|| format!("未配置 Git remote：{remote}"))?;
        Ok((url, root.to_path_buf()))
    })
}

/// 取目标项目的 Git 存储（REQ-62）。
///
/// 活跃工作区复用已打开的实例；其他项目按登记路径打开，且要求已是 Git 仓库
/// （读取不会顺带 `git init`）。
fn with_project_git<T>(
    state: &State<'_, AppState>,
    project_id: Option<&str>,
    f: impl FnOnce(&GitStorage, &Path) -> Result<T, String>,
) -> Result<T, String> {
    let root = state.resolve_workspace_root(project_id)?;
    let active = state.vault.lock().map_err(|e| e.to_string())?;
    if active.root == root {
        return f(&active.git, &root);
    }
    drop(active);
    if !root.join(".git").exists() {
        return Err(format!("该项目工作区不是 Git 仓库：{}", root.display()));
    }
    let git = GitStorage::open_or_init(&root).map_err(|e| e.to_string())?;
    f(&git, &root)
}

/// 设置 Git 凭证
/// kind: "https_token" | "https_userpass" | "ssh_key" | "ssh_agent"
/// value: PAT（https_token）| "username\npassword"（https_userpass）| 路径（ssh_key）| None（ssh_agent）
#[tauri::command]
pub fn git_set_cred(
    kind: String,
    value: Option<String>,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let (remote_url, workdir) = project_remote_context(&state, project_id.as_deref())?;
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
pub fn git_get_cred_kind(project_id: Option<String>, state: State<'_, AppState>) -> Result<String, String> {
    let (remote_url, workdir) = project_remote_context(&state, project_id.as_deref())?;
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
pub fn git_status(
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<GitStatus, String> {
    with_project_git(&state, project_id.as_deref(), |git, _root| {
        git.status().map_err(|e| e.to_string())
    })
}

/// 单文件 HEAD vs 工作区的内容差异（供 Monaco DiffEditor）
#[tauri::command]
pub fn git_diff_file(
    state: State<'_, AppState>,
    path: String,
    project_id: Option<String>,
) -> Result<GitFileDiff, String> {
    with_project_git(&state, project_id.as_deref(), |git, _root| {
        git.file_diff(&path).map_err(|e| e.to_string())
    })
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
pub fn git_set_remote(name: String, url: String, project_id: Option<String>, state: State<'_, AppState>) -> Result<(), String> {
    with_project_git(&state, project_id.as_deref(), |git, _root| {
        let clean_url = strip_remote_url_userinfo(url.trim());
        match git.add_remote(&name, &clean_url) {
            Ok(()) => Ok(()),
            Err(_) => git.set_remote(&name, &clean_url).map_err(|e| e.to_string()),
        }
    })
}

#[tauri::command]
pub fn git_list_remotes(project_id: Option<String>, state: State<'_, AppState>) -> Result<Vec<RemoteInfo>, String> {
    with_project_git(&state, project_id.as_deref(), |git, _root| {
        let remotes = git
            .list_remotes()
            .into_iter()
            .map(|(name, url)| {
                let clean_url = strip_remote_url_userinfo(&url);
                if clean_url != url {
                    let _ = git.set_remote(&name, &clean_url);
                }
                RemoteInfo {
                    name,
                    url: clean_url,
                }
            })
            .collect();
        Ok(remotes)
    })
}

#[derive(Serialize)]
pub struct GitSyncConfig {
    remote: String,
    branch: String,
}

#[tauri::command]
pub fn git_get_sync_config(project_id: String, state: State<'_, AppState>) -> Result<GitSyncConfig, String> {
    with_project_git(&state, Some(&project_id), |git, _root| {
        let (remote, branch) = git.sync_config().map_err(|e| e.to_string())?;
        Ok(GitSyncConfig { remote, branch })
    })
}

#[tauri::command]
pub fn git_set_sync_config(project_id: String, remote: String, branch: String, state: State<'_, AppState>) -> Result<(), String> {
    with_project_git(&state, Some(&project_id), |git, _root| {
        git.set_sync_config(&remote, &branch).map_err(|e| e.to_string())
    })
}

/// 是否已配置远端仓库
#[tauri::command]
pub fn git_has_remote(project_id: Option<String>, state: State<'_, AppState>) -> bool {
    with_project_git(&state, project_id.as_deref(), |git, _root| {
        if project_id.is_some() {
            let (remote, _) = git.sync_config().map_err(|e| e.to_string())?;
            return Ok(git.list_remotes().iter().any(|(name, _)| name == &remote));
        }
        Ok(!git.list_remotes().is_empty())
    })
    .unwrap_or(false)
}

/// 手动提交所有变更
/// 若 message 为空，自动填充时间戳消息
#[tauri::command]
pub fn git_commit_all(
    message: Option<String>,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<GitStatus, String> {
    let message = message
        .filter(|m| !m.trim().is_empty())
        .unwrap_or_else(|| format!("commit: {}", Local::now().format("%Y-%m-%d %H:%M")));
    with_project_git(&state, project_id.as_deref(), |git, _root| {
        let workdir = git
            .workdir()
            .ok_or_else(|| "bare repository not supported".to_string())?;
        git.commit_all(&workdir, &message)
            .map_err(|e| e.to_string())?;
        git.status().map_err(|e| e.to_string())
    })
}

/// Fetch + Merge + Push 一键同步
#[tauri::command]
pub fn git_sync(
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<SyncResult, String> {
    let cfg = state.config.read().unwrap();
    let remote = cfg.git.remote.clone();
    let branch = cfg.git.branch.clone();
    drop(cfg);

    with_project_git(&state, project_id.as_deref(), |git, workdir| {
        let (remote, branch) = if project_id.is_some() {
            git.sync_config().map_err(|e| e.to_string())?
        } else {
            (remote, branch)
        };
        if project_id.is_some() && git.status().map_err(|e| e.to_string())?.branch != branch {
            return Err("同步分支必须与当前检出的分支一致，请先切换分支或修改项目同步设置".into());
        }
        let remote_url = git
            .list_remotes()
            .into_iter()
            .find(|(name, _)| name == &remote)
            .map(|(_, url)| url)
            .ok_or_else(|| format!("未配置 Git remote：{remote}"))?;
        let cred = load_cred_for_remote(&remote_url, workdir)?;
        if remote_url.starts_with("http") && cred.is_none() {
            return Err("HTTPS 远端需要认证凭证，请在「设置 → Git & 同步 → 认证凭证」中保存".into());
        }
        git.sync(&remote, &branch, cred.as_ref())
            .map_err(|e| e.to_string())
    })
}

#[tauri::command]
pub fn git_log(
    limit: Option<usize>,
    offset: Option<usize>,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<Vec<GitCommit>, String> {
    with_project_git(&state, project_id.as_deref(), |git, _root| {
        git.log(limit.unwrap_or(20), offset.unwrap_or(0))
            .map_err(|e| e.to_string())
    })
}
