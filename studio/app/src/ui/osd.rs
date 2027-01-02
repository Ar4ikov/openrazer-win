//! On-screen hints for a mouse's DPI and profile buttons (issue #60), an
//! experiment that is off unless `Settings::osd` is on.
//!
//! A mouse in normal mode reports a DPI change on its own (input report
//! `05 02`), which the daemon reads and keeps for `osd.events`. A thread of
//! its own asks for those, on a connection of its own so a slow Bluetooth call
//! on the worker cannot hold a hint back, as `presses.rs` does; the daemon
//! answers when there is one, so a hint is up at once and nobody asks in vain.
//! A profile switch reports nothing by itself. But it usually changes the DPI,
//! and then the profile is asked for right after the DPI came; where it does
//! not, the worker's poll of the active profile tells us, up to two seconds
//! late.
//!
//! The DPI shown is always the last one the mouse reported. A sensitivity
//! clutch reports twice, when it is held and when it is let go: what it is
//! bound to is known from the mouse's own buttons, so its hint stays for as
//! long as it is held.
//!
//! Idle costs nothing: with the setting off the thread sleeps on a condition
//! variable and holds no connection, and the daemon closes the mouse's reader
//! once it is no longer asked. The hint itself is an `overlay.rs` card, which
//! never takes the keyboard from a game.

use super::app::title;
use crate::overlay::{self, Card, Overlay, Place};
use crate::settings::Settings;
use crate::worker::Snapshot;
use egui::{pos2, vec2, CornerRadius, Margin, Rect, Sense};
use openrazer_studio_core::rpc::{Client, RpcError};
use openrazer_studio_core::theme::{self, ACCENT, BORDER_HI, TEXT, TEXT_DIM};
use openrazer_studio_core::{t, tf, widgets};
use serde_json::{json, Value};
use std::collections::{BTreeMap, HashMap};
use std::sync::{Arc, Condvar, Mutex, MutexGuard, OnceLock};
use std::time::{Duration, Instant};

/// How long the daemon may keep a question while nothing happens, in seconds.
const WAIT: f64 = 4.0;
/// How often a daemon that answers at once is asked instead.
const POLL: Duration = Duration::from_millis(200);
/// How long a hint stays.
const SHOWN: Duration = Duration::from_millis(1400);
/// How long it stays for a clutch that is held, if nothing more is heard: the
/// report that it was let go can be lost, as when the mouse is unplugged.
const HELD: Duration = Duration::from_secs(30);
/// The lowest DPI the bar counts from.
const MIN_DPI: f64 = 100.0;

/// Which of the two a hint is about; the other is beside it.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Lead {
    Dpi,
    Profile,
}

#[derive(Clone, Debug, PartialEq)]
struct Hint {
    serial: String,
    lead: Lead,
    dpi: Option<(i64, i64)>,
    profile: Option<i64>,
}

/// What a hint has to know about its mouse, from the worker's snapshot.
#[derive(Clone, Debug, Default, PartialEq)]
struct Facts {
    name: String,
    max_dpi: i64,
    /// DPIs its buttons give while held, and that are no stage of its own.
    clutches: Vec<i64>,
    /// The onboard profiles it lists, by number, with their names.
    profiles: BTreeMap<i64, String>,
    active: Option<i64>,
}

#[derive(Default)]
struct State {
    enabled: bool,
    place: Place,
    /// Studio's window, for its fonts.
    ctx: Option<egui::Context>,
    facts: HashMap<String, Facts>,
    /// The profile each mouse was last seen on, by serial.
    profiles: HashMap<String, i64>,
    /// The last hint, and when it goes.
    hint: Option<(Hint, Instant)>,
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

/// The hint's place on the screen. Clicks go through it.
fn screen() -> &'static Overlay {
    static OVERLAY: OnceLock<Overlay> = OnceLock::new();
    OVERLAY.get_or_init(|| Overlay::new(false))
}

impl State {
    /// A DPI `serial` reported. `same` is one the daemon says it already had:
    /// a mouse waking up, unless it puts right what is on screen now.
    fn dpi(&mut self, serial: &str, dpi: (i64, i64), same: bool, now: Instant) -> bool {
        let up = self.up(serial, now);
        if same && up.as_ref().is_none_or(|hint| hint.dpi == Some(dpi)) {
            return false;
        }
        let held = dpi.0 == dpi.1 && self.facts.get(serial).is_some_and(|facts| facts.clutches.contains(&dpi.0));
        let profile = up.and_then(|hint| hint.profile);
        let hint = Hint { serial: serial.to_string(), lead: Lead::Dpi, dpi: Some(dpi), profile };
        self.hint = Some((hint, now + if held { HELD } else { SHOWN }));
        true
    }

