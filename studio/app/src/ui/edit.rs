//! What the controls show for one device, loaded from the daemon's state.
//!
//! The controls hold their own values so dragging a slider is smooth; they
//! are reloaded from the daemon whenever its saved state moves on, unless the
//! user touched something moments ago -- a reload then would snap a slider
//! back under their hand.

use super::effects::{own_zones, WAVE_SPEED_DEFAULT, ZONE_SOFTWARE};
use crate::worker::{Command, Detail, Device, Snapshot};
use egui::Color32;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::time::{Duration, Instant};

pub struct Pending {
    pub key: String,
    pub command: Command,
    pub due: Instant,
}

pub const DEFAULT_COLOURS: [Color32; 3] = [
    Color32::from_rgb(0x44, 0xD6, 0x2C),
    Color32::from_rgb(0x00, 0xC8, 0xFF),
    Color32::from_rgb(0x8A, 0x3C, 0xFF),
];

#[derive(Clone, Debug)]
pub struct ZoneEdit {
    pub effect: String,
    pub colours: [Color32; 3],
    pub active: usize,
    pub speed: i64,
    pub direction: i64,
    /// The delay byte a wave is sent with, on a zone whose wave takes one.
    pub wave_speed: Option<i64>,
    pub brightness: Option<f32>,
}

impl Default for ZoneEdit {
    fn default() -> Self {
        ZoneEdit { effect: String::new(), colours: DEFAULT_COLOURS, active: 0, speed: 1, direction: 1, wave_speed: None, brightness: None }
    }
}

/// A headset's sound settings as the controls show them.
#[derive(Clone, Debug, Default)]
pub struct AudioEdit {
    pub sidetone: bool,
    pub sidetone_level: f64,
    pub equalizer: bool,
    pub preset: String,
    pub bands: Vec<f64>,
    /// The preset `bands` were read for. Where each preset has a curve of its
    /// own, the bands are only the chosen preset's once the headset says so.
    pub bands_of: String,
    pub do_not_disturb: bool,
    pub noise_cancelling: bool,
    pub power_saving: bool,
}

impl AudioEdit {
    fn read(audio: &Value) -> AudioEdit {
        AudioEdit {
            sidetone: audio["sidetone"] == true,
            sidetone_level: audio["sidetone_level"].as_f64().unwrap_or(0.0),
            equalizer: audio["equalizer"] == true,
            preset: audio["equalizer_preset"].as_str().unwrap_or_default().to_string(),
            bands: audio["equalizer_bands"].as_array().map(|b| b.iter().filter_map(Value::as_f64).collect()).unwrap_or_default(),
            bands_of: audio["equalizer_preset"].as_str().unwrap_or_default().to_string(),
            do_not_disturb: audio["do_not_disturb"] == true,
            noise_cancelling: audio["microphone_noise_cancelling"] == true,
            power_saving: audio["power_saving"] == true,
        }
    }
}

/// A mouse's dynamic sensitivity curve. `Custom` is only ever read back.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub enum DynamicSensitivity {
    #[default]
    Off,
    Classic,
    Natural,
    Jump,
    Custom,
}

impl DynamicSensitivity {
    pub fn read(value: &Value) -> Self {
        match value.as_str() {
            Some("classic") => DynamicSensitivity::Classic,
            Some("natural") => DynamicSensitivity::Natural,
            Some("jump") => DynamicSensitivity::Jump,
            Some("custom") => DynamicSensitivity::Custom,
            _ => DynamicSensitivity::Off,
        }
    }

    pub fn name(self) -> &'static str {
        match self {
            DynamicSensitivity::Off => "off",
            DynamicSensitivity::Classic => "classic",
            DynamicSensitivity::Natural => "natural",
            DynamicSensitivity::Jump => "jump",
            DynamicSensitivity::Custom => "custom",
        }
    }
}

