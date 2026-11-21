# E3a receipts (experimental, whole gate FAILED)

Four modes, five pretrained seeds. No mode passed the complete frozen ability gate.
See gates.json, summary.json and failure_analysis.json. Predictions from all 100
stage checkpoints and full final J7 regressions replayed exactly (19,261,440 scalar
outputs). Selected learning continuations: 19 exact, modular-0 failed. Read
verification.json including all_learning_continuations_exact=false.

The frozen review intentionally stops at that mismatch; logs/review.log preserves
it. The posthoc complete review continues recording failures, without modifying
training/gates. state_audit.json diagnoses omitted inactive gradients in global
clipping; the selected-cut parameter delta is only 1.49e-8. Reconstructing those
gradients reproduces the original next update; this is diagnosis, not a repaired
candidate or a new passing result.

sources/frozen contains exact metadata-hashed sources; sources/audit contains the
posthoc review/diagnosis/metric expansion sources. The existing attention-v1 J7
archive and a checkout containing the metadata Git object remain dependencies.
Copies under sources are evidence snapshots, not a separately configured runnable
checkout. Development repeats seed0 only; paired relabels, replay and reused worlds
are not additional independent evidence. Peak feedback content is 48,754 bytes,
64 cases, excluding current batch, parameters/optimizer and RNG metadata; not RSS.
