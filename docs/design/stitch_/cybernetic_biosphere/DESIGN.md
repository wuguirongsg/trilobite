---
name: Cybernetic Biosphere
colors:
  surface: '#10141a'
  surface-dim: '#10141a'
  surface-bright: '#353940'
  surface-container-lowest: '#0a0e14'
  surface-container-low: '#181c22'
  surface-container: '#1c2026'
  surface-container-high: '#262a31'
  surface-container-highest: '#31353c'
  on-surface: '#dfe2eb'
  on-surface-variant: '#b9cbbc'
  inverse-surface: '#dfe2eb'
  inverse-on-surface: '#2d3137'
  outline: '#849587'
  outline-variant: '#3b4a3f'
  surface-tint: '#00e38b'
  primary: '#f4fff3'
  on-primary: '#00391f'
  primary-container: '#00ff9d'
  on-primary-container: '#007143'
  inverse-primary: '#006d40'
  secondary: '#bdf4ff'
  on-secondary: '#00363d'
  secondary-container: '#00e3fd'
  on-secondary-container: '#00616d'
  tertiary: '#fffaff'
  on-tertiary: '#412d00'
  tertiary-container: '#ffda9c'
  on-tertiary-container: '#815c00'
  error: '#ffb4ab'
  on-error: '#690005'
  error-container: '#93000a'
  on-error-container: '#ffdad6'
  primary-fixed: '#56ffa8'
  primary-fixed-dim: '#00e38b'
  on-primary-fixed: '#002110'
  on-primary-fixed-variant: '#00522f'
  secondary-fixed: '#9cf0ff'
  secondary-fixed-dim: '#00daf3'
  on-secondary-fixed: '#001f24'
  on-secondary-fixed-variant: '#004f58'
  tertiary-fixed: '#ffdea8'
  tertiary-fixed-dim: '#ffba20'
  on-tertiary-fixed: '#271900'
  on-tertiary-fixed-variant: '#5e4200'
  background: '#10141a'
  on-background: '#dfe2eb'
  surface-variant: '#31353c'
typography:
  display-lg:
    fontFamily: Space Grotesk
    fontSize: 32px
    fontWeight: '700'
    lineHeight: 40px
    letterSpacing: -0.02em
  headline-md:
    fontFamily: Space Grotesk
    fontSize: 20px
    fontWeight: '600'
    lineHeight: 28px
    letterSpacing: -0.01em
  headline-sm:
    fontFamily: Space Grotesk
    fontSize: 15px
    fontWeight: '600'
    lineHeight: 22px
    letterSpacing: 0.01em
  body-lg:
    fontFamily: Geist
    fontSize: 15px
    fontWeight: '400'
    lineHeight: 24px
  body-md:
    fontFamily: Geist
    fontSize: 13px
    fontWeight: '400'
    lineHeight: 20px
  body-sm:
    fontFamily: Geist
    fontSize: 12px
    fontWeight: '400'
    lineHeight: 18px
  code-md:
    fontFamily: JetBrains Mono
    fontSize: 13px
    fontWeight: '400'
    lineHeight: 21px
  code-sm:
    fontFamily: JetBrains Mono
    fontSize: 11.5px
    fontWeight: '400'
    lineHeight: 16px
  label-caps:
    fontFamily: JetBrains Mono
    fontSize: 10px
    fontWeight: '600'
    lineHeight: 14px
    letterSpacing: 0.08em
  hud-metric:
    fontFamily: JetBrains Mono
    fontSize: 11px
    fontWeight: '500'
    lineHeight: 14px
    letterSpacing: 0.02em
rounded:
  sm: 0.125rem
  DEFAULT: 0.25rem
  md: 0.375rem
  lg: 0.5rem
  xl: 0.75rem
  full: 9999px
spacing:
  unit-2xs: 2px
  unit-xs: 4px
  unit-sm: 8px
  unit-md: 12px
  unit-base: 16px
  unit-lg: 20px
  unit-xl: 24px
  unit-2xl: 32px
  sidebar-left-width: 260px
  sidebar-right-width: 380px
---

## Brand & Style

