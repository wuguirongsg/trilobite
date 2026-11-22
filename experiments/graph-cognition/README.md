# Graph cognition: E1a controlled pilot

Status: **experimental**, standalone research code. The original E1a scope below
is historical. Later work includes feedback-learning pilots and a read-only real
package-metadata demo; no product Agent integration or automatic promotion.

This first pilot narrows the proposed E1: it tests **ordered three-state relation
composition**, not the full true/false/unknown, conjunction, contradiction,
episodic-memory, or active-investigation experiments. States 0/1/2 are abstract
symbols, not truth/confidence values. Passing this pilot would support only a
restricted computation claim, not general thought or biological equivalence.

## Research handbook

The Chinese [graph cognition lab handbook](../../docs/research/graph-cognition-lab-handbook.md) covers the full research goals, E1a/E1b/E2a and J1–J7 results, training lessons, planned next experiments, reproducibility commands and application gates. Start there for continued work; the sections below retain the original E1a pilot instructions and later additions.

## Latest real-input example and diagnostics

[2026-11-22 report](../../docs/testing/2026-11-22-graph-cognition-diagnostic-demo.md):
`dependency_demo.py` reads actual local Python package metadata, compares explicit
version rules with five frozen graph models, and supports offline snapshot replay.
Three curated packages, all models agree; evidence withdrawal/restoration is
hypothetical. This demonstrates an input-to-graph pipeline, not learned domain
rules or value over ordinary dependency tools. E3c-D fixed-weight probes and full
replays are archived in `artifacts/diagnostic-demo-v1`. E3b remains failed.

## Task and controls

Each independent world has 64 anonymous nodes, six fixed relation types, a
directed query path and 96 distractor edges, including cycles and activated
dead-end branches. Relations are permutations of three abstract states; order
can change the answer. Only the source is stimulated. The target's state must
be inferred from the input edges, without intermediate-state supervision.

An exact product-graph oracle scores answers. Its transformation table is in
`worlds.py`; neural inference in `models.py` does not import or use that table.
The runner passes no label, path, depth, or intermediate states into the model.
Labels are used only for training loss and scoring. Readout is a linear map of
the target node's accumulated activity; it cannot inspect the full graph.

- Diffusion: untyped propagation with learned linear target-history readout.
- Bag: global relation counts and source/target neighborhoods; a shallow MLP
  with approximately the same parameter count as the graph models, no passing.
- Continuous: shared relation-weight message passing with sigmoid activity,
  leaky voltage and reset.
- LIF: identical trainable parameters, messages, leak and reset, with hard binary
  threshold spikes in the forward pass and a surrogate derivative in training.
  It is a discrete-time simulated SNN, not neuromorphic hardware or STDP.

The model update rules are hand designed, as in any neural architecture. The six
relation transformation matrices are **learned** from training labels, not
preloaded with the oracle rule. There is one selected path to the query target;
this is deliberately easier than branching symbolic inference with conjunction.

Training and validation use 2–3-step paths excluding six ordered relation pairs.
Hidden tests separately cover new graphs with familiar combinations (IID), held
relation pairs (novel), 4–6-step paths (long), and both changes (novel_long).
All relation meanings stay fixed; no arbitrary unseen predicate semantics are
assumed. Labels are balanced within depth groups. Novel whole graphs do not
necessarily imply novel short relation sequences; the novel split tests that.

## Freeze and scope

Two development runs use only 1,200 training and 300 validation worlds, seed 0,
8 epochs. They never construct hidden test sets. The first checks trainability;
the second also checks the shallow control. Their logs/summaries are retained in
the final evidence archive. `protocol.json` fixes the final five-seed budget.

Before `--phase confirm`, commit the implementation and protocol. Confirmation
creates and hashes all datasets, runs the fixed training budget, chooses each
checkpoint by validation macro-F1, and evaluates the hidden sets without tuning
the configuration afterward. Archive the freeze commit and source hashes.

Proposed gates are engineering choices: mean IID macro-F1 >= .90, every OOD split
>= .80 and >= .10 above diffusion. Report each seed, class, depth and shallow
control regardless of passing. These are not a definition of intelligence.
Paired accuracy intervals resample independent worlds after averaging training
seeds; report seed variability separately. These intervals do not represent all
future training randomness. No hyperparameter search is performed on test data.

