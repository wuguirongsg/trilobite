//! Incremental supervised learner for externally supplied, audited trajectories.
use std::{fs, path::PathBuf};
use trilobite_snn_evidence::{Demonstration, Policy, Result};

fn main() -> Result<()> {
    let args: Vec<_> = std::env::args().collect();
    if args.len() != 4 {
        return Err(
            "usage: train ABSOLUTE_CHECKPOINT ABSOLUTE_DEMOS_JSON ABSOLUTE_OUTPUT_CHECKPOINT"
                .into(),
        );
    }
    let paths: Vec<_> = args[1..].iter().map(PathBuf::from).collect();
    if paths.iter().any(|p| !p.is_absolute()) {
        return Err("all paths must be absolute".into());
    }
    let mut policy = Policy::load(&paths[0])?;
    let demos: Vec<Demonstration> = serde_json::from_slice(&fs::read(&paths[1])?)?;
    if demos.is_empty() || demos.iter().any(|d| d.steps.is_empty()) {
        return Err("empty demonstrations".into());
    }
    // Incremental updates, no reinitialization. Old replay is used before insertion.
    for (index, demo) in demos.iter().enumerate() {
        policy.learn(demo, 0.15, true)?;
        if !policy.checkpoint.replay.is_empty() {
            let old = policy.checkpoint.replay[index % policy.checkpoint.replay.len()].clone();
            policy.learn(&old, 0.15, true)?;
        }
    }
    for demo in demos {
        policy.remember(demo, 30);
    }
    policy.checkpoint.parent = Some(policy.checkpoint.generation);
    policy.checkpoint.generation += 1;
    policy.save(&paths[2])?;
    Ok(())
}
