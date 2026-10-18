//! Explicit cold-start checkpoint; never replace an active model implicitly.
use std::path::PathBuf;
use trilobite_snn_evidence::{Policy, Result};

fn main() -> Result<()> {
    let path = PathBuf::from(
        std::env::args()
            .nth(1)
            .ok_or("usage: init ABSOLUTE_NEW_CHECKPOINT")?,
    );
    if path.exists() {
        return Err("refusing to overwrite an existing checkpoint".into());
    }
    Policy::new(2).save(&path)
}