    /// `serial` is on `profile` now, at `dpi` if that is known.
    fn profile(&mut self, serial: &str, profile: i64, dpi: Option<(i64, i64)>, now: Instant) -> bool {
        if self.profiles.insert(serial.to_string(), profile) == Some(profile) {
            return false;
        }
        let dpi = dpi.or_else(|| self.up(serial, now).and_then(|hint| hint.dpi));
        self.hint = Some((Hint { serial: serial.to_string(), lead: Lead::Profile, dpi, profile: Some(profile) }, now + SHOWN));
        true
    }

    /// The hint on screen, if it is this mouse's.
    fn up(&self, serial: &str, now: Instant) -> Option<Hint> {
        self.hint.as_ref().filter(|(hint, until)| hint.serial == serial && now < *until).map(|(hint, _)| hint.clone())
    }

    /// Take in what the worker knows by now. A profile it has changed since is
    /// one picked in Studio, or already told us about: no hint for that.
    fn learn(&mut self, facts: HashMap<String, Facts>) {
        for (serial, new) in &facts {
            if let Some(active) = new.active {
                if self.facts.get(serial).is_none_or(|old| old.active != new.active) {
                    self.profiles.insert(serial.clone(), active);
                }
            }
        }
        self.facts = facts;
    }

    fn put_up(&self) {
        if let (true, Some(ctx), Some((hint, until))) = (self.enabled, &self.ctx, &self.hint) {
            let facts = self.facts.get(&hint.serial).cloned().unwrap_or_default();
            screen().show(ctx, card(hint.clone(), facts, self.place, *until));
        }
    }
}

/// The worker saw `serial`'s active onboard profile change to `profile`.
pub fn profile_changed(serial: &str, profile: i64, dpi: Option<(i64, i64)>) {
    let mut state = lock(shared());
    if state.enabled && state.profile(serial, profile, dpi, Instant::now()) {
        state.put_up();
    }
}

/// Asks the daemon for DPI changes while hints are on; sleeps otherwise.
fn follow(shared: &'static Shared) {
    let mut client: Option<Client> = None;
    let mut seq: Option<u64> = None;
    // A daemon from before 1.8.1 does not know how to wait.
    let mut waits = true;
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
            waits = true;
            // A daemon started again counts its events from nothing.
            seq = None;
        }
        let Some(c) = client.as_mut() else {
            std::thread::sleep(Duration::from_secs(2));
            continue;
        };
        let params = match (seq, waits) {
            (Some(since), true) => json!({ "since": since, "wait": WAIT }),
            (Some(since), false) => json!({ "since": since }),
            (None, _) => json!({}),
        };
        let asked = Instant::now();
        match c.call("osd.events", params) {
            Ok(answer) => {
                let changes = parse(&answer, seq.is_some());
                seq = answer["seq"].as_u64().or(seq);
                if let Some(last) = changes.last() {
                    let hinted = {
                        let mut state = lock(shared);
                        let now = Instant::now();
                        let mut hinted = false;
                        for change in &changes {
                            hinted |= state.dpi(&change.serial, change.dpi, change.same, now);
                        }
                        if hinted {
                            state.put_up();
                        }
                        // Not while a clutch is held: that is no new profile.
                        hinted && state.facts.get(&last.serial).is_some_and(|facts| facts.profiles.len() > 1 && !facts.clutches.contains(&last.dpi.0))
                    };
                    if hinted {
                        if let Some(profile) = c.device(&last.serial, "get_active_onboard_profile", vec![], None).ok().as_ref().and_then(Value::as_i64) {
                            profile_changed(&last.serial, profile, Some(last.dpi));
                        }
                    }
                } else if !waits || asked.elapsed() < Duration::from_millis(50) {
                    std::thread::sleep(POLL);
                }
            }
            Err(RpcError::Remote(_)) if waits && seq.is_some() => waits = false,
            // An older daemon has no such call, or it went away: try again
            // later rather than five times a second.
            Err(_) => {
                client = None;
                std::thread::sleep(Duration::from_secs(2));
            }
        }
    }
}

#[derive(Clone, Debug, PartialEq)]
struct Change {
    serial: String,
    dpi: (i64, i64),
    same: bool,
}