/// A mouse's sensor: its rotation, and one lift-off distance or two.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct SensorEdit {
    pub rotation: i64,
    /// The last angle chosen, kept while the rotation switch is off.
    pub last_rotation: i64,
    pub rotation_on: bool,
    pub asymmetric: bool,
    pub lift_off: i64,
    pub landing: i64,
    pub distance: i64,
    pub dynamic: DynamicSensitivity,
}

impl SensorEdit {
    /// What does not apply now starts where Synapse starts it.
    fn read(sensor: &Value) -> SensorEdit {
        let at = |key: &str, default: i64| sensor[key].as_i64().unwrap_or(default);
        let rotation = at("rotation", 0);
        SensorEdit {
            rotation,
            last_rotation: rotation,
            rotation_on: rotation != 0,
            asymmetric: sensor["asymmetric"] == true,
            lift_off: at("lift_off", 13),
            landing: at("landing", 12),
            // None picked, when the mouse has some other: 0 is no choice.
            distance: at("distance", 0),
            dynamic: DynamicSensitivity::read(&sensor["dynamic_sensitivity"]),
        }
    }

    /// This, just read, with what the mouse cannot say taken from what was
    /// there `before`: the angle last chosen, and a switch turned on at 0°, so
    /// that the slider under it can be reached.
    fn after(mut self, before: Option<SensorEdit>) -> SensorEdit {
        if let (0, Some(before)) = (self.rotation, before) {
            self.last_rotation = before.last_rotation;
            self.rotation_on = before.rotation_on && before.rotation == 0;
        }
        self
    }

    pub fn set_rotation_on(&mut self, on: bool) {
        if on {
            self.rotation_on = true;
            self.rotation = self.last_rotation;
        } else {
            if self.rotation != 0 {
                self.last_rotation = self.rotation;
            }
            self.rotation_on = false;
            self.rotation = 0;
        }
    }

    pub fn set_rotation(&mut self, degrees: i64) {
        self.rotation = degrees;
        if degrees != 0 {
            self.last_rotation = degrees;
        }
    }

    /// The landing distance is below the lift-off one: the one moved pushes the other along.
    pub fn set_lift_off(&mut self, lift_off: i64) {
        self.lift_off = lift_off;
        self.landing = self.landing.min(lift_off - 1);
    }

    pub fn set_landing(&mut self, landing: i64) {
        self.landing = landing;
        self.lift_off = self.lift_off.max(landing + 1);
    }
}

/// A wireless receiver's three indicator LED modes, by code.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct DongleEdit {
    pub leds: [i64; 3],
}

impl DongleEdit {
    fn read(leds: &Value) -> DongleEdit {
        let at = |i: usize| leds[i].as_i64().unwrap_or(0);
        DongleEdit { leds: [at(0), at(1), at(2)] }
    }
}

/// A wheel's finer settings: how strong acceleration and Smart Reel are, 0 to
/// 4, and which of its modes the button under it goes through.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct WheelEdit {
    pub acceleration: i64,
    pub smart_reel: i64,
    pub cycled: [bool; 3],
}

impl WheelEdit {
    fn read(wheel: &Value) -> WheelEdit {
        let mut cycled = [false; 3];
        for mode in wheel["cycled_modes"].as_array().into_iter().flatten().filter_map(Value::as_u64) {
            if let Some(on) = cycled.get_mut(mode as usize) {
                *on = true;
            }
        }
        // A mouse never told goes through all of them.
        if !cycled.contains(&true) {
            cycled = [true; 3];
        }
        let level = |key: &str| wheel[key].as_i64().unwrap_or(0);
        WheelEdit { acceleration: level("acceleration_level"), smart_reel: level("smart_reel_level"), cycled }
    }

    /// The modes the button goes through, in the wheel's order.
    pub fn modes(&self) -> Vec<i64> {
        (0..3).filter(|&mode| self.cycled[mode as usize]).collect()
    }
}

