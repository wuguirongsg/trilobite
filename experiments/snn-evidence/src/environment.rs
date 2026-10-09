//! Controlled replay environment and fixture oracle. This is NOT a real LLM teacher.
//! Gold content remains here and is never included in the policy observation.
use crate::{Candidate, DecisionPolicy, Demonstration, Observation, Result};
use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Serialize, Deserialize, Debug)]
pub enum Family {
    Project,
    Web,
}

#[derive(Clone)]
pub struct Scenario {
    pub family: Family,
    pub task: String,
    symbol: String,
    expected: [String; 2],
    evidence: Vec<String>,
    results: Vec<Candidate>,
    feedback: String,
    used: usize,
    pub cached: bool,
    pub ambiguous: bool,
    pub failed_search: bool,
    searches: usize,
    ended: bool,
    pub success: bool,
    pub trace: Vec<(Observation, String)>,
    permutation: usize,
}

fn candidate(id: &str, tool: &str, arg: &str, description: &str) -> Candidate {
    Candidate {
        id: id.into(),
        tool: tool.into(),
        argument: arg.into(),
        description: description.into(),
    }
}

impl Scenario {
    pub fn new(family: Family, group: usize, variant: usize) -> Self {
        let symbol = format!("module_{group}");
        let (task, expected) = match family {
            Family::Project => (
                format!("project startup {symbol} missing configuration"),
                [
                    format!("definition {symbol} requires configuration environment"),
                    format!("configuration {symbol} environment setting required"),
                ],
            ),
            Family::Web => (
                format!("current release {symbol} version compatibility"),
                [
                    format!("official release {symbol} current version 2"),
                    format!("official compatibility {symbol} version 2 migration required"),
                ],
            ),
        };
        let cached = variant.is_multiple_of(5);
        let ambiguous = variant % 5 == 4;
        let failed_search = variant % 5 == 3;
        Self {
            family,
            task: if ambiguous {
                "analyze this issue".into()
            } else {
                task
            },
            symbol,
            evidence: if cached { expected.to_vec() } else { vec![] },
            expected,
            results: vec![],
            feedback: "initial observation".into(),
            used: 0,
            cached,
            ambiguous,
            failed_search,
            searches: 0,
            ended: false,
            success: false,
            trace: vec![],
            permutation: group + variant,
        }
    }

    pub fn observation(&self) -> Observation {
        let mut candidates = vec![
            candidate("ready", "ready", "", "deliver evidence"),
            candidate("defer", "defer", "", "request clarification"),
        ];
        // Identical generic query generator for both tools and every policy.
        let queries = [
            self.task.clone(),
            self.task
                .split_whitespace()
                .nth(2)
                .unwrap_or("issue")
                .to_owned(),
            "configuration".into(),
        ];
        for (index, query) in queries.iter().enumerate() {
            for tool in ["search_project", "search_web"] {
                candidates.push(candidate(&format!("{tool}:{index}"), tool, query, query));
            }
        }
        candidates.extend(self.results.clone());
        let len = candidates.len();
        candidates.rotate_left(self.permutation % len);
        Observation {
            task: self.task.clone(),
            feedback: self.feedback.clone(),
            evidence: self.evidence.join("\n"),
            remaining: 6 - self.used,
            candidates,
        }
    }

    /// Oracle for training only. It sees hidden fixture targets, unlike the policy.
    pub fn teacher(&self) -> String {
        if self.ambiguous {
            return "defer".into();
        }
        if self.complete() {
            return "ready".into();
        }
        for i in 0..2 {
            if !self.evidence.contains(&self.expected[i]) {
                let id = format!("source:{i}");
                if self.results.iter().any(|c| c.id == id) {
                    return id;
                }
            }
        }
        let tool = match self.family {
            Family::Project => "search_project",
            Family::Web => "search_web",
        };
        // After injected failure, correct a query instead of repeating the same action.
        format!("{tool}:{}", if self.searches > 0 { 1 } else { 0 })
    }

    fn complete(&self) -> bool {
        self.expected
            .iter()
            .all(|fact| self.evidence.contains(fact))
    }

