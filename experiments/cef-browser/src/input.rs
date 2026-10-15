//! Native input injection.
//!
//! Events are pushed through CEF's own browser input pipeline
//! (`send_mouse_move_event` / `send_mouse_click_event` / `send_mouse_wheel_event`
//! / `send_key_event`) instead of being synthesised inside the page. That is the
//! exact difference the driver study measures: a JavaScript `el.click()`
//! produces `event.isTrusted === false`, while browser-level injection produces
//! `event.isTrusted === true` and is indistinguishable from a real user.
//!
//! Everything here runs on CEF's UI thread, is paced with jittered delays, and
//! is driven only by the host's bounded action contract. The page can never
//! reach into it, and handing control back to the user aborts mid-sequence.

use std::sync::Arc;

use cef::*;
use serde_json::json;
use trilobite_cef_c0::{jitter_ms, windows_key_code, KeyStep, Point};

/// Minimum human-like rhythm, in milliseconds. Deliberately jittered because
/// perfectly regular timing is itself a fingerprint.
const MOVE_SETTLE_MS: u32 = 45;
const CLICK_SETTLE_MS: u32 = 60;
const KEY_BASE_MS: u32 = 28;

fn main_host() -> Option<BrowserHost> {
    crate::host::main_browser().and_then(|browser| browser.host())
}

fn mouse(x: i32, y: i32) -> MouseEvent {
    MouseEvent { x, y, modifiers: 0 }
}

fn build_key(kind: KeyEventType, character: char, code: char, editable: i32) -> KeyEvent {
    // Built from `Default` so the CEF `size` field is always the real struct
    // size (`size_of::<_cef_key_event_t>()`) rather than an assumption.
    KeyEvent {
        type_: kind,
        windows_key_code: windows_key_code(code),
        character: character as u32 as u16,
        unmodified_character: character as u32 as u16,
        focus_on_editable_field: editable,
        ..Default::default()
    }
}

/// One full key press: raw key down, the character event that inserts text,
/// then key up.
///
/// The character is carried on **all three** events on purpose. CEF's macOS
/// translation (browser_platform_delegate_native_mac.mm) treats a key event
/// whose `character` and `unmodified_character` are both zero as an
/// `NSEventTypeFlagsChanged`, i.e. a modifier-key change — so sending
/// character-less down/up events corrupts the sequence. A real key press
/// carries its character on every event.
fn press_char(host: &BrowserHost, ch: char) {
    host.send_key_event(Some(&build_key(KeyEventType::RAWKEYDOWN, ch, ch, 0)));
    host.send_key_event(Some(&build_key(KeyEventType::CHAR, ch, ch, 1)));
    host.send_key_event(Some(&build_key(KeyEventType::KEYUP, ch, ch, 0)));
}

fn press_enter(host: &BrowserHost) {
    host.send_key_event(Some(&build_key(KeyEventType::RAWKEYDOWN, '\r', '\r', 0)));
    host.send_key_event(Some(&build_key(KeyEventType::CHAR, '\r', '\r', 1)));
    host.send_key_event(Some(&build_key(KeyEventType::KEYUP, '\r', '\r', 0)));
}

wrap_task! {
    struct ClickAt { point: Point, id: String }
    impl Task {
        fn execute(&self) {
            if crate::chat::handed_over() {
                crate::chat::finish_native(&self.id, false, json!({"message":"已交给你操作，动作未执行。"}));
                return;
            }
            let Some(host) = main_host() else {
                crate::chat::finish_native(&self.id, false, json!({"message":"当前页面未就绪。"}));
                return;
            };
            // Move first, then click: a jump-then-click with no pointer path is
            // itself unusual for a real user.
            host.send_mouse_move_event(Some(&mouse(self.point.x, self.point.y)), 0);
            let mut press = ClickPress::new(self.point, self.id.clone());
            post_delayed_task(ThreadId::UI, Some(&mut press), jitter_ms(0, MOVE_SETTLE_MS) as i64);
        }
    }
}

