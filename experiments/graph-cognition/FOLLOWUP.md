# E1b / E2a follow-up

Status: standalone **experimental** research, not product acceptance. Primary
protocol: `protocol-followup.json`; methods:
`../../docs/design/2026-11-19-graph-cognition-followup.md`.

E1b independently trains a 2x2 factorial: hard spikes vs smooth activation,
voltage retention .5 vs 0. All cells use the same surrogate derivative; 915
parameters, five seeds, 15 epochs, fresh hidden test worlds. A no-voltage model
still passes the previous activity through graph edges and accumulates target
activity for readout; it is not a stateless system.

E2a uses addressed observations, with three truth states (unobserved/status0/
status1). An entity's observation population connects to its memory population
and the memory population has a self-loop. The memory readout sees only the
queried population's current activity. Four 351-parameter controlled models and
a 315-parameter GRU are trained on 2400 sequences, 40 epochs, five seeds. Entity
banks are isolated by topology, so this tests retention/update, not learned
attention or shared-memory interference. Input tensors are replayed tick by tick;
this is simulated streaming, not a real-time continuously running agent.

Current-state oracle/register/log references are deterministic. Unknown means no
observation in the episode, not that an unrecorded real-world fact is false.
History queries, online learning and autonomous action remain untested.

The supplementary `memory-stress-protocol.json`/`memory_stress.py` insert a long
delay before a late revision, then score both the old and new current state. This
probe was committed before E2a training/evaluation, does not tune models, and does
not replace primary gates.

## Reproduce

Use a separate Python environment with torch 2.5.1 and NumPy. For analysis, also
install matplotlib in that experimental environment. No product dependency change
is required. Every output path must be absolute and new.

```sh
rtk proxy /ABS/VENV/bin/python /Users/wuguirong/sourceCode/trilobite/experiments/graph-cognition/test_followup.py -v
rtk proxy /ABS/VENV/bin/python /Users/wuguirong/sourceCode/trilobite/experiments/graph-cognition/followup.py --phase confirm --output /ABS/NEW_RUN
rtk proxy /ABS/VENV/bin/python /Users/wuguirong/sourceCode/trilobite/experiments/graph-cognition/followup_evidence.py --run /ABS/NEW_RUN --output /ABS/NEW_ARCHIVE
```

`--phase development` runs only 600 training/120 validation sequences/worlds, seed
0, eight epochs. It never creates hidden sets. The initial development run and
final settings are preserved in `artifacts/followup-preregistration.json`.

`followup_evidence.py` validates the frozen core/data hashes, recomputes all oracle
labels, reloads all 45 checkpoints and replays saved predictions. It separately
scores the fixed late-revision probe, computes paired training-seed factor
intervals, preserves complete input/prediction/checkpoint archives and plots.

Primary freeze: `7fe91fe32c3220bb60ab60b1c0d37ff2846e4886`.
Late-revision probe freeze: `07d6c7a9ffdc0516951ac7f24fcbb782d3868701`.
Report: `../../docs/testing/2026-11-19-graph-cognition-followup.md`.