This design system establishes a **Refined Cyberpunk & Futuristic Cyber-Minimalist** interface engineered for autonomous AI runtime execution, agentic codegen, and cognitive feedback telemetry. Unlike retro 80s synthwave or harsh neon noise, this paradigm treats intelligent software as a *synthetic digital organism*: precise, disciplined, and dark-adapted.

### Core Philosophy
- **Instrument Precision over Clutter:** Interfaces function like advanced aerospace telemetry and cyber-deck consoles. Data density is high, but noise is zero.
- **Controlled Luminescence:** Neon is never decorative filler; it acts purely as dynamic state telemetry—pulsing when thinking, solid when executing, sharp amber when an autonomous guardrail trips.
- **Architectural Edge:** Subtle chamfered corner cuts (45-degree cyber notches), 1px micro-borders, and faint dot-matrix grids replace muddy drop shadows and heavy organic curves.
- **Ergonomics for Extended Focus:** A deep obsidian base prevents eye fatigue during 12-hour continuous agentic monitoring and debugging cycles.

## Colors

The palette operates on calibrated contrast tiers designed for absolute clarity across dark mode surfaces.

### Primary Color: Cyber Emerald (`#00FF9D`)
The principal energetic beacon representing autonomous life, agent execution health, and positive assertion. Used for active tabs, primary commit actions, completed cognitive runs, and pulse emitters.

### Secondary Color: Electric Cyan (`#00E5FF`)
The analytical frequency. Utilized for cognitive reflection links, LLM telemetry readouts, token rate counters, active file links, and tool-call invocation tags.

### Tertiary Color: Kinetic Amber (`#FFB800`)
The precision guardrail signal. Reserved for mutation alerts, Git divergence, sidecar warnings, pending manual approval checkpoints, and boundary modifications.

### Neutral System: Deep Obsidian (`#0D1117`) & Dark Slate
- **Void Base (`#080A0E`):** App shell canvas and window margins.
- **Surface Canvas (`#0D1117`):** Primary editor background and main pane surfaces.
- **Surface Elevated (`#161B22`):** Navigation sidebars, file tree panels, and secondary inspector drawers.
- **Surface Overlay (`#21262D`):** Micro-chips, tool call capsules, input fields, and hover overlays.
- **Micro-Border (`rgba(240, 246, 252, 0.1)`): Crisp 1px structural dividing lines.
- **Glow Accent Border (`rgba(0, 255, 157, 0.35)`):** Focused states and streaming runtimes.
- **Text Primary (`#F0F6FC`):** Maximum readability crisp light silver.
- **Text Muted (`#8B949E`):** Line numbers, metadata tags, tool telemetry subtitles.

## Typography

The typographic hierarchy establishes a deliberate tension between geometric futurism and developer precision:

- **Headlines (`Space Grotesk`):** Technical, angular display typography for product framing, pane titling, and top-level modal HUD titles.
- **Body (`Geist`):** Neutral, hyper-legible geometric grotesque for agent conversation streams, Markdown documentation, and rationale breakdowns.
- **Code & Labels (`JetBrains Mono`):** Monospaced precision for file trees, code blocks, JSON tool arguments, cognitive timeline states, and micro-HUD badges. All system status indicators, tokens counters, and telemetry metrics use uppercase monospaced rendering (`label-caps`).

## Layout & Spacing

The workstation implements an ultra-responsive, fixed-flexible **3-Column Command Cockpit Layout**:

1. **Left Column (Context & File Matrix - `260px`):** Collapsible file tree, workspace selectors, Git delta branches, and agent skill libraries.
2. **Center Column (Core Execution & Markdown/Code Canvas - Flexible `1fr`):** Breadcrumbs, split code views, Markdown editing panes with inline diffs, and sidecar sync indicators.
3. **Right Column (Autonomous Cognitive Telemetry HUD - `380px` to `440px`):** Live model trace stream, tool invocation stacks (`read_file`, `list_dir`), internal chain-of-thought reflection accordions, and agent input trigger bar.

### Spacing Rhythm
- **Rhythm Density:** Built on a tight `4px`/`8px` base. Information density is prioritized over decorative whitespace.
- **Panels & Dividers:** Separated by hairline `1px` borders (`#21262D`) with seamless zero-gap transitions between panels.
- **Dot-Matrix Micro Texture:** Canvas workspaces feature an ultra-subtle SVG dot-matrix grid pattern (`radial-gradient(rgba(240, 246, 252, 0.05) 1px, transparent 0)`) sized at `16px × 16px` to maintain depth without distracting readability.

