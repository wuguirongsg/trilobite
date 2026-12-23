# Independent finish review — C0 native probe (re-review)

Date: 2026-10-12. Re-review after the `RuntimeStyle::ALLOY` → `DEFAULT` window-frame
fix, re-verified on real hardware at 14:17 CST. Role: fresh generic reviewer under the
impeccable degraded finish-review contract; the dedicated shipped role was unavailable.
Scope: macOS experimental native display/input surface only, not full C0 acceptance.

## disposition

**ship** for the bounded feasibility surface. This does not approve Chinese IME,
effective sandbox enforcement, trusted/external context separation or Windows.

## persistence

The C0 evidence set exists. `trusted-pane-desktop.png` was re-captured from the fixed
build (2026-10-12 14:17): native macOS window controls, no Alloy capsule, left manual
fixture / 300px right fixed local status view. `ui/PRODUCT.md`, the local direction
brief and the desktop/compact screenshots persist. Missing global DESIGN.md is
pre-existing documentation drift, excluded from this precise extension.

## fidelity

The host window now uses CEF `RuntimeStyle::DEFAULT`, so it borrows the native macOS
window frame; the re-capture shows the red/yellow/green window controls, replacing the
earlier self-drawn Alloy capsule that violated the native-control requirement. The left
pane is the inherited white manual fixture; the right pane is fixed local status copy
that names its boundary. System typography, native window affordances and one real
browser view match the six-block direction contract. Experimental / no-Agent /
fictional-Cookie wording is legible; Chinese paste is correctly distinguished from IME
proof.

## ceiling

The approved engineering surface has reached its display/input fidelity ceiling; adding
a new identity or the C1 workspace would exceed scope.

## material_fixes

None outstanding for this surface. The earlier Alloy-capsule deviation is resolved and
re-verified. Remaining security/platform gates are acceptance blockers, not cosmetic
polish tasks.

## keep

Keep native controls, synthetic test copy, the unchanged incumbent fixture and the
existing WK entry. The proof images are review evidence, not shipping raster assets.
