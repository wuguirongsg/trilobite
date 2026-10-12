# Upstream provenance

- Bindings: `tauri-apps/cef-rs`, crate `cef =154.5.0` (published metadata `154.5.0+154.0.34`), corresponding source revision `2861f6991fae3ee31f877891382adcbc9b9f0953`.
- `src/mac.rs` is adapted from the revision's `examples/cefsimple/src/mac/mod.rs` CEF `NSApplication` protocol implementation; host/helper lifecycle uses the same revision's cefsimple example as API reference. Other application logic is local experimental code.
- Upstream licensing: Apache-2.0 OR MIT. MIT attribution: Copyright (c) 2023 Wu Yuwei. Full MIT text is retained in `LICENSE.cef-rs-MIT`. Upstream license text: <https://github.com/tauri-apps/cef-rs/blob/2861f6991fae3ee31f877891382adcbc9b9f0953/LICENSE-MIT> and <https://github.com/tauri-apps/cef-rs/blob/2861f6991fae3ee31f877891382adcbc9b9f0953/LICENSE-APACHE>.
- CEF and Chromium carry separate bundled license/notice files. Keep those with the runtime; this experiment is not a distributable signed release.
- Reused local fixture: `src-tauri/fixtures/browser-manual.html`, unchanged. No production raster assets were added.
