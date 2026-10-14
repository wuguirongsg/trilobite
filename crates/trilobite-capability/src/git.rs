use std::path::{Path, PathBuf};
use std::process::Command;

use git2::{ErrorCode, Oid, Repository, Signature, Sort};
use serde::{Deserialize, Serialize};

use crate::error::{Result, CapabilityError};

/// git 远端认证凭证
#[derive(Debug, Clone)]
pub enum GitCred {
    /// HTTPS Personal Access Token（用 token 作为 password，username 来自 URL 或默认 "git"）
    HttpsToken(String),
    /// HTTPS 用户名 + 密码（自托管 Gitea/Gogs/Bitbucket Server 等）
    HttpsUserPass { username: String, password: String },
    /// SSH 私钥文件路径
    SshKeyFile(PathBuf),
    /// 使用本机 SSH agent（ssh-add 添加的 key）
    SshAgent,
}

/// sync() 返回的详细结果
#[derive(Debug, Clone, Serialize)]
pub struct SyncResult {
    pub pushed: usize,
    pub pulled: usize,
    /// 自动解决的冲突文件列表（以"local wins"策略）
    pub auto_resolved: Vec<String>,
    pub message: String,
}

pub struct GitStorage {
    repo: Repository,
}

/// 供前端展示的 Git 状态快照
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GitStatus {
    pub branch: String,
    pub ahead: usize,
    pub staged: usize,
    pub modified: usize,
    pub untracked: usize,
    pub files: Vec<GitFileStatus>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GitFileStatus {
    pub path: String,
    pub status: String,
    pub staged: bool,
}

/// 单条提交记录（供 Git Dashboard 展示）
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GitCommit {
    pub hash: String,
    pub message: String,
    pub author: String,
    pub timestamp: i64,
}

/// 单条笔记文件的提交记录（附带是否为明文的安全标记）
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct NoteCommitInfo {
    pub hash: String,
    pub short_hash: String,
    pub message: String,
    pub author: String,
    pub timestamp: i64,
    /// true = 该提交版本为明文（安全风险），false = 已加密或文件被删除
    pub is_plaintext: bool,
}

impl GitStorage {
    /// 同步目标保存在当前仓库的本地配置中，不读写应用全局配置。
    pub fn sync_config(&self) -> Result<(String, String)> {
        let config = self.repo.config()?.open_level(git2::ConfigLevel::Local)?;
        let current_branch = self.repo.find_reference("HEAD").ok()
            .and_then(|head| head.symbolic_target().and_then(|target| target.strip_prefix("refs/heads/")).map(str::to_owned))
            .unwrap_or_else(|| "main".into());
        let remote = config.get_string("trilobite.sync.remote")
            .or_else(|_| config.get_string(&format!("branch.{current_branch}.remote")))
            .unwrap_or_else(|_| "origin".into());
        let branch = config.get_string("trilobite.sync.branch")
            .or_else(|_| config.get_string(&format!("branch.{current_branch}.merge"))
                .map(|value| value.strip_prefix("refs/heads/").unwrap_or(&value).to_owned()))
            .unwrap_or(current_branch);
        Ok((remote, branch))
    }

    pub fn set_sync_config(&self, remote: &str, branch: &str) -> Result<()> {
        if remote.trim().is_empty() || branch.trim().is_empty() {
            return Err(CapabilityError::Other("同步远端和分支不能为空".into()));
        }
        if !git2::Reference::is_valid_name(&format!("refs/heads/{}", branch.trim())) {
            return Err(CapabilityError::Other("无效的 Git 分支名".into()));
        }
        let mut config = self.repo.config()?.open_level(git2::ConfigLevel::Local)?;
        config.set_str("trilobite.sync.remote", remote.trim())?;
        config.set_str("trilobite.sync.branch", branch.trim())?;
        Ok(())
    }

    /// 打开已有 repo；若不存在则初始化新 repo
    pub fn open_or_init(path: &Path) -> Result<Self> {
        let repo = Repository::open(path)
            .or_else(|_| Repository::init(path))?;
        Ok(GitStorage { repo })
    }

    /// 暂存指定文件并提交；返回新 commit 的 OID 字符串
    pub fn auto_commit(&self, file_path: &Path, message: &str) -> Result<String> {
        let workdir = self
            .repo
            .workdir()
            .ok_or_else(|| CapabilityError::Other("bare repository not supported".into()))?
            .to_path_buf();

        let relative = file_path
            .strip_prefix(&workdir)
            .unwrap_or(file_path);

        // git add
        let mut index = self.repo.index()?;
        index.add_path(relative)?;
        index.write()?;

        let tree_id = index.write_tree()?;
        let tree = self.repo.find_tree(tree_id)?;
        let sig = self.make_signature()?;

        // 首次提交时 HEAD 不存在
        let parent_commit = match self.repo.head() {
            Ok(head) => Some(head.peel_to_commit()?),
            Err(e) if e.code() == ErrorCode::UnbornBranch => None,
            Err(e) => return Err(e.into()),
        };
        let parents: Vec<&git2::Commit> = parent_commit.iter().collect();

        let oid = self.repo.commit(
            Some("HEAD"),
            &sig,
            &sig,
            message,
            &tree,
            &parents,
        )?;

        Ok(oid.to_string())
    }

    /// 暂存多个指定文件并提交（Agent 落盘等需一次提交多文件的场景）
    pub fn auto_commit_paths(&self, file_paths: &[&Path], message: &str) -> Result<String> {
        if file_paths.is_empty() {
            return Err(CapabilityError::Other("no files to commit".into()));
        }
        let workdir = self
            .repo
            .workdir()
            .ok_or_else(|| CapabilityError::Other("bare repository not supported".into()))?
            .to_path_buf();

        let mut index = self.repo.index()?;
        for file_path in file_paths {
            let relative = file_path.strip_prefix(&workdir).unwrap_or(file_path);
            index.add_path(relative)?;
        }
        index.write()?;

        let tree_id = index.write_tree()?;
        let tree = self.repo.find_tree(tree_id)?;
        let sig = self.make_signature()?;

        let parent_commit = match self.repo.head() {
            Ok(head) => Some(head.peel_to_commit()?),
            Err(e) if e.code() == ErrorCode::UnbornBranch => None,
            Err(e) => return Err(e.into()),
        };
        let parents: Vec<&git2::Commit> = parent_commit.iter().collect();

        let oid = self.repo.commit(
            Some("HEAD"),
            &sig,
            &sig,
            message,
            &tree,
            &parents,
        )?;

        Ok(oid.to_string())
    }

    /// 暂存仓库内所有非忽略文件并提交（批量保存场景）
    pub fn commit_all(&self, _workdir: &Path, message: &str) -> Result<String> {
        let mut index = self.repo.index()?;
        index.add_all(["*"], git2::IndexAddOption::DEFAULT, None)?;
        index.update_all(["*"], None)?;
        index.write()?;

        let tree_id = index.write_tree()?;
        let tree = self.repo.find_tree(tree_id)?;
        let sig = self.make_signature()?;

        let parent_commit = match self.repo.head() {
            Ok(head) => Some(head.peel_to_commit()?),
            Err(e) if e.code() == ErrorCode::UnbornBranch => None,
            Err(e) => return Err(e.into()),
        };
        let parents: Vec<&git2::Commit> = parent_commit.iter().collect();

        // 如果 index 与 HEAD 完全相同，不产生空提交
        if let Some(parent) = &parent_commit {
            if parent.tree_id() == tree_id {
                return Ok(parent.id().to_string());
            }
        }

        let oid = self.repo.commit(
            Some("HEAD"),
            &sig,
            &sig,
            message,
            &tree,
            &parents,
        )?;

        tracing::info!("git commit: {} - {}", &oid.to_string()[..8], message);
        Ok(oid.to_string())
    }
}

/// 单文件 diff 内容（供前端 Monaco DiffEditor 展示）
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GitFileDiff {
    pub path: String,
    pub status: String,
    /// HEAD 侧内容；文件为新增时为 None
    pub old_content: Option<String>,
    /// 工作区侧内容；文件已删除时为 None
    pub new_content: Option<String>,
    /// 二进制文件（无法按文本展示）为 true
    pub binary: bool,
}

impl GitStorage {
    /// 计算单个文件 HEAD 版本与工作区版本的文本差异内容。
    /// 路径为相对 repo 根的 POSIX 路径。
    pub fn file_diff(&self, path: &str) -> Result<GitFileDiff> {
        let workdir = self
            .repo
            .workdir()
            .ok_or_else(|| CapabilityError::Other("bare repository not supported".into()))?
            .to_path_buf();

        // 判定状态与工作区侧内容
        let abs = workdir.join(path);
        let new_content = if abs.is_file() {
            match std::fs::read(&abs) {
                Ok(bytes) => Some(bytes),
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => None,
                Err(e) => return Err(e.into()),
            }
        } else {
            None
        };

        // HEAD 侧内容
        let old_content = match self.repo.head() {
            Ok(head) => {
                let commit = head.peel_to_commit()?;
                let tree = commit.tree().map_err(CapabilityError::from)?;
                let components: Vec<Vec<u8>> = path
                    .split('/')
                    .map(|p| p.as_bytes().to_vec())
                    .collect();
                let comp_refs: Vec<&[u8]> =
                    components.iter().map(|v| v.as_slice()).collect();
                self.find_blob_in_tree(&tree, &comp_refs)
                    .and_then(|oid| self.repo.find_blob(oid).ok())
                    .map(|blob| blob.content().to_vec())
            }
            Err(e) if e.code() == ErrorCode::UnbornBranch => None,
            Err(e) => return Err(e.into()),
        };

        let is_binary = |c: &Option<Vec<u8>>| {            c.as_ref()
                .map(|b| b.contains(&0u8))
                .unwrap_or(false)
        };
        let binary = is_binary(&old_content) || is_binary(&new_content);
        let to_text = |v: Option<Vec<u8>>| -> Option<String> {
            if binary {
                return None;
            }
            v.map(|b| String::from_utf8_lossy(&b).into_owned())
        };

        let status = if old_content.is_none() && new_content.is_none() {
            return Err(CapabilityError::Other(format!("file not found: {path}")));
        } else if old_content.is_none() {
            "added"
        } else if new_content.is_none() {
            "deleted"
        } else {
            "modified"
        };

        Ok(GitFileDiff {
            path: path.to_string(),
            status: status.to_string(),
            old_content: to_text(old_content),
            new_content: to_text(new_content),
            binary,
        })
    }

    /// 当前 repo 状态快照
    pub fn status(&self) -> Result<GitStatus> {
        let branch = self
            .repo
            .head()
            .ok()
            .and_then(|h| h.shorthand().map(str::to_owned))
            .unwrap_or_else(|| "main".into());

        let statuses = self.repo.statuses(Some(
            git2::StatusOptions::new()
                .include_untracked(true)
                .renames_head_to_index(true),
        ))?;

        let mut staged = 0usize;
        let mut modified = 0usize;
        let mut untracked = 0usize;
        let mut files = Vec::new();

        for entry in statuses.iter() {
            let s = entry.status();
            let path = entry
                .head_to_index()
                .and_then(|d| d.new_file().path().or_else(|| d.old_file().path()))
                .or_else(|| {
                    entry
                        .index_to_workdir()
                        .and_then(|d| d.new_file().path().or_else(|| d.old_file().path()))
                })
                .or_else(|| entry.path().map(Path::new));

            if s.intersects(
                git2::Status::INDEX_NEW
                    | git2::Status::INDEX_MODIFIED
                    | git2::Status::INDEX_DELETED,
            ) {
                staged += 1;
            }
            if s.intersects(git2::Status::WT_MODIFIED | git2::Status::WT_DELETED) {
                modified += 1;
            }
            if s.contains(git2::Status::WT_NEW) {
                untracked += 1;
            }

            if let Some(path) = path {
                // 收录全部未提交文件（含代码/配置），供 Files 侧栏"更改"列表使用；
                // 早先只收 .md 是为笔记提交服务的，会漏掉源码改动。
                files.push(GitFileStatus {
                    path: path.to_string_lossy().into_owned(),
                    status: status_label(s).to_string(),
                    staged: s.intersects(
                        git2::Status::INDEX_NEW
                            | git2::Status::INDEX_MODIFIED
                            | git2::Status::INDEX_DELETED,
                    ),
                });
            }
        }

        // ahead = commits local has that remote doesn't（简单计算）
        let ahead = self.count_ahead().unwrap_or(0);

        Ok(GitStatus {
            branch,
            ahead,
            staged,
            modified,
            untracked,
            files,
        })
    }

    /// 暂存文件删除并提交（用于 delete_note）
    pub fn remove_and_commit(&self, file_path: &Path, message: &str) -> Result<String> {
        let workdir = self
            .repo
            .workdir()
            .ok_or_else(|| CapabilityError::Other("bare repository not supported".into()))?
            .to_path_buf();
        let relative = file_path.strip_prefix(&workdir).unwrap_or(file_path);

        let mut index = self.repo.index()?;
        let _ = index.remove_path(relative); // 文件已不存在，忽略错误
        index.write()?;

        self.commit_from_index(message)
    }

    /// 暂存重命名（旧路径删除 + 新路径添加）并提交（用于 move_note）
    pub fn move_and_commit(&self, from: &Path, to: &Path, message: &str) -> Result<String> {
        let workdir = self
            .repo
            .workdir()
            .ok_or_else(|| CapabilityError::Other("bare repository not supported".into()))?
            .to_path_buf();
        let rel_from = from.strip_prefix(&workdir).unwrap_or(from);
        let rel_to = to.strip_prefix(&workdir).unwrap_or(to);

        let mut index = self.repo.index()?;
        let _ = index.remove_path(rel_from);
        index.add_path(rel_to)?;
        index.write()?;

        self.commit_from_index(message)
    }

    /// 当前工作目录路径
    pub fn workdir(&self) -> Option<PathBuf> {
        self.repo.workdir().map(Path::to_path_buf)
    }

    /// 从当前磁盘 index 状态直接创建 commit（调用前须已 index.write()）
    fn commit_from_index(&self, message: &str) -> Result<String> {
        let mut index = self.repo.index()?;
        let tree_id = index.write_tree()?;
        let tree = self.repo.find_tree(tree_id)?;
        let sig = self.make_signature()?;

        let parent_commit = match self.repo.head() {
            Ok(head) => Some(head.peel_to_commit()?),
            Err(e) if e.code() == ErrorCode::UnbornBranch => None,
            Err(e) => return Err(e.into()),
        };
        let parents: Vec<&git2::Commit> = parent_commit.iter().collect();

        let oid = self.repo.commit(Some("HEAD"), &sig, &sig, message, &tree, &parents)?;
        Ok(oid.to_string())
    }

    fn make_signature(&self) -> Result<Signature<'_>> {
        self.repo.signature().or_else(|_| {
            Signature::now("Trilobite", "tlb@local").map_err(CapabilityError::Git)
        })
    }

    fn count_ahead(&self) -> Option<usize> {
        let head = self.repo.head().ok()?;
        let local = head.peel_to_commit().ok()?.id();
        let branch_name = head.shorthand()?;
        let remote_ref = format!("refs/remotes/origin/{}", branch_name);
        let remote_oid = self.repo.refname_to_id(&remote_ref).ok()?;
        let (ahead, _) = self.repo.graph_ahead_behind(local, remote_oid).ok()?;
        Some(ahead)
    }

    /// 返回提交记录（HEAD → 旧），跳过前 `offset` 条，最多取 `limit` 条
    pub fn log(&self, limit: usize, offset: usize) -> Result<Vec<GitCommit>> {
        let mut revwalk = self.repo.revwalk()?;
        // 空仓库没有 HEAD，直接返回空列表
        if revwalk.push_head().is_err() {
            return Ok(vec![]);
        }

        let mut commits = Vec::new();
        for oid in revwalk.skip(offset).take(limit) {
            let oid = oid?;
            let commit = self.repo.find_commit(oid)?;
            commits.push(GitCommit {
                hash: oid.to_string()[..7].to_string(),
                message: commit.summary().unwrap_or("").to_string(),
                author: commit.author().name().unwrap_or("unknown").to_string(),
                timestamp: commit.time().seconds(),
            });
        }
        Ok(commits)
    }

    /// 返回接触过指定文件的所有提交，附带该版本是否为明文的标记。
    ///
    /// 纯 git2 实现：revwalk + tree.iter() 字节匹配（避免 get_path
    /// 在 macOS 非 ASCII 路径上的 binary search 问题），支持子目录路径。
    pub fn note_git_log(&self, note_relative_path: &str) -> Result<Vec<NoteCommitInfo>> {
        let mut revwalk = self.repo.revwalk()?;
        if revwalk.push_head().is_err() {
            return Ok(vec![]);
        }
        revwalk.set_sorting(Sort::TIME | Sort::TOPOLOGICAL)?;

        // 把路径按 '/' 拆成字节段列表，便于逐级查找
        let components = path_components(note_relative_path);

        let mut results = Vec::new();

        for oid_result in revwalk {
            let oid = oid_result?;
            let commit = self.repo.find_commit(oid)?;
            let cur_tree = commit.tree()?;

            let cur_blob_id = self.find_blob_in_tree(&cur_tree, &components);

            let par_blob_id = if commit.parent_count() > 0 {
                commit
                    .parent(0)
                    .ok()
                    .and_then(|p| p.tree().ok())
                    .and_then(|t| self.find_blob_in_tree(&t, &components))
            } else {
                None
            };

            // 文件在两版本中均不存在，或 blob 未变化 → 跳过
            if cur_blob_id.is_none() && par_blob_id.is_none() {
                continue;
            }
            if cur_blob_id == par_blob_id {
                continue;
            }

            let is_plaintext = cur_blob_id
                .and_then(|id| self.repo.find_blob(id).ok())
                .map(|blob| {
                    let content = std::str::from_utf8(blob.content()).unwrap_or("");
                    !content.contains("encrypted: true")
                })
                .unwrap_or(false);

            let hash = oid.to_string();
            results.push(NoteCommitInfo {
                short_hash: hash[..hash.len().min(7)].to_string(),
                hash,
                message: commit.summary().unwrap_or("").to_string(),
                author: commit.author().name().unwrap_or("unknown").to_string(),
                timestamp: commit.time().seconds(),
                is_plaintext,
            });

            if results.len() >= 200 {
                break;
            }
        }

        Ok(results)
    }

    /// 在 git tree 中按路径段逐级定位文件，返回 blob OID。
    /// 使用 entry.name_bytes() 做精确字节匹配，避免 get_path 的 Unicode 问题。
    fn find_blob_in_tree(&self, tree: &git2::Tree<'_>, components: &[&[u8]]) -> Option<Oid> {
        if components.is_empty() {
            return None;
        }
        let name = components[0];
        for entry in tree.iter() {
            if entry.name_bytes() != name {
                continue;
            }
            if components.len() == 1 {
                // 最终文件
                return Some(entry.id());
            }
            // 中间目录：递归进入子树
            if let Ok(subtree) = self.repo.find_tree(entry.id()) {
                return self.find_blob_in_tree(&subtree, &components[1..]);
            }
        }
        None
    }

    /// 读取某次提交时该文件的完整内容（原始 markdown 文本）
    pub fn note_content_at_commit(&self, note_relative_path: &str, commit_hash: &str) -> Result<String> {
        let oid = Oid::from_str(commit_hash)
            .map_err(|e| CapabilityError::Other(format!("无效 commit hash: {e}")))?;
        let commit = self.repo.find_commit(oid)?;
        let tree = commit.tree()?;
        let components = path_components(note_relative_path);
        let blob_id = self
            .find_blob_in_tree(&tree, &components)
            .ok_or_else(|| CapabilityError::Other("该提交中不存在此文件".to_string()))?;
        let blob = self.repo.find_blob(blob_id)?;
        let content = std::str::from_utf8(blob.content())
            .map_err(|e| CapabilityError::Other(format!("内容解码失败: {e}")))?;

        Ok(content.to_string())
    }

    /// 将指定文件从所有 git 历史中清除，然后重新提交当前版本（加密版）
    ///
    /// ⚠️ 不可逆操作：会重写所有 commit hash，已有远端需 force push。
    pub fn purge_note_history(&self, note_relative_path: &str) -> Result<()> {
        let workdir = self
            .repo
            .workdir()
            .ok_or_else(|| CapabilityError::Other("bare repository 不支持".to_string()))?
            .to_path_buf();

        // 读取当前文件内容（加密版），稍后重新写入
        let abs_path = workdir.join(note_relative_path);
        let current_content = std::fs::read_to_string(&abs_path)
            .map_err(|e| CapabilityError::Other(format!("读取文件失败: {e}")))?;

        // 用 git filter-branch 将该文件从所有历史提交中抹去
        let filter_cmd = format!(
            "git rm --cached --ignore-unmatch '{}'",
            note_relative_path.replace('\'', "'\\''")
        );
        let status = Command::new("git")
            .current_dir(&workdir)
            .env("FILTER_BRANCH_SQUELCH_WARNING", "1")
            .args([
                "filter-branch",
                "--force",
                "--index-filter",
                &filter_cmd,
                "--prune-empty",
                "--tag-name-filter",
                "cat",
                "--",
                "--all",
            ])
            .status()
            .map_err(|e| CapabilityError::Other(format!("无法执行 git filter-branch: {e}")))?;

        if !status.success() {
            return Err(CapabilityError::Other(
                "git filter-branch 执行失败，请检查 git 环境".to_string(),
            ));
        }

        // 写回当前加密内容
        std::fs::write(&abs_path, &current_content)
            .map_err(|e| CapabilityError::Other(format!("写回文件失败: {e}")))?;

        // 重新暂存并提交加密版
        self.auto_commit(
            &abs_path,
            &format!("chore: 重新提交加密版（已清除明文历史） — {note_relative_path}"),
        )?;

        // 清理 reflog 和悬空对象，让旧对象真正不可达
        let _ = Command::new("git")
            .current_dir(&workdir)
            .args(["reflog", "expire", "--expire=now", "--all"])
            .status();
        let _ = Command::new("git")
            .current_dir(&workdir)
            .args(["gc", "--prune=now", "--aggressive"])
            .status();

        Ok(())
    }

    pub fn list_remotes(&self) -> Vec<(String, String)> {
        let remotes = match self.repo.remotes() {
            Ok(r) => r,
            Err(_) => return Vec::new(),
        };
        remotes
            .iter()
            .filter_map(|name| {
                let name = name?.to_string();
                if name.is_empty() {
                    return None;
                }
                let url = self
                    .repo
                    .find_remote(&name)
                    .ok()
                    .and_then(|r| r.url().map(str::to_string))
                    .unwrap_or_default();
                Some((name, url))
            })
            .collect()
    }

    pub fn set_remote(&self, name: &str, url: &str) -> Result<()> {
        self.repo.remote_set_url(name, url)?;
        Ok(())
    }

    pub fn add_remote(&self, name: &str, url: &str) -> Result<()> {
        self.repo.remote(name, url)?;
        Ok(())
    }

    /// 旧接口保留（无凭证，仅适用于无需认证的本地 bare repo）
    pub fn push(&self, remote: &str, branch: &str) -> Result<()> {
        self.push_with_cred(remote, branch, None)
    }

    /// 带凭证推送到远端
    pub fn push_with_cred(&self, remote_name: &str, branch: &str, cred: Option<&GitCred>) -> Result<()> {
        let base_url = self.remote_url(remote_name)?;
        let effective_url = inject_https_cred(&base_url, cred);

        // 临时将凭证写入 remote URL（libgit2 命名 remote 能正确识别 URL 里的 userinfo）
        // 操作完立即恢复，确保 .git/config 不残留凭证
        let url_changed = effective_url != base_url;
        if url_changed {
            self.repo.remote_set_url(remote_name, &effective_url)
                .map_err(|e| CapabilityError::Other(e.to_string()))?;
        }

        let result = self.do_push(remote_name, branch, cred);

        if url_changed {
            let _ = self.repo.remote_set_url(remote_name, &base_url);
        }
        result
    }

    fn do_push(&self, remote_name: &str, branch: &str, cred: Option<&GitCred>) -> Result<()> {
        self.do_push_inner(remote_name, branch, cred, false)
    }

    fn do_push_inner(&self, remote_name: &str, branch: &str, cred: Option<&GitCred>, force: bool) -> Result<()> {
        let mut remote = self.repo.find_remote(remote_name)
            .map_err(|e| CapabilityError::Other(format!("remote not found: {e}")))?;
        let callbacks = full_callbacks(cred);
        let mut opts = git2::PushOptions::new();
        opts.remote_callbacks(callbacks);
        let prefix = if force { "+" } else { "" };
        let refspec = format!("{prefix}refs/heads/{branch}:refs/heads/{branch}");
        remote.push(&[&refspec], Some(&mut opts))
            .map_err(|e| CapabilityError::Other(format!("push failed: {e}")))
    }

    pub fn force_push_with_cred(&self, remote_name: &str, branch: &str, cred: Option<&GitCred>) -> Result<()> {
        let base_url = self.remote_url(remote_name)?;
        let effective_url = inject_https_cred(&base_url, cred);

        let url_changed = effective_url != base_url;
        if url_changed {
            self.repo.remote_set_url(remote_name, &effective_url)
                .map_err(|e| CapabilityError::Other(e.to_string()))?;
        }

        let result = self.do_push_inner(remote_name, branch, cred, true);

        if url_changed {
            let _ = self.repo.remote_set_url(remote_name, &base_url);
        }
        result
    }

    /// Fetch 远端最新（更新 refs/remotes/{remote}/{branch}）
    pub fn fetch(&self, remote_name: &str, branch: &str, cred: Option<&GitCred>) -> Result<()> {
        let base_url = self.remote_url(remote_name)?;
        let effective_url = inject_https_cred(&base_url, cred);

        let url_changed = effective_url != base_url;
        if url_changed {
            self.repo.remote_set_url(remote_name, &effective_url)
                .map_err(|e| CapabilityError::Other(e.to_string()))?;
        }

        let result = self.do_fetch(remote_name, branch, cred);

        if url_changed {
            let _ = self.repo.remote_set_url(remote_name, &base_url);
        }
        result
    }

    fn do_fetch(&self, remote_name: &str, branch: &str, cred: Option<&GitCred>) -> Result<()> {
        let mut remote = self.repo.find_remote(remote_name)
            .map_err(|e| CapabilityError::Other(format!("remote not found: {e}")))?;
        let callbacks = full_callbacks(cred);
        let mut fo = git2::FetchOptions::new();
        fo.remote_callbacks(callbacks);
        let refspec = format!("refs/heads/{branch}:refs/remotes/{remote_name}/{branch}");
        remote.fetch(&[&refspec], Some(&mut fo), None)
            .map_err(|e| CapabilityError::Other(format!("fetch failed: {e}")))
    }

    fn remote_url(&self, remote_name: &str) -> Result<String> {
        let remote = self.repo.find_remote(remote_name)
            .map_err(|e| CapabilityError::Other(format!("remote not found: {e}")))?;
        Ok(remote.url().unwrap_or("").to_string())
    }

    /// 本地 ahead 于远端的提交数
    fn count_behind_remote(&self, branch: &str, remote_name: &str) -> Option<usize> {
        let remote_ref = format!("refs/remotes/{remote_name}/{branch}");
        let remote_oid = self.repo.refname_to_id(&remote_ref).ok()?;
        let head = self.repo.head().ok()?;
        let local_oid = head.peel_to_commit().ok()?.id();
        let (_, behind) = self.repo.graph_ahead_behind(local_oid, remote_oid).ok()?;
        Some(behind)
    }

    /// Fetch + Merge + Push：一键同步
    ///
    /// 策略：
    /// 1. 提交所有本地未提交变更（带时间戳消息）
    /// 2. Fetch 远端
    /// 3. 若远端无新提交 → 直接 push
    /// 4. 若远端有新提交：
    ///    a. fast-forward → move HEAD
    ///    b. 需 merge → auto-merge，冲突文件以"local wins"解决
    /// 5. Push
    pub fn sync(&self, remote_name: &str, branch: &str, cred: Option<&GitCred>) -> Result<SyncResult> {
        // ① 提交未保存的本地变更
        let workdir = self.repo.workdir()
            .ok_or_else(|| CapabilityError::Other("bare repo not supported".into()))?
            .to_path_buf();

        let pushed_pre = self.count_ahead().unwrap_or(0);
        if let Ok(status) = self.status() {
            if status.staged + status.modified + status.untracked > 0 {
                let now = chrono::Local::now().format("%Y-%m-%d %H:%M");
                let _ = self.commit_all(&workdir, &format!("auto-commit {now}"));
            }
        }
        let pushed_after = self.count_ahead().unwrap_or(0);
        let local_commits = pushed_after.max(pushed_pre);

        // ② Fetch
        self.fetch(remote_name, branch, cred)?;

        // ③ 检查 remote ref 是否存在（首次推送时可能没有）
        let remote_ref = format!("refs/remotes/{remote_name}/{branch}");
        let remote_oid = match self.repo.refname_to_id(&remote_ref) {
            Ok(oid) => oid,
            Err(_) => {
                // 首次推送，remote 还没有这个分支
                self.push_with_cred(remote_name, branch, cred)?;
                return Ok(SyncResult {
                    pushed: local_commits,
                    pulled: 0,
                    auto_resolved: vec![],
                    message: format!("首次推送 {local_commits} 个提交到 {remote_name}/{branch}"),
                });
            }
        };

        let fetch_commit = self.repo.find_annotated_commit(remote_oid)
            .map_err(|e| CapabilityError::Other(e.to_string()))?;

        let (analysis, _) = self.repo.merge_analysis(&[&fetch_commit])
            .map_err(|e| CapabilityError::Other(e.to_string()))?;

        let pulled;
        let mut auto_resolved = vec![];

        if analysis.is_up_to_date() {
            // 本地已是最新，只推
            pulled = 0;
        } else if analysis.is_fast_forward() || analysis.is_unborn() {
            // Fast-forward：直接移动 HEAD
            let behind = self.count_behind_remote(branch, remote_name).unwrap_or(0);
            let refname = format!("refs/heads/{branch}");
            self.repo
                .find_reference(&refname)
                .map_err(|e| CapabilityError::Other(e.to_string()))?
                .set_target(remote_oid, "fast-forward sync")
                .map_err(|e| CapabilityError::Other(e.to_string()))?;
            self.repo
                .set_head(&refname)
                .map_err(|e| CapabilityError::Other(e.to_string()))?;
            self.repo
                .checkout_head(Some(git2::build::CheckoutBuilder::default().force()))
                .map_err(|e| CapabilityError::Other(e.to_string()))?;
            pulled = behind;
        } else {
            // Normal merge 需要三方合并
            let behind = self.count_behind_remote(branch, remote_name).unwrap_or(0);
            self.repo
                .merge(&[&fetch_commit], None, None)
                .map_err(|e| CapabilityError::Other(format!("merge failed: {e}")))?;

            let mut index = self.repo.index()
                .map_err(|e| CapabilityError::Other(e.to_string()))?;

            if index.has_conflicts() {
                // 以 local wins 解决所有冲突：将 our blob 写回 workdir + 重新 add
                let conflict_entries: Vec<(String, git2::Oid)> = index
                    .conflicts()
                    .map_err(|e: git2::Error| CapabilityError::Other(e.to_string()))?
                    .filter_map(|c| c.ok())
                    .filter_map(|c| {
                        c.our.map(|e| {
                            (String::from_utf8_lossy(&e.path).into_owned(), e.id)
                        })
                    })
                    .collect();

                for (path_str, blob_id) in &conflict_entries {
                    let abs_path = workdir.join(path_str);
                    if let Ok(blob) = self.repo.find_blob(*blob_id) {
                        let _ = std::fs::write(&abs_path, blob.content());
                    }
                    index.add_path(Path::new(path_str)).ok();
                }
                index.write()
                    .map_err(|e| CapabilityError::Other(e.to_string()))?;
                auto_resolved = conflict_entries.into_iter().map(|(p, _)| p).collect();
            }

            // 创建 merge commit
            let tree_id = index.write_tree()
                .map_err(|e| CapabilityError::Other(e.to_string()))?;
            let tree = self.repo.find_tree(tree_id)
                .map_err(|e| CapabilityError::Other(e.to_string()))?;
            let sig = self.make_signature()?;
            let head_commit = self.repo.head()
                .map_err(|e| CapabilityError::Other(e.to_string()))?
                .peel_to_commit()
                .map_err(|e| CapabilityError::Other(e.to_string()))?;
            let remote_commit = self.repo.find_commit(remote_oid)
                .map_err(|e| CapabilityError::Other(e.to_string()))?;
            self.repo
                .commit(
                    Some("HEAD"),
                    &sig,
                    &sig,
                    &format!("merge: sync with {remote_name}/{branch}"),
                    &tree,
                    &[&head_commit, &remote_commit],
                )
                .map_err(|e| CapabilityError::Other(e.to_string()))?;

            // 清理 merge 状态
            self.repo.cleanup_state()
                .map_err(|e| CapabilityError::Other(e.to_string()))?;
            pulled = behind;
        }

        // ④ Push
        let local_ahead = self.count_ahead().unwrap_or(0);
        if local_ahead > 0 {
            self.push_with_cred(remote_name, branch, cred)?;
        }

        Ok(SyncResult {
            pushed: local_ahead,
            pulled,
            auto_resolved,
            message: format!("↑{local_ahead} ↓{pulled}"),
        })
    }
}

