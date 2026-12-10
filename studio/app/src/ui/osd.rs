//! On-screen hints for a mouse's DPI and profile buttons (issue #60), an
//! experiment that is off unless `Settings::osd` is on.
//!
//! A mouse in normal mode reports a DPI change on its own (input report
//! `05 02`), which the daemon reads and keeps for `osd.events`. A thread of
//! its own asks for those five times a second, on a connection of its own so a
//! slow Bluetooth call on the worker cannot hold a hint back, as `presses.rs`
//! does. A profile switch reports nothing; the worker's existing poll of the
//! active profile tells us instead, so its hint can come up to two seconds late.
//!
//! Idle costs nothing: with the setting off the thread sleeps on a condition
//! variable and holds no connection, and the daemon closes the mouse's reader
//! once it is no longer asked. With it on, nothing is drawn and no frame asked
//! for until a hint arrives; while one is up, a single repaint is asked for at
//! the moment it goes (issue #28: a window that keeps asking spins a core).

use super::app::title;
use crate::settings::Settings;
use crate::shell;
use crate::worker::Snapshot;
use egui::{vec2, Align, CornerRadius, Frame, Layout, Margin, Rect, RichText, Sense, Stroke};
use openrazer_studio_core::rpc::Client;
use openrazer_studio_core::theme::{self, ACCENT, BORDER, SURFACE, TEXT, TEXT_DIM};
use openrazer_studio_core::{t, tf, widgets};
use serde_json::{json, Value};
use std::sync::{Condvar, Mutex, MutexGuard, OnceLock};
use std::time::{Duration, Instant};

/// How often the daemon is asked while hints are on.
const POLL: Duration = Duration::from_millis(200);
/// How long a hint stays.
const SHOWN: Duration = Duration::from_millis(1500);
/// The lowest DPI the bar counts from.
const MIN_DPI: f64 = 100.0;

#[derive(Clone, Debug, PartialEq)]
enum Kind {
    Dpi(i64, i64),
    Profile(i64),
}

#[derive(Clone, Debug, PartialEq)]
struct Hint {
    serial: String,
    kind: Kind,
}

#[derive(Default)]
struct State {
    enabled: bool,
    /// To wake the window when a hint comes in while nothing is being drawn.
    ctx: Option<egui::Context>,
    /// The newest hint not yet shown: a newer one replaces it.
    next: Option<Hint>,
    showing: Option<(Hint, Instant)>,
}

struct Shared {
    state: Mutex<State>,
    wake: Condvar,
}

fn shared() -> &'static Shared {
    static SHARED: OnceLock<&'static Shared> = OnceLock::new();
    SHARED.get_or_init(|| {
        let shared: &'static Shared = Box::leak(Box::new(Shared { state: Mutex::new(State::default()), wake: Condvar::new() }));
        std::thread::Builder::new().name("osd".into()).spawn(move || follow(shared)).ok();
        shared
    })
}

fn lock(shared: &Shared) -> MutexGuard<'_, State> {
    shared.state.lock().unwrap_or_else(|e| e.into_inner())
}

/// Queue `hint` and wake the window, if hints are on.
fn push(hint: Hint) {
    let shared = shared();
    let mut state = lock(shared);
    if !state.enabled {
        return;
    }
    state.next = Some(hint);
    if let Some(ctx) = &state.ctx {
        ctx.request_repaint();
    }
}

/// The worker saw `serial`'s active onboard profile change to `profile`.
pub fn profile_changed(serial: &str, profile: i64) {
    push(Hint { serial: serial.to_string(), kind: Kind::Profile(profile) });
}

