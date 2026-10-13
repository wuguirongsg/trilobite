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
dedicated profile, user-opened HTTP(S) links routed to the current view after navigation validation.
Not implemented: Agent observation/actions, handover, pause/stop, recording, data export or popup login.
No Agent/IPC bridge, no credential/profile import. Keep native macOS window controls.
The toolbar has only four bounded manual-navigation form intents, validated and canceled by the host;
it is not an external-page or general-purpose IPC bridge. Remote content cannot invoke them.

## Confirmed Direction

User approved the Stitch browser reference as a visual starting point, with a conversation-first right
panel and collapsed process. On 2026-10-13 the user authorized direct manual-version visual work and
static placeholders for future functionality, not implementation of those capabilities.
Disabled controls and explicit preview labels must distinguish planned functions from working ones.

## Evidence

Reference: ../../docs/design/stitch_/browser/{screen.png,code.html,DESIGN.md}.
Review: ../../docs/design/2026-10-13-browser-stitch-assessment.md.
Unknowns: effective sandbox enforcement, IME and Windows acceptance remain open.

## Principles

- Real webpage and working navigation take priority over mock chrome.
- Control and capability labels must describe actual state.
- No new high-privilege page bridge as a shortcut to visual fidelity.