fn path_components(path: &str) -> Vec<&[u8]> {
    path.split('/').map(str::as_bytes).collect()
}

/// 将 HTTPS 凭证注入 URL（避免 libgit2 HTTP transport 回调不可靠问题）
/// SSH URL 原样返回
fn inject_https_cred(url: &str, cred: Option<&GitCred>) -> String {
    let (username, password) = match cred {
        Some(GitCred::HttpsToken(token)) => ("token".to_string(), token.clone()),
        Some(GitCred::HttpsUserPass { username, password }) => (username.clone(), password.clone()),
        _ => return url.to_string(), // SSH：不修改 URL
    };

    // 只处理 http:// 和 https:// scheme
    if let Some(pos) = url.find("://") {
        let scheme = &url[..pos + 3];
        let rest = &url[pos + 3..];
        // 去掉已有 userinfo（@之前的部分）
        let host_path = if let Some(at) = rest.find('@') {
            &rest[at + 1..]
        } else {
            rest
        };
        format!(
            "{}{}:{}@{}",
            scheme,
            url_encode(&username),
            url_encode(&password),
            host_path
        )
    } else {
        url.to_string()
    }
}

/// 对 URL userinfo 部分做 percent-encoding（RFC 3986 unreserved chars 保持原样）
fn url_encode(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for b in s.bytes() {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9'
            | b'-' | b'_' | b'.' | b'~' => out.push(b as char),
            _ => out.push_str(&format!("%{b:02X}")),
        }
    }
    out
}

