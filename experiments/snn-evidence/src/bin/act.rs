//! JSONL policy worker. The caller owns read-only tool execution and authorization.
use serde::Deserialize;
use std::{
    io::{self, BufRead, Write},
    path::PathBuf,
};
use trilobite_snn_evidence::{Observation, Policy, Result};

#[derive(Deserialize)]
struct Request {
    new_task: bool,
    observation: Observation,
}

fn main() -> Result<()> {
    let path = PathBuf::from(
        std::env::args()
            .nth(1)
            .ok_or("usage: act ABSOLUTE_CHECKPOINT < requests.jsonl")?,
    );
    if !path.is_absolute() {
        return Err("checkpoint path must be absolute".into());
    }
    let mut policy = Policy::load(&path)?;
    let mut stdout = io::stdout().lock();
    for line in io::stdin().lock().lines() {
        let request: Request = serde_json::from_str(&line?)?;
        if request.new_task {
            policy.reset_task();
        }
        let id = policy.choose(&request.observation)?;
        writeln!(
            stdout,
            "{}",
            serde_json::json!({"candidate_id":id,"generation":policy.checkpoint.generation})
        )?;
        stdout.flush()?;
    }
    Ok(())
}