#[derive(Default)]
pub struct DeviceEdit {
    pub zone: Option<String>,
    pub zones: HashMap<String, ZoneEdit>,
    pub dpi: Option<(i64, i64)>,
    pub dpi_linked: bool,
    pub stages: Option<(i64, Vec<(i64, i64)>)>,
    pub poll_rate: Option<i64>,
    pub scroll_mode: Option<i64>,
    pub scroll_acceleration: Option<bool>,
    pub smart_reel: Option<bool>,
    pub wheel: Option<WheelEdit>,
    pub sensor: Option<SensorEdit>,
    pub dongle: Option<DongleEdit>,
    pub keyswitch: Option<String>,
    pub idle_minutes: Option<f32>,
    pub low_battery: Option<f32>,
    pub audio: AudioEdit,
    generation: u64,
    detail_seen: bool,
    touched: Option<Instant>,
}

impl DeviceEdit {
    /// Note that the user just changed something.
    pub fn touch(&mut self) {
        self.touched = Some(Instant::now());
    }

    fn recently_touched(&self) -> bool {
        self.touched.is_some_and(|t| t.elapsed() < Duration::from_millis(900))
    }

    pub fn refresh(&mut self, device: &Device, detail: &Detail, snap: &Snapshot) {
        let Some(caps) = detail.caps.as_ref() else { return };
        // The headset is the one holding these, and it can be used without Studio.
        if let Some(audio) = detail.audio.as_ref().filter(|_| !self.recently_touched()) {
            self.audio = AudioEdit::read(audio);
        }
        // The worker reads a device piece by piece after its capabilities, so
        // DPI, polling rate and the rest can arrive after the first look:
        // take them when they do, or the controls show defaults for good.
        if self.detail_seen {
            self.dpi = self.dpi.or(detail.dpi);
            if self.stages.is_none() {
                self.stages = detail.dpi_stages.clone();
            }
            self.poll_rate = self.poll_rate.or(detail.poll_rate);
            self.scroll_mode = self.scroll_mode.or(detail.scroll_mode);
            self.scroll_acceleration = self.scroll_acceleration.or(detail.scroll_acceleration);
            self.smart_reel = self.smart_reel.or(detail.smart_reel);
            self.wheel = self.wheel.or(detail.scroll_wheel.as_ref().map(WheelEdit::read));
            self.sensor = self.sensor.or(detail.sensor.as_ref().map(SensorEdit::read));
            self.dongle = self.dongle.or(detail.dongle_leds.as_ref().map(DongleEdit::read));
            self.keyswitch = self.keyswitch.take().or_else(|| detail.keyswitch.clone());
            self.idle_minutes = self.idle_minutes.or(detail.idle_time.map(|s| s as f32 / 60.0));
            self.low_battery = self.low_battery.or(detail.low_battery.map(|v| v as f32));
            for (zone, edit) in self.zones.iter_mut() {
                if edit.brightness.is_none() {
                    edit.brightness = detail.brightness.get(zone).map(|b| *b as f32);
                }
            }
        }
        let first = !self.detail_seen;
        if !first && (snap.generation == self.generation || self.recently_touched()) {
            return;
        }
        self.detail_seen = true;
        self.generation = snap.generation;
        self.dpi_linked = self.dpi_linked || first;

        let saved = &snap.persistence[&device.serial];
        let zone_names: Vec<String> = caps["zones"].as_object().map(|z| z.keys().cloned().collect()).unwrap_or_default();
        let own = own_zones(caps);
        if self.zone.as_ref().is_none_or(|z| !zone_names.contains(z)) {
            self.zone = order_zones(&zone_names).into_iter().next();
        }
        for zone in &zone_names {
            let state = &saved["zones"][zone];
            let edit = self.zones.entry(zone.clone()).or_default();
            edit.effect = state["effect"].as_str().unwrap_or_default().to_string();
            let ears = saved["zone_colours"].is_array().then(|| [rgb(&saved["zone_colours"], 0), rgb(&saved["zone_colours"], 3)]);
            let colours = if let Some(ears) = ears.filter(|_| matches!(zone.as_str(), "backlight" | "left" | "right")) {
                // The Bluetooth headset keeps each ear's colour at the device
                // level, and no effect per ear: an ear is lit or it is dark.
                // Reading the ear's own (absent) effect blanked the effect a
                // moment after it was chosen, taking the colour picker with it,
                // so an ear once turned off could not be lit again. Both ears
                // show the colour of whichever is lit, not always the left's.
                let colour = match zone.as_str() {
                    "left" => ears[0],
                    "right" => ears[1],
                    _ => ears.into_iter().find(|c| *c != Color32::BLACK).unwrap_or(Color32::BLACK),
                };
                edit.effect = if colour == Color32::BLACK { "none" } else { "static" }.to_string();
                Some([colour, edit.colours[1], edit.colours[2]])
            } else if state["colors"].is_array() {
                Some([rgb(&state["colors"], 0), rgb(&state["colors"], 3), rgb(&state["colors"], 6)])
            } else {
                None
            };
            if let Some(colours) = colours {
                edit.colours = colours;
            }
            if zone == "backlight" {
                if let Some(effect) = snap.software.get(&device.serial) {
                    edit.effect = effect.clone();
                }
            }
            if own.contains(zone) {
                // An ear the daemon draws: its effect and colour are in what it draws.
                let options = snap.software_options.get(&device.serial).cloned().unwrap_or_default();
                let drawn = match snap.software.get(&device.serial).map(String::as_str) {
                    Some("zones") => Some(options["zones"][zone].clone()),
                    Some(effect) if ZONE_SOFTWARE.contains(&effect) => Some(json!({ "effect": effect, "colour": options["colour"] })),
                    _ => None,
                };
                if let Some(drawn) = drawn {
                    edit.effect = drawn["effect"].as_str().unwrap_or("none").to_string();
                    if drawn["colour"].is_array() {
                        edit.colours[0] = rgb(&drawn["colour"], 0);
                    }
                }
            }
            edit.speed = state["speed"].as_i64().unwrap_or(1).clamp(1, 4);
            edit.direction = state["wave_dir"].as_i64().unwrap_or(1).clamp(1, 2);
            edit.wave_speed = (caps["zones"][zone]["wave_speed"] == true).then(|| state["wave_speed"].as_i64().unwrap_or(WAVE_SPEED_DEFAULT).clamp(1, 255));
            edit.brightness = detail
                .brightness
                .get(zone)
                .copied()
                .or_else(|| state["brightness"].as_f64())
                .map(|b| b as f32);
        }
        if first || detail.dpi.is_some() {
            self.dpi = detail.dpi.or(self.dpi);
        }
        self.stages = detail.dpi_stages.clone().or(self.stages.take());
        self.poll_rate = detail.poll_rate.or(self.poll_rate);
        self.scroll_mode = detail.scroll_mode.or(self.scroll_mode);
        self.scroll_acceleration = detail.scroll_acceleration.or(self.scroll_acceleration);
        self.smart_reel = detail.smart_reel.or(self.smart_reel);
        self.wheel = detail.scroll_wheel.as_ref().map(WheelEdit::read).or(self.wheel);
        let before = self.sensor;
        self.sensor = detail.sensor.as_ref().map(|sensor| SensorEdit::read(sensor).after(before)).or(before);
        self.dongle = detail.dongle_leds.as_ref().map(DongleEdit::read).or(self.dongle);
        self.keyswitch = detail.keyswitch.clone().or(self.keyswitch.take());
        self.idle_minutes = detail.idle_time.map(|s| s as f32 / 60.0).or(self.idle_minutes);
        self.low_battery = detail.low_battery.map(|v| v as f32).or(self.low_battery);
    }
}

