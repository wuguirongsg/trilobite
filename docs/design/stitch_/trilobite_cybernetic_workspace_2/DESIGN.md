---
name: Trilobite Cybernetic Workspace
colors:
  surface: '#faf8ff'
  surface-dim: '#d2d9f4'
  surface-bright: '#faf8ff'
  surface-container-lowest: '#ffffff'
  surface-container-low: '#f2f3ff'
  surface-container: '#eaedff'
  surface-container-high: '#e2e7ff'
  surface-container-highest: '#dae2fd'
  on-surface: '#131b2e'
  on-surface-variant: '#3d4a42'
  inverse-surface: '#283044'
  inverse-on-surface: '#eef0ff'
  outline: '#6d7a72'
  outline-variant: '#bccac0'
  surface-tint: '#006c4a'
  primary: '#006948'
  on-primary: '#ffffff'
  primary-container: '#00855d'
  on-primary-container: '#f5fff7'
  inverse-primary: '#68dba9'
  secondary: '#006398'
  on-secondary: '#ffffff'
  secondary-container: '#5bb8fe'
  on-secondary-container: '#00476e'
  tertiary: '#8d4b00'
  on-tertiary: '#ffffff'
  tertiary-container: '#b15f00'
  on-tertiary-container: '#fffbff'
  error: '#ba1a1a'
  on-error: '#ffffff'
  error-container: '#ffdad6'
  on-error-container: '#93000a'
  primary-fixed: '#85f8c4'
  primary-fixed-dim: '#68dba9'
  on-primary-fixed: '#002114'
  on-primary-fixed-variant: '#005137'
  secondary-fixed: '#cce5ff'
  secondary-fixed-dim: '#93ccff'
  on-secondary-fixed: '#001d31'
  on-secondary-fixed-variant: '#004b73'
  tertiary-fixed: '#ffdcc3'
  tertiary-fixed-dim: '#ffb77d'
  on-tertiary-fixed: '#2f1500'
  on-tertiary-fixed-variant: '#6e3900'
  background: '#faf8ff'
  on-background: '#131b2e'
  surface-variant: '#dae2fd'
typography:
  headline-xl:
    fontFamily: Space Grotesk
    fontSize: 32px
    fontWeight: '600'
    lineHeight: 40px
    letterSpacing: -0.02em
  headline-xl-mobile:
    fontFamily: Space Grotesk
    fontSize: 26px
    fontWeight: '600'
    lineHeight: 34px
    letterSpacing: -0.01em
  headline-lg:
    fontFamily: Space Grotesk
    fontSize: 24px
    fontWeight: '600'
    lineHeight: 32px
    letterSpacing: -0.015em
  headline-lg-mobile:
    fontFamily: Space Grotesk
    fontSize: 20px
    fontWeight: '600'
    lineHeight: 28px
    letterSpacing: -0.01em
  headline-md:
    fontFamily: Space Grotesk
    fontSize: 18px
    fontWeight: '500'
    lineHeight: 24px
    letterSpacing: -0.01em
  body-lg:
    fontFamily: Geist
    fontSize: 16px
    fontWeight: '400'
    lineHeight: 24px
    letterSpacing: 0em
  body-md:
    fontFamily: Geist
    fontSize: 14px
    fontWeight: '400'
    lineHeight: 20px
    letterSpacing: 0em
  body-sm:
    fontFamily: Geist
    fontSize: 12px
    fontWeight: '400'
    lineHeight: 18px
    letterSpacing: 0.01em
  label-code-md:
    fontFamily: JetBrains Mono
    fontSize: 13px
    fontWeight: '500'
    lineHeight: 20px
    letterSpacing: -0.01em
  label-code-sm:
    fontFamily: JetBrains Mono
    fontSize: 11px
    fontWeight: '500'
    lineHeight: 16px
    letterSpacing: 0.02em
  label-caps-telemetry:
    fontFamily: JetBrains Mono
    fontSize: 10px
    fontWeight: '600'
    lineHeight: 14px
    letterSpacing: 0.08em
rounded:
  sm: 0.125rem
  DEFAULT: 0.25rem
  md: 0.375rem
  lg: 0.5rem
  xl: 0.75rem
  full: 9999px
spacing:
  gutter-xs: 0.25rem
  gutter-sm: 0.5rem
  gutter-md: 0.75rem
  gutter-lg: 1rem
  panel-gap: 0.375rem
  sidebar-width: 16rem
  terminal-min-height: 12rem
  margin-page: 1.5rem
---

## Brand & Style

This design system delivers an advanced, clinical cybernetic environment inspired by ultra-sterile research laboratories, xenobiology workstations, and aerospace telemetry displays. It breaks away from conventional dark developer terminals by adopting a high-clarity, daylight clean-room atmosphere: crisp titanium whites, cool surgical slates, and precise laser-sharp delineation.

