# Product — CEF browser workspace

<!-- impeccable:product-schema 1 -->

Scope: this independent browser experiment, not a replacement product definition for Trilobite.

## Platform

web

Desktop CEF Views shell with a local HTML panel; macOS first, Windows later and not yet verified.

## Users and Purpose

Users browse real websites and will later collaborate with an Agent on the same visible page.
Manual login and explicit human participation are essential; the browser is not a headless mirror.

## Capabilities and Constraints

Implemented experimentally: visible left browser, isolated local HTML address/navigation toolbar, isolated right local view,
dedicated profile, user-opened HTTP(S) links routed to the current view after navigation validation; right-panel chat
with on-demand page text, and a bounded agent operate loop (perceive elements → click/type/scroll/upload → read result) with
"我来操作" handover and immediate stop. Every action is host-validated and limited to click/type/scroll/upload.
An upload names files and the host answers the file chooser itself, so the agent never drives a native panel:
paths must be absolute and are re-read from disk by the host, at most ten per action and 25 MB each.
Not implemented: screenshots, multi-frame/tab, login popup, recording, data export, Windows, and tool-based page
control for the general agent (the operate loop is host-owned, not a tool the main agent can call).
No Agent/IPC bridge beyond the bounded operate loop, no credential/profile import. Keep native macOS window controls.
The toolbar has only four bounded manual-navigation form intents, validated and canceled by the host;
it is not an external-page or general-purpose IPC bridge. Remote content cannot invoke them.

## Confirmed Direction

User approved the Stitch browser reference as a visual starting point, with a conversation-first right
panel and collapsed process. On 2026-10-13 the user authorized direct manual-version visual work.
On 2026-10-14 the user authorized the minimal operate loop (perceive → click/type/scroll → read result)
with "我来操作" handover and immediate stop; that increment is implemented experimentally (REQ-92).
Anything else still shown as a placeholder must stay labelled as planned, not working.

## Evidence

Reference: ../../docs/design/stitch_/browser/{screen.png,code.html,DESIGN.md}.
Review: ../../docs/design/2026-10-13-browser-stitch-assessment.md.
Operate loop: ../../docs/design/2026-10-14-browser-operate-loop.md,
../../docs/testing/2026-10-14-browser-operate-loop.md (real-machine + real-model acceptance pending).
Unknowns: effective sandbox enforcement, IME and Windows acceptance remain open.

## Principles

- Real webpage and working navigation take priority over mock chrome.
- Control and capability labels must describe actual state.
- No new high-privilege page bridge as a shortcut to visual fidelity.

## 2026-10-16 Browser controls refinement

Implemented experimentally: full-width webpage with top titlebar tabs; address-bar trailing go arrow while editing; status/control toggle after the omnibox; separate trusted native dropdown overlay for privacy, handover/resume and browser stop. Conversation now uses the main Agent, so the browser's old right conversation/composer is removed. Tab-strip blank space is draggable and interactive tabs/buttons are excluded. Existing private browser-op routing and user gesture/origin checks remain in place; earlier side-panel presentation descriptions above are historical.

## 2026-10-16 Home, settings and startup restoration

Implemented experimentally: Tbrowser opens unclosed tabs from the current browser Profile by default, preserving ordered URLs and the active tab index. Settings offers “恢复上次未关闭的标签页” and “打开新标签页”; the choice takes effect on the next launch. Every manually created new tab opens the local home page regardless of startup mode. Home provides URL entry, the inherited T/globe identity, a current startup summary and settings links; settings is also reachable from the native controls menu. Changing a radio selection displays unsaved-change feedback; saving displays the host-confirmed result.

The per-Profile `tbrowser-session.json` is written atomically with local owner-only permissions (`0600`). Native Quit saves all open tabs; explicitly closing the last tab clears the saved session. Restoration reloads saved URLs; it does not recover form contents, DOM state or navigation history. This browser startup preference is separate from Agent task/checkpoint recovery. Home and settings are fixed trusted local documents: their narrow forms require a real user gesture and exact-origin validation. They load no page scripts or remote assets; host-injected updates only synchronize their own state.

Visual scope: sparse white and deep-green utility pages, native system type and the existing T/globe brand; no replacement visual world or raster assets. The historical conversation/overlay descriptions above do not describe these pages; current settings access uses native controls. Source: `assets/home.html`, `assets/settings.html`, `src/internal_pages.rs`, `src/session.rs`, `src/host.rs` and `src/main.rs`. Actual CEF captures at 1180px and 640px: `../../output/playwright/tbrowser-{home,settings}-{1180,640}.png`. This increment does not change the wider experimental browser acceptance status; `features.json` remains authoritative.