Interventions on hidden IID worlds: no messages, one tick, relation type removed,
and membrane retention removed. They are post-training sensitivity checks, not
retrained capacity-matched baselines. Separately change a task-relevant relation
and recompute the true answer; modify an irrelevant relation and verify unchanged
truth; rename nodes/reorder edges and check output invariance.

## Reproduce

Use a separate environment; do not add torch to the product's dependencies.
Tested runtime: Python 3.12, torch 2.5.1, NumPy, CPU with one torch thread.

```sh
rtk proxy /ABS/VENV/bin/python -m pip install -r /Users/wuguirong/sourceCode/trilobite/experiments/graph-cognition/requirements.txt
rtk proxy /ABS/VENV/bin/python -m unittest discover -s /Users/wuguirong/sourceCode/trilobite/experiments/graph-cognition -p test_experiment.py -v
rtk proxy /ABS/VENV/bin/python /Users/wuguirong/sourceCode/trilobite/experiments/graph-cognition/run.py --phase confirm --output /ABS/NEW_OUTPUT
```

`--output` must be absolute and unused. No path depends on the shell's working
directory. Development and run directories under `artifacts/` are ignored; retain
a separate compact evidence archive for the delivered result.

Outputs: configuration/runtime/source hashes, compressed complete input worlds,
five seeds' checkpoints, training curves, predictions/confusions by group,
intervention results, failure-world IDs, bootstrap comparisons and peak process
RSS. Report wall time for inference with already collated tensors separately
from setup/serialization; CPU activity counts are not an energy measurement.

After completion, replay checkpoints with `verify.py --run /ABS/RUN` in the
training environment. Then run `analyze.py --run /ABS/RUN --output /ABS/NEW_ARCHIVE
--freeze-commit COMMIT` in an environment with NumPy and matplotlib to preserve
inputs/checkpoints/predictions, export CSV scores, and render the static figure.
Coverage includes unique relation sequences: many independently randomized
worlds can instantiate the same short relation program.

