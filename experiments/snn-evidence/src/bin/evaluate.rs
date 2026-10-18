//! Local replay evaluator; never executes tools or modifies a checkpoint.
use std::{fs, path::PathBuf};
use trilobite_snn_evidence::{Demonstration, Policy, Result};
fn main() -> Result<()> {
    let args: Vec<_> = std::env::args().collect();
    if args.len() != 3 {
        return Err("usage: evaluate ABSOLUTE_CHECKPOINT ABSOLUTE_DEMOS_JSON".into());
    }
    let paths: Vec<_> = args[1..].iter().map(PathBuf::from).collect();
    if paths.iter().any(|p| !p.is_absolute()) {
        return Err("paths must be absolute".into());
    }
    let mut policy = Policy::load(&paths[0])?;
    let demos: Vec<Demonstration> = serde_json::from_slice(&fs::read(&paths[1])?)?;
    let mut correct = Vec::new();
    for demo in demos {
        policy.reset_task();
        for (obs, expected) in demo.steps {
            correct.push(policy.choose(&obs)? == expected);
        }
    }
    println!("{}", serde_json::json!({"correct":correct}));
    Ok(())
}
