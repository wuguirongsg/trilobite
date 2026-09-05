//! Generate an Ed25519 key pair for the release secret store.
//!
//! This command deliberately prints the private key once and never writes it.
//! Run it only in a trusted terminal, put the private value in CI Secrets, and
//! put the public value in the release build environment.

use base64::{engine::general_purpose::STANDARD, Engine as _};
use ring::rand::SystemRandom;
use ring::signature::{Ed25519KeyPair, KeyPair};

fn main() -> Result<(), String> {
    let pkcs8 = Ed25519KeyPair::generate_pkcs8(&SystemRandom::new())
        .map_err(|_| "生成 Ed25519 私钥失败".to_string())?;
    let key_pair = Ed25519KeyPair::from_pkcs8(pkcs8.as_ref())
        .map_err(|_| "读取刚生成的 Ed25519 私钥失败".to_string())?;
    println!(
        "INKNOTE_RUNTIME_MANIFEST_SIGNING_KEY_B64={}",
        STANDARD.encode(pkcs8.as_ref())
    );
    println!(
        "INKNOTE_RUNTIME_MANIFEST_PUBLIC_KEY_B64={}",
        STANDARD.encode(key_pair.public_key().as_ref())
    );
    Ok(())
}
