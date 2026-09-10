use std::path::Path;

use trilobite_legacy::Note;
use trilobite_capability::{decrypt_with_key, derive_key_from_salt_b64, encrypt, encrypt_with_raw_key};
use tauri::State;

use crate::state::AppState;

use super::crud::LockedAwareNote;

pub(super) const ANNOTATION_ENC_PREFIX: &str = "INKENC1:";

/// 若批注文件内容以 INKENC1: 开头，用已有 key 解密后返回明文；否则返回 None（未加密）
pub(super) fn try_decrypt_annotation_content(
    content: &str,
    key: &[u8; 32],
    note_id: &str,
) -> Result<Option<String>, String> {
    let Some(rest) = content.strip_prefix(ANNOTATION_ENC_PREFIX) else {
        return Ok(None);
    };
    let (nonce_b64, ciphertext_b64) = rest
        .split_once('\n')
        .ok_or_else(|| "批注加密格式无效".to_string())?;
    let plaintext =
        decrypt_with_key(ciphertext_b64.trim(), nonce_b64.trim(), key, note_id)
            .map_err(|e| e.to_string())?;
    Ok(Some(plaintext))
}

fn encrypt_annotation_file(path: &Path, key: &[u8; 32], note_id: &str) -> Result<(), String> {
    if !path.exists() {
        return Ok(());
    }
    let content = std::fs::read_to_string(path).map_err(|e| e.to_string())?;
    if content.starts_with(ANNOTATION_ENC_PREFIX) {
        return Ok(());
    }
    let (ciphertext_b64, nonce_b64) =
        encrypt_with_raw_key(&content, key, note_id).map_err(|e| e.to_string())?;
    let encrypted = format!("{ANNOTATION_ENC_PREFIX}{nonce_b64}\n{ciphertext_b64}");
    let ext = path.extension().and_then(|e| e.to_str()).unwrap_or("tmp");
    let tmp = path.with_extension(format!("{ext}.tmp"));
    std::fs::write(&tmp, &encrypted).map_err(|e| e.to_string())?;
    std::fs::rename(&tmp, path).map_err(|e| {
        let _ = std::fs::remove_file(&tmp);
        e.to_string()
    })
}

fn decrypt_annotation_file_if_encrypted(
    path: &Path,
    key: &[u8; 32],
    note_id: &str,
) -> Result<(), String> {
    if !path.exists() {
        return Ok(());
    }
    let content = std::fs::read_to_string(path).map_err(|e| e.to_string())?;
    let Some(plaintext) = try_decrypt_annotation_content(&content, key, note_id)? else {
        return Ok(());
    };
    let ext = path.extension().and_then(|e| e.to_str()).unwrap_or("tmp");
    let tmp = path.with_extension(format!("{ext}.tmp"));
    std::fs::write(&tmp, &plaintext).map_err(|e| e.to_string())?;
    std::fs::rename(&tmp, path).map_err(|e| {
        let _ = std::fs::remove_file(&tmp);
        e.to_string()
    })
}

/// 加密一篇笔记，用密码派生 AES key，将正文+blocknote_content 加密写回磁盘
/// 若笔记有手写批注，批注的 JSON 和 SVG 文件同步用同一 key 加密
#[tauri::command]
pub fn encrypt_note(id: String, password: String, state: State<'_, AppState>) -> Result<(), String> {
    let vault = state.vault.lock().unwrap();
    let path = vault.fs.id_to_path(&id);
    let note = vault.fs.read_note(&path).map_err(|e| e.to_string())?;

    if note.front_matter.encrypted {
        return Err("笔记已加密".to_string());
    }

    let plaintext = serde_json::to_string(&serde_json::json!({
        "body": note.body,
        "blocknote_content": note.front_matter.blocknote_content,
    }))
    .map_err(|e| e.to_string())?;

    let payload = encrypt(&plaintext, &password, &id).map_err(|e| e.to_string())?;
    // 直接使用 encrypt() 已派生的 key，避免重复跑 Argon2
    let key = payload.derived_key;

    let mut encrypted_note = note.clone();
    encrypted_note.front_matter.encrypted = true;
    encrypted_note.front_matter.encrypted_nonce = Some(payload.nonce_b64);
    encrypted_note.front_matter.encrypted_salt = Some(payload.salt_b64);
    encrypted_note.front_matter.blocknote_content = None;
    encrypted_note.body = payload.ciphertext_b64;

    vault.fs.write_note(&encrypted_note).map_err(|e| e.to_string())?;

    // 同步加密批注文件（JSON + SVG）
    if let Some(ann) = &encrypted_note.front_matter.annotation {
        let json_abs = vault.fs.notes_dir.join(Path::new(&ann.json_path));
        let svg_abs = vault.fs.notes_dir.join(Path::new(&ann.svg_path));
        encrypt_annotation_file(&json_abs, &key, &id)?;
        encrypt_annotation_file(&svg_abs, &key, &id)?;
    }

    drop(vault);

    state.encryption_keys.lock().unwrap().insert(id, key);
    Ok(())
}

