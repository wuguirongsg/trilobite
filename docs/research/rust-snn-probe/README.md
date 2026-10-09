# Rust SNN isolated probes

Research-only; not a Trilobite runtime dependency. These two tests check recurrent-state causality and delayed eligibility update direction, not task learning or e-prop equivalence.

Run from any directory (replace the repository path as needed):

```sh
rtk proxy cargo test --manifest-path /Users/wuguirong/sourceCode/trilobite/docs/research/rust-snn-probe/Cargo.toml --target-dir /tmp/trilobite-rust-snn-probe-target
```

The investigation first ran these tests against the exact downloaded oxicuda-snn 0.5.5 source archive using a path dependency. The manifest here pins the corresponding registry release. See the adjacent investigation report for archive hashes and the upstream-test scope.

The saved registry manifest was also executed successfully on 2026-10-09: 2 passed, 0 failed. Cargo.lock records the resolved dependency versions.