## Elevation & Depth

This system avoids heavy drop shadows and fuzzy ambient light. Depth is established through **Structural Luminescence and Tonal Tiering**:

- **Tier 0 (Root Void):** `#080A0E` - Framing edge of the workstation window.
- **Tier 1 (Base Worksurface):** `#0D1117` - Code editor and primary Markdown pane.
- **Tier 2 (Console Sidebars):** `#161B22` - File tree and HUD inspector panes.
- **Tier 3 (Floating HUD Nodes & Tool Chips):** `#21262D` - Chamfered badges, interactive dropdowns, and message cards.
- **Glow Borders (Cybernetic Precision):** Hovered and active elements receive a dual stroke:
  - `1px solid rgba(0, 255, 157, 0.4)` inner border.
  - `box-shadow: 0 0 12px -2px rgba(0, 255, 157, 0.18)` focused glow.
- **Reflection Glass:** Modals and tool confirmation popups use `backdrop-filter: blur(12px)` over `rgba(13, 17, 23, 0.85)` with a hairline highlight `rgba(240, 246, 252, 0.08)` along the top edge.

## Shapes

The design system uses a strict **Geometric Micro-Radius (Level 1)** with specialized **Cyber Chamfer Cuts**:

- **Standard Elements:** `4px` corner radius (`0.25rem`) applied to input fields, buttons, and conversation cards, preserving an engineered, technical feel.
- **Cyber Chamfer (Angle Cut):** Special interactive triggers, action buttons, and active tabs employ a 45-degree clipped corner (`clip-path: polygon(0 0, calc(100% - 6px) 0, 100% 6px, 100% 100%, 0 100%)`).
- **Pill Micro-Badges:** Tool call status chips (`completed`, `running`) utilize an ultra-compact `9999px` full capsule radius, standing in dynamic contrast to the structural grid.

## Components

### Buttons & Action Triggers
- **Primary Cyber Button:** Background `#00FF9D`, text `#080A0E` (JetBrains Mono bold), with a 45° chamfered top-right corner. On hover, produces an intense green perimeter aura (`0 0 14px rgba(0, 255, 157, 0.4)`).
- **Secondary Ghost Wire Button:** Background transparent, border `1px solid #30363D`, text `#F0F6FC`. On hover, border turns `#00E5FF` with text tinted cyan.
- **Run/Autonomous Action Button:** Deep slate background with a constant pulsing emerald pip (`2px × 2px` ping animation) indicating live thread orchestration.

### Chips & Micro-Capsules
- **Tool Invocation Tag:** Monospaced 11px capsule displaying terminal calls (`list_dir`, `read_file`). Styled with background `#161B22`, border `1px solid #30363D`, and an icon indicator showing output diffs.
- **Autonomous State Chip:** 
  - *Thinking:* Subtle electric cyan border with a breathing shimmer animation.
  - *Verified:* Cyber emerald text with a micro `✓` glyph.
  - *Boundary Alert:* Kinetic amber border with caution glyph `⚠`.

### Agent Reflection HUD & Chat Nodes
- **Agent Output Card:** Enclosed in a hairline slate border with a top left header displaying the agent signature (`TRILOBITE • deepseek-v4-flash`), latency metrics (`142ms`), and token generation speeds.
- **Collapsible Reasoning Accordion ("思考过程"):** Monospaced disclosure panel in `#161B22` featuring a left accent border in `#00E5FF` (`2px` solid). Expanding smoothly reveals un-truncated chain-of-thought tokens.

### Editor & Markdown Specifications
- **AGENTS.md Directives:** Line numbers in `#484F58`. Headings auto-adorned with faint `#00FF9D` hashtag counters. Focus lines highlighted with `rgba(0, 255, 157, 0.04)` and a left border pip.
- **Self-Evolution Guardrail Indicator:** Read-only supervisor boundaries marked with subtle amber dotted borders and a lock icon badge (`#FFB800`).

### Interactive Console Input
- Docked terminal-style composer with multi-line expandability. Features active model chips, file-attachment pills, and a floating chamfered send arrow illuminated in neon mint upon input detection.