/// 解锁笔记：用密码派生 key 存入内存，返回解密后的完整笔记
#[tauri::command]
pub fn unlock_note(id: String, password: String, state: State<'_, AppState>) -> Result<LockedAwareNote, String> {
    let vault = state.vault.lock().unwrap();
    let path = vault.fs.id_to_path(&id);
    let note = vault.fs.read_note(&path).map_err(|e| e.to_string())?;
    drop(vault);

    if !note.front_matter.encrypted {
        return Ok(LockedAwareNote { note, is_locked: false });
    }

    let salt_b64 = note.front_matter.encrypted_salt.as_deref()
        .ok_or("缺少加密 salt")?;
    let key = derive_key_from_salt_b64(&password, salt_b64).map_err(|e| e.to_string())?;

    let decrypted = decrypt_note_with_key_inner(note, &key, &id)?;
    state.encryption_keys.lock().unwrap().insert(id, key);
    Ok(LockedAwareNote { note: decrypted, is_locked: false })
}

/// 锁定笔记：清除内存中的 key
#[tauri::command]
pub fn lock_note(id: String, state: State<'_, AppState>) -> Result<(), String> {
    state.encryption_keys.lock().unwrap().remove(&id);
    Ok(())
}

/// 解密笔记：用密码将加密笔记恢复为明文，写回磁盘
/// 若笔记有手写批注，批注的 JSON 和 SVG 文件同步解密恢复明文
#[tauri::command]
pub fn decrypt_note(id: String, password: String, state: State<'_, AppState>) -> Result<Note, String> {
    let vault = state.vault.lock().unwrap();
    let path = vault.fs.id_to_path(&id);
    let note = vault.fs.read_note(&path).map_err(|e| e.to_string())?;

    if !note.front_matter.encrypted {
        return Ok(note);
    }

    let salt_b64 = note.front_matter.encrypted_salt.as_deref().ok_or("缺少加密 salt")?;
    let key = derive_key_from_salt_b64(&password, salt_b64).map_err(|e| e.to_string())?;
    let plain_note = decrypt_note_with_key_inner(note.clone(), &key, &id)?;

    let mut saved = plain_note.clone();
    saved.front_matter.encrypted = false;
    saved.front_matter.encrypted_nonce = None;
    saved.front_matter.encrypted_salt = None;

    vault.fs.write_note(&saved).map_err(|e| e.to_string())?;

    // 同步解密批注文件（JSON + SVG）
    if let Some(ann) = &saved.front_matter.annotation {
        let json_abs = vault.fs.notes_dir.join(Path::new(&ann.json_path));
        let svg_abs = vault.fs.notes_dir.join(Path::new(&ann.svg_path));
        decrypt_annotation_file_if_encrypted(&json_abs, &key, &id)?;
        decrypt_annotation_file_if_encrypted(&svg_abs, &key, &id)?;
    }

    drop(vault);

    state.encryption_keys.lock().unwrap().remove(&id);
    Ok(saved)
}

/// 用内存密钥解密笔记 body（还原 body + blocknote_content）。crud 的 get_note/save_note 也复用。
pub(super) fn decrypt_note_with_key_inner(mut note: Note, key: &[u8; 32], id: &str) -> Result<Note, String> {
    let nonce_b64 = note.front_matter.encrypted_nonce.as_deref().ok_or("缺少 nonce")?;
    let plaintext = decrypt_with_key(&note.body, nonce_b64, key, id).map_err(|e| e.to_string())?;
    let parsed: serde_json::Value = serde_json::from_str(&plaintext).map_err(|e| e.to_string())?;
    note.body = parsed["body"].as_str().unwrap_or("").to_string();
    note.front_matter.blocknote_content = parsed["blocknote_content"].as_str().map(str::to_owned);
    Ok(note)
}
