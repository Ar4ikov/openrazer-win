//! Batteries outside the window: the lines in the tray, and the warning that
//! comes up when one runs low. Both work with the window in the tray.

use super::app::{short_name, title};
use crate::overlay::{Card, Overlay, Place};
use crate::settings::Settings;
use crate::shell;
use crate::worker::{Device, Snapshot};
use egui::{vec2, Align, Color32, CornerRadius, Layout, Margin, Rect, RichText, Sense, Stroke, StrokeKind};
use openrazer_studio_core::theme::{self, TEXT, TEXT_DIM};
use openrazer_studio_core::{t, tf, widgets};
use std::collections::{HashSet, VecDeque};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

/// How long the warning may stay on screen, in seconds.
pub const SECONDS: std::ops::RangeInclusive<f64> = 2.0..=120.0;
/// The charge a warning may come at, and the one a device has to be charged
/// past before the next.
pub const WARN_AT: std::ops::RangeInclusive<f64> = 5.0..=50.0;
pub const REARM_AT: std::ops::RangeInclusive<f64> = 10.0..=95.0;

/// A device with a battery, as the tray has it.
pub struct Entry {
    /// What its name and battery are filed under.
    pub key: String,
    /// Its own name, shortened.
    pub name: String,
    /// The last level it reported, and whether that is what it says now.
    pub level: Option<f64>,
    pub live: bool,
    pub charging: bool,
    /// When `level` was read, if it is not what it says now.
    pub seen: Option<u64>,
}

/// Every device with a battery: those listed first, then those remembered.
pub fn entries(snap: &Snapshot) -> Vec<Entry> {
    let mut entries: Vec<Entry> = Vec::new();
    for device in &snap.devices {
        let Some(detail) = snap.details.get(&device.serial) else { continue };
        if detail.caps.as_ref().is_none_or(|caps| caps["battery"] != true) {
            continue;
        }
        let key = key(snap, device);
        // 0% is a device that doesn't answer, and has never been seen to.
        let level = detail.battery.filter(|level| *level > 0.0);
        let live = level.is_some() && detail.battery_seen.is_none();
        let entry = Entry { key, name: title(device, snap), level, live, charging: live && detail.charging == Some(true), seen: detail.battery_seen };
        // One mouse on its cable and on its receiver: the one that answers.
        match entries.iter_mut().find(|e| e.key == entry.key) {
            Some(twin) if live && !twin.live => *twin = entry,
            Some(_) => {}
            None => entries.push(entry),
        }
    }
    for (key, last) in &snap.batteries.devices {
        if !last.name.is_empty() && !entries.iter().any(|e| &e.key == key) {
            entries.push(Entry { key: key.clone(), name: short_name(&last.name), level: Some(last.level), live: false, charging: false, seen: Some(last.at) });
        }
    }
    entries
}

/// What a listed device's battery and tray name are filed under.
pub fn key(snap: &Snapshot, device: &Device) -> String {
    snap.batteries.key(&device.serial, device.pid).to_string()
}

/// The name `entry` goes by in the tray: the one it was given there, or its own.
pub fn name<'a>(settings: &'a Settings, entry: &'a Entry) -> &'a str {
    settings.tray_names.get(&entry.key).map(|name| name.trim()).filter(|name| !name.is_empty()).unwrap_or(&entry.name)
}

/// The tray's line for `entry`: its name and level, and whether it is charging
/// or not here.  None while it has no level.
fn line(settings: &Settings, entry: &Entry) -> Option<String> {
    let (name, level) = (name(settings, entry), entry.level?);
    Some(match (entry.live, entry.charging) {
        (true, true) => format!("{name}: {level:.0}% ({})", t("charging")),
        (true, false) => format!("{name}: {level:.0}%"),
        (false, _) => format!("{name}: {level:.0}% ({})", t("offline")),
    })
}

/// The tray's lines, one for each device not hidden from it.
pub fn tray_lines(settings: &Settings, snap: &Snapshot) -> Vec<String> {
    entries(snap).iter().filter(|entry| !settings.tray_hidden.contains(&entry.key)).filter_map(|entry| line(settings, entry)).collect()
}