/// 构建完整的 RemoteCallbacks（HTTPS + SSH 均处理）
/// HTTPS 凭证已通过 URL 注入，此处作为兜底；SSH 必须走回调
fn full_callbacks(cred: Option<&GitCred>) -> git2::RemoteCallbacks<'static> {
    let mut callbacks = git2::RemoteCallbacks::new();
    let cred_clone = cred.cloned();
    let mut attempts = 0u8;
    callbacks.credentials(move |_url, username_from_url, _allowed| {
        attempts += 1;
        if attempts > 2 {
            return Err(git2::Error::new(
                git2::ErrorCode::Auth,
                git2::ErrorClass::Callback,
                "authentication failed after multiple attempts",
            ));
        }
        let url_username = username_from_url.unwrap_or("git");
        match &cred_clone {
            Some(GitCred::HttpsToken(token)) => {
                git2::Cred::userpass_plaintext(url_username, token)
            }
            Some(GitCred::HttpsUserPass { username, password }) => {
                git2::Cred::userpass_plaintext(username, password)
            }
            Some(GitCred::SshKeyFile(path)) => {
                git2::Cred::ssh_key(url_username, None, path, None)
            }
            Some(GitCred::SshAgent) | None => {
                git2::Cred::ssh_key_from_agent(url_username)
            }
        }
    });
    callbacks
}

