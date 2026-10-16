//! Host-only visibility policy. No website content or page-callable UI bridge.
use std::time::{Duration, Instant};

pub const HIDE_DELAY: Duration = Duration::from_millis(450);

#[derive(Default)]
pub struct ToolbarVisibility {
    scrolled: bool,
    home: bool,
    visible: bool,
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

    pub fn scroll_down(&mut self) {
        if !self.home {
            self.scrolled = true;
            self.scroll_pending = true;
        }
    }

    pub fn update(&mut self, now: Instant, hovering: bool, focused: bool, menu: bool) -> bool {
        if self.home || !self.scrolled || hovering || focused || menu {
            self.visible = true;
            self.hide_at = None;
        } else if self.scroll_pending {
            self.visible = false;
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

    #[test]
    fn scroll_collapses_but_hover_reveals_with_a_cancellable_delay() {
        let now = Instant::now();
        let mut state = ToolbarVisibility::default();
        state.reset(false);
        assert!(state.update(now, false, false, false));
        state.scroll_down();
        assert!(!state.update(now, false, false, false));
        assert!(state.update(now, true, false, false));
        assert!(state.update(now, false, false, false));
        assert!(state.update(
            now + HIDE_DELAY - Duration::from_millis(1),
            false,
            false,
            false
        ));
        assert!(state.update(now + HIDE_DELAY, true, false, false));
        assert!(state.update(now + HIDE_DELAY, false, false, false));
        assert!(!state.update(now + HIDE_DELAY * 2, false, false, false));
    }

    #[test]
    fn home_editing_and_native_menu_protect_the_controls() {
        let now = Instant::now();
        let mut state = ToolbarVisibility::default();
        state.reset(true);
        state.scroll_down();
        assert!(state.update(now, false, false, false));
        state.reset(false);
        state.scroll_down();
        assert!(state.update(now, false, true, false));
        assert!(state.update(now, false, false, true));
        assert!(state.update(now, false, false, false));
        assert!(!state.update(now + HIDE_DELAY, false, false, false));
        state.reset(false);
        assert!(state.update(now + HIDE_DELAY, false, false, false));
    }
}