Research context and proposed later work:
[experiment design](../../docs/design/2026-11-19-graph-neural-cognition-experiments.md),
[GRSNN research code](https://github.com/pkuxmq/GRSNN).

## J5 paired semantic invariance diagnosis (experimental)

Fixed J4 cache-forward checkpoints; no retraining. Compare duplicate and neutral premises at the terminal gate with message-scale/degree-channel controls. Freeze protocol: `protocol-paired.json`; design: [J5](../../docs/design/2026-11-20-graph-cognition-paired.md). Run `paired_run.py --output /ABS/NEW_RUN`, verify `paired_review.py --run /ABS/RUN`, then archive `paired_analyze.py --run /ABS/RUN --output /ABS/NEW_ARCHIVE`. Use the experiment PyTorch environment. Frozen checkpoints remain in `artifacts/evidence-v1/checkpoints.tar.gz`; their hash is in the protocol.

## J6 arity coverage x aggregation (experimental)

Four retrained conditions compare binary/mixed fan-in and sum/max. See [J6 protocol](../../docs/design/2026-11-20-graph-cognition-arity.md) and [application gates](../../docs/design/2026-11-19-graph-cognition-stage-gates.md). Run `arity_run.py --phase development --output /ABS/DEV` before `--phase confirm --output /ABS/RUN`; verify using `arity_review.py --run /ABS/RUN --development /ABS/DEV`. Archive using `arity_analyze.py --run /ABS/RUN --development /ABS/DEV --output /ABS/NEW_ARCHIVE`. Full checkpoints remain directly available for replay; no product integration.

## J7 relation-aware attention (experimental)

Compare the original max/16 core, near-capacity max/18, two-head softmax attention and independent sigmoid gating. All use the same new mixed-fan-in training/dev data, fixed update budget and five seeds. The GRU/event/cache mechanism is retained: this borrows local Q/K/V attention, not the full Transformer architecture. No LLM, online adaptation or product integration. See [J7 frozen protocol](../../docs/design/2026-11-20-graph-cognition-attention-j7.md).

After committing all sources/config, run `attention_run.py --phase development --output /ABS/DEV`, then `attention_run.py --phase confirm --output /ABS/RUN`. Each output must be absolute and unused. Replay with `attention_review.py --run /ABS/RUN --development /ABS/DEV`; archive with `attention_analyze.py --run /ABS/RUN --development /ABS/DEV --output /ABS/NEW_ARCHIVE`. Use the existing standalone experiment environment; set a writable `MPLCONFIGDIR` for plotting. Both the full reliability gates and the separately frozen pilot-help criteria must be reported, including all failures.

J7 completed 2026-11-21: softmax passed all frozen controlled reliability gates and the separate pilot-help criteria; other candidates failed the joint reliability gates. Hardest six-answer accuracy: max16 45.62%, near-capacity max18 50.31%, softmax 96.09%, sigmoid 50.16%. Full replay: 20 checkpoints, 510 groups, 9,400,320 node outputs plus 46,080 permutation outputs. See the [report](../../docs/testing/2026-11-21-graph-cognition-attention.md) and [archive manifest](artifacts/attention-v1/manifest.json). This does not pass full E1/E2, continual learning, persistent runtime memory or application gates.

## E3a sequential feedback learning (experimental)

E3a starts from the five archived J7 softmax checkpoints and compares frozen parameters, naive updates, bounded replay and isolated relation modules. New predicate functions differ from J7's identity/negation meanings. The A/B/C/A-revised stream supplies query-target feedback only, with at most 64 retained feedback cases; evaluation separates new acquisition, valid-old retention, explicit correction, novel rule cooccurrence and full J7 regression. See the [frozen protocol](../../docs/design/2026-11-21-graph-cognition-continual-e3a.md). This is a narrow pilot, not a claim of arbitrary lifelong learning or resident graph-state persistence.

Run `continual_run.py --phase development --output /ABS/DEV` before `continual_run.py --phase confirm --output /ABS/RUN`. Each output must be absolute and unused. Verify `continual_review.py --run /ABS/RUN --development /ABS/DEV`, then archive `continual_analyze.py --run /ABS/RUN --development /ABS/DEV --output /ABS/NEW_ARCHIVE`. The existing J7 archive is a hash-verified dependency. Use the standalone experiment environment and a writable plotting cache.

E3a completed: **no mode passed the whole frozen gate**. Replay passed acquisition/correction/cooccurrence but failed valid-old retention for one seed; modular isolation protected old parameters but missed acquisition thresholds. See the [result report](../../docs/testing/2026-11-21-graph-cognition-continual.md).

The frozen `continual_review.py` correctly stops at a modular continuation mismatch. Preserve that failure. The posthoc `continual_audit_review.py` performs the same remaining checks and records each continuation as true/false, without changing training or gates. `continual_state_audit.py` reproduces omitted inactive gradients participating in global clipping. Its diagnostic reconstruction is not a new trained candidate or an acceptance repair. The resulting `verification.json` must be read including `all_learning_continuations_exact`; file existence does not mean all checks passed. Archived evidence is under `artifacts/continual-v1`; the frozen training sources remain unchanged.

## E3b gradient boundaries and replay policy (experimental)

E3b preserves E3a sources and starts from the same five J7 checkpoints, using fresh worlds/stream seeds. It crosses whole-core versus current-relation updates with uniform-all versus balanced-past-task replay under the same feedback, memory and optimizer-step budget. New paired diagnostics ensure adequate revised-rule sensitivity coverage. See the [frozen design](../../docs/design/2026-11-22-graph-cognition-retention-e3b.md) and [result report](../../docs/testing/2026-11-22-graph-cognition-retention.md). No mode passed the whole ability gate: relation isolation with all-case replay passed acquisition, retention, correction and J7 regression but failed the per-seed floor on unseen AB cooccurrence.

Use `retention_run.py --phase development --output /ABS/DEV`, then `--phase confirm --output /ABS/RUN`, followed by `retention_review.py --run /ABS/RUN --development /ABS/DEV` and `retention_analyze.py --run /ABS/RUN --development /ABS/DEV --output /ABS/NEW_ARCHIVE`. The runner requires unused absolute outputs; the review checks 160 selected full-step continuations plus receipts. Checkpoints only support cleared-gradient optimizer-step boundaries. The J7 archive remains a hash-verified dependency. If sandbox OpenMP cannot open shared memory before startup, preserve the failure log and use an authorized environment with local shared-memory access; do not change the frozen scheme to recover execution.