### Design Movement & Ethos
The aesthetic merges **High-Tech Cleanroom Sci-Fi** with **Precision Functionalism**:
- **Sterile Clarity**: Glare-free, cool-cast white and slate surfaces evoke vacuum-sealed clean rooms, bio-synthetic assembly bays, and orbital laboratory instrumentation.
- **Bioluminescent Accents**: Vivid emerald cyber-greens and electric atmospheric cyans provide purposeful telemetry signaling, synthetic feedback, and tactical navigation.
- **Instrument Precision**: Dense yet scannable data layouts, monospaced HUD readouts, crisp sub-pixel grid lines, and calibrated micro-indicators replace ornamental noise.
- **Tactile Modernity**: Flat, disciplined panels accented by razor-thin, luminous borders and muted hairline grid dividers rather than muddy skeuomorphic shadows.

## Colors

The palette establishes a high-luminosity, tactical working surface optimized for intensive code engineering, synthetic agent monitoring, and telemetry analysis.

### Primary Palette
- **Primary Cyber Emerald (`#059669` / `#10B981`)**: The master telemetry signal. Used for operational status indicators, verified execution states, primary action anchors, synthetic heartbeats, and activated nodes.
- **Secondary Electric Cyan (`#0284C7` / `#06B6D4`)**: The data stream accent. Denotes active compiler feeds, synthetic agent telemetry, code intelligence highlights, and interactive focal points.
- **Tertiary Alert Amber (`#D97706` / `#F59E0B`)**: Sci-fi warning state for diagnostic overrides, uncommitted memory buffers, telemetry discrepancies, and high-heat processing thresholds.

### Neutral & Foundation Surfaces
- **Canvas Root (`#F8FAFC`)**: Base cleanroom field across the workspace frame.
- **Surface Elevation 1 (`#FFFFFF`)**: Active editor tabs, inspector panels, and telemetry cards.
- **Surface Elevation 2 (`#F1F5F9`)**: Sidebars, docked terminal bays, secondary tool palettes, and inactive panes.
- **Surface Elevation 3 (`#E2E8F0`)**: Outer borders, hairline dividers, unselected tab chips, and structural rails.
- **Type Dominant (`#0F172A`)**: Critical syntax, active metrics, primary headers, and terminal commands.
- **Type Subordinate (`#334155`)**: Property labels, secondary telemetry readouts, inactive parameters, and path headers.
- **Type Muted (`#64748B`)**: Line numbering, timestamp tags, inactive telemetry keys, and grid guides.

### Functional Rules
- Maintain an ultra-crisp contrast ratio: background surfaces must never drop below 85% luminosity, ensuring maximum legibility against the slate core typography.
- Never use full-saturation backgrounds for large content areas; reserve radiant emerald and cyan for borders, badges, cursor beams, and active state highlights.

## Typography

Typography establishes an analytical hierarchy that pairs geometric display presence with razor-sharp monospaced readouts:

- **Display & Headings (Space Grotesk)**: Chosen for its technological geometry and assertive structural proportions. Used for workspace panel anchors, modal headers, agent identification tiles, and primary module banners.
- **Interface & Prose (Geist)**: Delivers surgical legibility across dense file trees, documentation splits, and agent dialogue transcripts. Its neutral, high-aperture forms avoid ocular fatigue during extended sessions.
- **Instrumentation & Telemetry (JetBrains Mono)**: Drives code editors, variable inspectors, memory telemetry readouts, status pills, and terminal logs. Provides rock-solid columnar alignment for raw system feeds.

### Usage Standards
- All uppercase telemetry labels (`label-caps-telemetry`) must use uppercase transformations with tracking between `+0.06em` and `+0.08em` for rapid visual parsing.
- Keep numbers and metrics in monospaced font families (`JetBrains Mono`) with tabular figures enabled to prevent jitter during live data streaming.

## Layout & Spacing

The workspace uses a precision docked tile grid. It balances continuous real estate with surgical isolation of code, compiler pipelines, agent HUD feeds, and file directories.

### Structural Model
- **Workbench Multi-Pane Layout**: The screen partitions into modular docked panes bounded by `0.375rem` split gaps or `1px` structural rails (`#E2E8F0`).
- **Sidebar & Telemetry Rails**: The left explorer collapses between `3rem` (icon-only rail) and `16rem` (expanded file hierarchy). The right inspector defaults to `20rem` for memory graphs and neural agent states.
- **Terminal & Status HUD**: The lower shelf holds terminal shells, compiler feeds, and telemetry logs with a default floor of `12rem`.
- **Micro-Grid Spacing Rhythm**: Built strictly on a 4px increment scale (`4px`, `8px`, `12px`, `16px`, `24px`, `32px`). This compact rhythm preserves data density without crowding interface controls.

### Responsive Breakpoints
- **Desktop Ultrawide (>1440px)**: Three-column layout + persistent bottom terminal HUD + floating telemetry drawers.
- **Standard Desktop (1024px - 1439px)**: Dual-column workspace; inspector collapses into an overlay panel.
- **Tablet & Compact (<1023px)**: Single active pane with segmented navigation bars, full-bleed modals, and mobile-scaled typography (`headline-*-mobile`).