wrap_task! {
    struct ClickPress { point: Point, id: String }
    impl Task {
        fn execute(&self) {
            let Some(host) = main_host() else {
                crate::chat::finish_native(&self.id, false, json!({"message":"当前页面未就绪。"}));
                return;
            };
            let event = mouse(self.point.x, self.point.y);
            host.send_mouse_click_event(Some(&event), MouseButtonType::LEFT, 0, 1);
            host.send_mouse_click_event(Some(&event), MouseButtonType::LEFT, 1, 1);
            crate::chat::finish_native(&self.id, true, json!({"note":"已点击","injected":"native"}));
        }
    }
}

wrap_task! {
    struct ScrollAt { point: Point, dy: i32, id: String }
    impl Task {
        fn execute(&self) {
            if crate::chat::handed_over() {
                crate::chat::finish_native(&self.id, false, json!({"message":"已交给你操作，动作未执行。"}));
                return;
            }
            let Some(host) = main_host() else {
                crate::chat::finish_native(&self.id, false, json!({"message":"当前页面未就绪。"}));
                return;
            };
            // Keyboard and wheel events are only delivered to a focused view,
            // unlike mouse events which are routed by coordinate.
            host.set_focus(1);
            let event = mouse(self.point.x, self.point.y);
            host.send_mouse_wheel_event(Some(&event), 0, self.dy);
            crate::chat::finish_native(&self.id, true, json!({"note":format!("已滚动 {}px", self.dy),"injected":"native"}));
        }
    }
}

wrap_task! {
    struct TypeInto { point: Point, steps: Arc<Vec<KeyStep>>, id: String }
    impl Task {
        fn execute(&self) {
            if crate::chat::handed_over() {
                crate::chat::finish_native(&self.id, false, json!({"message":"已交给你操作，动作未执行。"}));
                return;
            }
            let Some(host) = main_host() else {
                crate::chat::finish_native(&self.id, false, json!({"message":"当前页面未就绪。"}));
                return;
            };
            // Typing needs the field focused, and only a real click focuses it
            // the way a user would (JS focus() would not move the caret state).
            // The browser itself must be focused too, or key events are dropped.
            host.set_focus(1);
            let event = mouse(self.point.x, self.point.y);
            host.send_mouse_move_event(Some(&event), 0);
            host.send_mouse_click_event(Some(&event), MouseButtonType::LEFT, 0, 1);
            host.send_mouse_click_event(Some(&event), MouseButtonType::LEFT, 1, 1);
            let note = if matches!(self.steps.last(), Some(KeyStep::Enter)) { "已输入并回车" } else { "已输入" };
            let mut keys = PacedKeys::new(self.steps.clone(), 0, self.id.clone(), note.to_string());
            post_delayed_task(ThreadId::UI, Some(&mut keys), jitter_ms(0, CLICK_SETTLE_MS) as i64);
        }
    }
}

wrap_task! {
    struct PacedKeys { steps: Arc<Vec<KeyStep>>, index: usize, id: String, note: String }
    impl Task {
        fn execute(&self) {
            if self.index >= self.steps.len() {
                crate::chat::finish_native(&self.id, true, json!({"note":self.note,"injected":"native"}));
                return;
            }
            if crate::chat::handed_over() {
                crate::chat::finish_native(&self.id, false, json!({"message":"已交给你操作，输入已中止。"}));
                return;
            }
            let Some(host) = main_host() else {
                crate::chat::finish_native(&self.id, false, json!({"message":"当前页面未就绪。"}));
                return;
            };
            match self.steps[self.index] {
                KeyStep::Char(ch) => press_char(&host, ch),
                KeyStep::Enter => press_enter(&host),
            }
            let mut next = PacedKeys::new(self.steps.clone(), self.index + 1, self.id.clone(), self.note.clone());
            post_delayed_task(ThreadId::UI, Some(&mut next), jitter_ms(self.index, KEY_BASE_MS) as i64);
        }
    }
}

pub fn click(point: Point, id: &str) {
    let mut task = ClickAt::new(point, id.to_string());
    post_task(ThreadId::UI, Some(&mut task));
}

pub fn scroll(point: Point, dy: i32, id: &str) {
    let mut task = ScrollAt::new(point, dy, id.to_string());
    post_task(ThreadId::UI, Some(&mut task));
}

pub fn type_text(point: Point, text: &str, id: &str) {
    let steps: Arc<Vec<KeyStep>> = Arc::new(trilobite_cef_c0::key_steps(text));
    let mut task = TypeInto::new(point, steps, id.to_string());
    post_task(ThreadId::UI, Some(&mut task));
}
