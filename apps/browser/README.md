# Tbrowser — CEF feasibility probe (experimental)

## Home and startup

New tabs open the local Tbrowser home page with URL entry and a Settings link.
Settings is also available from the native controls menu. Startup defaults to
restoring unclosed tabs in order, including the active position; choose
“打开新标签页” and save to start fresh instead. Changes apply on the next launch.
Closing the window or quitting preserves its tabs; explicitly closing a tab
removes it, including the last tab. Web pages reload; unsent forms and in-page
history are not restored. The existing dedicated CEF profile is reused.

The profile-local `tbrowser-session.json` stores startup mode, ordered URLs and
active index, with atomic replacement and owner-only permissions. Saved URLs
are revalidated before startup. Corrupt/oversized state falls back to home.
`TLB_CEF_URL` is an explicit single-page launch override for experiments; it
takes precedence over startup restoration. The old manual fixture remains
available for tests but is no longer the default home/new-tab page.

Restart regression: `scripts/probe-session-ui.py` (sidecar Python + Playwright,
visible macOS session/Swift compiler). It uses a temporary profile and local
fictional pages only. See [session acceptance](../../docs/testing/2026-10-16-tbrowser-session.md).

The macOS app display name, native menu, window title and toolbar brand are
`Tbrowser`. Its icon source/preview/bundle asset are `assets/Tbrowser.svg`,
`Tbrowser.png` and `Tbrowser.icns`; regenerate them with Python + Pillow using
`scripts/generate-app-icon.py`. The executable, bundle directory and identifiers
retain their existing internal names so the main app can still discover it.

Independent Rust/CEF host. macOS is the reference path; Windows has its own
platform layer (`win.rs`) sharing the same host code. The main app's managed entry launches it;
WK remains a fallback. It does not start its own sidecar, read credentials, or
import browser profiles, and it exposes no debug port by default. The dropdown controls use a native menu; no control-overlay BrowserView is created.
The main Agent drives page operations through the existing private parent/child
pipe; this browser no longer includes its own conversation sidebar. A gated, experiment-only loopback CDP switch
(`TLB_CEF_DEBUG_PORT`, off unless explicitly set) exists solely to test whether
Playwright can attach. It is not a product path, and its measured wall is that
CDP exposes the toolbar on the same endpoint — see
[the CDP attach spike](../../docs/testing/2026-10-14-cef-cdp-attach-spike.md).
Windows sandbox bootstrap remains planned.
No claim of Baidu/1688 compatibility or full C0 acceptance yet.

## Current window controls (2026-10-16, experimental)

The webpage fills the window. A status button after the omnibox opens the native
control menu with privacy, handover/resume and stop; conversations stay in the
main Agent. The go arrow appears inside a changed, nonempty address field; Enter
also navigates. The titlebar blank area is draggable; tabs/new-tab controls are
excluded. Scrolling down with the wheel/trackpad (or page scroll keys outside
editable fields) collapses the navigation row, leaving the 40px tab strip. Moving
the pointer to the top reveals it; leaving waits 450ms before collapsing again.
Home pages, navigation/tab changes and toolbar keyboard focus keep it visible;
the native control menu also pins it. Height animates over 180ms and respects the
macOS Reduce Motion setting. These signals stay in the host; no website listener
or callable UI bridge is installed. Historical conversation/side-pane descriptions below document the
older implementation and do not describe the current presentation. The legacy
private protocol remains for compatibility.

## Build

From this directory, not the repository root (the CEF bundler reads Cargo metadata):

```sh
cargo test --locked --no-default-features
cargo build --locked --bins
cargo run --locked --bin cef-c0-bundle
```

Rebuild **all binaries** before every bundle after source changes. `cargo check`
does not update the browser executable; running only `cef-c0-bundle` copies the
existing executables and can silently package an older browser. The bundler now
resolves the profile directory from `CARGO_TARGET_DIR` (falling back to
`<manifest>/target`) and aborts if the executables are missing, so a shared build
cache can no longer produce a silently stale bundle. The bundle itself always
stays under `<manifest>/target/c0-bundle`, which is where the main app looks.

