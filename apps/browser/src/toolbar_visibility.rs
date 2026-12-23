//! Host-only visibility policy. No website content or page-callable UI bridge.
use std::time::{Duration, Instant};

pub const HIDE_DELAY: Duration = Duration::from_millis(450);

#[derive(Default)]
pub struct ToolbarVisibility {
    scrolled: bool,
    home: bool,
    visible: bool,
    /// Once the user calls the controls back (hover, focus, native menu) they
    /// stay open until an explicit scroll-down. Websites often place their own
    /// fixed header near the top, so hiding on pointer-leave made the toolbar
    /// flicker exactly where users need to click.
    sticky: bool,
    hide_at: Option<Instant>,
    scroll_pending: bool,
}

impl ToolbarVisibility {
    pub fn reset(&mut self, home: bool) {
        *self = Self {
            home,
            visible: true,
            ..Self::default()
        };
    }

    /// A deliberate scroll-down: collapse the controls and drop any pin.
    pub fn scroll_down(&mut self) {
        if !self.home {
            self.scrolled = true;
            self.scroll_pending = true;
            self.sticky = false;
        }
    }

    pub fn update(&mut self, now: Instant, hovering: bool, focused: bool, menu: bool) -> bool {
        if self.home || !self.scrolled {
            self.visible = true;
            self.hide_at = None;
        } else if self.scroll_pending {
            // Scrolling wins even while the pointer sits in the reveal strip.
            self.visible = false;
            self.hide_at = None;
        } else if hovering || focused || menu {
            self.visible = true;
            self.hide_at = None;
            self.sticky = true;
        } else if self.sticky {
            self.visible = true;
            self.hide_at = None;
        } else if self.visible {
            let hide_at = self.hide_at.get_or_insert(now + HIDE_DELAY);
            if now >= *hide_at {
                self.visible = false;
                self.hide_at = None;
            }
        }
        self.scroll_pending = false;
        self.visible
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tick(state: &mut ToolbarVisibility, at: Instant, hovering: bool) -> bool {
        state.update(at, hovering, false, false)
    }

    #[test]
    fn reveal_survives_the_pointer_leaving_until_the_next_scroll() {
        let now = Instant::now();
        let mut state = ToolbarVisibility::default();
        state.reset(false);
        assert!(tick(&mut state, now, false));

        state.scroll_down();
        assert!(!tick(&mut state, now, false));

        // The pointer reaches the top strip: the controls come back and pin.
        assert!(tick(&mut state, now + Duration::from_millis(10), true));
        // Leaving is no longer enough to hide them, at any later moment.
        assert!(tick(&mut state, now + Duration::from_millis(500), false));
        assert!(tick(&mut state, now + Duration::from_secs(30), false));
        assert!(tick(&mut state, now + Duration::from_secs(120), false));

        // Only a new scroll-down collapses them again.
        state.scroll_down();
        assert!(!tick(&mut state, now + Duration::from_secs(121), false));
        // And they can be pinned again afterwards.
        assert!(tick(&mut state, now + Duration::from_secs(122), true));
        assert!(tick(&mut state, now + Duration::from_secs(180), false));
    }

    #[test]
    fn home_pages_focus_and_the_native_menu_keep_the_controls_open() {
        let now = Instant::now();
        let mut state = ToolbarVisibility::default();
        state.reset(true);
        state.scroll_down();
        assert!(state.update(now, false, false, false));

        // Focus and the native menu reveal the controls on their own tick, not
        // in the same tick as a scroll (scrolling always wins there).
        state.reset(false);
        state.scroll_down();
        assert!(!state.update(now, false, false, false));
        assert!(state.update(now, false, true, false));
        assert!(state.update(now + Duration::from_secs(5), false, false, false));

        state.reset(false);
        state.scroll_down();
        assert!(!state.update(now, false, false, false));
        assert!(state.update(now, false, false, true));
        assert!(state.update(now + Duration::from_secs(5), false, false, false));
    }

    #[test]
    fn a_scroll_collapses_even_while_the_pointer_is_in_the_reveal_strip() {
        let now = Instant::now();
        let mut state = ToolbarVisibility::default();
        state.reset(false);
        assert!(state.update(now, true, false, false));

        state.scroll_down();
        assert!(!state.update(now, true, false, false));
        // No pin is left behind: the next idle tick stays hidden.
        assert!(!state.update(now + Duration::from_secs(1), false, false, false));
    }
}