fn status_label(status: git2::Status) -> &'static str {
    if status.intersects(git2::Status::INDEX_DELETED | git2::Status::WT_DELETED) {
        "deleted"
    } else if status.intersects(git2::Status::INDEX_NEW | git2::Status::WT_NEW) {
        "added"
    } else if status.intersects(git2::Status::INDEX_MODIFIED | git2::Status::WT_MODIFIED) {
        "modified"
    } else {
        "staged"
    }
}

#[cfg(test)]
mod tests {
    use std::fs;
    use std::time::{SystemTime, UNIX_EPOCH};

    use super::GitStorage;

    #[test]
    fn sync_config_is_local_to_each_repository() {
        let root = std::env::temp_dir().join(format!("trilobite-sync-config-{}-{}", std::process::id(), SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos()));
        let a = GitStorage::open_or_init(&root.join("a")).unwrap();
        let b = GitStorage::open_or_init(&root.join("b")).unwrap();
        let b_before = b.sync_config().unwrap();
        a.set_sync_config("upstream", "release-a").unwrap();
        assert_eq!(a.sync_config().unwrap(), ("upstream".into(), "release-a".into()));
        assert_eq!(b.sync_config().unwrap(), b_before);
        b.set_sync_config("origin", "release-b").unwrap();
        assert_eq!(a.sync_config().unwrap().1, "release-a");
        assert_eq!(b.sync_config().unwrap().1, "release-b");
        drop(a);
        drop(b);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn sync_config_uses_repository_tracking_defaults_and_rejects_invalid_branch() {
        let root = std::env::temp_dir().join(format!("trilobite-sync-tracking-{}-{}", std::process::id(), SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos()));
        let git = GitStorage::open_or_init(&root).unwrap();
        git.repo.set_head("refs/heads/develop").unwrap();
        let mut config = git.repo.config().unwrap().open_level(git2::ConfigLevel::Local).unwrap();
        config.set_str("branch.develop.remote", "upstream").unwrap();
        config.set_str("branch.develop.merge", "refs/heads/integration").unwrap();
        assert_eq!(git.sync_config().unwrap(), ("upstream".into(), "integration".into()));
        assert!(git.set_sync_config("origin", "bad..branch").is_err());
        assert_eq!(git.sync_config().unwrap().1, "integration");
        drop(config);
        drop(git);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn note_git_history_supports_cjk_markdown_paths() {
        let unique = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let repo_dir = std::env::temp_dir().join(format!("tlb-git-history-{unique}"));
        fs::create_dir_all(&repo_dir).unwrap();
        let repo_dir = repo_dir.canonicalize().unwrap();

        let git = GitStorage::open_or_init(&repo_dir).unwrap();
        let note_path = repo_dir.join("测试加密.md");

        fs::write(&note_path, "---\nencrypted: false\n---\n\n明文内容").unwrap();
        let plaintext_hash = git.auto_commit(&note_path, "plaintext").unwrap();

        fs::write(&note_path, "---\nencrypted: true\n---\n\nciphertext").unwrap();
        git.auto_commit(&note_path, "encrypted").unwrap();

        let commits = git.note_git_log("测试加密.md").unwrap();
        assert_eq!(commits.len(), 2);
        assert!(!commits[0].is_plaintext);
        assert!(commits[1].is_plaintext);

        let historical = git
            .note_content_at_commit("测试加密.md", &plaintext_hash)
            .unwrap();
        assert!(historical.contains("明文内容"));

        drop(git);
        fs::remove_dir_all(repo_dir).unwrap();
    }

    /// 回归：status().files 必须收录非 .md 的源码/配置改动，
    /// 否则 Files 侧栏"更改"列表会错误显示为空。
    #[test]
    fn status_lists_non_markdown_files_and_diff_both_sides() {
        let unique = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let repo_dir = std::env::temp_dir().join(format!("tlb-git-status-{unique}"));
        fs::create_dir_all(&repo_dir).unwrap();
        let repo_dir = repo_dir.canonicalize().unwrap();

        let git = GitStorage::open_or_init(&repo_dir).unwrap();
        let src = repo_dir.join("main.rs");
        fs::write(&src, "fn main() {}\n").unwrap();
        git.auto_commit(&src, "init rs").unwrap();

        // 修改源码文件 + 新增未跟踪文件
        fs::write(&src, "fn main() { println!(\"hi\"); }\n").unwrap();
        fs::write(repo_dir.join("new.tsx"), "export const A = 1;\n").unwrap();

        let status = git.status().unwrap();
        let paths: Vec<&str> = status.files.iter().map(|f| f.path.as_str()).collect();
        assert!(
            paths.contains(&"main.rs"),
            "modified .rs must be listed, got {paths:?}"
        );
        assert!(
            paths.contains(&"new.tsx"),
            "untracked non-md must be listed, got {paths:?}"
        );

        // 修改文件：两侧都有内容
        let diff = git.file_diff("main.rs").unwrap();
        assert_eq!(diff.status, "modified");
        assert!(diff.old_content.as_deref().unwrap().contains("fn main"));
        assert!(diff.new_content.as_deref().unwrap().contains("println"));

        // 新增文件：HEAD 侧为空
        let added = git.file_diff("new.tsx").unwrap();
        assert_eq!(added.status, "added");
        assert!(added.old_content.is_none());
        assert!(added.new_content.is_some());

        drop(git);
        fs::remove_dir_all(repo_dir).unwrap();
    }
}