/// Asks the daemon for DPI changes while hints are on; sleeps otherwise.
fn follow(shared: &'static Shared) {
    let mut client: Option<Client> = None;
    let mut seq: Option<u64> = None;
    loop {
        {
            let mut state = lock(shared);
            if !state.enabled {
                // Let the daemon go too: it stops reading the mice once nobody asks.
                client = None;
                seq = None;
                while !state.enabled {
                    state = shared.wake.wait(state).unwrap_or_else(|e| e.into_inner());
                }
            }
        }
        if client.is_none() {
            client = Client::connect().ok();
        }
        let Some(c) = client.as_mut() else {
            std::thread::sleep(Duration::from_secs(2));
            continue;
        };
        let params = match seq {
            Some(since) => json!({ "since": since }),
            None => json!({}),
        };
        match c.call("osd.events", params) {
            Ok(answer) => {
                let newest = parse(&answer, seq.is_some()).pop();
                seq = answer["seq"].as_u64().or(seq);
                if let Some(hint) = newest {
                    push(hint);
                }
            }
            // An older daemon has no such call, or it went away: try again
            // later rather than five times a second.
            Err(_) => {
                client = None;
                std::thread::sleep(Duration::from_secs(2));
            }
        }
        std::thread::sleep(POLL);
    }
}

/// The DPI changes in one answer the mouse made itself. None on the first
/// answer, which only finds the place to start from; none the daemon marks as
/// the echo of a DPI Studio set (`host`); and none that only repeat the DPI
/// the mouse already had (`same`), as a wireless mouse does when it wakes.
fn parse(answer: &Value, started: bool) -> Vec<Hint> {
    if !started {
        return Vec::new();
    }
    answer["events"]
        .as_array()
        .map(|list| {
            list.iter()
                .filter(|e| e["kind"] == "dpi" && e["host"] != true && e["same"] != true)
                .filter_map(|e| Some(Hint { serial: e["serial"].as_str()?.to_string(), kind: Kind::Dpi(e["x"].as_i64()?, e["y"].as_i64()?) }))
                .collect()
        })
        .unwrap_or_default()
}

/// How far along the bar `dpi` is, on a log scale up to `max`: each doubling
/// is the same step, as it feels under the hand.
fn fraction(dpi: i64, max: i64) -> f32 {
    let (dpi, max) = (dpi.max(1) as f64, (max as f64).max(MIN_DPI * 2.0));
    ((dpi / MIN_DPI).ln() / (max / MIN_DPI).ln()).clamp(0.0, 1.0) as f32
}

/// Called every frame: shows the hint that is due, if hints are on.
pub fn show(ctx: &egui::Context, settings: &Settings, snap: &Snapshot) {
    let shared = shared();
    let hint = {
        let mut state = lock(shared);
        if state.enabled != settings.osd {
            state.enabled = settings.osd;
            shared.wake.notify_all();
        }
        if !state.enabled {
            state.next = None;
            state.showing = None;
            return;
        }
        if state.ctx.is_none() {
            state.ctx = Some(ctx.clone());
        }
        let now = Instant::now();
        if let Some(next) = state.next.take() {
            state.showing = Some((next, now + SHOWN));
        }
        if state.showing.as_ref().is_some_and(|(_, until)| now >= *until) {
            state.showing = None;
        }
        let Some((hint, until)) = state.showing.clone() else { return };
        // Once, when it goes: that frame no longer shows the window, which closes it.
        ctx.request_repaint_after(until - now);
        hint
    };
    window(ctx, &hint, snap);
}

