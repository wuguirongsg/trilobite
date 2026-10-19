//! Experimental candidate policy. No tool routing rules or LLM calls live here.
use oxicuda_snn::{
    handle::LcgRng,
    layer::recurrent::SpikingRecurrent,
    neuron::lif::{LifConfig, ResetMode},
    training::eprop::{EligibilityTraces, EpropConfig, update_eligibility_traces},
};
use serde::{Deserialize, Serialize};
use std::{collections::BTreeSet, error::Error, fs, path::Path};

pub type Result<T> = std::result::Result<T, Box<dyn Error>>;
pub mod environment;
const INPUT: usize = 256;
const HIDDEN: usize = 64;
const TICKS: usize = 6;
const SCHEMA: u32 = 1;

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Candidate {
    /// Stable execution identity; deliberately excluded from neural features.
    pub id: String,
    pub tool: String,
    pub argument: String,
    pub description: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Observation {
    pub task: String,
    pub feedback: String,
    pub evidence: String,
    pub remaining: usize,
    pub candidates: Vec<Candidate>,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct Demonstration {
    pub steps: Vec<(Observation, String)>,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct CreditStep {
    pub observation: Observation,
    pub selected: String,
    pub reward: i8,
}

/// Plain SGD has no hidden optimizer state. Replay and its cursor are persisted.
#[derive(Clone, Serialize, Deserialize)]
pub struct Checkpoint {
    pub schema: u32,
    pub encoder: String,
    pub component: String,
    pub generation: u64,
    pub parent: Option<u64>,
    pub seed: u64,
    pub input_weights: Vec<f32>,
    pub recurrent_weights: Vec<f32>,
    pub readout: Vec<f32>,
    pub replay: Vec<Demonstration>,
    pub replay_cursor: usize,
}

pub struct Policy {
    net: SpikingRecurrent,
    pub checkpoint: Checkpoint,
}

pub trait DecisionPolicy {
    fn reset_task(&mut self);
    fn choose(&mut self, observation: &Observation) -> Result<String>;
}

impl DecisionPolicy for Policy {
    fn reset_task(&mut self) {
        Policy::reset_task(self);
    }
    fn choose(&mut self, observation: &Observation) -> Result<String> {
        Policy::choose(self, observation)
    }
}

/// Same frozen features and candidates, without spikes, recurrence, or neural state.
pub struct LinearPolicy {
    pub weights: Vec<f32>,
}

impl LinearPolicy {
    pub fn new() -> Self {
        Self {
            weights: vec![0.0; INPUT],
        }
    }

    pub fn learn(&mut self, demo: &Demonstration, rate: f32) -> Result<()> {
        for (obs, id) in &demo.steps {
            let target = obs
                .candidates
                .iter()
                .position(|c| &c.id == id)
                .ok_or("missing teacher candidate")?;
            let inputs: Vec<_> = obs.candidates.iter().map(|c| features(obs, c)).collect();
            let scores: Vec<_> = inputs.iter().map(|x| dot(x, &self.weights)).collect();
            let max = scores.iter().copied().fold(f32::NEG_INFINITY, f32::max);
            let probabilities: Vec<_> = scores.iter().map(|s| (s - max).exp()).collect();
            let sum: f32 = probabilities.iter().sum();
            let mut gradient = vec![0.0; INPUT];
            for (index, x) in inputs.iter().enumerate() {
                let error = (if index == target { 1.0 } else { 0.0 }) - probabilities[index] / sum;
                for (g, value) in gradient.iter_mut().zip(x) {
                    *g += error * value;
                }
            }
            update(&mut self.weights, &gradient, rate);
        }
        Ok(())
    }
}

impl Default for LinearPolicy {
    fn default() -> Self {
        Self::new()
    }
}

impl DecisionPolicy for LinearPolicy {
    fn reset_task(&mut self) {}
    fn choose(&mut self, observation: &Observation) -> Result<String> {
        observation
            .candidates
            .iter()
            .map(|c| (dot(&features(observation, c), &self.weights), &c.id))
            .max_by(|(a, a_id), (b, b_id)| a.total_cmp(b).then_with(|| b_id.cmp(a_id)))
            .map(|(_, id)| id.clone())
            .ok_or_else(|| "empty candidate set".into())
    }
}

struct Encoded {
    rate: Vec<f32>,
    input_trace: EligibilityTraces,
    recurrent_trace: EligibilityTraces,
    state: SpikingRecurrent,
}

fn words(text: &str) -> BTreeSet<String> {
    text.to_lowercase()
        .split(|c: char| !c.is_alphanumeric() && c != '_')
        .filter(|s| !s.is_empty())
        .map(str::to_owned)
        .collect()
}

fn hash(text: &str) -> usize {
    text.bytes()
        .fold(2166136261u32, |h, b| (h ^ b as u32).wrapping_mul(16777619)) as usize
}

/// Frozen lexical and generic relational features; no task labels or gold ids.
fn features(obs: &Observation, candidate: &Candidate) -> Vec<f32> {
    let mut x = vec![0.0; INPUT];
    x[0] = 1.0;
    let task = words(&obs.task);
    let arg = words(&format!("{} {}", candidate.argument, candidate.description));
    let evidence = words(&obs.evidence);
    let overlap = task.intersection(&arg).count() as f32 / task.len().max(1) as f32;
    let tool = &candidate.tool;
    // All actions get the same observable statistics. Their weights are learned.
    for (name, value) in [
        ("task_overlap", overlap),
        (
            "evidence_length",
            obs.evidence.len().min(1024) as f32 / 1024.0,
        ),
        ("budget", obs.remaining as f32 / 6.0),
        (
            "already_observed",
            arg.intersection(&evidence).count() as f32 / arg.len().max(1) as f32,
        ),
    ] {
        x[1 + hash(&format!("{tool}:{name}")) % (INPUT - 1)] += value;
    }
    for (namespace, text) in [
        ("task", obs.task.as_str()),
        ("feedback", obs.feedback.as_str()),
        ("evidence", obs.evidence.as_str()),
        ("argument", candidate.description.as_str()),
    ] {
        for token in words(text) {
            x[1 + hash(&format!("{namespace}:{tool}:{token}")) % (INPUT - 1)] += 0.5;
        }
    }
    x[1 + hash(tool) % (INPUT - 1)] += 1.0;
    x
}

impl Policy {
    /// Replay the actual chosen branches, never today's argmax, for delayed credit.
    pub fn credit_probabilities(&mut self, steps: &[CreditStep]) -> Result<Vec<f32>> {
        self.reset_task();
        let mut result = Vec::new();
        for step in steps {
            let encoded = step
                .observation
                .candidates
                .iter()
                .map(|c| self.encode(&step.observation, c))
                .collect::<Result<Vec<_>>>()?;
            let target = step
                .observation
                .candidates
                .iter()
                .position(|c| c.id == step.selected)
                .ok_or("missing credited candidate")?;
            let scores: Vec<_> = encoded
                .iter()
                .map(|e| dot(&e.rate, &self.checkpoint.readout))
                .collect();
            let max = scores.iter().copied().fold(f32::NEG_INFINITY, f32::max);
            let sum: f32 = scores.iter().map(|s| (s - max).exp()).sum();
            result.push((scores[target] - max).exp() / sum);
            self.net = encoded[target].state.clone();
        }
        Ok(result)
    }

    /// Bounded signed log-policy update of the spike readout. Hidden connections
    /// stay fixed during credit assignment; this is not full RL or exact e-prop.
    pub fn reinforce(&mut self, steps: &[CreditStep]) -> Result<()> {
        if steps.is_empty()
            || steps.len() > 2
            || steps.iter().any(|s| !(-1..=1).contains(&s.reward))
        {
            return Err("invalid credit trajectory".into());
        }
        self.reset_task();
        let mut gradient = vec![0.0; HIDDEN];
        for step in steps {
            let encoded = step
                .observation
                .candidates
                .iter()
                .map(|c| self.encode(&step.observation, c))
                .collect::<Result<Vec<_>>>()?;
            let target = step
                .observation
                .candidates
                .iter()
                .position(|c| c.id == step.selected)
                .ok_or("missing credited candidate")?;
            let scores: Vec<_> = encoded
                .iter()
                .map(|e| dot(&e.rate, &self.checkpoint.readout))
                .collect();
            let max = scores.iter().copied().fold(f32::NEG_INFINITY, f32::max);
            let sum: f32 = scores.iter().map(|s| (s - max).exp()).sum();
            for (index, e) in encoded.iter().enumerate() {
                let error = step.reward as f32
                    * ((if index == target { 1.0 } else { 0.0 })
                        - (scores[index] - max).exp() / sum);
                for (g, rate) in gradient.iter_mut().zip(&e.rate) {
                    *g += error * rate;
                }
            }
            self.net = encoded[target].state.clone();
        }
        // Normalize the credit direction: a saturated high-confidence policy's
        // tiny softmax gradient must not disappear into f32 rounding. The total
        // parameter step remains bounded at 0.02, including for negative credit.
        let norm = gradient.iter().map(|g| g * g).sum::<f32>().sqrt();
        if norm > 1e-9 {
            for g in &mut gradient {
                *g /= norm;
            }
            update(&mut self.checkpoint.readout, &gradient, 0.02);
        }
        Ok(())
    }

    pub fn new(seed: u64) -> Self {
        let mut rng = LcgRng::new(seed);
        let mut net = SpikingRecurrent::new(INPUT, HIDDEN, config(), &mut rng);
        for w in &mut net.w_rec {
            *w *= 0.2;
        }
        let mut readout = vec![0.0; HIDDEN];
        rng.fill_normal(&mut readout);
        for w in &mut readout {
            *w *= 0.05;
        }
        let checkpoint = Checkpoint {
            schema: SCHEMA,
            encoder: "lexical-fnv-action-cross-v1".into(),
            component: "oxicuda-snn=0.5.5".into(),
            generation: 0,
            parent: None,
            seed,
            input_weights: net.w_in.clone(),
            recurrent_weights: net.w_rec.clone(),
            readout,
            replay: Vec::new(),
            replay_cursor: 0,
        };
        Self { net, checkpoint }
    }

    /// Start a task without erasing learned connections.
    pub fn reset_task(&mut self) {
        self.net.state.v.fill(0.0);
        self.net.last_spikes.fill(0.0);
    }

    fn encode(&self, obs: &Observation, candidate: &Candidate) -> Result<Encoded> {
        // Branch all candidates from identical short-term state: order independent.
        let mut state = self.net.clone();
        let x = features(obs, candidate);
        let mut input_trace = EligibilityTraces::new(INPUT, HIDDEN);
        let mut recurrent_trace = EligibilityTraces::new(HIDDEN, HIDDEN);
        let mut rate = vec![0.0; HIDDEN];
        let cfg = EpropConfig {
            tau_e: 20.0,
            f_reg: 0.0,
            ..Default::default()
        };
        for _ in 0..TICKS {
            let prev = state.last_spikes.clone();
            let membrane = state.state.v.clone();
            let mut spikes = vec![0.0; HIDDEN];
            // Trace derivatives require PRE-reset voltage, not the reset state.
            let voltage: Vec<f32> = (0..HIDDEN)
                .map(|j| {
                    let input: f32 = x
                        .iter()
                        .enumerate()
                        .map(|(i, v)| state.w_in[j * INPUT + i] * v)
                        .sum();
                    let recur: f32 = prev
                        .iter()
                        .enumerate()
                        .map(|(i, v)| state.w_rec[j * HIDDEN + i] * v)
                        .sum();
                    (-state.lif_cfg.dt / state.lif_cfg.tau_m).exp() * membrane[j] + input + recur
                })
                .collect();
            state.forward_step(&x, &mut spikes)?;
            // Analog features use the same eligibility algebra as presynaptic rates.
            // This is a local approximation, not a claim of exact e-prop/BPTT.
            update_eligibility_traces(&mut input_trace, &x, &spikes, &voltage, 1.0, &cfg)?;
            update_eligibility_traces(&mut recurrent_trace, &prev, &spikes, &voltage, 1.0, &cfg)?;
            for (r, s) in rate.iter_mut().zip(spikes) {
                *r += s / TICKS as f32;
            }
        }
        Ok(Encoded {
            rate,
            input_trace,
            recurrent_trace,
            state,
        })
    }

    pub fn choose(&mut self, obs: &Observation) -> Result<String> {
        if obs.candidates.is_empty() {
            return Err("empty candidate set".into());
        }
        let mut best: Option<(f32, String, SpikingRecurrent)> = None;
        for candidate in &obs.candidates {
            let encoded = self.encode(obs, candidate)?;
            let score = dot(&encoded.rate, &self.checkpoint.readout);
            let replace = best
                .as_ref()
                .is_none_or(|(s, id, _)| score > *s || (score == *s && candidate.id < *id));
            if replace {
                best = Some((score, candidate.id.clone(), encoded.state));
            }
        }
        let (_, id, state) = best.unwrap();
        self.net = state;
        Ok(id)
    }

    pub fn learn(&mut self, demo: &Demonstration, rate: f32, plastic: bool) -> Result<f32> {
        if !rate.is_finite() || rate < 0.0 {
            return Err("invalid learning rate".into());
        }
        self.reset_task();
        let mut loss = 0.0;
        for (obs, target_id) in &demo.steps {
            let target = obs
                .candidates
                .iter()
                .position(|c| c.id == *target_id)
                .ok_or("missing teacher candidate")?;
            let encoded = obs
                .candidates
                .iter()
                .map(|c| self.encode(obs, c))
                .collect::<Result<Vec<_>>>()?;
            let scores: Vec<_> = encoded
                .iter()
                .map(|e| dot(&e.rate, &self.checkpoint.readout))
                .collect();
            let max = scores.iter().copied().fold(f32::NEG_INFINITY, f32::max);
            let mut probabilities: Vec<_> = scores.iter().map(|s| (s - max).exp()).collect();
            let sum: f32 = probabilities.iter().sum();
            for p in &mut probabilities {
                *p /= sum;
            }
            loss -= probabilities[target].max(1e-9).ln();
            let mut di = vec![0.0; INPUT * HIDDEN];
            let mut dr = vec![0.0; HIDDEN * HIDDEN];
            let mut dout = vec![0.0; HIDDEN];
            for (i, e) in encoded.iter().enumerate() {
                let error = (if i == target { 1.0 } else { 0.0 }) - probabilities[i];
                for post in 0..HIDDEN {
                    dout[post] += error * e.rate[post];
                    let signal = error * self.checkpoint.readout[post] / TICKS as f32;
                    for pre in 0..INPUT {
                        di[post * INPUT + pre] += signal * e.input_trace.e[pre * HIDDEN + post];
                    }
                    for pre in 0..HIDDEN {
                        dr[post * HIDDEN + pre] +=
                            signal * e.recurrent_trace.e[pre * HIDDEN + post];
                    }
                }
            }
            update(&mut self.checkpoint.readout, &dout, rate);
            if plastic {
                update(&mut self.net.w_in, &di, rate * 0.1);
                update(&mut self.net.w_rec, &dr, rate * 0.1);
            }
            // Teacher forcing carries the chosen branch's state, with updated weights.
            self.net.state = encoded[target].state.state.clone();
            self.net.last_spikes = encoded[target].state.last_spikes.clone();
        }
        self.checkpoint.input_weights.clone_from(&self.net.w_in);
        self.checkpoint
            .recurrent_weights
            .clone_from(&self.net.w_rec);
        Ok(loss / demo.steps.len().max(1) as f32)
    }

    pub fn remember(&mut self, demo: Demonstration, capacity: usize) {
        if capacity == 0 {
            return;
        }
        if self.checkpoint.replay.len() < capacity {
            self.checkpoint.replay.push(demo);
        } else {
            let index = self.checkpoint.replay_cursor % capacity;
            self.checkpoint.replay[index] = demo;
        }
        self.checkpoint.replay_cursor += 1;
    }

    pub fn save(&self, path: &Path) -> Result<()> {
        if !path.is_absolute() {
            return Err("checkpoint requires absolute path".into());
        }
        let temp = path.with_extension("tmp");
        let mut file = fs::File::create(&temp)?;
        serde_json::to_writer(&mut file, &self.checkpoint)?;
        file.sync_all()?;
        fs::rename(temp, path)?;
        Ok(())
    }

    pub fn load(path: &Path) -> Result<Self> {
        let checkpoint: Checkpoint = serde_json::from_slice(&fs::read(path)?)?;
        if checkpoint.schema != SCHEMA
            || checkpoint.encoder != "lexical-fnv-action-cross-v1"
            || checkpoint.component != "oxicuda-snn=0.5.5"
            || checkpoint.input_weights.len() != INPUT * HIDDEN
            || checkpoint.recurrent_weights.len() != HIDDEN * HIDDEN
            || checkpoint.readout.len() != HIDDEN
            || checkpoint
                .input_weights
                .iter()
                .chain(&checkpoint.recurrent_weights)
                .chain(&checkpoint.readout)
                .any(|v| !v.is_finite())
        {
            return Err("incompatible or invalid checkpoint".into());
        }
        let mut policy = Self::new(checkpoint.seed);
        policy.net.w_in.clone_from(&checkpoint.input_weights);
        policy.net.w_rec.clone_from(&checkpoint.recurrent_weights);
        policy.checkpoint = checkpoint;
        Ok(policy)
    }
}

fn config() -> LifConfig {
    LifConfig {
        tau_m: 5.0,
        reset: ResetMode::Soft,
        ..Default::default()
    }
}

fn dot(a: &[f32], b: &[f32]) -> f32 {
    a.iter().zip(b).map(|(x, y)| x * y).sum()
}

fn update(weights: &mut [f32], gradient: &[f32], rate: f32) {
    if rate == 0.0 {
        return;
    }
    let norm = gradient.iter().map(|x| x * x).sum::<f32>().sqrt().max(1.0);
    for (w, g) in weights.iter_mut().zip(gradient) {
        *w = (*w + rate * g / norm).clamp(-4.0, 4.0);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn obs() -> Observation {
        Observation {
            task: "project startup missing configuration".into(),
            feedback: "initial".into(),
            evidence: String::new(),
            remaining: 6,
            candidates: vec![
                Candidate {
                    id: "a".into(),
                    tool: "search_project".into(),
                    argument: "startup".into(),
                    description: "startup".into(),
                },
                Candidate {
                    id: "b".into(),
                    tool: "ready".into(),
                    argument: String::new(),
                    description: String::new(),
                },
            ],
        }
    }
    #[test]
    fn signed_credit_changes_real_weights_in_the_right_direction() -> Result<()> {
        for reward in [-1, 1] {
            let mut p = Policy::new(19);
            let steps = vec![CreditStep {
                observation: obs(),
                selected: "a".into(),
                reward,
            }];
            let old = p.checkpoint.clone();
            let before = p.credit_probabilities(&steps)?[0];
            p.reinforce(&steps)?;
            let after = p.credit_probabilities(&steps)?[0];
            assert!((after - before) * reward as f32 > 0.0);
            assert_ne!(old.readout, p.checkpoint.readout);
            assert_eq!(old.input_weights, p.checkpoint.input_weights);
            assert_eq!(old.recurrent_weights, p.checkpoint.recurrent_weights);
        }
        let mut p = Policy::new(19);
        let old = p.checkpoint.readout.clone();
        p.reinforce(&[CreditStep {
            observation: obs(),
            selected: "a".into(),
            reward: 0,
        }])?;
        assert_eq!(old, p.checkpoint.readout);
        assert!(
            p.reinforce(&[CreditStep {
                observation: obs(),
                selected: "a".into(),
                reward: 2
            }])
            .is_err()
        );
        Ok(())
    }
    #[test]
    fn order_and_ids_do_not_encode_teacher() -> Result<()> {
        let mut p = Policy::new(7);
        let o = obs();
        let first = p.choose(&o)?;
        p.reset_task();
        let mut shuffled = o.clone();
        shuffled.candidates.reverse();
        assert_eq!(first, p.choose(&shuffled)?);
        let mut renamed = o.clone();
        renamed.candidates[0].id = "unknown".into();
        assert_eq!(
            features(&o, &o.candidates[0]),
            features(&renamed, &renamed.candidates[0])
        );
        Ok(())
    }
    #[test]
    fn learning_changes_connections_but_zero_rate_and_reset_preserve_them() -> Result<()> {
        let mut p = Policy::new(9);
        let before = p.checkpoint.clone();
        let d = Demonstration {
            steps: vec![(obs(), "a".into())],
        };
        p.learn(&d, 0.0, true)?;
        assert_eq!(before.input_weights, p.checkpoint.input_weights);
        assert_eq!(before.recurrent_weights, p.checkpoint.recurrent_weights);
        assert_eq!(before.readout, p.checkpoint.readout);
        for _ in 0..5 {
            p.learn(&d, 0.1, true)?;
        }
        assert_ne!(before.input_weights, p.checkpoint.input_weights);
        assert_ne!(before.recurrent_weights, p.checkpoint.recurrent_weights);
        let learned = p.checkpoint.input_weights.clone();
        p.reset_task();
        assert_eq!(learned, p.checkpoint.input_weights);
        assert!(p.net.state.v.iter().all(|v| *v == 0.0));
        Ok(())
    }
    #[test]
    fn rectangular_trace_maps_pre_to_post_without_transposing_weights() {
        let mut trace = EligibilityTraces::new(3, 2);
        let cfg = EpropConfig::default();
        update_eligibility_traces(
            &mut trace,
            &[1.0, 2.0, 3.0],
            &[0.0; 2],
            &[1.0, 0.5],
            1.0,
            &cfg,
        )
        .unwrap();
        let mut post_major = [0.0; 6];
        for post in 0..2 {
            for pre in 0..3 {
                post_major[post * 3 + pre] = trace.e[pre * 2 + post];
            }
        }
        assert_eq!(post_major, [1.0, 2.0, 3.0, 0.5, 1.0, 1.5]);
    }
    #[test]
    fn checkpoint_preserves_learning_and_resets_task_state() -> Result<()> {
        let root = std::env::temp_dir().join(format!("snn-checkpoint-{}", std::process::id()));
        fs::create_dir_all(&root)?;
        let path = root.join("model.json");
        let mut p = Policy::new(11);
        p.learn(
            &Demonstration {
                steps: vec![(obs(), "a".into())],
            },
            0.1,
            true,
        )?;
        p.save(&path)?;
        let mut restored = Policy::load(&path)?;
        p.reset_task();
        assert_eq!(p.choose(&obs())?, restored.choose(&obs())?);
        assert_eq!(
            p.checkpoint.input_weights,
            restored.checkpoint.input_weights
        );
        fs::remove_dir_all(root)?;
        Ok(())
    }
}