/// The DPI changes in one answer the mouse made itself. None on the first
/// answer, which only finds the place to start from, and none the daemon marks
/// as the echo of a DPI Studio set (`host`).
fn parse(answer: &Value, started: bool) -> Vec<Change> {
    if !started {
        return Vec::new();
    }
    answer["events"]
        .as_array()
        .map(|list| {
            list.iter()
                .filter(|e| e["kind"] == "dpi" && e["host"] != true)
                .filter_map(|e| Some(Change { serial: e["serial"].as_str()?.to_string(), dpi: (e["x"].as_i64()?, e["y"].as_i64()?), same: e["same"] == true }))
                .collect()
        })
        .unwrap_or_default()
}

/// What a hint may need about every mouse there is.
fn facts(snap: &Snapshot) -> HashMap<String, Facts> {
    let mice = snap.devices.iter().filter(|device| device.kind == "mouse");
    mice.map(|device| {
        let detail = snap.details.get(&device.serial);
        let max_dpi = detail.and_then(|d| d.caps.as_ref()).and_then(|caps| caps["max_dpi"].as_i64()).unwrap_or(16000);
        let stages: Vec<i64> = detail.and_then(|d| d.dpi_stages.as_ref()).map(|(_, list)| list.iter().map(|(x, _)| *x).collect()).unwrap_or_default();
        let onboard = detail.and_then(|d| d.onboard.as_ref());
        let mut facts = Facts { name: title(device, snap), max_dpi, ..Default::default() };
        if let Some(onboard) = onboard {
            facts.active = onboard["profiles"]["active"].as_i64();
            facts.profiles = onboard["profiles"]["profiles"]
                .as_array()
                .map(|list| list.iter().filter_map(|p| Some((p["id"].as_i64()?, p["name"].as_str().unwrap_or("").trim().to_string()))).collect())
                .unwrap_or_default();
            // A clutch set to a stage's own DPI cannot be told from that stage.
            facts.clutches = clutches(&onboard["bindings"]).into_iter().filter(|dpi| !stages.contains(dpi)).collect();
        }
        (device.serial.clone(), facts)
    })
    .collect()
}

/// The DPI of every `dpi:clutch:400` among a profile's bindings, on any layer.
fn clutches(bindings: &Value) -> Vec<i64> {
    let layers = bindings.as_object().into_iter().flat_map(|layers| layers.values());
    let rows = layers.filter_map(Value::as_array).flatten();
    rows.filter_map(|row| row["action"].as_str()?.strip_prefix("dpi:clutch:")?.parse().ok()).collect()
}

/// How far along the bar `dpi` is, on a log scale up to `max`: each doubling
/// is the same step, as it feels under the hand.
fn fraction(dpi: i64, max: i64) -> f32 {
    let (dpi, max) = (dpi.max(1) as f64, (max as f64).max(MIN_DPI * 2.0));
    ((dpi / MIN_DPI).ln() / (max / MIN_DPI).ln()).clamp(0.0, 1.0) as f32
}

/// Called every frame: what the thread has to know, and whether hints are on.
pub fn show(ctx: &egui::Context, settings: &Settings, snap: &Snapshot) {
    if pretend(snap) {
        return;
    }
    let shared = shared();
    let mut state = lock(shared);
    state.place = settings.osd_place;
    if state.enabled != settings.osd {
        state.enabled = settings.osd;
        if !state.enabled {
            state.hint = None;
            screen().dismiss();
        }
        shared.wake.notify_all();
    }
    if state.enabled {
        state.ctx.get_or_insert_with(|| ctx.clone());
        state.learn(facts(snap));
    }
}

/// Show what a hint looks like where it would be, for the settings page.
pub fn example(ctx: &egui::Context, settings: &Settings, snap: &Snapshot) {
    let known = facts(snap).into_values().next();
    let facts = known.unwrap_or_else(|| Facts { name: "OpenRazer Studio".into(), max_dpi: 26000, ..Default::default() });
    let hint = Hint { serial: String::new(), lead: Lead::Dpi, dpi: Some((1600, 1600)), profile: None };
    screen().show(ctx, card(hint, facts, settings.osd_place, Instant::now() + SHOWN));
}

