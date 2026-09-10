use trilobite_capability::{decrypt_with_key, NoteCommitInfo};
use tauri::State;

use crate::state::AppState;

/// 查询某篇笔记的 git 提交历史，并标记每次提交是否包含明文内容
#[tauri::command]
pub fn get_note_git_log(id: String, state: State<'_, AppState>) -> Result<Vec<NoteCommitInfo>, String> {
    let vault = state.vault.lock().unwrap();
    let relative_path = note_relative_path(&id);
    vault.git.note_git_log(&relative_path).map_err(|e| e.to_string())
}

/// 读取某次提交时笔记文件的原始内容，若笔记已加密且密钥在内存中则自动解密
#[tauri::command]
pub fn get_note_content_at_commit(
    id: String,
    commit_hash: String,
    state: State<'_, AppState>,
) -> Result<String, String> {
    let vault = state.vault.lock().unwrap();
    let relative_path = note_relative_path(&id);
    let raw = vault.git.note_content_at_commit(&relative_path, &commit_hash).map_err(|e| e.to_string())?;

    // 检查当前笔记是否加密，若是且密钥在内存中则尝试解密
    let path = vault.fs.id_to_path(&id);
    let current_note = vault.fs.read_note(&path).map_err(|e| e.to_string())?;
    drop(vault);

    if !current_note.front_matter.encrypted {
        return Ok(raw);
    }

    let key_copy = state.encryption_keys.lock().unwrap().get(&id).copied();
    let key = match key_copy {
        Some(k) => k,
        None => return Ok(raw), // 密钥不在内存中，返回原始密文
    };

    // 解析历史提交内容的前置元数据
    let (fm_yaml, body) = if let Some(rest) = raw.strip_prefix("---\n") {
        if let Some(end) = rest.find("\n---\n") {
            (rest[..end].to_string(), rest[end + 5..].trim().to_string())
        } else {
            return Ok(raw);
        }
    } else {
        return Ok(raw);
    };

    // 提取 encrypted_nonce
    let fm: serde_yaml::Value = serde_yaml::from_str(&fm_yaml).map_err(|e| e.to_string())?;
    let nonce_b64 = fm
        .get("encrypted_nonce")
        .and_then(|v| v.as_str())
        .ok_or("历史版本缺少 encrypted_nonce")?;

    // 解密
    let plaintext = decrypt_with_key(&body, nonce_b64, &key, &id).map_err(|e| e.to_string())?;
    let parsed: serde_json::Value = serde_json::from_str(&plaintext).map_err(|e| e.to_string())?;
    let decrypted_body = parsed["body"].as_str().unwrap_or("").to_string();

    // 重构 markdown：front matter + 解密后的正文
    let mut result = String::with_capacity(fm_yaml.len() + decrypted_body.len() + 20);
    result.push_str("---\n");
    result.push_str(&fm_yaml);
    result.push_str("\n---\n\n");
    result.push_str(&decrypted_body);
    Ok(result)
}

/// 将笔记从所有 git 历史中清除并重新提交当前加密版本（不可逆）
#[tauri::command]
pub fn purge_note_git_history(id: String, state: State<'_, AppState>) -> Result<(), String> {
    let vault = state.vault.lock().unwrap();
    let relative_path = note_relative_path(&id);
    vault.git.purge_note_history(&relative_path).map_err(|e| e.to_string())
}

fn note_relative_path(id: &str) -> String {
    let id = id.trim_start_matches('/');
    if id.ends_with(".md") {
        id.to_string()
    } else {
        format!("{id}.md")
    }
}

#[cfg(test)]
mod tests {
    use super::note_relative_path;

    #[test]
    fn note_relative_path_does_not_duplicate_markdown_extension() {
        assert_eq!(note_relative_path("测试加密.md"), "测试加密.md");
        assert_eq!(note_relative_path("ABC/测试加密.md"), "ABC/测试加密.md");
    }

    #[test]
    fn note_relative_path_supports_legacy_ids_without_extension() {
        assert_eq!(note_relative_path("测试加密"), "测试加密.md");
        assert_eq!(note_relative_path("/ABC/测试加密"), "ABC/测试加密.md");
    }
}