/// The batteries with icons of their own: each device in the tray, when they
/// are asked for (issue #45).
pub fn tray_icons(settings: &Settings, snap: &Snapshot) -> Vec<shell::BatteryIcon> {
    if !settings.tray_battery_icons {
        return Vec::new();
    }
    entries(snap)
        .iter()
        .filter(|entry| !settings.tray_hidden.contains(&entry.key))
        .filter_map(|entry| {
            let (tooltip, level) = (line(settings, entry)?, entry.level?);
            let charge = match (entry.live, entry.charging) {
                (false, _) => shell::Charge::Offline,
                (true, true) => shell::Charge::Charging,
                (true, false) if level <= f64::from(settings.low_battery_warn_at) => shell::Charge::Low,
                (true, false) => shell::Charge::Normal,
            };
            Some(shell::BatteryIcon { key: entry.key.clone(), tooltip, level: level.round().clamp(0.0, 100.0) as u8, charge })
        })
        .collect()
}

#[derive(Clone, Debug, PartialEq)]
struct Warning {
    name: String,
    level: f64,
}

/// Which batteries have been warned about, and the warning on screen.
#[derive(Default)]
pub struct LowBattery {
    /// Devices warned about since they were last charged.
    warned: HashSet<String>,
    waiting: VecDeque<Warning>,
    /// Until when the warning on screen is there, if one is.
    until: Option<Instant>,
    /// Set when it is clicked.
    closed: Arc<AtomicBool>,
    overlay: Option<Overlay>,
}

impl LowBattery {
    /// Look at every battery, once per reading. A device hidden from the tray still warns.
    pub fn check(&mut self, settings: &Settings, snap: &Snapshot) {
        for warning in self.due(settings, snap) {
            if settings.low_battery_system_notification {
                shell::notify(&tf("{}: low battery", &[&warning.name]), &tf("{}% left", &[&format!("{:.0}", warning.level)]));
            }
            if settings.low_battery_popup {
                self.waiting.push_back(warning);
            }
        }
    }

    fn due(&mut self, settings: &Settings, snap: &Snapshot) -> Vec<Warning> {
        let mut due = Vec::new();
        for entry in entries(snap).iter().filter(|entry| entry.live) {
            let level = entry.level.unwrap_or(100.0);
            let rearm = settings.low_battery_rearm_at.max(settings.low_battery_warn_at.saturating_add(1));
            if !settings.low_battery_warning || entry.charging || level.round() >= f64::from(rearm) {
                self.warned.remove(&entry.key);
            } else if level.round() <= f64::from(settings.low_battery_warn_at) && self.warned.insert(entry.key.clone()) {
                due.push(Warning { name: name(settings, entry).to_string(), level });
            }
        }
        due
    }

    /// Keep the next warning that waits on screen, until its time is up or it is clicked.
    pub fn show(&mut self, ctx: &egui::Context, settings: &Settings) {
        let now = Instant::now();
        if self.until.is_some_and(|until| now >= until) || self.closed.swap(false, Ordering::Relaxed) {
            self.until = None;
        }
        if self.until.is_none() {
            let Some(warning) = self.waiting.pop_front() else { return };
            let seconds = f64::from(settings.low_battery_popup_seconds).clamp(*SECONDS.start(), *SECONDS.end());
            let until = now + Duration::from_secs_f64(seconds);
            self.until = Some(until);
            let (closed, repaint) = (self.closed.clone(), ctx.clone());
            let on_click = move || {
                closed.store(true, Ordering::Relaxed);
                repaint.request_repaint();
            };
            self.overlay.get_or_insert_with(|| Overlay::new(true)).show(ctx, card(warning, until, Some(Arc::new(on_click))));
        }
        if let Some(until) = self.until {
            ctx.request_repaint_after(until.saturating_duration_since(now));
        }
    }
}

/// The warning as a small card over everything else. It never takes the
/// keyboard from what is in front.
fn card(warning: Warning, until: Instant, on_click: Option<Arc<dyn Fn() + Send + Sync>>) -> Card {
    let draw = move |ui: &mut egui::Ui| body(ui, &warning);
    Card { size: vec2(330.0, 72.0), place: Place::Bottom, until, padding: Margin { left: 8, right: 18, top: 0, bottom: 0 }, draw: Arc::new(draw), on_click }
}