fn rgb(flat: &Value, offset: usize) -> Color32 {
    let at = |i: usize| flat[offset + i].as_u64().unwrap_or(0).min(255) as u8;
    if flat[offset].is_null() {
        return DEFAULT_COLOURS[offset / 3 % 3];
    }
    Color32::from_rgb(at(0), at(1), at(2))
}

/// Give an effect that is chosen with black colours something to show.
///
/// A zone that was turned off reads back black, so choosing "Static" there
/// lit it black -- still dark.
pub fn light_up(edit: &mut ZoneEdit, count: usize) {
    for (slot, colour) in edit.colours.iter_mut().enumerate().take(count) {
        if *colour == Color32::BLACK {
            *colour = DEFAULT_COLOURS[slot];
        }
    }
}

/// The order zones are offered in: the whole device first.
pub fn order_zones(zones: &[String]) -> Vec<String> {
    const ORDER: [&str; 8] = ["backlight", "logo", "scroll", "left", "right", "charging", "fast_charging", "fully_charged"];
    let mut sorted: Vec<String> = zones.to_vec();
    sorted.sort_by_key(|z| ORDER.iter().position(|o| o == z).unwrap_or(ORDER.len()));
    sorted
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn headset(left: [u8; 3], right: [u8; 3]) -> (Device, Detail, Snapshot) {
        let device = Device { serial: "BLE1".into(), kind: "headset".into(), ..Default::default() };
        let zones = json!({ "backlight": { "effects": ["none", "static"] }, "left": { "effects": ["none", "static"] }, "right": { "effects": ["none", "static"] } });
        let detail = Detail { caps: Some(json!({ "zones": zones, "zone_colours": true })), ..Default::default() };
        let flat: Vec<u8> = left.iter().chain(right.iter()).copied().collect();
        let snap = Snapshot {
            persistence: json!({ "BLE1": { "zone_colours": flat, "zones": { "backlight": { "effect": "static", "colors": flat } } } }),
            generation: 1,
            ..Default::default()
        };
        (device, detail, snap)
    }

    #[test]
    fn the_landing_distance_stays_below_the_lift_off_one() {
        let mut sensor = SensorEdit::read(&json!({ "rotation": -24, "asymmetric": true, "lift_off": 13, "landing": 12, "distance": null }));
        assert_eq!((sensor.rotation, sensor.asymmetric, sensor.distance), (-24, true, 0));
        sensor.set_lift_off(4);
        assert_eq!((sensor.lift_off, sensor.landing), (4, 3));
        sensor.set_lift_off(24);
        assert_eq!((sensor.lift_off, sensor.landing), (24, 3));
        sensor.set_landing(25);
        assert_eq!((sensor.lift_off, sensor.landing), (26, 25));
        // With one distance for both, the two are where Synapse starts them.
        let one = SensorEdit::read(&json!({ "rotation": 0, "asymmetric": false, "lift_off": null, "landing": null, "distance": 2 }));
        assert_eq!((one.lift_off, one.landing, one.distance), (13, 12, 2));
        assert!(!one.rotation_on);
    }

    #[test]
    fn the_rotation_switch_is_off_at_zero_and_remembers_the_angle() {
        let mut sensor = SensorEdit::read(&json!({ "rotation": -24, "asymmetric": false, "distance": 2 }));
        assert!(sensor.rotation_on);
        assert_eq!((sensor.rotation, sensor.last_rotation), (-24, -24));
        sensor.set_rotation_on(false);
        assert_eq!((sensor.rotation_on, sensor.rotation, sensor.last_rotation), (false, 0, -24));
        sensor.set_rotation_on(true);
        assert_eq!((sensor.rotation_on, sensor.rotation, sensor.last_rotation), (true, -24, -24));
        sensor.set_rotation(12);
        assert_eq!((sensor.rotation, sensor.last_rotation), (12, 12));
    }

    #[test]
    fn the_rotation_switch_stays_on_at_zero_until_it_is_turned_off() {
        let at = |rotation: i64| SensorEdit::read(&json!({ "rotation": rotation, "asymmetric": false, "distance": 2 }));
        // Turned on with nothing chosen yet: the mouse still says 0.
        let mut sensor = at(0);
        sensor.set_rotation_on(true);
        let mut sensor = at(0).after(Some(sensor));
        assert!(sensor.rotation_on);
        sensor.set_rotation(-24);
        let mut sensor = at(-24).after(Some(sensor));
        sensor.set_rotation_on(false);
        let sensor = at(0).after(Some(sensor));
        assert_eq!((sensor.rotation_on, sensor.rotation, sensor.last_rotation), (false, 0, -24));
        // Set to 0 elsewhere, a profile say: off.
        assert!(!at(0).after(Some(at(-24))).rotation_on);
        assert!(at(12).after(None).rotation_on);
    }

    #[test]
    fn a_sensor_reads_its_dynamic_sensitivity_and_the_receiver_its_leds() {
        let sensor = SensorEdit::read(&json!({ "rotation": 0, "asymmetric": false, "distance": 2, "dynamic_sensitivity": "jump" }));
        assert_eq!(sensor.dynamic, DynamicSensitivity::Jump);
        assert_eq!(sensor.dynamic.name(), "jump");
        assert_eq!(DynamicSensitivity::read(&Value::Null), DynamicSensitivity::Off);
        let dongle = DongleEdit::read(&json!([2, 1, 3]));
        assert_eq!(dongle.leds, [2, 1, 3]);
    }

    #[test]
    fn a_wheel_reads_its_levels_and_the_modes_its_button_goes_through() {
        let wheel = WheelEdit::read(&json!({ "acceleration_level": 4, "smart_reel_level": 1, "cycled_modes": [0, 2] }));
        assert_eq!((wheel.acceleration, wheel.smart_reel, wheel.cycled), (4, 1, [true, false, true]));
        assert_eq!(wheel.modes(), vec![0, 2]);
        // None at all, or only ones the wheel does not have: all three.
        let fresh = WheelEdit::read(&json!({ "acceleration_level": 0, "smart_reel_level": 0, "cycled_modes": [7] }));
        assert_eq!(fresh.modes(), vec![0, 1, 2]);
    }

    #[test]
    fn wheel_settings_read_after_the_first_look_are_taken_when_they_arrive() {
        let device = Device { serial: "M1".into(), kind: "mouse".into(), ..Default::default() };
        let mut detail = Detail { caps: Some(json!({ "zones": {}, "scroll_mode": true, "scroll_wheel": { "levels": [0, 4] } })), ..Default::default() };
        let snap = Snapshot { generation: 1, ..Default::default() };
        let mut edit = DeviceEdit::default();
        edit.refresh(&device, &detail, &snap);
        assert_eq!(edit.wheel, None);
        detail.scroll_wheel = Some(json!({ "acceleration_level": 2, "smart_reel_level": 3, "cycled_modes": [1] }));
        edit.refresh(&device, &detail, &snap);
        assert_eq!(edit.wheel.map(|w| (w.acceleration, w.smart_reel, w.modes())), Some((2, 3, vec![1])));
    }

    #[test]
    fn an_ear_reads_as_lit_or_dark_from_its_colour() {
        let (device, detail, snap) = headset([0, 0, 0], [255, 0, 0]);
        let mut edit = DeviceEdit::default();
        edit.refresh(&device, &detail, &snap);
        assert_eq!(edit.zones["left"].effect, "none");
        assert_eq!(edit.zones["right"].effect, "static");
        assert_eq!(edit.zones["right"].colours[0], Color32::from_rgb(255, 0, 0));
        // Both ears: lit, in the colour of the one that is.
        assert_eq!(edit.zones["backlight"].effect, "static");
        assert_eq!(edit.zones["backlight"].colours[0], Color32::from_rgb(255, 0, 0));
    }

    #[test]
    fn both_ears_dark_read_as_off() {
        let (device, detail, snap) = headset([0, 0, 0], [0, 0, 0]);
        let mut edit = DeviceEdit::default();
        edit.refresh(&device, &detail, &snap);
        assert_eq!(edit.zones["backlight"].effect, "none");
    }

    #[test]
    fn an_ear_lit_again_keeps_its_effect_after_a_reload() {
        let (device, detail, mut snap) = headset([0, 0, 0], [255, 0, 0]);
        let mut edit = DeviceEdit::default();
        edit.refresh(&device, &detail, &snap);
        // What the daemon saves once the left ear is set to static green.
        snap.persistence["BLE1"]["zone_colours"] = json!([0x44, 0xD6, 0x2C, 255, 0, 0]);
        snap.generation += 1;
        edit.refresh(&device, &detail, &snap);
        assert_eq!(edit.zones["left"].effect, "static");
        assert_eq!(edit.zones["left"].colours[0], Color32::from_rgb(0x44, 0xD6, 0x2C));
    }

    #[test]
    fn ears_the_daemon_draws_read_as_what_it_draws_on_them() {
        let (device, mut detail, mut snap) = headset([0, 0, 0], [255, 0, 0]);
        detail.caps.as_mut().unwrap()["software_effects"] = json!(true);
        detail.caps.as_mut().unwrap()["zone_order"] = json!(["left", "right"]);
        snap.software.insert("BLE1".into(), "zones".into());
        snap.software_options.insert("BLE1".into(), json!({ "zones": { "left": { "effect": "music", "colour": [0, 0, 255] }, "right": { "effect": "static", "colour": [255, 0, 0] } } }));
        let mut edit = DeviceEdit::default();
        edit.refresh(&device, &detail, &snap);
        assert_eq!(edit.zones["left"].effect, "music");
        assert_eq!(edit.zones["left"].colours[0], Color32::from_rgb(0, 0, 255));
        assert_eq!(edit.zones["right"].effect, "static");
        assert_eq!(edit.zones["backlight"].effect, "zones");
        // One effect on the whole headset is that effect on each ear.
        snap.software.insert("BLE1".into(), "wave_soft".into());
        snap.software_options.insert("BLE1".into(), json!({ "colour": [1, 2, 3] }));
        snap.generation += 1;
        edit.refresh(&device, &detail, &snap);
        assert_eq!(edit.zones["right"].effect, "wave_soft");
        assert_eq!(edit.zones["right"].colours[0], Color32::from_rgb(1, 2, 3));
    }

    #[test]
    fn values_read_after_the_first_look_are_taken_when_they_arrive() {
        let device = Device { serial: "M1".into(), kind: "mouse".into(), ..Default::default() };
        let mut detail = Detail { caps: Some(json!({ "zones": {}, "dpi": true, "poll_rate": true })), ..Default::default() };
        let snap = Snapshot { generation: 1, ..Default::default() };
        let mut edit = DeviceEdit::default();
        edit.refresh(&device, &detail, &snap);
        assert_eq!((edit.dpi, edit.poll_rate), (None, None));
        // The same generation: the daemon's saved state has not moved on.
        detail.dpi = Some((1800, 1800));
        detail.poll_rate = Some(500);
        edit.refresh(&device, &detail, &snap);
        assert_eq!((edit.dpi, edit.poll_rate), (Some((1800, 1800)), Some(500)));
    }

    #[test]
    fn a_keyswitch_mode_read_after_the_first_look_is_taken_when_it_arrives() {
        let device = Device { serial: "K1".into(), kind: "keyboard".into(), ..Default::default() };
        let mut detail = Detail { caps: Some(json!({ "zones": {}, "keyswitch_optimization": true })), ..Default::default() };
        let snap = Snapshot { generation: 1, ..Default::default() };
        let mut edit = DeviceEdit::default();
        edit.refresh(&device, &detail, &snap);
        assert_eq!(edit.keyswitch, None);
        detail.keyswitch = Some("gaming".into());
        edit.refresh(&device, &detail, &snap);
        assert_eq!(edit.keyswitch.as_deref(), Some("gaming"));
    }

    #[test]
    fn sound_settings_follow_the_headset_except_under_the_hand() {
        let device = Device { serial: "H1".into(), kind: "headset".into(), ..Default::default() };
        let mut detail = Detail { caps: Some(json!({ "zones": {}, "audio": {} })), ..Default::default() };
        detail.audio = Some(json!({ "sidetone": true, "sidetone_level": 5, "equalizer_preset": "game", "equalizer_bands": [1, -2] }));
        let snap = Snapshot { generation: 1, ..Default::default() };
        let mut edit = DeviceEdit::default();
        edit.refresh(&device, &detail, &snap);
        assert!(edit.audio.sidetone);
        assert_eq!((edit.audio.sidetone_level, edit.audio.preset.as_str()), (5.0, "game"));
        assert_eq!(edit.audio.bands, vec![1.0, -2.0]);
        edit.audio.sidetone_level = 9.0;
        edit.touch();
        edit.refresh(&device, &detail, &snap);
        assert_eq!(edit.audio.sidetone_level, 9.0);
    }

    #[test]
    fn the_curve_on_screen_is_known_by_the_preset_it_was_read_for() {
        let audio = json!({ "equalizer_preset": "game", "equalizer_bands": [1, -2], "microphone_noise_cancelling": true, "power_saving": false });
        let mut edit = AudioEdit::read(&audio);
        assert_eq!((edit.bands_of.as_str(), edit.noise_cancelling, edit.power_saving), ("game", true, false));
        // Another preset chosen: until the headset is read again, the bands
        // are still the last preset's and are not the new one's to change.
        edit.preset = "movie".into();
        assert_ne!(edit.bands_of, edit.preset);
        let read = AudioEdit::read(&json!({ "equalizer_preset": "movie", "equalizer_bands": [0, 0] }));
        assert_eq!(read.bands_of, read.preset);
    }

    #[test]
    fn a_wave_speed_is_read_only_where_the_wave_takes_one() {
        let device = Device { serial: "D1".into(), kind: "accessory".into(), ..Default::default() };
        let zones = json!({ "backlight": { "effects": ["wave"], "wave_speed": true }, "logo": { "effects": ["wave"], "wave_speed": false } });
        let detail = Detail { caps: Some(json!({ "zones": zones })), ..Default::default() };
        let mut snap = Snapshot { persistence: json!({ "D1": { "zones": { "backlight": { "effect": "wave", "wave_speed": 10 } } } }), generation: 1, ..Default::default() };
        let mut edit = DeviceEdit::default();
        edit.refresh(&device, &detail, &snap);
        assert_eq!((edit.zones["backlight"].wave_speed, edit.zones["logo"].wave_speed), (Some(10), None));
        // None saved: the driver's own.
        snap.persistence = json!({ "D1": { "zones": { "backlight": { "effect": "wave" } } } });
        snap.generation += 1;
        edit.refresh(&device, &detail, &snap);
        assert_eq!(edit.zones["backlight"].wave_speed, Some(WAVE_SPEED_DEFAULT));
    }

    #[test]
    fn lighting_up_replaces_only_black_colours_in_use() {
        let mut zone = ZoneEdit { colours: [Color32::BLACK, Color32::BLACK, Color32::RED], ..Default::default() };
        light_up(&mut zone, 1);
        assert_eq!(zone.colours, [DEFAULT_COLOURS[0], Color32::BLACK, Color32::RED]);
        light_up(&mut zone, 3);
        assert_eq!(zone.colours, [DEFAULT_COLOURS[0], DEFAULT_COLOURS[1], Color32::RED]);
    }
}
