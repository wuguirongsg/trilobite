# Experimental SNN evidence policy

Status: **experimental prototype**; an opt-in sidecar tool adapter is now available.
The Rust inference core has no runtime PyTorch,
Python, GPU, LLM, or network dependency. `oxicuda-snn=0.5.5` + serialization only.
Rust 1.94 tested. This program is not evidence that general subconscious agency exists.

The current pilot uses a fixture oracle and in-memory tool replay. “Project” and “Web”
are task families, NOT real filesystem/network adapters. Task phrases are English
templates; held-out groups change symbol strings, not entire realistic repositories.
Teacher labels are private to the environment. The candidate generator does not choose
the action. Search previews do not count as acquired evidence; the policy must read/open
the sources and choose when to finish. All candidates, including repeated tools, remain
available. Invalid/early READY and budget exhaustion fail.

## Reproduce

Use absolute paths from any directory; output must be a dedicated experimental directory.

```sh
rtk proxy cargo test --release --manifest-path /Users/wuguirong/sourceCode/trilobite/experiments/snn-evidence/Cargo.toml --target-dir /tmp/trilobite-snn-evidence-release --locked --offline
rtk proxy cargo run --release --bin trilobite-snn-evidence --manifest-path /Users/wuguirong/sourceCode/trilobite/experiments/snn-evidence/Cargo.toml --target-dir /tmp/trilobite-snn-evidence-release --locked --offline -- /tmp/trilobite-snn-evidence-reproduction 5
```

Offline requires cached crates; omit `--offline` for the first dependency fetch.
Pilot output: `metadata.json`, full observations/actions in `results.json`, all SNN
checkpoints. Five seeds × frozen/readout/plastic/no-replay plus deterministic linear
baseline. Each learning phase uses 200 episodes (repeated examples from 30 distinct
fixture variants), with one old-task replay per new example in T2 except no-replay.
The original pilot has no blind test, drift adaptation, or real LLM teacher.
Limited real-tool integration checks are documented below.

`artifacts/` preserves the initial pilot summary, compressed full traces, metadata,
and one example model. Compression is ordinary gzip; decompress into an experimental
output directory before loading. See the [pilot report](../../docs/testing/2026-10-09-snn-evidence-pilot.md).

## Incremental learning and inference workers

Build `act` and `train` binaries with `cargo build --release --bins`. These are experimental
integration interfaces, not autonomous tool executors. The caller supplies authorized
candidate tools and performs execution; the worker returns only a candidate id.

`act ABSOLUTE_CHECKPOINT` reads one request per line:

```json
{"new_task":true,"observation":{"task":"project startup missing configuration","feedback":"initial","evidence":"","remaining":6,"candidates":[{"id":"query-1","tool":"search_project","argument":"startup configuration","description":"startup configuration"},{"id":"ready","tool":"ready","argument":"","description":"deliver evidence"}]}}
```

It responds with `candidate_id` and `generation`. Later observations in the same task
use `new_task:false`; a new task clears membrane/spike state without resetting weights.
Inference does not update weights or consult an LLM. Policy choices are not authorization.

`train ABSOLUTE_CHECKPOINT ABSOLUTE_DEMOS_JSON ABSOLUTE_OUTPUT_CHECKPOINT` loads existing
weights, applies one pass of new supervised examples with old replay, adds the new examples
to a bounded 30-episode ring, increments generation/parent and atomically saves. It does
not evaluate or promote its own output. Demonstration JSON is an array of:

```json
{"steps":[[{"task":"...","feedback":"...","evidence":"...","remaining":6,"candidates":[]},"teacher-candidate-id"]]}
```

Replace the empty candidate list with actual candidates. The teacher id must be present.
Actual LLM/user teacher collection and validation are still to be connected. Ring replay
alone has no per-skill retention guarantee and must be evaluated before promotion.

## Learning limitations

- Every score is computed from SNN spike rates; no learned linear skip path bypasses SNN.
- Inputs are frozen lexical hash features crossed with candidate tool, plus generic
  task overlap/evidence overlap/length/budget features. This is limited lexical routing,
  not broad semantic understanding. Candidate IDs are execution identities, excluded from
  features (stable IDs break exact score ties).
- Candidate branches start with identical recurrent state; selected branch state survives
  to the next decision. Input/recurrent/output weights all learn in plastic mode.
- Hidden updates are clipped local feedback approximations using upstream eligibility
  algebra and pre-reset voltage. Traces currently accumulate within one decision's six
  ticks, not across tool boundaries: long delayed credit assignment remains unimplemented.
  This is neither exact BPTT nor validated paper-equivalent e-prop.
- Checkpoints contain weights, encoder/component versions, seed, replay and cursor,
  generation/parent. SGD has no additional optimizer state. New tasks reset short-term
  state. Checkpoint serialization alone does not prove task correctness.
- The pilot comparison uses a deterministic linear model with the same features and
  candidates; repeating it across seeds does not create independent linear trials.

Do not use these pilot results to enable automatic external effects or claim the full
experiment's acceptance criteria passed.

## Experimental real-tool adapter (2026-10-18)

`train_local.py` builds a separately versioned Chinese/ASCII tool-adapter model from
explicit teacher instructions and real temporary files; `run_local.py` executes the
same read-only preparation used by the opt-in chat hook. This is not the original
in-memory pilot and is not a completed continual-learning acceptance test.

> **Note (2026-10-20, commit 5c7c248)**: `train_local.py`, `run_local.py` and
> `src/bin/reinforce.rs` were removed together with the SNN autonomous-tool-execution
> teardown; the chat hook they drove no longer exists. The Rust core still builds and
> still owns checkpoint I/O: `cargo run --bin init <ABS_NEW_CHECKPOINT>` writes a
> cold-start checkpoint (verified 2026-10-20), and `train` / `act` / `evaluate` remain
> for pilot reproduction. What is gone is the one-command driver that also regenerated
> the sidecar manifest (`policy.prefetch.json` with `adapter` + `sha256`) and picked
> the worker, so wiring a newly built checkpoint back into the substrate is manual.

See [integration report and enable instructions](../../docs/testing/2026-10-18-snn-real-tool-integration.md)
for real-file results, exact validation boundaries and the default-off chat setting.
