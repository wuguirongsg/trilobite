use serde::Serialize;
use std::{fs, path::PathBuf, time::Instant};
use trilobite_snn_evidence::{
    DecisionPolicy, LinearPolicy, Policy, Result,
    environment::{Family, Outcome, Scenario},
};

#[derive(Serialize)]
struct Evaluation {
    phase: String,
    project_success: usize,
    web_success: usize,
    each_family_total: usize,
    cached_no_extra_tools: usize,
    cached_total: usize,
    outcomes: Vec<Outcome>,
}

#[derive(Serialize)]
struct Run {
    seed: u64,
    mode: String,
    evaluations: Vec<Evaluation>,
    restart_identical: Option<bool>,
    input_changed: bool,
    recurrence_changed: bool,
    elapsed_seconds: f64,
}

fn evaluate(policy: &mut impl DecisionPolicy, phase: &str) -> Result<Evaluation> {
    // Validation groups. Never train or choose hyperparameters on a later blind set.
    let mut outcomes = vec![];
    for family in [Family::Project, Family::Web] {
        for group in 6..8 {
            for variant in 0..5 {
                outcomes.push(Scenario::new(family, group, variant).run(policy)?);
            }
        }
    }
    Ok(Evaluation {
        phase: phase.into(),
        each_family_total: 10,
        project_success: outcomes[..10].iter().filter(|o| o.success).count(),
        web_success: outcomes[10..].iter().filter(|o| o.success).count(),
        cached_no_extra_tools: outcomes
            .iter()
            .filter(|o| o.cached && o.actions == ["ready"])
            .count(),
        cached_total: outcomes.iter().filter(|o| o.cached).count(),
        outcomes,
    })
}

fn main() -> Result<()> {
    let output = PathBuf::from(
        std::env::args()
            .nth(1)
            .ok_or("usage: trilobite-snn-evidence ABSOLUTE_OUTPUT_DIRECTORY [seed-count]")?,
    );
    if !output.is_absolute() {
        return Err("output directory must be absolute".into());
    }
    fs::create_dir_all(&output)?;
    let seeds: u64 = std::env::args().nth(2).unwrap_or("5".into()).parse()?;
    if !(1..=100).contains(&seeds) {
        return Err("seed-count must be 1..100".into());
    }
    fs::write(
        output.join("metadata.json"),
        serde_json::to_vec_pretty(&serde_json::json!({
            "status": "experimental_validation_only", "teacher": "fixture_oracle_not_llm",
            "tools": "in_memory_replay_not_real_files_or_network", "blind_test_run": false,
            "train_groups": [0,1,2,3,4,5], "validation_groups": [6,7], "variants": 5,
            "training_episodes_per_phase": 200, "replay_capacity": 30,
            "learning_rate": 0.15, "encoder": "lexical-fnv-action-cross-v1",
            "input": 256, "hidden": 64, "ticks": 6, "max_actions": 6,
            "component": "oxicuda-snn=0.5.5", "inference_llm_calls": 0
        }))?,
    )?;
    let mut runs = vec![];
    for seed in 1..=seeds {
        for mode in ["frozen", "readout", "plastic", "no_replay"] {
            let start = Instant::now();
            let mut policy = Policy::new(seed);
            let original = policy.checkpoint.clone();
            let mut evaluations = vec![evaluate(&mut policy, "T0")?];
            for (phase, family) in [("T1", Family::Project), ("T2", Family::Web)] {
                for episode in 0..200 {
                    let demo = Scenario::new(family, episode % 6, episode % 5).demonstrate()?;
                    if mode != "frozen" {
                        policy.learn(&demo, 0.15, mode != "readout")?;
                        if phase == "T2"
                            && mode != "no_replay"
                            && !policy.checkpoint.replay.is_empty()
                        {
                            let old = policy.checkpoint.replay
                                [episode % policy.checkpoint.replay.len()]
                            .clone();
                            policy.learn(&old, 0.15, mode != "readout")?;
                        }
                    }
                    // Reserve old-task replay throughout T2, avoiding silent overwrite.
                    if phase == "T1" {
                        policy.remember(demo, 30);
                    }
                }
                policy.checkpoint.parent = Some(policy.checkpoint.generation);
                policy.checkpoint.generation += 1;
                evaluations.push(evaluate(&mut policy, phase)?);
                eprintln!(
                    "seed={seed} mode={mode} {phase} project={}/10 web={}/10",
                    evaluations.last().unwrap().project_success,
                    evaluations.last().unwrap().web_success
                );
            }
            let path = output.join(format!("model-{seed}-{mode}.json"));
            policy.save(&path)?;
            let mut restored = Policy::load(&path)?;
            let before = evaluate(&mut policy, "restart")?;
            let after = evaluate(&mut restored, "restart")?;
            let restart_identical = serde_json::to_vec(&before)? == serde_json::to_vec(&after)?;
            runs.push(Run {
                seed,
                mode: mode.into(),
                evaluations,
                restart_identical: Some(restart_identical),
                input_changed: original.input_weights != policy.checkpoint.input_weights,
                recurrence_changed: original.recurrent_weights
                    != policy.checkpoint.recurrent_weights,
                elapsed_seconds: start.elapsed().as_secs_f64(),
            });
            // Persist completed runs even if a later experiment is interrupted.
            fs::write(
                output.join("results.json"),
                serde_json::to_vec_pretty(&runs)?,
            )?;
        }
        let start = Instant::now();
        let mut linear = LinearPolicy::new();
        let mut evaluations = vec![evaluate(&mut linear, "T0")?];
        let mut replay = vec![];
        for (phase, family) in [("T1", Family::Project), ("T2", Family::Web)] {
            for episode in 0..200 {
                let demo = Scenario::new(family, episode % 6, episode % 5).demonstrate()?;
                linear.learn(&demo, 0.15)?;
                if phase == "T1" {
                    replay.push(demo);
                    if replay.len() > 30 {
                        replay.remove(0);
                    }
                }
                if phase == "T2" {
                    linear.learn(&replay[episode % replay.len()], 0.15)?;
                }
            }
            evaluations.push(evaluate(&mut linear, phase)?);
        }
        runs.push(Run {
            seed,
            mode: "linear".into(),
            evaluations,
            restart_identical: None,
            input_changed: false,
            recurrence_changed: false,
            elapsed_seconds: start.elapsed().as_secs_f64(),
        });
        fs::write(
            output.join("results.json"),
            serde_json::to_vec_pretty(&runs)?,
        )?;
    }
    println!("{}", output.join("results.json").display());
    Ok(())
}
