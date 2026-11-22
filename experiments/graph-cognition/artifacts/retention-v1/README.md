# E3b receipts (experimental, whole ability gate FAILED)

Four conditions x five pretrained seeds. No condition passed the whole frozen
ability gate. Relation isolation with all-case replay passed acquisition, valid-old
retention, correction, final valid tasks and original J7 regression, but failed
the worst-seed floor for unseen AB cooccurrence. Balanced past-task replay did not
improve whole-gate performance. Read gates.json and both failure analysis files.

All 100 stage checkpoints and final J7 basic/paired predictions replayed exactly:
19,261,440 node scalar outputs. All 160 selected learning continuations and chunk
receipts matched exactly. Development seed0's 20 stage states/traces/curves matched;
32 development continuations were also checked. Only cleared-gradient full-step
boundaries are supported, not arbitrary cuts, devices or resident graph caches.

420 formal state files, 84 development files. sources/frozen matches metadata and
frozen Git objects. sources/posthoc contains metric expansion/report/input checks
and local orchestration snapshots; these do not alter training or gate definitions.
The same six-candidate symbolic reference has stronger priors and perfect final
accuracy; that is not evidence that neural computation is necessary.

This uses the same E3a rule meanings and stage order, fresh worlds/stream seeds and
stronger paired diagnostic coverage. Do not subtract scores across rounds as a
controlled method gain. Repeated phases, paired relabels, replay and reused seeds
are not additional independent worlds. Peak retained feedback content is 48,391
bytes for at most64 cases, excluding current batch, model/Adam and RNG; not RSS.
The existing attention-v1 J7 archive and a checkout with metadata Git objects remain
required dependencies. Source snapshots are evidence, not a separately configured
runnable checkout. No LLM/product/private-data integration or SNN-mechanism claim.