/// For checking the design, with `OPENRAZER_STUDIO_CAPTURE=page.png` set:
/// `OPENRAZER_STUDIO_OSD=1600` (`1600x800`, `profile:2`, or `1600,profile:2`
/// for both) saves that hint for the first device beside the capture, as
/// `page.hint.png`. True when it did; nothing is put on the screen then.
fn pretend(snap: &Snapshot) -> bool {
    static DONE: OnceLock<()> = OnceLock::new();
    let (Some(path), Ok(spec)) = (std::env::var_os("OPENRAZER_STUDIO_CAPTURE"), std::env::var("OPENRAZER_STUDIO_OSD")) else { return false };
    let Some(device) = snap.devices.first() else { return true };
    if snap.details.get(&device.serial).is_some_and(|d| d.caps.is_some()) && DONE.set(()).is_ok() {
        let mut hint = Hint { serial: device.serial.clone(), lead: Lead::Profile, dpi: None, profile: None };
        for part in spec.split(',') {
            if let Some(profile) = part.strip_prefix("profile:") {
                hint.profile = profile.parse().ok();
            } else {
                let (x, y) = part.split_once('x').unwrap_or((part, part));
                hint.dpi = x.parse().ok().zip(y.parse().ok());
                hint.lead = Lead::Dpi;
            }
        }
        let facts = facts(snap).remove(&device.serial).unwrap_or_else(|| Facts { name: title(device, snap), max_dpi: 16000, ..Default::default() });
        let card = card(hint, facts, Place::default(), Instant::now());
        let mut canvas = crate::offscreen::Canvas::new(crate::offscreen::studio_fonts());
        overlay::picture(&mut canvas, &card, 2.0).save(&std::path::Path::new(&path).with_extension("hint.png"));
    }
    true
}

fn card(hint: Hint, facts: Facts, place: Place, until: Instant) -> Card {
    let draw = Arc::new(move |ui: &mut egui::Ui| body(ui, &hint, &facts));
    Card { size: overlay::SIZE, place, until, padding: Margin::symmetric(18, 12), draw, on_click: None }
}

