//! Release-only manifest signer.
//!
//! Input is an unsigned RuntimeManifest JSON. The private PKCS#8 key is read
//! from `INKNOTE_RUNTIME_MANIFEST_SIGNING_KEY_B64` and never written to disk.

use std::env;
use std::fs;
use std::path::PathBuf;

use base64::{engine::general_purpose::STANDARD, Engine as _};
use inknote_tauri::runtime_manifest::{RuntimeManifest, SignedRuntimeManifest};
use ring::signature::{Ed25519KeyPair, KeyPair};

fn main() -> Result<(), String> {
    let mut args = env::args().skip(1);
    let input = PathBuf::from(
        args.next()
            .ok_or("usage: sign_runtime_manifest <input> <output>")?,
    );
    let output = PathBuf::from(
        args.next()
            .ok_or("usage: sign_runtime_manifest <input> <output>")?,
    );
    if args.next().is_some() {
        return Err("usage: sign_runtime_manifest <input> <output>".to_string());
    }

    let key_b64 = env::var("INKNOTE_RUNTIME_MANIFEST_SIGNING_KEY_B64")
        .map_err(|_| "缺少 INKNOTE_RUNTIME_MANIFEST_SIGNING_KEY_B64".to_string())?;
    let pkcs8 = STANDARD
        .decode(key_b64)
        .map_err(|_| "签名私钥不是有效 base64".to_string())?;
    let key_pair = Ed25519KeyPair::from_pkcs8(&pkcs8)
        .map_err(|_| "签名私钥不是有效 Ed25519 PKCS#8 数据".to_string())?;
    if let Ok(expected_public_key) = env::var("INKNOTE_RUNTIME_MANIFEST_PUBLIC_KEY_B64") {
        let actual_public_key = STANDARD.encode(key_pair.public_key().as_ref());
        if expected_public_key.trim() != actual_public_key {
            return Err("签名私钥与 INKNOTE_RUNTIME_MANIFEST_PUBLIC_KEY_B64 不匹配".to_string());
        }
    }
    let manifest: RuntimeManifest = serde_json::from_slice(
        &fs::read(&input).map_err(|error| format!("读取输入清单失败: {error}"))?,
    )
    .map_err(|error| format!("输入清单 JSON 无效: {error}"))?;

    let unsigned = SignedRuntimeManifest {
        manifest,
        signature: String::new(),
    };
    let signed = SignedRuntimeManifest {
        signature: STANDARD.encode(key_pair.sign(&unsigned.canonical_payload()?)),
        ..unsigned
    };
    fs::write(
        &output,
        serde_json::to_vec_pretty(&signed)
            .map_err(|error| format!("序列化签名清单失败: {error}"))?,
    )
    .map_err(|error| format!("写入签名清单失败: {error}"))?;

    println!(
        "public_key_b64={}",
        STANDARD.encode(key_pair.public_key().as_ref())
    );
    Ok(())
}
