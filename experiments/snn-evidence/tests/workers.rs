use std::{
    fs,
    io::Write,
    process::{Command, Stdio},
};
use trilobite_snn_evidence::{
    Policy, Result,
    environment::{Family, Scenario},
};

#[test]
fn worker_restores_in_fresh_process_and_incremental_training_preserves_lineage() -> Result<()> {
    let root = std::env::temp_dir().join(format!("snn-workers-{}", std::process::id()));
    fs::create_dir_all(&root)?;
    let initial = root.join("initial.json");
    let next = root.join("next.json");
    let demos_path = root.join("demos.json");
    let mut policy = Policy::new(2);
    let demo = Scenario::new(Family::Project, 1, 1).demonstrate()?;
    policy.learn(&demo, 0.15, true)?;
    policy.remember(demo.clone(), 30);
    policy.save(&initial)?;
    let observation = Scenario::new(Family::Project, 7, 1).observation();
    policy.reset_task();
    let expected = policy.choose(&observation)?;
    let mut worker = Command::new(env!("CARGO_BIN_EXE_act"))
        .arg(&initial)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()?;
    writeln!(
        worker.stdin.take().unwrap(),
        "{}",
        serde_json::json!({"new_task":true,"observation":observation})
    )?;
    let output = worker.wait_with_output()?;
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let response: serde_json::Value = serde_json::from_slice(&output.stdout)?;
    assert_eq!(response["candidate_id"], expected);
    fs::write(&demos_path, serde_json::to_vec(&vec![demo])?)?;
    let output = Command::new(env!("CARGO_BIN_EXE_train"))
        .args([&initial, &demos_path, &next])
        .output()?;
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let restored = Policy::load(&next)?;
    assert_eq!(restored.checkpoint.parent, Some(0));
    assert_eq!(restored.checkpoint.generation, 1);
    assert_ne!(
        restored.checkpoint.input_weights,
        policy.checkpoint.input_weights
    );
    assert_eq!(restored.checkpoint.replay.len(), 2);
    fs::remove_dir_all(root)?;
    Ok(())
}