The first native build downloads a matching CEF SDK/runtime using `cef-dll-sys`.
It can be large; the dependency downloader checks the archive's upstream SHA-1.
The lockfile is committed here; the application workspace/lockfile is untouched.
The generated app and SDK stay under ignored `target/`. Do not use `cargo run`
for the browser itself: macOS requires the framework and helper app layout.
This development bundle is not signed/notarized for distribution.

On Windows the build additionally needs **CMake and Ninja on `PATH`**: `cef-dll-sys`
generates the CEF wrapper with `-G Ninja`, and a missing Ninja fails the build
script (`cmake` exiting during generation) before any crate code is compiled.
The dialog and bundling modules are deliberately kept free of `cef` types so they
can still be compiled and tested under plain `rustc` when that toolchain is not
available:

```sh
rustc --edition 2024 --test src/win_dialog.rs -o win_dialog_test.exe && ./win_dialog_test.exe
rustc --edition 2024 --test src/win_bundle.rs -o win_bundle_test.exe && ./win_bundle_test.exe
```

`scripts/tbrowser-build.ps1` runs the whole Windows cycle in one step: build the
binaries, assemble the install folder, mirror it into the data root, and record
the revision it was built from. Use it instead of copying files by hand - a stale
anchored copy is what makes an already-shipped fix look like a regression.

## Run the isolated app

```sh
TLB_CEF_DATA_ROOT=/private/tmp/trilobite-cef-c0 \
  target/c0-bundle/trilobite-cef-c0.app/Contents/MacOS/trilobite-cef-c0
```

Choose a dedicated **absolute** data directory and keep it unchanged when checking
persistence. The host creates its private `cef-c0-profile/` child; it never clears
it automatically. Do not use real accounts in C0. Default page reuses the local
fictional manual-input fixture, embedded in a fixed data URL (no local file access).
To check a public site, set `TLB_CEF_URL=https://example.com/` before launch.
This is a manually operable C1 workspace with a toolbar (back / forward / reload) and a typed address field; the top-level navigation gate still applies. The left view
hosts the allowed page; the 360px right view uses a separate no-Cookie request
context, with no iframe/DOM sharing. Chat only connects when launched by a parent
providing the private pipe. Standalone launches remain disconnected. Closing the
window exits, not hides.
The native Edit menu supports select-all/paste; the View menu supports zoom/reset.
The unified titlebar keeps native macOS window buttons and uses inline SVG
navigation icons in a fixed local HTML view. Its 56px toolbar uses the approved Stitch-inspired light palette
even in macOS dark mode; webpage color schemes are unchanged.
Theme callbacks reapply the chrome colors and resizing updates the drag gutters.
The toolbar groups 28px navigation targets with hover/pressed/disabled states, TRILOBITE identity,
a rounded manual-mode label, the white CSS omnibox and a rounded green open action; no fake
security/latency, recording or bookmark capabilities are shown.
Its four local GET form intents are canceled before networking and require a known
toolbar browser, exact fixed main document, user gesture and no redirect. Every
other toolbar navigation is denied. The external navigation gate still applies to
open commands; the reserved command hostname is denied in external views. Host state
sync is text-only into the fixed toolbar (base64 encoded); no page scripts, generic
IPC or Agent controls are enabled in the toolbar. Toolbar page zoom is fixed.
Chinese paste is verified, but Chinese IME composition/candidates are not yet verified.

