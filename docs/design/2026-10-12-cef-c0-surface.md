# CEF C0 native probe — experimental surface brief

Mode: Operate. Scope: engineering feasibility, not the C1 Atlas-style workspace.
The user accepted the precise C0 scope; reuse the incumbent manual fixture and
native window affordances. No new visual identity, concept round or production assets.

## Direction contract

THESIS: prove a real Chromium view can sit beside a separately-contained trusted status view, without a screenshot mirror, browser-to-host bridge or Agent claims.

OWN-WORLD: inherit the existing white manual test fixture, system typography, blue focus outline and native macOS window controls; do not change the main UI system.

STORY: identify the experimental window, type/copy/click on fictional local content, see the fixed local status view state its boundary, then check a public page; no account use or automation.

FIRST VIEWPORT: a genuine CEF Views browser occupies the left working field; a 300px fixed local status view on the right names the experimental boundary. Preferred 1180×760, minimum 1024×520. No address toolbar, chat or Agent action until C1.

FORM: precise technical extension of the existing test surface; no concept seed required. Primary artifact `experiments/cef-browser/src/host.rs`; fixture remains unchanged. The right pane is a second, fixed data-URL BrowserView with a distinct no-Cookie request context; it is neither an iframe nor a child of the external page, and has no browser-to-host bridge.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

No DESIGN.md rewrite: this is not a new visual world. If the native runtime cannot
start, record the blocker and leave the surface unreviewed/unfinished, not approved.
For this ordinary extension, the DESIGN.md portion of FINISH is satisfied by
the comparison/preservation handoff in the experiment's
`.impeccable/review/documentation.md`, not a new global design file.