/// The inside of a hint: the mouse's name, then the DPI or the profile with
/// the other beside it, then how far along its range the DPI is.
fn body(ui: &mut egui::Ui, hint: &Hint, facts: &Facts) {
    ui.spacing_mut().item_spacing.y = 4.0;
    let width = ui.available_width();
    ui.label(widgets::galley_fit(ui, &facts.name, theme::bold(12.0), TEXT_DIM, width));

    let dpi = hint.dpi.map(|(x, y)| if x == y { x.to_string() } else { format!("{x} × {y}") });
    let profile = hint.profile.map(|profile| tf("Profile {}", &[&profile]));
    let named = hint.profile.and_then(|profile| facts.profiles.get(&profile)).filter(|name| name.chars().any(|c| !c.is_ascii_digit()));
    let (figure, unit, aside) = match (hint.lead, dpi, profile) {
        (Lead::Dpi, Some(dpi), profile) => (dpi, t("DPI").to_string(), profile),
        (_, dpi, profile) => (profile.unwrap_or_default(), named.cloned().unwrap_or_default(), dpi.map(|dpi| format!("{dpi} {}", t("DPI")))),
    };
    let (row, _) = ui.allocate_exact_size(vec2(width, 28.0), Sense::hover());
    let base = row.bottom() - 2.0;
    let write = |left: f32, text: String, font: egui::FontId, colour: egui::Color32, room: f32, right: bool| {
        let galley = widgets::galley_fit(ui, &text, font, colour, room.max(1.0));
        let size = galley.size();
        // On one line with each other, whatever their sizes.
        let at = pos2(if right { left - size.x } else { left }, base - size.y * 0.80 - 2.0);
        ui.painter().galley(at, galley, colour);
        size.x
    };
    let beside = aside.map_or(0.0, |aside| write(row.right(), aside, theme::body(12.5), TEXT_DIM, width * 0.45, true) + 10.0);
    let used = write(row.left(), figure, theme::heavy(22.0), TEXT, width - beside, false) + 6.0;
    if !unit.is_empty() && width - beside - used > 24.0 {
        write(row.left() + used, unit, theme::body(12.5), TEXT_DIM, width - beside - used, false);
    }

    if let Some((x, y)) = hint.dpi {
        let (rect, _) = ui.allocate_exact_size(vec2(width, 4.0), Sense::hover());
        ui.painter().rect_filled(rect, CornerRadius::same(2), BORDER_HI);
        let fill = Rect::from_min_size(rect.min, vec2(rect.width() * fraction(x.max(y), facts.max_dpi), rect.height()));
        ui.painter().rect_filled(fill, CornerRadius::same(2), ACCENT);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::worker::{Detail, Device};

    const A: &str = "A";

    fn state(clutches: &[i64]) -> State {
        let facts = Facts { name: "Basilisk V3".into(), max_dpi: 26000, clutches: clutches.to_vec(), active: Some(1), ..Default::default() };
        let mut state = State { enabled: true, ..Default::default() };
        state.learn(HashMap::from([(A.to_string(), facts)]));
        state
    }

    fn shown(state: &State) -> (Lead, Option<i64>, Option<i64>) {
        let (hint, _) = state.hint.as_ref().unwrap();
        (hint.lead, hint.dpi.map(|(x, _)| x), hint.profile)
    }

    #[test]
    fn the_first_answer_only_finds_the_place() {
        let answer = json!({ "seq": 3, "events": [{ "seq": 3, "serial": "A", "kind": "dpi", "x": 1600, "y": 1600, "host": false }] });
        assert!(parse(&answer, false).is_empty());
        assert_eq!(parse(&answer, true), vec![Change { serial: A.into(), dpi: (1600, 1600), same: false }]);
    }

    #[test]
    fn a_dpi_studio_set_itself_is_no_hint() {
        let answer = json!({ "seq": 5, "events": [
            { "seq": 4, "serial": "A", "kind": "dpi", "x": 800, "y": 800, "host": true },
            { "seq": 5, "serial": "A", "kind": "dpi", "x": 3200, "y": 1600, "same": true },
        ] });
        assert_eq!(parse(&answer, true), vec![Change { serial: A.into(), dpi: (3200, 1600), same: true }]);
    }

    #[test]
    fn a_wake_that_repeats_the_dpi_is_no_hint() {
        let (mut state, now) = (state(&[]), Instant::now());
        assert!(!state.dpi(A, (1600, 1600), true, now));
        assert!(state.hint.is_none());
        assert!(state.dpi(A, (3200, 3200), false, now));
        assert!(!state.dpi(A, (3200, 3200), true, now), "up already");
    }

    #[test]
    fn a_held_clutch_stays_up_and_letting_go_shows_the_dpi_it_went_back_to() {
        let (mut state, now) = (state(&[400]), Instant::now());
        assert!(state.dpi(A, (400, 400), false, now));
        let later = now + Duration::from_secs(8);
        assert!(state.up(A, later).is_some(), "still held");
        // Even if the daemon took the DPI it went back to for one it had.
        assert!(state.dpi(A, (800, 800), true, later));
        assert_eq!(shown(&state), (Lead::Dpi, Some(800), None));
        assert!(state.up(A, later + SHOWN).is_none());
        // Off and on faster than a hint comes and goes: always the last one.
        for (i, dpi) in [400, 800, 400, 800, 400, 800].into_iter().enumerate() {
            state.dpi(A, (dpi, dpi), false, later + Duration::from_millis(40 * i as u64));
            assert_eq!(shown(&state).1, Some(dpi));
        }
        assert!(state.up(A, later + Duration::from_secs(4)).is_none());
    }

    #[test]
    fn a_profile_and_its_dpi_are_one_hint() {
        let (mut state, now) = (state(&[]), Instant::now());
        state.dpi(A, (1600, 1600), false, now);
        assert!(!state.profile(A, 1, Some((1600, 1600)), now), "the profile it was on");
        assert_eq!(shown(&state), (Lead::Dpi, Some(1600), None));
        assert!(state.profile(A, 2, Some((1600, 1600)), now));
        assert_eq!(shown(&state), (Lead::Profile, Some(1600), Some(2)));
        assert!(!state.profile(A, 2, None, now), "the worker's poll says it again");
        // The DPI button, with that still up: the profile stays beside it.
        state.dpi(A, (3200, 3200), false, now + Duration::from_millis(300));
        assert_eq!(shown(&state), (Lead::Dpi, Some(3200), Some(2)));
        state.dpi(A, (800, 800), false, now + Duration::from_secs(5));
        assert_eq!(shown(&state), (Lead::Dpi, Some(800), None));
    }

    #[test]
    fn a_profile_picked_in_studio_is_no_hint() {
        let (mut state, now) = (state(&[]), Instant::now());
        let picked = Facts { active: Some(3), ..state.facts[A].clone() };
        state.learn(HashMap::from([(A.to_string(), picked)]));
        assert!(!state.profile(A, 3, None, now));
        assert!(state.profile(A, 1, None, now), "and back, on the mouse, is one");
    }

    #[test]
    fn a_clutch_is_known_by_what_the_buttons_do() {
        let device = Device { serial: A.into(), name: "Razer Basilisk V3".into(), kind: "mouse".into(), pid: 0x99, ..Default::default() };
        let onboard = json!({
            "profiles": { "active": 2, "max": 5, "profiles": [{ "id": 1, "name": null }, { "id": 2, "name": " Games " }] },
            "bindings": {
                "normal": [{ "button": 1, "action": "left" }, { "button": 15, "action": "dpi:clutch:400" }, { "button": 4, "action": "dpi:clutch:1600" }],
                "hypershift": [{ "button": 15, "action": "dpi:clutch:200" }, { "button": 5, "action": null }],
            },
        });
        let detail = Detail { caps: Some(json!({ "max_dpi": 26000 })), dpi_stages: Some((1, vec![(800, 800), (1600, 1600)])), onboard: Some(onboard), ..Default::default() };
        let mut snap = Snapshot::default();
        snap.details.insert(A.into(), detail);
        snap.devices.push(device);
        let facts = facts(&snap).remove(A).unwrap();
        assert_eq!(facts.clutches, [200, 400], "1600 is a stage too, so it says nothing");
        assert_eq!((facts.active, facts.max_dpi), (Some(2), 26000));
        assert_eq!(facts.profiles, BTreeMap::from([(1, String::new()), (2, "Games".to_string())]));
    }

    #[test]
    fn every_kind_of_hint_fits_its_card() {
        let mut canvas = crate::offscreen::Canvas::new(egui::FontDefinitions::default());
        let facts = Facts { name: "A mouse with a name far too long for any card to hold".into(), max_dpi: 26000, profiles: BTreeMap::from([(2, "Counter-Strike and others".into())]), ..Default::default() };
        for (lead, dpi, profile) in [(Lead::Dpi, Some((26000, 12800)), Some(4)), (Lead::Profile, Some((800, 800)), Some(2)), (Lead::Profile, None, Some(2)), (Lead::Dpi, Some((100, 100)), None)] {
            let hint = Hint { serial: A.into(), lead, dpi, profile };
            let empty = overlay::picture(&mut canvas, &Card { draw: Arc::new(|_| {}), ..card(hint.clone(), facts.clone(), Place::Bottom, Instant::now()) }, 1.0);
            let picture = overlay::picture(&mut canvas, &card(hint, facts.clone(), Place::Bottom, Instant::now()), 1.0);
            // Text and bar leave the padding, and the shadow past it, alone.
            let (left, top) = (22 + 17, 22 + 10);
            let (right, bottom) = (picture.width - left, picture.height - top);
            let mut inked = 0;
            for (i, (a, b)) in picture.rgba.chunks_exact(4).zip(empty.rgba.chunks_exact(4)).enumerate() {
                let (x, y) = (i % picture.width, i / picture.width);
                if a != b {
                    inked += 1;
                    assert!((left..right).contains(&x) && (top..bottom).contains(&y), "{lead:?} {dpi:?} {profile:?} draws at {x}, {y}");
                }
            }
            assert!(inked > 300);
        }
    }

    /// Writes hints as they look with Studio's own fonts, for looking at:
    /// `OPENRAZER_SHOTS=<dir> cargo test -- --ignored pictures`.
    #[test]
    #[ignore]
    fn pictures() {
        let dir = std::path::PathBuf::from(std::env::var_os("OPENRAZER_SHOTS").expect("OPENRAZER_SHOTS"));
        let mut canvas = crate::offscreen::Canvas::new(crate::offscreen::studio_fonts());
        let named = Facts { name: "Basilisk V3".into(), max_dpi: 26000, profiles: BTreeMap::from([(2, "2".into()), (3, "Counter-Strike".into())]), ..Default::default() };
        let hints = [(Lead::Dpi, Some((1600, 1600)), None), (Lead::Dpi, Some((26000, 12800)), Some(4)), (Lead::Profile, Some((800, 800)), Some(3)), (Lead::Profile, None, Some(2))];
        for (i, (lead, dpi, profile)) in hints.into_iter().enumerate() {
            let hint = Hint { serial: A.into(), lead, dpi, profile };
            for scale in [1.0, 2.0] {
                overlay::picture(&mut canvas, &card(hint.clone(), named.clone(), Place::Bottom, Instant::now()), scale).save(&dir.join(format!("hint-{i}-{scale}x.png")));
            }
        }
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
