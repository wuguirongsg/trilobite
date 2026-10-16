---
name: Trilobite CEF browser workspace
description: A quiet conversation workspace beside a real, manually operated browser.
colors:
  surface: "#fff"
  ground: "#f7f8ff"
  toolbar: "#f2f3ff"
  line: "#e2e7f0"
  ink: "#131b2e"
  muted: "#596579"
  green: "#006948"
  tint: "#e6f5ee"
  message: "#eaedff"
  chrome-rule: "#d6dce6"
  chrome-border: "#dce3e8"
  chrome-hover: "#e1e5f1"
  chrome-pressed: "#d2d9e8"
  chrome-disabled: "#8993a5"
  chrome-dot: "#649c89"
  chrome-mode: "#d9f4e7"
  chrome-selection: "#ccebdc"
  green-hover: "#00563b"
  green-pressed: "#00472f"
typography:
  title:
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif'
    fontSize: "16px"
    fontWeight: 700
    lineHeight: "24px"
  body:
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif'
    fontSize: "14px"
    lineHeight: 1.65
  label:
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif'
    fontSize: "12px"
    fontWeight: 600
  caption:
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif'
    fontSize: "11px"
rounded:
  chrome-tab-top: "8px"
  chrome-icon: "6px"
  chrome-mode: "5px"
  control: "8px"
  container: "12px"
  message-tail: "4px"
  pill: "999px"
spacing:
  compact: "6px"
  small: "8px"
  medium: "12px"
  inset: "14px"
  comfortable: "16px"
  panel: "20px"
---

# Design System: Trilobite CEF browser workspace

## Overview

**Creative North Star: "A quiet conversation workspace"**

The approved Stitch direction combines cool white and pale blue-violet surfaces with deep green emphasis and slate text. System typography, fine rules and restrained curves keep attention on browsing and conversation. This document captures the implemented experimental manual surface, not the main application's design system.

**Key Characteristics:**

- Light surfaces with restrained green emphasis.
- Conversation first, process revealed on demand.
- Explicit, disabled previews for future capabilities.

## Colors

### Primary

Deep green identifies the assistant, manual mode and the disabled send preview. Its pale tint supports the mode badge.

### Neutral

White is the main panel and field surface. Cool ground separates the composer, pale violet marks user messages and the native toolbar, slate provides text hierarchy, and fine cool rules separate regions. The panel and toolbar intentionally remain light when the operating system uses dark appearance; webpage appearance belongs to the website.

## Typography

One system UI stack serves all roles. The compact title anchors the panel; body text carries conversation; smaller labels and captions distinguish authors, preview state and supporting information. Assistant body text uses a more open line height (1.85); the composer uses a slightly smaller size (13px). Toolbar brand is 13px (12px at widths ≤1100px), address/action 12px, and manual-mode label 11px.

## Layout

The native window opens at 1180×760 with a 1024×520 minimum. The browser header is 92px: a 40px top titlebar/tab strip followed by a 52px navigation row, following the user-requested Chrome ordering (2026-10-16). The titlebar preserves native macOS window controls and the 100px left / 36px right native drag gutters. Tabs use 34px-high text targets, a separate close button, 8px top corners and a white active surface joining the navigation row. Long titles truncate; overflow scrolls horizontally and activation reveals the selected tab. The new-tab action follows the tabs. Navigation retains the existing palette, 28px icon targets / 18px SVGs, identity/manual labels, 34px white omnibox and green open action. Header groups have 16px gaps (12px at widths ≤1100px). Focus and selection remain green; reduced-motion removes transitions. No bitmap assets were added.

The webpage now fills the entire content region. The old 360px conversation sidebar and composer are removed (2026-10-16 user direction); conversation belongs to the main Agent. A compact status button after the omnibox opens a separate native 340×360 control overlay, aligned to the right below navigation. It contains handover/resume, privacy and stop controls, plus connection/ownership text; controls use the existing private pipe and trusted fixed document. The button reflects disconnected, manual browsing, Agent operation, user takeover and privacy states.

The omnibox has no persistent “打开” button. A trailing go-arrow appears only for nonempty changed input; Enter also submits, and Escape restores the current URL. The redundant manual-mode badge beside the identity is removed. The titlebar blank area uses CEF draggable regions; tabs and new-tab controls are explicitly excluded. Page focus and Escape dismiss the control overlay. The floating document may scroll at small heights; it never consumes permanent webpage width.

## Elevation & Depth

No shadows are implemented. Tonal surfaces and single-pixel rules provide separation without floating layers.

## Shapes

Controls use modest curves; the composer and user message use larger container curves. The user bubble has a tighter lower-right corner. The panel's manual-mode badge uses a pill silhouette; the toolbar label is a compact rounded rectangle. Inline SVG icons use rounded strokes and retain their Lucide/Feather license notices. The toolbar no longer embeds SF Symbols PNGs; historical assets remain on disk and no raster is added.

## Components

The local HTML toolbar provides working manual navigation and address entry. Its four fixed form intents are intercepted and canceled by the host; only the exact toolbar main document, known browser ID, GET, user gesture and no redirect can trigger them. A next-UI-task dispatch drives the existing external navigation gate. The toolbar cannot load another document; it has a separate no-Cookie request context and no page scripts or remote resources. Host state sync updates only that fixed toolbar using base64-safe text, never external-page JavaScript. This is a narrow manual-navigation connection, not an Agent or general-purpose IPC bridge. The local right panel contains a mode badge, labeled example messages, process/results disclosures and a bottom composer preview. Message text is flat; only the user message receives a tinted bubble.

All future-action buttons and the textarea are disabled, with explicit labels explaining that Agent, attachment, stop and export capabilities are not connected. Preserve their readable text instead of relying on opacity alone. Native details are the panel's working interaction; their chevrons rotate on expansion and respect reduced motion. Keyboard focus uses a green outline. Exact focus, motion and component snippets live in `.impeccable/design.json`.

The panel is static local HTML under a CSP that disallows scripts, network connections and forms. It has no Agent bridge. These constraints describe this experimental surface, not a claim about whole-browser security.

## Do's and Don'ts

### Do:

- Do keep capability labels faithful to the implemented manual state.
- Do keep conversation readable with header and composer reachable at the minimum window size.
- Do use fine rules and tonal surfaces for separation.

### Don't:

- Don't imply that disabled preview controls perform Agent actions.
- Don't introduce faux diagnostics, security guarantees or decorative telemetry.
- Don't turn this experiment's palette into a redesign of the main application.