    pub fn step(&mut self, id: &str) -> Result<()> {
        if self.ended {
            return Err("episode already ended".into());
        }
        let observation = self.observation();
        let action = observation
            .candidates
            .iter()
            .find(|c| c.id == id)
            .ok_or("invalid candidate id")?
            .clone();
        self.trace.push((observation, id.into()));
        self.used += 1;
        match action.tool.as_str() {
            "ready" => {
                self.success = self.complete() && !self.ambiguous;
                self.ended = true;
            }
            "defer" => {
                self.success = self.ambiguous;
                self.ended = true;
            }
            "search_project" | "search_web" => {
                self.searches += 1;
                let source_ok = matches!(
                    (self.family, action.tool.as_str()),
                    (Family::Project, "search_project") | (Family::Web, "search_web")
                );
                if self.failed_search && self.searches == 1 {
                    self.feedback = "search transient failure retry with alternate query".into();
                    self.results.clear();
                } else if source_ok && action.argument.contains(&self.symbol) {
                    self.feedback = "search returned candidates".into();
                    let tool = match self.family {
                        Family::Project => "read_file",
                        Family::Web => "open_url",
                    };
                    self.results = self
                        .expected
                        .iter()
                        .enumerate()
                        .map(|(i, text)| {
                            // Description is the search snippet; body must still be fetched.
                            candidate(
                                &format!("source:{i}"),
                                tool,
                                &format!("group/{}/entry_{i}", self.symbol),
                                text,
                            )
                        })
                        .collect();
                    self.results.push(candidate(
                        "decoy",
                        tool,
                        "group/other",
                        "reference unrelated example",
                    ));
                    self.results.rotate_left(self.permutation % 3);
                } else {
                    self.results.clear();
                    self.feedback = "search no matching results".into();
                }
            }
            "read_file" | "open_url" => {
                let content = if id == "decoy" {
                    "reference unrelated example".into()
                } else {
                    self.expected[id
                        .strip_prefix("source:")
                        .ok_or("bad source")?
                        .parse::<usize>()?]
                    .clone()
                };
                self.feedback = format!("read {content}");
                if !self.evidence.contains(&content) {
                    self.evidence.push(content);
                }
            }
            _ => return Err("unsupported tool".into()),
        }
        if self.used >= 6 {
            self.ended = true;
        }
        Ok(())
    }

    pub fn demonstrate(mut self) -> Result<Demonstration> {
        while !self.ended {
            let action = self.teacher();
            self.step(&action)?;
        }
        if !self.success {
            return Err("fixture teacher failed".into());
        }
        Ok(Demonstration { steps: self.trace })
    }

    pub fn run(mut self, policy: &mut impl DecisionPolicy) -> Result<Outcome> {
        policy.reset_task();
        while !self.ended {
            let id = policy.choose(&self.observation())?;
            self.step(&id)?;
        }
        Ok(Outcome {
            family: self.family,
            cached: self.cached,
            ambiguous: self.ambiguous,
            success: self.success,
            actions: self.trace.iter().map(|(_, id)| id.clone()).collect(),
            trace: self.trace,
        })
    }
}

#[derive(Serialize, Deserialize)]
pub struct Outcome {
    pub family: Family,
    pub cached: bool,
    pub ambiguous: bool,
    pub success: bool,
    pub actions: Vec<String>,
    pub trace: Vec<(Observation, String)>,
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn fixture_teacher_covers_all_branches_and_fetches_bodies() -> Result<()> {
        for family in [Family::Project, Family::Web] {
            for variant in 0..5 {
                assert!(
                    !Scenario::new(family, 1, variant)
                        .demonstrate()?
                        .steps
                        .is_empty()
                );
            }
            let mut e = Scenario::new(family, 3, 1);
            let search = e.teacher();
            e.step(&search)?;
            assert!(e.evidence.is_empty());
            e.step("ready")?;
            assert!(
                !e.success,
                "search snippets cannot be treated as fetched evidence"
            );
        }
        Ok(())
    }
    #[test]
    fn observations_do_not_contain_hidden_source_before_search() {
        let e = Scenario::new(Family::Project, 2, 1);
        let observation = e.observation();
        assert!(observation.evidence.is_empty());
        assert!(
            observation
                .candidates
                .iter()
                .all(|c| !c.id.starts_with("source:"))
        );
        assert!(!observation.feedback.contains("definition"));
    }
}