## Elevation & Depth

Visual hierarchy does not rely on heavy drop shadows, which would muddy the high-tech cleanroom aesthetic. Instead, elevation is achieved through **Tonal Surface Tiers**, **Subtle Luminescent Ghost Borders**, and **Technical Edge Insets**.

### Hierarchy Tiers
- **Base Level 0 (System Mat - `#F8FAFC`)**: The ground plane on which the entire workstation rests. Contains micro grid line backgrounds (`1px` lines spaced at `24px` with `4%` slate opacity).
- **Docked Surface Level 1 (`#FFFFFF` with `#E2E8F0` Border)**: Standard code editors, sidebars, and status docks. Bounded by a crisp `1px` solid border.
- **Elevated Diagnostic Level 2 (Floating Agent HUDs & Modals)**: Floated modals use pure `#FFFFFF` surfaces paired with an ultra-fine outer ambient shadow: `0 8px 24px -4px rgba(15, 23, 42, 0.08), 0 2px 6px -1px rgba(15, 23, 42, 0.04)`.
- **Active State Glow**: When a panel gains active focus, replace its standard border with a razor-thin dual border: `1px solid #059669` flanked by a soft peripheral glow: `box-shadow: 0 0 0 1px rgba(5, 150, 105, 0.15), 0 0 12px 0 rgba(16, 185, 129, 0.10)`.

### Technical Accents
- Top headers of primary panes feature a `2px` colored alignment rail (primary green, electric cyan, or neutral slate) to identify functional context instantly.

## Shapes

The workspace leverages precise, restrained geometry to mirror precision instruments, micro-machined chassis, and modern laboratory apparatus.

- **Base Radius (`0.25rem` / 4px)**: Applied to buttons, code blocks, docked panel corners, input frames, and contextual menu items. Retains a crisp, engineered form factor.
- **Medium Panels (`0.5rem` / 8px)**: Reserved for floating inspection dialogs, neural agent chat cards, and diagnostic overlays.
- **Badge & Status Pills (`9999px`)**: Fully rounded pills are strictly reserved for telemetry status capsules, compiler indicator nodes, and agent mode pills to contrast sharply with the square-tiled layout.
- **Notched & Ruled Edge Accents**: Panel corners may occasionally feature a 45-degree chamfered tab indicator on active terminal tabs to reinforce the sci-fi industrial aesthetic.

## Components

### Buttons
- **Primary Action (Cyber Execution)**: Solid `#059669` fill with `#FFFFFF` text (`label-code-sm`). Transitions to `#047857` on hover. Accented with an optional left-side blinking status square (3x3px).
- **Secondary Action (Subsystem Call)**: Cool slate-white `#FFFFFF` surface with `1px solid #E2E8F0` border and `#0F172A` text. On hover, background shifts to `#F1F5F9` and border to `#0284C7`.
- **Ghost Utility**: Transparent surface with `#334155` text, converting to `#F1F5F9` background on hover. Designed for compact tab switches and panel expanders.

### Chips & Telemetry Pills
- **Active System Node**: Pill shape with pale emerald tint (`#ECFDF5`), `1px solid #A7F3D0` border, `#065F46` monospaced text, and a glowing `#10B981` radial bullet.
- **Compiler Stream Node**: Cyan tint (`#F0F9FF`), `1px solid #BAE6FD` border, `#0369A1` text, indicating background sync and live test coverage.
- **Warning Telemetry**: Amber tint (`#FFFBEB`), `1px solid #FDE68A` border, `#92400E` text.

### Inputs & Terminal Fields
- **Inspector Input**: Flat `#FFFFFF` surface, `1px solid #CBD5E1` border, `0.25rem` radius, typed in `JetBrains Mono` (`label-code-md`). Focused states switch the border to `#0284C7` with a cyan ambient ring (`box-shadow: 0 0 0 2px rgba(2, 132, 199, 0.15)`).
- **Terminal Shell Prompt**: Root background `#F8FAFC` embedded inside an `#E2E8F0` casing. The prompt line starts with an emerald prompt anchor (`>_`), trailing a blinking cyan block cursor (`#0284C7`).

### Cards & Telemetry Panels
- **HUD Panel**: Constructed with `#FFFFFF` background and `#E2E8F0` border. Headers feature an uppercase title (`label-caps-telemetry`) alongside real-time execution metrics.
- **Synthetic Agent Bubble**: Distinct card with a subtle vertical accent stripe on the left edge (`2px solid #0284C7`), crisp `#F8FAFC` interior fill, and monospaced parameter tables.

### Checkboxes & Segmented Switches
- **Instrument Checkbox**: Sharp `4px` rounded square with a `1.5px solid #94A3B8` border. When checked, transitions to `#059669` background with a clean white vector checkmark.
- **Segmented Mode Switcher**: `#F1F5F9` recessed track holding sliding `#FFFFFF` tabs bounded by `1px solid #CBD5E1` and micro drop shadow for rapid toolchain swapping.