The conversation-first pane now has real messages, a collapsed process section,
fixed composer, stop and privacy controls. Page scripts/network remain disabled;
three narrow user form intents are intercepted natively. Only an explicit checked
attachment reads the current viewport via a fixed renderer extraction program.
On 2026-10-14 a minimal operate loop was added: the parent drives
observe → one model turn → a single whitelisted action → read result, at most
8 steps, so the agent can click, type and scroll. An upload action names files
for a file input and the host answers the chooser itself, reporting from the
chooser rather than from the click that opens it. Actions are proposed by the
model but validated by both the parent and the browser process
(`parse_page_action` / `validate_inventory`); the renderer only ever runs a
fixed program. "我来操作" hands the page back to the user and stops the loop
before its next action; "立即停止" cancels the run. No screenshots, arbitrary JS,
multi-frame/tab or login popup exist, and the operate loop is not exposed as a
tool to the general agent. See the
[operate-loop design](../../docs/design/2026-10-14-browser-operate-loop.md) and
[test report](../../docs/testing/2026-10-14-browser-operate-loop.md).
The parent forces an empty tool allowlist and `browser_operate` mode in the existing
Agent. Replies are plain text. Recent UI history is bounded/in-memory; run events
are retained by the existing sidecar ledger. Privacy cannot retract sent content.
See the [read-only chat design](../../docs/design/2026-10-14-browser-chat-readonly.md)
and [test report](../../docs/testing/2026-10-14-browser-chat-readonly.md).

## Synthetic persistence check

Start the bounded loopback fixture in a separate terminal:

```sh
cargo run --locked --no-default-features --bin cef-c0-fixture
```

It prints a URL containing its randomly assigned port. Launch the app using that
URL as `TLB_CEF_URL`, that port as `TLB_CEF_FIXTURE_PORT`, and the same dedicated
`TLB_CEF_DATA_ROOT` on both launches. The page reports whether its **fictional,
HttpOnly test Cookie** was received. Close the app normally and restart while the
fixture server stays running; do not use a real login. Stop the server afterwards.

## Safety scope

The binary refuses extra command-line switches. Sandbox is compiled in and requested
unconditionally; no `--no-sandbox` fallback. Helpers fail if sandbox initialization
fails. This is configuration, **not proof of effective sandbox enforcement**.
Record helper/process evidence before accepting that gate. Popup creation is denied.
User-initiated HTTP(S) popup links in the left view are instead opened in that
same view after the existing navigation gate passes. Automatic popups, blank or
non-web targets, and all popup requests from the trusted pane remain denied.
This does not implement popup-based login flows that require an opener/new window.
Top-level navigation allows public HTTP(S) and only the exact embedded fixture;
it is **not** a DNS/subresource network sandbox. An explicit `TLB_CEF_FIXTURE_PORT`
allows only `http://127.0.0.1:<port>` for synthetic persistence checks.
Downloads and file dialogs are user-triggered OS operations, not part of the
sandbox boundary: `http`/`https`/`blob`/`data` downloads are saved to
`~/Downloads` (falling back to the temp directory) under a host-chosen name that
never overwrites an existing file, and file inputs open the native open/save
panel (`NSOpenPanel`/`NSSavePanel` on macOS; `GetOpenFileNameW`/`GetSaveFileNameW`
with `SHBrowseForFolderW` for folders on Windows). Both read or write the user's disk, so they carry the same weight as a
manual click and are announced on the tab strip. Popup creation and permission
requests are still denied by the host callbacks. These code paths do not
constitute a full security audit.

CEF's default Chromium background services/component downloads remain enabled;
the native test observed component caches and background network activity. No
autonomous browsing is enabled: the agent can only act on the page the user
already has open, only after an explicit operate task, and every action is
host-validated. This is still **not an offline browser**.
Privacy, component/update policy and release signing must be reviewed before
product integration; do not disable security updates as a shortcut.

## Required evidence before C0 passes

- Native CEF window, real public page, resize/focus; Chinese IME composition/commit
  (pasting Chinese does not prove IME), copy/paste and zoom.
- Dedicated profile keeps a synthetic persistent Cookie after orderly exit/restart.
- Framework/helper layout, default sandbox, clean shutdown/process cleanup.
- Fixed local/external-renderer separation: narrow chat form/pipe gates are
  experimental, not a general trusted IPC or complete hostile-page security audit.
- Native Windows minimum build/start (not implemented or verified on this Mac).

Until these are recorded, `feat-browser-cef-feasibility` stays false. The manual C1
toolbar, managed entry and visual adaptation are incremental experimental work;
Agent operation tools and further migration gates remain separate. See the migration plan under `docs/design/`.
The macOS evidence and remaining gates are recorded in
[the C0 test report](../../docs/testing/2026-10-12-cef-c0-feasibility.md).