fn body(ui: &mut egui::Ui, warning: &Warning) {
    let whole = ui.max_rect();
    let colour = if warning.level < 20.0 { theme::DANGER } else { theme::WARN };
    let bar = Rect::from_min_size(whole.min + vec2(0.0, 16.0), vec2(3.0, whole.height() - 32.0));
    ui.painter().rect_filled(bar, CornerRadius::same(2), colour);
    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
        ui.spacing_mut().item_spacing.x = theme::GAP;
        gauge(ui, warning.level, colour);
        let width = ui.available_width() - 14.0;
        ui.allocate_ui_with_layout(vec2(width, 40.0), Layout::top_down(Align::Min), |ui| {
            ui.spacing_mut().item_spacing.y = 3.0;
            let name = widgets::galley_fit(ui, &warning.name, theme::bold(14.0), TEXT, width);
            ui.label(name);
            ui.label(RichText::new(t("Low battery")).size(12.5).color(TEXT_DIM));
        });
    });
}

/// The level in large figures beside the battery itself.
fn gauge(ui: &mut egui::Ui, level: f64, colour: Color32) {
    ui.label(RichText::new(format!("{level:.0}%")).font(theme::heavy(20.0)).color(colour));
    let (rect, _) = ui.allocate_exact_size(vec2(34.0, 18.0), Sense::hover());
    let painter = ui.painter();
    let body = Rect::from_min_size(rect.min, vec2(30.0, 18.0));
    painter.rect_stroke(body, CornerRadius::same(4), Stroke::new(1.4_f32, TEXT_DIM), StrokeKind::Inside);
    painter.rect_filled(Rect::from_min_size(egui::pos2(body.right() + 1.0, body.center().y - 4.0), vec2(3.0, 8.0)), CornerRadius::same(1), TEXT_DIM);
    let inner = body.shrink(3.5);
    let fill = Rect::from_min_size(inner.min, vec2(inner.width() * (level / 100.0).clamp(0.06, 1.0) as f32, inner.height()));
    painter.rect_filled(fill, CornerRadius::same(1), colour);
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::batterylog::Reading;
    use crate::worker::Detail;
    use serde_json::json;

    fn mouse(serial: &str, name: &str, pid: u16) -> Device {
        Device { serial: serial.into(), name: name.into(), kind: "mouse".into(), pid, ..Default::default() }
    }

    fn detail(level: Option<f64>, seen: Option<u64>, charging: bool) -> Detail {
        Detail { caps: Some(json!({ "battery": true })), battery: level, battery_seen: seen, charging: Some(charging), ..Default::default() }
    }

    fn snapshot(devices: Vec<(Device, Detail)>) -> Snapshot {
        let mut snap = Snapshot::default();
        for (device, detail) in devices {
            snap.details.insert(device.serial.clone(), detail);
            snap.devices.push(device);
        }
        snap
    }

    #[test]
    fn the_tray_lists_batteries_by_the_names_given_there() {
        let mut settings = Settings::default();
        let mut snap = snapshot(vec![
            (mouse("A", "Razer Viper Ultimate (Wireless)", 1), detail(Some(55.4), None, false)),
            (mouse("B", "Razer Basilisk V3 Pro", 2), detail(Some(80.0), None, true)),
            (mouse("C", "Razer Naga", 3), detail(Some(30.0), Some(100), false)),
            (mouse("D", "Razer DeathAdder", 4), Detail { caps: Some(json!({ "battery": false })), ..Default::default() }),
        ]);
        snap.batteries.devices.insert("E".into(), Reading { level: 12.0, at: 5, name: "Razer Orochi V2".into(), pid: 5 });
        settings.tray_names.insert("A".into(), " Work ".into());
        settings.tray_names.insert("B".into(), "  ".into());
        let (charging, offline) = (t("charging"), t("offline"));
        assert_eq!(
            tray_lines(&settings, &snap),
            ["Work: 55%".to_string(), format!("Basilisk V3 Pro: 80% ({charging})"), format!("Naga: 30% ({offline})"), format!("Orochi V2: 12% ({offline})")]
        );
        settings.tray_hidden.extend(["B".to_string(), "E".to_string()]);
        assert_eq!(tray_lines(&settings, &snap).len(), 2);
    }

    #[test]
    fn battery_icons_are_for_the_devices_in_the_tray_once_asked_for() {
        use crate::shell::Charge;
        let mut settings = Settings::default();
        let snap = snapshot(vec![
            (mouse("A", "Razer Viper Ultimate (Wireless)", 1), detail(Some(55.4), None, false)),
            (mouse("B", "Razer Basilisk V3 Pro", 2), detail(Some(80.0), None, true)),
            (mouse("C", "Razer Naga", 3), detail(Some(30.0), Some(100), false)),
            (mouse("D", "Razer Orochi V2", 4), detail(Some(9.0), None, false)),
        ]);
        assert!(tray_icons(&settings, &snap).is_empty());
        settings.tray_battery_icons = true;
        settings.tray_hidden.insert("C".into());
        let icons = tray_icons(&settings, &snap);
        let shown: Vec<(&str, u8, Charge)> = icons.iter().map(|i| (i.key.as_str(), i.level, i.charge)).collect();
        assert_eq!(shown, [("A", 55, Charge::Normal), ("B", 80, Charge::Charging), ("D", 9, Charge::Low)]);
        assert_eq!(icons[0].tooltip, "Viper Ultimate (Wireless): 55%");
        settings.tray_hidden.clear();
        assert_eq!(tray_icons(&settings, &snap)[2].charge, Charge::Offline);
    }

    /// Writes the warning as it looks, as `osd.rs` does its hints.
    #[test]
    #[ignore]
    fn pictures() {
        let dir = std::path::PathBuf::from(std::env::var_os("OPENRAZER_SHOTS").expect("OPENRAZER_SHOTS"));
        let mut canvas = crate::offscreen::Canvas::new(crate::offscreen::studio_fonts());
        for (name, level) in [("Viper Ultimate (Wireless)", 12.0), ("A headset whose name goes on and on and on", 25.0)] {
            let card = card(Warning { name: name.into(), level }, Instant::now(), None);
            crate::overlay::picture(&mut canvas, &card, 2.0).save(&dir.join(format!("battery-{level}.png")));
        }
    }

    #[test]
    fn a_mouse_on_its_cable_and_receiver_is_one_line() {
        let snap = snapshot(vec![
            (mouse("A", "Razer Viper Ultimate (Wireless)", 1), detail(Some(55.0), Some(9), false)),
            (mouse("A2", "Razer Viper Ultimate (Wired)", 2), detail(Some(0.0), None, false)),
        ]);
        assert_eq!(tray_lines(&Settings::default(), &snap).len(), 1, "0% is no level");
        let mut twins = snapshot(vec![(mouse("A", "Razer Viper Ultimate (Wireless)", 1), detail(Some(55.0), Some(9), false))]);
        twins.devices.push(mouse("A", "Razer Viper Ultimate (Wired)", 2));
        assert_eq!(entries(&twins).len(), 1);
    }

    #[test]
    fn a_low_battery_warns_once_until_it_is_charged() {
        let settings = Settings { low_battery_warn_at: 15, low_battery_rearm_at: 25, ..Default::default() };
        let mut low = LowBattery::default();
        let mut at = |level: f64, charging: bool| low.due(&settings, &snapshot(vec![(mouse("A", "Razer Naga", 3), detail(Some(level), None, charging))])).len();
        assert_eq!(at(16.0, false), 0);
        assert_eq!(at(15.0, false), 1);
        assert_eq!(at(14.0, false), 0, "said once");
        assert_eq!(at(20.0, false), 0, "up a little, not charged");
        assert_eq!(at(15.0, false), 0);
        assert_eq!(at(30.0, false), 0);
        assert_eq!(at(15.0, false), 1, "charged since");
        assert_eq!(at(16.0, true), 0);
        assert_eq!(at(15.0, false), 1, "off the charger too soon");
    }

    #[test]
    fn no_warning_for_a_level_the_device_does_not_say_now() {
        let settings = Settings::default();
        let mut low = LowBattery::default();
        for detail in [detail(Some(5.0), Some(100), false), detail(Some(0.0), None, false), detail(None, None, false)] {
            assert!(low.due(&settings, &snapshot(vec![(mouse("A", "Razer Naga", 3), detail)])).is_empty());
        }
        let off = Settings { low_battery_warning: false, ..Default::default() };
        assert!(low.due(&off, &snapshot(vec![(mouse("A", "Razer Naga", 3), detail(Some(5.0), None, false))])).is_empty());
    }
}
