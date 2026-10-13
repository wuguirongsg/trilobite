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

One system UI stack serves all roles. The compact title anchors the panel; body text carries conversation; smaller labels and captions distinguish authors, preview state and supporting information. Assistant body text uses a more open line height (1.85); the composer uses a slightly smaller size (13px). Native CEF controls retain native typography.

## Layout

The native window opens at 1180×760 with a 1024×520 minimum. A unified toolbar (56px) preserves native macOS window buttons, with a left drag gutter (100px), right gutter (16px), compact navigation controls, TRILOBITE identity, a pale-green manual-mode label, a flexible white native rounded address field and a green open button. Controls are 32px high, the address field 36px, and gaps 8px. Address/action type is 13px; identity/mode type is bold 12px. A hairline separates it from the content row. The native colored label/action backgrounds are rectangular rather than the reference's HTML rounded badges; no new raster or renderer bridge is used to imitate them.

The webpage fills the left region; the local conversation panel stays fixed on the right (360px), separated by a fine rule. Its header and composer remain reachable while only the conversation thread scrolls. Process and results use initially closed native disclosures. At heights up to 560px, padding and textarea height compact; there is no mobile or width-based rearrangement. Windows remains unverified.

## Elevation & Depth

No shadows are implemented. Tonal surfaces and single-pixel rules provide separation without floating layers.

## Shapes

Controls use modest curves; the composer and user message use larger container curves. The user bubble has a tighter lower-right corner. Only the small manual-mode badge uses a pill silhouette. Inline line icons use rounded strokes; the HTML retains their Lucide/Feather license notices. Existing native toolbar icons are embedded PNGs generated from SF Symbols; this adaptation adds no raster assets.

## Components

The native toolbar provides working manual navigation and address entry. The local panel contains a mode badge, labeled example messages, process/results disclosures and a bottom composer preview. Message text is flat; only the user message receives a tinted bubble.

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