fn window(ctx: &egui::Context, hint: &Hint, snap: &Snapshot) {
    let size = vec2(260.0, 78.0);
    // A caption of its own: corners are rounded on the window found by it.
    let caption = t("DPI and profile hint");
    let mut builder = egui::ViewportBuilder::default()
        .with_title(caption)
        .with_decorations(false)
        .with_always_on_top()
        .with_resizable(false)
        .with_taskbar(false)
        .with_active(false)
        .with_mouse_passthrough(true)
        .with_inner_size(size);
    if let Some(at) = shell::above_taskbar(size, ctx.pixels_per_point()) {
        builder = builder.with_position(at);
    }
    let device = snap.devices.iter().find(|d| d.serial == hint.serial);
    let name = device.map(|d| title(d, snap)).unwrap_or_default();
    let max_dpi = snap.details.get(&hint.serial).and_then(|d| d.caps.as_ref()).and_then(|caps| caps["max_dpi"].as_i64()).unwrap_or(16000);
    ctx.show_viewport_immediate(egui::ViewportId::from_hash_of("osd-hint"), builder, |ctx, _| {
        shell::round_corners(caption);
        let frame = Frame::new().fill(SURFACE).stroke(Stroke::new(1.0_f32, BORDER)).inner_margin(Margin::symmetric(18, 12));
        egui::CentralPanel::default().frame(frame).show(ctx, |ui| {
            ui.spacing_mut().item_spacing.y = 4.0;
            let width = ui.available_width();
            ui.label(widgets::galley_fit(ui, &name, theme::bold(12.0), TEXT_DIM, width));
            match hint.kind {
                Kind::Dpi(x, y) => {
                    ui.with_layout(Layout::left_to_right(Align::Max), |ui| {
                        ui.spacing_mut().item_spacing.x = 6.0;
                        let figure = if x == y { x.to_string() } else { format!("{x} × {y}") };
                        ui.label(RichText::new(figure).font(theme::heavy(22.0)).color(TEXT));
                        ui.label(RichText::new(t("DPI")).size(12.5).color(TEXT_DIM));
                    });
                    let (rect, _) = ui.allocate_exact_size(vec2(width, 4.0), Sense::hover());
                    ui.painter().rect_filled(rect, CornerRadius::same(2), BORDER);
                    let fill = Rect::from_min_size(rect.min, vec2(rect.width() * fraction(x.max(y), max_dpi), rect.height()));
                    ui.painter().rect_filled(fill, CornerRadius::same(2), ACCENT);
                }
                Kind::Profile(profile) => {
                    ui.label(RichText::new(tf("Profile {}", &[&profile])).font(theme::heavy(22.0)).color(TEXT));
                }
            }
        });
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_first_answer_only_finds_the_place() {
        let answer = json!({ "seq": 3, "events": [{ "seq": 3, "serial": "A", "kind": "dpi", "x": 1600, "y": 1600, "host": false }] });
        assert!(parse(&answer, false).is_empty());
        assert_eq!(parse(&answer, true), vec![Hint { serial: "A".into(), kind: Kind::Dpi(1600, 1600) }]);
    }

    #[test]
    fn a_dpi_studio_set_itself_is_no_hint() {
        let answer = json!({ "seq": 5, "events": [
            { "seq": 4, "serial": "A", "kind": "dpi", "x": 800, "y": 800, "host": true },
            { "seq": 5, "serial": "A", "kind": "dpi", "x": 3200, "y": 1600 },
        ] });
        assert_eq!(parse(&answer, true), vec![Hint { serial: "A".into(), kind: Kind::Dpi(3200, 1600) }]);
    }

    #[test]
    fn a_wake_that_repeats_the_dpi_is_no_hint() {
        let answer = json!({ "seq": 7, "events": [
            { "seq": 6, "serial": "A", "kind": "dpi", "x": 1600, "y": 1600, "host": false, "same": true },
            { "seq": 7, "serial": "A", "kind": "dpi", "x": 3200, "y": 3200, "host": false, "same": false },
        ] });
        assert_eq!(parse(&answer, true), vec![Hint { serial: "A".into(), kind: Kind::Dpi(3200, 3200) }]);
    }

    #[test]
    fn the_bar_doubles_in_equal_steps() {
        assert_eq!(fraction(100, 25600), 0.0);
        assert_eq!(fraction(25600, 25600), 1.0);
        assert!((fraction(1600, 25600) - 0.5).abs() < 1e-6);
        assert_eq!(fraction(30000, 25600), 1.0);
        assert_eq!(fraction(0, 16000), 0.0);
        assert!(fraction(800, 0) > 0.0, "a mouse that does not say its maximum still gets a bar");
    }
}
