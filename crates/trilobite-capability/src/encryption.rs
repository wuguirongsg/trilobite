use aes_gcm::{
    aead::{Aead, KeyInit, Payload},
    Aes256Gcm, Key, Nonce,
};
use argon2::{Argon2, Params, Algorithm, Version};
use base64::{engine::general_purpose::STANDARD as B64, Engine};
use rand::RngCore;

use crate::error::{Result, CapabilityError};

const NONCE_LEN: usize = 12;
const SALT_LEN: usize = 16;

pub struct EncryptedPayload {
    pub ciphertext_b64: String,
    pub nonce_b64: String,
    pub salt_b64: String,
    /// 派生出的 AES key，供调用方直接存入内存（避免重复跑 Argon2）
    pub derived_key: [u8; 32],
}

/// 将明文 + note_id（AAD）用密码加密，返回 base64 密文、nonce、salt
pub fn encrypt(plaintext: &str, password: &str, note_id: &str) -> Result<EncryptedPayload> {
    let mut salt = [0u8; SALT_LEN];
    rand::thread_rng().fill_bytes(&mut salt);

    let key = derive_key(password, &salt)?;

    let mut nonce_bytes = [0u8; NONCE_LEN];
    rand::thread_rng().fill_bytes(&mut nonce_bytes);

    let cipher = Aes256Gcm::new(Key::<Aes256Gcm>::from_slice(&key));
    let nonce = Nonce::from_slice(&nonce_bytes);
    let payload = Payload {
        msg: plaintext.as_bytes(),
        aad: note_id.as_bytes(),
    };
    let ciphertext = cipher
        .encrypt(nonce, payload)
        .map_err(|_| CapabilityError::Other("加密失败".to_string()))?;

    Ok(EncryptedPayload {
        ciphertext_b64: B64.encode(&ciphertext),
        nonce_b64: B64.encode(&nonce_bytes),
        salt_b64: B64.encode(&salt),
        derived_key: key,
    })
}

/// 用密码解密，返回明文字符串
pub fn decrypt(
    ciphertext_b64: &str,
    nonce_b64: &str,
    salt_b64: &str,
    password: &str,
    note_id: &str,
) -> Result<String> {
    let ciphertext = B64
        .decode(ciphertext_b64)
        .map_err(|e| CapabilityError::Other(format!("base64解码失败: {e}")))?;
    let nonce_bytes = B64
        .decode(nonce_b64)
        .map_err(|e| CapabilityError::Other(format!("nonce解码失败: {e}")))?;
    let salt = B64
        .decode(salt_b64)
        .map_err(|e| CapabilityError::Other(format!("salt解码失败: {e}")))?;

    if nonce_bytes.len() != NONCE_LEN {
        return Err(CapabilityError::Other("nonce长度无效".to_string()));
    }
    if salt.len() != SALT_LEN {
        return Err(CapabilityError::Other("salt长度无效".to_string()));
    }

    let key = derive_key(password, &salt)?;
    let cipher = Aes256Gcm::new(Key::<Aes256Gcm>::from_slice(&key));
    let nonce = Nonce::from_slice(&nonce_bytes);
    let payload = Payload {
        msg: &ciphertext,
        aad: note_id.as_bytes(),
    };
    let plaintext = cipher
        .decrypt(nonce, payload)
        .map_err(|_| CapabilityError::Other("密码错误或数据已损坏".to_string()))?;

    String::from_utf8(plaintext).map_err(|e| CapabilityError::Other(format!("UTF-8解码失败: {e}")))
}

/// 用已知 AES key（32字节）直接加密，不派生密钥，返回 (ciphertext_b64, nonce_b64)
/// 适用于保存加密笔记：key 已在内存中，无需重新输密码
pub fn encrypt_with_raw_key(plaintext: &str, key: &[u8; 32], note_id: &str) -> Result<(String, String)> {
    let mut nonce_bytes = [0u8; NONCE_LEN];
    rand::thread_rng().fill_bytes(&mut nonce_bytes);

    let cipher = Aes256Gcm::new(Key::<Aes256Gcm>::from_slice(key));
    let nonce = Nonce::from_slice(&nonce_bytes);
    let payload = Payload {
        msg: plaintext.as_bytes(),
        aad: note_id.as_bytes(),
    };
    let ciphertext = cipher
        .encrypt(nonce, payload)
        .map_err(|_| CapabilityError::Other("加密失败".to_string()))?;

    Ok((B64.encode(&ciphertext), B64.encode(&nonce_bytes)))
}

/// 用已知 AES key（32字节）直接解密，跳过密钥派生
pub fn decrypt_with_key(
    ciphertext_b64: &str,
    nonce_b64: &str,
    key: &[u8; 32],
    note_id: &str,
) -> Result<String> {
    let ciphertext = B64
        .decode(ciphertext_b64)
        .map_err(|e| CapabilityError::Other(format!("base64解码失败: {e}")))?;
    let nonce_bytes = B64
        .decode(nonce_b64)
        .map_err(|e| CapabilityError::Other(format!("nonce解码失败: {e}")))?;
    if nonce_bytes.len() != NONCE_LEN {
        return Err(CapabilityError::Other("nonce长度无效".to_string()));
    }
    let cipher = Aes256Gcm::new(Key::<Aes256Gcm>::from_slice(key));
    let nonce = Nonce::from_slice(&nonce_bytes);
    let payload = Payload {
        msg: &ciphertext,
        aad: note_id.as_bytes(),
    };
    let plaintext = cipher
        .decrypt(nonce, payload)
        .map_err(|_| CapabilityError::Other("密码错误或数据已损坏".to_string()))?;
    String::from_utf8(plaintext).map_err(|e| CapabilityError::Other(format!("UTF-8解码失败: {e}")))
}

/// 从已知 salt 派生 AES key（用于已知 key 的快速验证/解密）
pub fn derive_key_from_salt_b64(password: &str, salt_b64: &str) -> Result<[u8; 32]> {
    let salt = B64
        .decode(salt_b64)
        .map_err(|e| CapabilityError::Other(format!("salt解码失败: {e}")))?;
    if salt.len() != SALT_LEN {
        return Err(CapabilityError::Other("salt长度无效".to_string()));
    }
    derive_key(password, &salt)
}

fn derive_key(password: &str, salt: &[u8]) -> Result<[u8; 32]> {
    let params = Params::new(65536, 3, 1, Some(32))
        .map_err(|e| CapabilityError::Other(format!("Argon2参数错误: {e}")))?;
    let argon2 = Argon2::new(Algorithm::Argon2id, Version::V0x13, params);
    let mut key = [0u8; 32];
    argon2
        .hash_password_into(password.as_bytes(), salt, &mut key)
        .map_err(|e| CapabilityError::Other(format!("密钥派生失败: {e}")))?;
    Ok(key)
}
