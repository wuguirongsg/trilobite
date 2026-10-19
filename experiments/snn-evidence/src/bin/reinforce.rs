//! Delayed, signed credit on the exact executed SNN trajectory.
use std::{fs, path::PathBuf};
use trilobite_snn_evidence::{CreditStep, Policy, Result};

fn main() -> Result<()> {
    let paths: Vec<_> = std::env::args().skip(1).map(PathBuf::from).collect();
    if !(paths.len() == 2 || paths.len() == 3) || paths.iter().any(|p| !p.is_absolute()) {
        return Err("usage: reinforce ABS_MODEL ABS_CREDIT_JSON [ABS_OUTPUT]".into());
    }
    let mut policy = Policy::load(&paths[0])?;
    let steps: Vec<CreditStep> = serde_json::from_slice(&fs::read(&paths[1])?)?;
    if steps.is_empty() || steps.len() > 2 || steps.iter().any(|s| !(-1..=1).contains(&s.reward)) {
        return Err("invalid credit trajectory".into());
    }
    let before = policy.credit_probabilities(&steps)?;
    if paths.len() == 3 {
        policy.reinforce(&steps)?;
        policy.checkpoint.parent = Some(policy.checkpoint.generation);
        policy.checkpoint.generation += 1;
        policy.save(&paths[2])?;
    }
    let after = policy.credit_probabilities(&steps)?;
    println!("{}", serde_json::json!({"before": before, "after": after}));
    Ok(())
}
