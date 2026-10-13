---
version: 1
slug: "experiments-cef-browser-assets-workspace-html"
primary_target: "experiments/cef-browser/assets/workspace.html"
related_targets: ["experiments/cef-browser/src/host.rs", "experiments/cef-browser/assets/toolbar.html"]
---

# Manual browser visual adaptation

Status: user-approved BUILD, 2026-10-13. Mode: Operate.
Scope: existing native CEF toolbar and right fixed local view only; no Agent or main-app redesign.
User chose conversation-first, collapsed process, direct code implementation with static future UI.

## Direction contract

THESIS: a real browser beside a quiet conversation workspace, not an automation diagnostics console.

OWN-WORLD: inherit the user's Stitch reference: cool white, pale blue-violet surfaces, dark slate text,
deep green emphasis, fine borders, 12px panel corners. Use system UI typography and existing icons.
No new bitmap assets or decorative telemetry. The reference is a style guide, not a pixel contract:
the user explicitly approved simplifying its function and replacing its right-side organization.

STORY: the user browses normally and recognizes the future conversation workflow without believing
that the Agent is already connected. Every planned action is labeled and disabled.

FIRST VIEWPORT: 56px unified toolbar with native window buttons, local CSS 28px navigation targets /
18px SVG icons / hover and pressed states, compact brand/manual labels, white 34px omnibox and rounded
32px green open action (2026-10-13 user refinement); real webpage on the left;
360px conversation panel on the right with title/manual state, labeled example conversation, default
closed process/results, and a bottom-pinned disabled composer. At minimum 1024×520, only the message
area scrolls; header and composer remain reachable. No controls overlap the webpage.

FORM: existing-surface adaptation, user-pinned composition and palette. No concept seed or generated
comp: code-led explicitly selected by “直接做…视觉改造”. No global workflow default is recorded.
The signature interaction is the native details disclosure for execution history, not a fake Agent loop.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

## Boundaries

Local panel remains a fixed data URL, separate no-Cookie context, CSP with no script/network/form;
renderer process messages stay denied. Disabled composer, takeover/stop and export are only previews.
Do not inherit Zero-Leakage, C0 GRADE, fake TLS/latency, automatic handover or recording from the reference.
Current user-link navigation fix and native window buttons remain unchanged.
Toolbar-only manual navigation uses four intercepted fixed form intents from its known main document;
all intent URLs are canceled before networking. This is not a general or Agent IPC bridge.
