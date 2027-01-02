//! One device in full: a header with its picture and the profile picker, tabs
//! under it -- performance, lighting, power, profiles, keys, about -- and the
//! settings of the chosen tab in titled panels.

use super::app::{draw_picture, kind_label, scroll, App};
use crate::settings::AppRule;
use crate::worker::{Command, Device, Snapshot, Then};
use egui::{vec2, Align, CornerRadius, Frame, Layout, Margin, Rect, RichText, Sense, Stroke};
use openrazer_studio_core::theme::{self, icon, ACCENT, BORDER, SURFACE_HI, TEXT, TEXT_DIM, TEXT_FAINT};
use openrazer_studio_core::widgets::{self, Button, Group, IconButton};
use openrazer_studio_core::{t, tf};
use serde_json::json;

const DPI_PRESETS: [i64; 8] = [400, 800, 1200, 1600, 3200, 6400, 12800, 25600];
/// Below this width the panels of a tab stack instead of standing side by side.
pub const TWO_COLUMNS: f32 = 820.0;

#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub enum Tab {
    #[default]
    Performance,
    Lighting,
    Sound,
    Power,
    Profiles,
    Keys,
    About,
}

impl Tab {
    fn label(self) -> &'static str {
        match self {
            Tab::Performance => t("Performance"),
            Tab::Lighting => t("Lighting"),
            Tab::Sound => t("Sound"),
            Tab::Power => t("Power"),
            Tab::Profiles => t("Profiles"),
            Tab::Keys => t("Keys"),
            Tab::About => t("About"),
        }
    }

    pub fn from_name(name: &str) -> Tab {
        match name {
            "lighting" => Tab::Lighting,
            "sound" => Tab::Sound,
            "power" => Tab::Power,
            "profiles" => Tab::Profiles,
            "keys" => Tab::Keys,
            "about" => Tab::About,
            _ => Tab::Performance,
        }
    }
}

#[derive(Default)]
pub struct DeviceUi {
    pub tab: Tab,
    pub profile_name: String,
    /// The profile being copied, as (serial, profile), and the name the copy
    /// is to have.
    pub duplicating: Option<(String, String)>,
    pub duplicate_name: String,
    /// The new-profile and the copy forms, sent: each goes once the list has
    /// its name, and stays to be put right if not.
    creating: bool,
    copying: bool,
    /// The profile an app is being chosen for.
    pub linking: Option<String>,
    pub app_name: String,
    apps: Vec<String>,
    /// When the sound page last asked the headset how it stands.
    pub audio_read: Option<std::time::Instant>,
    /// The onboard button being changed on the Buttons tab.
    pub onboard_edit: Option<super::onboard::ButtonEdit>,
    /// The Buttons tab shows the Hypershift layer rather than the normal one.
    pub onboard_hypershift: bool,
}

/// The labels of the scroll wheel's modes, in the order the device numbers them.
fn scroll_mode_labels(modes: &[i64]) -> Vec<(i64, String)> {
    // With a third mode the steps tell the two tactile ones apart.
    let fine = modes.contains(&2);
    modes
        .iter()
        .map(|&mode| {
            let label = match mode {
                0 if fine => t("Tactile, 24 steps"),
                0 => t("Tactile"),
                1 => t("Free spin"),
                2 => t("Tactile, 48 steps"),
                _ => return (mode, mode.to_string()),
            };
            (mode, label.to_string())
        })
        .collect()
}

/// How strong acceleration or Smart Reel is: five steps, as in Synapse.
fn wheel_level(g: &mut Group, label: &str, help: &str, level: &mut i64) -> bool {
    let steps: Vec<(i64, String)> = (0..5).map(|step| (step, (step + 1).to_string())).collect();
    let mut changed = false;
    g.field(label, help, |ui| {
        changed = widgets::segmented(ui, &steps, level);
    });
    changed
}

/// The wheel: tactile or free spin, and the switches some mice add to it.
fn scroll_wheel(ui: &mut egui::Ui, caps: &serde_json::Value, serial: &str, edit: &mut super::edit::DeviceEdit, send: &mut Vec<Command>) {
    let modes: Vec<i64> = caps["scroll_modes"].as_array().map(|m| m.iter().filter_map(serde_json::Value::as_i64).collect()).unwrap_or_else(|| vec![0, 1]);
    let call = |method: &str, value: serde_json::Value| Command::Call { serial: serial.to_string(), method: method.into(), args: vec![value], zone: None, then: Then::Performance };
    widgets::group(ui, t("Scroll wheel"), |g| {
        let labels = scroll_mode_labels(&modes);
        let mode = edit.scroll_mode.unwrap_or(-1);
        g.field(t("Scrolling"), t("Tactile scrolls in steps you can feel. Free spin lets the wheel run on by itself."), |ui| {
            // A list, as "Free spin" and the steps do not fit side by side in every language.
            let shown = labels.iter().find(|(m, _)| *m == mode).map_or("—".to_string(), |(_, label)| label.clone());
            let mut picked = None;
            widgets::select(ui, ("scroll-mode", serial), shown, 200.0, |ui| {
                for (value, label) in &labels {
                    if widgets::option(ui, *value == mode, label).clicked() {
                        picked = Some(*value);
                    }
                }
            });
            if let Some(mode) = picked.filter(|p| *p != mode) {
                edit.scroll_mode = Some(mode);
                send.push(call("set_scroll_mode", json!(mode)));
            }
        });
        let mut wheel = edit.wheel.filter(|_| caps["scroll_wheel"].is_object());
        if caps["scroll_acceleration"] == true {
            let mut on = edit.scroll_acceleration.unwrap_or(false);
            if g.switch(t("Scroll acceleration"), t("The faster you turn the wheel, the further the page moves."), &mut on) {
                edit.scroll_acceleration = Some(on);
                send.push(call("set_scroll_acceleration", json!(on)));
            }
            if let Some(wheel) = wheel.as_mut().filter(|_| on) {
                if wheel_level(g, t("Acceleration strength"), t("1 adds the least, 5 the most."), &mut wheel.acceleration) {
                    send.push(call("set_scroll_acceleration_level", json!(wheel.acceleration)));
                }
            }
        }
        if caps["scroll_smart_reel"] == true {
            let mut on = edit.smart_reel.unwrap_or(false);
            if g.switch(t("Smart Reel"), t("A hard flick switches the wheel to free spin, and it goes back to tactile when it slows down."), &mut on) {
                edit.smart_reel = Some(on);
                send.push(call("set_scroll_smart_reel", json!(on)));
            }
            if let Some(wheel) = wheel.as_mut().filter(|_| on) {
                if wheel_level(g, t("Smart Reel sensitivity"), t("1 is the least sensitive, 5 the most."), &mut wheel.smart_reel) {
                    send.push(call("set_scroll_smart_reel_level", json!(wheel.smart_reel)));
                }
            }
        }
        if let Some(wheel) = wheel.as_mut().filter(|_| labels.len() > 1) {
            // A heading and its switches: the modes are rows of their own.
            g.custom(|ui| {
                ui.vertical(|ui| {
                    ui.spacing_mut().item_spacing.y = 2.0;
                    ui.label(RichText::new(t("Mode button")).size(14.0).color(TEXT));
                    widgets::help(ui, t("The button under the wheel switches between the modes turned on here."));
                });
            });
            for (mode, label) in &labels {
                let Some(slot) = usize::try_from(*mode).ok().filter(|&i| i < wheel.cycled.len()) else { continue };
                let mut on = wheel.cycled[slot];
                // One is always left for the button to switch to.
                let last = on && wheel.modes().len() == 1;
                let changed = g.ui.add_enabled_ui(!last, |ui| {
                    ui.horizontal(|ui| {
                        // Under the heading they belong to.
                        ui.add_space(theme::GAP);
                        widgets::toggle_row(ui, label, "", &mut on)
                    })
                    .inner
                })
                .inner;
                if changed {
                    wheel.cycled[slot] = on;
                    send.push(call("set_scroll_cycled_modes", json!(wheel.modes())));
                    // The mouse leaves a mode taken out for the first one kept.
                    if !on && edit.scroll_mode == Some(*mode) {
                        edit.scroll_mode = wheel.modes().first().copied();
                    }
                }
            }
        }
        if wheel != edit.wheel.filter(|_| caps["scroll_wheel"].is_object()) {
            edit.wheel = wheel;
        }
    });
}

/// What one of the receiver's three LEDs shows, from its capability name.
fn dongle_led_label(mode: &str) -> &'static str {
    match mode {
        "off" => t("Off"),
        "battery" => t("Battery"),
        "link" => t("Link quality"),
        "polling" => t("Polling rate"),
        "dpi" => t("DPI stage"),
        _ => "—",
    }
}

/// The radio link quality a receiver reports, 1 red to 4 green.
fn link_label(quality: i64) -> &'static str {
    match quality {
        1 => t("Poor"),
        2 => t("Fair"),
        3 => t("Good"),
        4 => t("Excellent"),
        _ => "—",
    }
}

/// The sensor: which way is up, how far from the pad it stops tracking, and
/// how the pointer speeds up.
fn sensor(ui: &mut egui::Ui, caps: &serde_json::Value, serial: &str, edit: &mut super::edit::DeviceEdit, later: &mut Vec<(String, Command)>) {
    use super::edit::DynamicSensitivity;
    let Some(mut sensor) = edit.sensor else { return };
    let range = |key: &str, default: [f64; 2]| {
        let at = |i: usize| caps["sensor"][key][i].as_f64().unwrap_or(default[i]);
        at(0)..=at(1)
    };
    let call = |method: &str, args: Vec<serde_json::Value>| Command::Call { serial: serial.to_string(), method: method.into(), args, zone: None, then: Then::Performance };
    let before = sensor;
    let dynamic_label = |mode: DynamicSensitivity| match mode {
        DynamicSensitivity::Off => t("Off"),
        DynamicSensitivity::Classic => t("Classic"),
        DynamicSensitivity::Natural => t("Natural"),
        DynamicSensitivity::Jump => t("Jump"),
        DynamicSensitivity::Custom => t("Custom"),
    };
    widgets::group(ui, t("Sensor"), |g| {
        let mut rotation_on = sensor.rotation_on;
        if g.switch(t("Rotation"), t("Turns the pointer's movement, for a mouse held at an angle. 0° is straight."), &mut rotation_on) {
            sensor.set_rotation_on(rotation_on);
        }
        let mut degrees = sensor.rotation as f64;
        g.field(t("Angle"), "", |ui| {
            ui.add_enabled_ui(sensor.rotation_on, |ui| {
                if widgets::slider_field(ui, ("rotation", serial), &mut degrees, range("rotation", [-44.0, 44.0]), 1.0, 0, "°", 88.0) && sensor.rotation_on {
                    sensor.set_rotation(degrees.round() as i64);
                }
            });
        });
        let modes: Vec<DynamicSensitivity> = match caps["sensor"]["dynamic_sensitivity"].as_array() {
            Some(items) if !items.is_empty() => items.iter().filter_map(|m| m.as_str()).map(|m| DynamicSensitivity::read(&json!(m))).collect(),
            _ => Vec::new(),
        };
        if !modes.is_empty() {
            let options: Vec<(DynamicSensitivity, String)> = modes.iter().map(|m| (*m, dynamic_label(*m).to_string())).collect();
            g.custom(|ui| {
                ui.vertical(|ui| {
                    ui.spacing_mut().item_spacing.y = 4.0;
                    ui.label(RichText::new(t("Dynamic sensitivity")).size(14.0).color(TEXT));
                    widgets::help(ui, t("Speeds the pointer up or slows it down the faster you move."));
                    widgets::segmented(ui, &options, &mut sensor.dynamic);
                });
            });
        }
        g.switch(t("Asymmetric cut-off"), t("A distance each for lifting the mouse and for putting it down."), &mut sensor.asymmetric);
        if sensor.asymmetric {
            let (mut lift_off, mut landing) = (sensor.lift_off as f64, sensor.landing as f64);
            g.field(t("Lift-off distance"), t("Lifted above this, the mouse stops tracking."), |ui| {
                if widgets::slider_field(ui, ("lift-off", serial), &mut lift_off, range("lift_off", [2.0, 26.0]), 1.0, 0, "", 88.0) {
                    sensor.set_lift_off(lift_off.round() as i64);
                }
            });
            g.field(t("Landing distance"), t("Put down below this, it tracks again. Always below the lift-off distance."), |ui| {
                if widgets::slider_field(ui, ("landing", serial), &mut landing, range("landing", [1.0, 25.0]), 1.0, 0, "", 88.0) {
                    sensor.set_landing(landing.round() as i64);
                }
            });
        } else {
            let range = range("distance", [1.0, 3.0]);
            let distances: Vec<(i64, String)> = (*range.start() as i64..=*range.end() as i64).map(|mm| (mm, tf("{} mm", &[&mm]))).collect();
            g.field(t("Lift-off distance"), t("Lifted above this, the mouse stops tracking."), |ui| {
                widgets::segmented(ui, &distances, &mut sensor.distance);
            });
        }
    });
    if sensor == before {
        return;
    }
    // Back to one distance, with none known to go back to: the middle one.
    if !sensor.asymmetric && sensor.distance == 0 {
        sensor.distance = 2;
    }
    edit.sensor = Some(sensor);
    if sensor.rotation != before.rotation {
        later.push((format!("rotation:{serial}"), call("set_sensor_rotation", vec![json!(sensor.rotation)])));
    }
    if sensor.dynamic != before.dynamic {
        later.push((format!("dynamic:{serial}"), call("set_dynamic_sensitivity", vec![json!(sensor.dynamic.name())])));
    }
    let cutoff = |s: &super::edit::SensorEdit| (s.asymmetric, s.lift_off, s.landing, s.distance);
    if cutoff(&sensor) != cutoff(&before) {
        let command = if sensor.asymmetric {
            call("set_asymmetric_cutoff", vec![json!(sensor.lift_off), json!(sensor.landing)])
        } else {
            call("set_lift_off_distance", vec![json!(sensor.distance)])
        };
        later.push((format!("cutoff:{serial}"), command));
    }
}

/// A profile is lighting, DPI, polling rate and the keyswitch mode: a device
/// with none of them has nothing to put in one.
fn keeps_profiles(caps: Option<&serde_json::Value>) -> bool {
    !caps.is_some_and(|c| {
        c["zones"].as_object().is_some_and(|z| z.is_empty()) && !["dpi", "poll_rate", "keyswitch_optimization"].iter().any(|key| c[*key] == true)
    })
}

fn tabs_for(device: &Device, snap: &Snapshot) -> Vec<Tab> {
    let detail = snap.details.get(&device.serial);
    let caps = detail.and_then(|d| d.caps.as_ref());
    let mut tabs = vec![];
    if let Some(caps) = caps {
        if caps["dpi"] == true || caps["poll_rate"] == true || caps["keyswitch_optimization"] == true || caps["scroll_mode"] == true || caps["sensor"].is_object() || caps["dongle_leds"].is_object() || super::snaptap::shown_on(device) {
            tabs.push(Tab::Performance);
        }
        if caps["zones"].as_object().is_some_and(|z| !z.is_empty()) {
            tabs.push(Tab::Lighting);
        }
        if caps["audio"].is_object() {
            tabs.push(Tab::Sound);
        }
        if caps["battery"] == true || caps["idle_time"] == true {
            tabs.push(Tab::Power);
        }
    }
    if keeps_profiles(caps) {
        tabs.push(Tab::Profiles);
    }
    // Buttons the mouse keeps itself count, as well as keys the PC reassigns.
    let onboard = caps.is_some_and(|c| c["onboard_buttons"] == true);
    if onboard || detail.and_then(|d| d.macros.as_ref()).is_some_and(|m| m["keys"].as_array().is_some_and(|k| !k.is_empty())) {
        tabs.push(Tab::Keys);
    }
    tabs.push(Tab::About);
    tabs
}

pub fn page(app: &mut App, ui: &mut egui::Ui, snap: &Snapshot) {
    let Some(device) = app.device(snap).cloned() else {
        widgets::page_header(ui, t("Devices"), "", |_| {});
        widgets::plain_panel(ui, |ui| widgets::empty_state(ui, t("No device chosen"), t("Plug one in or switch a wireless one on."), |_| {}));
        return;
    };
    header(app, ui, &device, snap);
    let tabs = tabs_for(&device, snap);
    if !tabs.contains(&app.device_ui.tab) {
        // Ask for Lighting on a device whose zones are still loading, and get it once they are.
        if !(matches!(app.device_ui.tab, Tab::Lighting | Tab::Sound) && snap.details.get(&device.serial).and_then(|d| d.caps.as_ref()).is_none()) {
            app.device_ui.tab = tabs[0];
        }
    }
    // A mouse has buttons where a keyboard has keys.
    let mouse = snap.details.get(&device.serial).and_then(|d| d.caps.as_ref()).is_some_and(|caps| caps["type"] == "mouse");
    let options: Vec<(Tab, &str)> = tabs.iter().map(|tab| (*tab, if *tab == Tab::Keys && mouse { t("Buttons") } else { tab.label() })).collect();
    widgets::tabs(ui, &options, &mut app.device_ui.tab);
    ui.add_space(theme::GAP);
    if app.device_ui.tab == Tab::Lighting {
        return super::lighting::page(app, ui, snap, &device);
    }
    scroll(ui, "device-tab", |ui| {
        match app.device_ui.tab {
            Tab::Performance => performance(app, ui, &device, snap),
            Tab::Sound => super::audio::page(app, ui, &device, snap),
            Tab::Power => power(app, ui, &device, snap),
            Tab::Profiles => profiles(app, ui, &device, snap),
            Tab::Keys => {
                if snap.details.get(&device.serial).and_then(|d| d.caps.as_ref()).is_some_and(|c| c["onboard_buttons"] == true) {
                    super::onboard::panel(app, ui, &device, snap);
                }
                super::macros::device_keys(app, ui, &device, snap);
            }
            Tab::About => about(app, ui, &device, snap),
            Tab::Lighting => {}
        }
    });
    link_app_dialog(app, ui);
}

/// The groups of a tab: side by side when `two`, else one column as wide as
/// Settings reads, so that a switch is not the window's width from its name.
pub fn tab_columns(ui: &mut egui::Ui, two: bool, split: f32, mut column: impl FnMut(&mut egui::Ui, usize)) {
    if two {
        widgets::columns(ui, split, TWO_COLUMNS, column);
    } else {
        widgets::reading_column(ui, |ui| {
            column(ui, 0);
            column(ui, 1);
        });
    }
}

/// The device's picture, name and state, and the profile picker on the right.
fn header(app: &mut App, ui: &mut egui::Ui, device: &Device, snap: &Snapshot) {
    let charged = last_charged(device, snap);
    let detail = snap.details.get(&device.serial);
    let caps = detail.and_then(|d| d.caps.as_ref());
    let width = ui.available_width();
    // One height for every device, whether it has a battery or badges to show.
    ui.allocate_ui_with_layout(vec2(width, 96.0), Layout::left_to_right(Align::Center), |ui| {
        ui.set_min_size(vec2(width, 96.0));
        ui.spacing_mut().item_spacing.x = theme::GAP;
        let (rect, _) = ui.allocate_exact_size(vec2(132.0, 84.0), Sense::hover());
        ui.painter().add(super::app::stage_frame().paint(rect));
        draw_picture(app, ui, device, rect.shrink(8.0));
        let text_width = (ui.available_width() - 236.0).max(200.0);
        ui.allocate_ui_with_layout(vec2(text_width, 88.0), Layout::top_down(Align::Min), |ui| {
            ui.set_min_height(88.0);
            ui.spacing_mut().item_spacing = vec2(theme::SPACING, 4.0);
            ui.add_space(2.0);
            let name = widgets::galley_fit(ui, &super::app::title(device, snap).to_uppercase(), theme::heavy(22.0), TEXT, text_width);
            let (rect, response) = ui.allocate_exact_size(vec2(text_width, 30.0), Sense::hover());
            ui.painter().galley(egui::pos2(rect.left(), rect.center().y - name.size().y / 2.0), name, TEXT);
            response.on_hover_text(&device.name);
            let bluetooth = caps.is_some_and(|c| c["protocol"] == "razer-ble");
            let mut facts = vec![kind_label(&device.kind).to_string(), if bluetooth { "Bluetooth".into() } else { "USB".into() }, format!("1532:{:04X}", device.pid)];
            if let Some(firmware) = &device.firmware {
                facts.push(tf("Firmware {}", &[firmware]));
            }
            ui.add(egui::Label::new(RichText::new(facts.join("  ·  ")).size(13.0).color(TEXT_DIM)).truncate());
            ui.allocate_ui_with_layout(vec2(text_width, 22.0), Layout::left_to_right(Align::Center), |ui| {
                ui.set_min_height(22.0);
                ui.spacing_mut().item_spacing.x = 8.0;
                if let Some(detail) = detail {
                    super::widgets::battery_of(ui, detail);
                }
                if let Some(text) = charged.filter(|_| detail.is_some_and(|d| d.battery.is_some())) {
                    ui.label(RichText::new(text).size(12.5).color(TEXT_FAINT));
                    ui.add_space(4.0);
                }
                if let Some(effect) = snap.software.get(&device.serial) {
                    widgets::badge(ui, super::effects::label(effect), ACCENT);
                }
                if detail.and_then(|d| d.game_mode) == Some(true) {
                    widgets::badge(ui, t("Game mode"), theme::WARN);
                }
                if detail.and_then(|d| d.audio.as_ref()).is_some_and(|a| a["microphone_muted"] == true) {
                    widgets::badge(ui, t("Microphone muted"), theme::WARN);
                }
            });
        });
        if keeps_profiles(caps) {
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                ui.allocate_ui_with_layout(vec2(220.0, 60.0), Layout::top_down(Align::Min), |ui| {
                    ui.spacing_mut().item_spacing.y = 6.0;
                    ui.label(RichText::new(t("Profile")).size(12.5).color(TEXT_DIM));
                    profile_switcher(app, ui, device, snap);
                });
            });
        }
    });
    ui.add_space(4.0);
}

// -- performance ----------------------------------------------------------------------

fn performance(app: &mut App, ui: &mut egui::Ui, device: &Device, snap: &Snapshot) {
    let Some(caps) = snap.details.get(&device.serial).and_then(|d| d.caps.clone()) else {
        // Snap Tap needs only the daemon's word on it, not the capabilities
        // still being read: it stays on the tab meanwhile, as it always did.
        if super::snaptap::shown_on(device) {
            widgets::reading_column(ui, |ui| super::snaptap::panel(app, ui, device, snap));
        }
        return;
    };
    let serial = device.serial.clone();
    let max_dpi = caps["max_dpi"].as_i64().unwrap_or(16000).max(800);
    let mut send: Vec<Command> = Vec::new();
    let mut later: Vec<(String, Command)> = Vec::new();
    let edit = app.edits.entry(serial.clone()).or_default();
    let has_dpi = caps["dpi"] == true;
    let has_side = caps["dpi_stages"] == true && edit.stages.is_some() || caps["poll_rate"] == true || caps["keyswitch_optimization"] == true || caps["scroll_mode"] == true || caps["sensor"].is_object() || caps["dongle_leds"].is_object();
    let snaptap = super::snaptap::shown_on(device);
    if !has_dpi && !has_side {
        // A keyboard here only for Snap Tap.
        if snaptap {
            widgets::reading_column(ui, |ui| super::snaptap::panel(app, ui, device, snap));
        }
        return;
    }

    let two = has_dpi && has_side;
    // A keyboard's Snap Tap goes under its own settings, in the one column.
    let mut snaptap_here = false;
    tab_columns(ui, two, 0.56, |ui, column| {
        let side = has_side && if two { column == 1 } else { column == 0 };
        // A mouse with a few fixed steps (the DeathAdder 3.5G) gets just those.
        let choices: Vec<i64> = caps["dpi_choices"].as_array().map(|c| c.iter().filter_map(serde_json::Value::as_i64).collect()).unwrap_or_default();
        if column == 0 && has_dpi && !choices.is_empty() {
            widgets::group(ui, t("Sensitivity"), |g| {
                g.intro(t("This mouse has these settings only."));
                let current = edit.dpi.map(|(x, _)| x);
                g.custom(|ui| {
                    ui.horizontal_wrapped(|ui| {
                        ui.spacing_mut().item_spacing = vec2(6.0, 6.0);
                        for choice in &choices {
                            let label = choice.to_string();
                            let button = if current == Some(*choice) { Button::primary(&label) } else { Button::secondary(&label) };
                            if ui.add(button.small().min_width(58.0)).clicked() {
                                edit.dpi = Some((*choice, *choice));
                                send.push(Command::Call { serial: serial.clone(), method: "set_dpi".into(), args: vec![json!(choice), json!(choice)], zone: None, then: Then::Nothing });
                            }
                        }
                    });
                });
            });
        } else if column == 0 && has_dpi {
            widgets::group(ui, t("Sensitivity"), |g| {
                let (x, y) = edit.dpi.unwrap_or((800, 800));
                let (mut fx, mut fy) = (x as f64, y as f64);
                let step = caps["dpi_step"].as_f64().unwrap_or(50.0).max(1.0);
                let mut changed = false;
                g.field(t("Sensitivity"), t("Dots per inch: the higher, the further the pointer goes."), |ui| {
                    changed |= widgets::slider_field(ui, ("dpi-x", &serial), &mut fx, 100.0..=max_dpi as f64, step, 0, "DPI", 104.0);
                });
                let mut separate = !edit.dpi_linked;
                if g.switch(t("Separate X and Y"), t("Set the vertical sensitivity on its own."), &mut separate) {
                    edit.dpi_linked = !separate;
                    if !separate {
                        fy = fx;
                        changed = true;
                    }
                }
                g.field(t("Vertical"), "", |ui| {
                    ui.add_enabled_ui(!edit.dpi_linked, |ui| {
                        let mut shown = if edit.dpi_linked { fx } else { fy };
                        if widgets::slider_field(ui, ("dpi-y", &serial), &mut shown, 100.0..=max_dpi as f64, step, 0, "DPI", 104.0) {
                            fy = shown;
                            changed = true;
                        }
                    });
                });
                g.field(t("Presets"), "", |ui| {
                    // In reading order, whichever way the row lays out its control.
                    ui.with_layout(Layout::left_to_right(Align::Center).with_main_wrap(true), |ui| {
                        ui.spacing_mut().item_spacing = vec2(6.0, 6.0);
                        for preset in DPI_PRESETS.iter().filter(|p| **p <= max_dpi) {
                            if ui.add(Button::secondary(&preset.to_string()).small().min_width(58.0)).clicked() {
                                fx = *preset as f64;
                                fy = *preset as f64;
                                changed = true;
                            }
                        }
                    });
                });
                if edit.dpi_linked {
                    fy = fx;
                }
                if changed {
                    let (x, y) = (fx.round() as i64, fy.round() as i64);
                    edit.dpi = Some((x, y));
                    later.push((format!("dpi:{serial}"), Command::Call { serial: serial.clone(), method: "set_dpi".into(), args: vec![json!(x), json!(y)], zone: None, then: Then::Nothing }));
                }
            });
        }
        // Under the sensitivity it goes with.
        if column == 0 && caps["sensor"].is_object() {
            sensor(ui, &caps, &serial, edit, &mut later);
        }
        if side {
            if caps["dpi_stages"] == true {
                if let Some((mut active, mut stages)) = edit.stages.clone() {
                    let mut apply = false;
                    let mut add = false;
                    let can_add = stages.len() < 5;
                    widgets::headed_group(
                        ui,
                        t("Sensitivity stages"),
                        |ui| {
                            add = ui.add(Button::ghost(t("Add a stage")).icon(icon::ADD).small().enabled(can_add)).clicked();
                        },
                        |g| {
                            g.intro(t("What the DPI button on the mouse steps through. Click a stage to use it now."));
                            let mut remove = None;
                            let total = stages.len();
                            g.custom(|ui| {
                                ui.vertical(|ui| {
                                    ui.spacing_mut().item_spacing.y = 6.0;
                                    for (i, stage) in stages.iter_mut().enumerate() {
                                        let number = i as i64 + 1;
                                        let (row, _) = widgets::list_row(ui, active == number, 44.0, |ui| {
                                            ui.label(RichText::new(tf("Stage {}", &[&number])).font(theme::bold(13.5)).color(TEXT));
                                            if active == number {
                                                widgets::badge(ui, t("In use"), ACCENT);
                                            }
                                            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                                                ui.spacing_mut().item_spacing.x = 6.0;
                                                if ui.add(IconButton::new(icon::CLOSE, t("Remove")).danger().enabled(total > 1)).clicked() {
                                                    remove = Some(i);
                                                }
                                                let mut v = stage.0 as f64;
                                                if !edit.dpi_linked {
                                                    let mut vy = stage.1 as f64;
                                                    if widgets::number_field(ui, ("stage-y", &serial, i), &mut vy, 100.0..=max_dpi as f64, 0, "Y", 88.0) {
                                                        stage.1 = vy.round() as i64;
                                                    }
                                                }
                                                if widgets::number_field(ui, ("stage-x", &serial, i), &mut v, 100.0..=max_dpi as f64, 0, if edit.dpi_linked { "DPI" } else { "X" }, 96.0) {
                                                    stage.0 = v.round() as i64;
                                                }
                                                if edit.dpi_linked {
                                                    stage.1 = stage.0;
                                                }
                                            });
                                        });
                                        if row.clicked() {
                                            active = number;
                                            apply = true;
                                        }
                                    }
                                });
                            });
                            if let Some(i) = remove {
                                if stages.len() > 1 {
                                    stages.remove(i);
                                    active = active.min(stages.len() as i64);
                                }
                            }
                            g.footer(t("Sent to the mouse, which keeps them."), |ui| {
                                if ui.add(Button::primary(t("Apply stages"))).clicked() {
                                    apply = true;
                                }
                            });
                        },
                    );
                    if add && stages.len() < 5 {
                        let last = stages.last().copied().unwrap_or((800, 800));
                        stages.push(((last.0 * 2).min(max_dpi), (last.1 * 2).min(max_dpi)));
                    }
                    if apply {
                        let list: Vec<_> = stages.iter().map(|(x, y)| json!([x, y])).collect();
                        send.push(Command::Call { serial: serial.clone(), method: "set_dpi_stages".into(), args: vec![json!(active), json!(list)], zone: None, then: Then::Performance });
                    }
                    edit.stages = Some((active, stages));
                }
            }
            if caps["poll_rate"] == true {
                widgets::group(ui, t("Polling rate"), |g| {
                    let rates: Vec<(i64, String)> = caps["supported_poll_rates"].as_array().map(|r| r.iter().filter_map(|v| v.as_i64()).map(|v| (v, format!("{v} Hz"))).collect()).unwrap_or_default();
                    let mut rate = edit.poll_rate.unwrap_or(0);
                    // The group's title names the setting: its help, and the choice under it.
                    g.intro(t("How often the device reports to the PC. Higher is smoother; on a wireless device it costs battery."));
                    g.custom(|ui| {
                        // Up to 8000 Hz there are six, which do not fit side by side.
                        let changed = if rates.len() > 4 {
                            let shown = rates.iter().find(|(v, _)| *v == rate).map_or("—".to_string(), |(_, label)| label.clone());
                            let mut picked = None;
                            widgets::select(ui, ("poll-rate", &serial), shown, 160.0, |ui| {
                                for (value, label) in &rates {
                                    if widgets::option(ui, *value == rate, label).clicked() {
                                        picked = Some(*value);
                                    }
                                }
                            });
                            picked.filter(|p| *p != rate).inspect(|p| rate = *p).is_some()
                        } else {
                            widgets::segmented(ui, &rates, &mut rate)
                        };
                        if changed {
                            edit.poll_rate = Some(rate);
                            send.push(Command::Call { serial: serial.clone(), method: "set_poll_rate".into(), args: vec![json!(rate)], zone: None, then: Then::Performance });
                        }
                    });
                });
            }
            // Not before they were read: all three are written at once, so a
            // guess at the other two would switch them off.
            if let (true, Some(mut dongle)) = (caps["dongle_leds"].is_object(), edit.dongle) {
                let modes: Vec<String> = caps["dongle_leds"]["modes"].as_array().into_iter().flatten().filter_map(|m| m.as_str().map(str::to_string)).collect();
                let before = dongle.leds;
                let quality = snap.details.get(&serial).and_then(|d| d.link_quality);
                widgets::group(ui, t("Receiver"), |g| {
                    g.intro(t("The three lights on the wireless receiver."));
                    for (index, led) in dongle.leds.iter_mut().enumerate() {
                        let label = tf("LED {}", &[&(index + 1)]);
                        g.field(&label, "", |ui| {
                            let current = *led;
                            let shown = usize::try_from(current).ok().and_then(|i| modes.get(i)).map_or("—".to_string(), |m| dongle_led_label(m).to_string());
                            let mut picked = None;
                            widgets::select(ui, ("dongle-led", &serial, index), shown, 180.0, |ui| {
                                for (code, mode) in modes.iter().enumerate() {
                                    if widgets::option(ui, code as i64 == current, dongle_led_label(mode)).clicked() {
                                        picked = Some(code as i64);
                                    }
                                }
                            });
                            if let Some(code) = picked {
                                *led = code;
                            }
                        });
                    }
                    if let Some(q) = quality {
                        g.field(t("Link quality"), t("How strong the receiver's radio link is."), |ui| {
                            widgets::badge(ui, link_label(q), if q >= 3 { ACCENT } else { theme::WARN });
                        });
                    }
                });
                if dongle.leds != before {
                    let leds = dongle.leds;
                    edit.dongle = Some(dongle);
                    send.push(Command::Call {
                        serial: serial.clone(),
                        method: "set_hyperpolling_wireless_dongle_multi_indicator_led_modes".into(),
                        args: vec![json!(leds[0]), json!(leds[1]), json!(leds[2])],
                        zone: None,
                        then: Then::Performance,
                    });
                }
            }
            if caps["scroll_mode"] == true {
                scroll_wheel(ui, &caps, &serial, edit, &mut send);
            }
            // A keyboard's own settings: another one goes in as a second row.
            if caps["keyswitch_optimization"] == true {
                widgets::group(ui, t("Keyboard"), |g| {
                    let modes = [("typing".to_string(), t("Typing").to_string()), ("gaming".to_string(), t("Gaming").to_string())];
                    let mut mode = edit.keyswitch.clone().unwrap_or_default();
                    g.field(t("Keyswitch optimization"), t("Typing keeps a short delay that filters out accidental double presses. Gaming removes it, so a key registers at once."), |ui| {
                        if widgets::segmented(ui, &modes, &mut mode) {
                            edit.keyswitch = Some(mode.clone());
                            send.push(Command::Call { serial: serial.clone(), method: "set_keyswitch_optimization".into(), args: vec![json!(mode)], zone: None, then: Then::Keyboard });
                        }
                    });
                });
            }
        }
        if !two && column == 1 && snaptap {
            snaptap_here = true;
        }
    });

    if !send.is_empty() || !later.is_empty() {
        edit.touch();
    }
    for command in send {
        app.send(command);
    }
    for (key, command) in later {
        app.debounce(key, command, 150);
    }
    if snaptap_here {
        widgets::reading_column(ui, |ui| super::snaptap::panel(app, ui, device, snap));
    } else if snaptap {
        super::snaptap::panel(app, ui, device, snap);
    }
}

// -- power ------------------------------------------------------------------------------

/// "Charged to 98%, 3 h ago", while it isn't charging again.
fn last_charged(device: &Device, snap: &Snapshot) -> Option<String> {
    let charging = snap.details.get(&device.serial).is_some_and(|d| d.charging == Some(true) && d.battery_seen.is_none());
    let charge = snap.batteries.charges.get(&super::battery::key(snap, device)).filter(|_| !charging)?;
    charge.text(crate::batterylog::now())
}

fn power(app: &mut App, ui: &mut egui::Ui, device: &Device, snap: &Snapshot) {
    let Some(detail) = snap.details.get(&device.serial) else { return };
    let Some(caps) = detail.caps.clone() else { return };
    let serial = device.serial.clone();
    let mut later: Vec<(String, Command)> = Vec::new();
    let edit = app.edits.entry(serial.clone()).or_default();
    let has_battery = caps["battery"] == true;
    let has_saving = caps["idle_time"] == true || has_battery && detail.low_battery.is_some();

    let two = has_battery && has_saving;
    tab_columns(ui, two, 0.42, |ui, column| {
        let saving_here = has_saving && if two { column == 1 } else { column == 0 };
        if column == 0 && has_battery {
            widgets::panel(ui, t("Battery"), |ui| match detail.battery {
                Some(level) => {
                    let charging = detail.charging.unwrap_or(false);
                    let colour = if level < 20.0 { theme::DANGER } else { ACCENT };
                    ui.horizontal(|ui| {
                        ui.label(RichText::new(format!("{level:.0}%")).font(theme::heavy(40.0)).color(colour));
                        ui.vertical(|ui| {
                            ui.add_space(12.0);
                            match detail.battery_seen {
                                Some(at) => ui.label(RichText::new(tf("last reported {}", &[&crate::batterylog::ago(at, crate::batterylog::now())])).color(TEXT_FAINT)),
                                None => ui.label(RichText::new(if charging { t("charging") } else { t("on battery") }).color(TEXT_DIM)),
                            };
                        });
                    });
                    let (rect, _) = ui.allocate_exact_size(vec2(ui.available_width(), 8.0), Sense::hover());
                    ui.painter().rect_filled(rect, CornerRadius::same(4), SURFACE_HI);
                    ui.painter().rect_filled(Rect::from_min_size(rect.min, vec2(rect.width() * (level / 100.0).clamp(0.0, 1.0) as f32, rect.height())), CornerRadius::same(4), colour);
                    if let Some(text) = last_charged(device, snap) {
                        ui.add_space(4.0);
                        ui.label(widgets::dim(text));
                    }
                }
                None => {
                    ui.label(widgets::dim(t("Not reported yet.")));
                }
            });
        }
        if saving_here {
            widgets::group(ui, t("Power saving"), |g| {
                if caps["idle_time"] == true {
                    let mut minutes = edit.idle_minutes.unwrap_or(5.0) as f64;
                    // A device that says how far its timer goes counts in whole
                    // minutes and can stay on; the rest sleep within fifteen.
                    let longest = caps["idle_time_max"].as_f64().map(|seconds| seconds / 60.0);
                    // Not every headset can stay on: one says the shortest
                    // time it takes, another the only times it takes.
                    let shortest = caps["idle_time_min"].as_f64().map_or(0.0, |seconds| seconds / 60.0);
                    let choices: Vec<i64> = caps["idle_time_choices"].as_array().map(|list| list.iter().filter_map(|v| v.as_i64()).collect()).unwrap_or_default();
                    let (range, step, decimals, hint) = match longest {
                        Some(longest) if choices.contains(&0) => (shortest..=longest, 1.0, 0, t("Minutes without use before the headset switches off; Off keeps it on.")),
                        Some(longest) if shortest > 0.0 => (shortest..=longest, 1.0, 0, t("Minutes without use before the headset switches off.")),
                        Some(longest) => (0.0..=longest, 1.0, 0, t("Minutes without use before the headset switches off; 0 keeps it on.")),
                        None => (1.0..=15.0, 0.5, 1, t("Minutes without use before the device sleeps.")),
                    };
                    g.field(t("Turn off after"), hint, |ui| {
                        let mut seconds = None;
                        if choices.is_empty() {
                            if widgets::slider_field(ui, ("idle", &serial), &mut minutes, range, step, decimals, t("min"), 88.0) {
                                seconds = Some((minutes * 60.0).round() as i64);
                            }
                        } else {
                            let options: Vec<(i64, String)> = choices.iter().map(|&s| (s, if s == 0 { t("Off").to_string() } else { (s / 60).to_string() })).collect();
                            let mut chosen = (minutes * 60.0).round() as i64;
                            if widgets::segmented(ui, &options, &mut chosen) {
                                minutes = chosen as f64 / 60.0;
                                seconds = Some(chosen);
                            }
                        }
                        if let Some(seconds) = seconds {
                            edit.idle_minutes = Some(minutes as f32);
                            later.push((format!("idle:{serial}"), Command::Call { serial: serial.clone(), method: "set_idle_time".into(), args: vec![json!(seconds)], zone: None, then: Then::Power }));
                        }
                    });
                }
                if has_battery && detail.low_battery.is_some() {
                    let mut threshold = edit.low_battery.unwrap_or(10.0) as f64;
                    g.field(t("Low battery warning"), t("The device warns you when the battery falls below this."), |ui| {
                        if widgets::slider_field(ui, ("low", &serial), &mut threshold, 5.0..=100.0, 1.0, 0, "%", 88.0) {
                            edit.low_battery = Some(threshold as f32);
                            later.push((format!("low:{serial}"), Command::Call { serial: serial.clone(), method: "set_low_battery_threshold".into(), args: vec![json!(threshold.round())], zone: None, then: Then::Nothing }));
                        }
                    });
                }
            });
        }
    });
    if !later.is_empty() {
        edit.touch();
    }
    for (key, command) in later {
        app.debounce(key, command, 250);
    }
}

// -- profiles -------------------------------------------------------------------------------

/// The profile the daemon writes this device's changes into, if any.
fn active_profile(profiles: &[serde_json::Value]) -> Option<&str> {
    profiles.iter().find(|p| p["active"] == true).and_then(|p| p["name"].as_str())
}

/// Whether there is a profile called `name`, matched as the daemon matches names.
fn has_profile(profiles: &[serde_json::Value], name: &str) -> bool {
    profiles.iter().any(|p| p["name"].as_str().is_some_and(|n| n.eq_ignore_ascii_case(name.trim())))
}

/// The profile picker in the device's header. It shows the active profile and
/// switches to another; with none saved it says so, at the same size.
pub fn profile_switcher(app: &mut App, ui: &mut egui::Ui, device: &Device, snap: &Snapshot) {
    let profiles = snap.details.get(&device.serial).map(|d| d.profiles.clone()).unwrap_or_default();
    let names: Vec<String> = profiles.iter().filter_map(|p| p["name"].as_str().map(str::to_string)).collect();
    let active = active_profile(&profiles).map(str::to_string);
    let mut chosen: Option<String> = None;
    let width = ui.available_width();
    ui.add_enabled_ui(!names.is_empty(), |ui| {
        let label = active.as_deref().unwrap_or(if names.is_empty() { t("No profiles saved") } else { t("Apply a profile…") });
        let shown = RichText::new(label).color(if active.is_some() { TEXT } else { TEXT_DIM });
        widgets::select(ui, ("profile", &device.serial), shown, width, |ui| {
            for name in &names {
                let current = active.as_deref() == Some(name.as_str());
                // The active one too: applying it again undoes any drift.
                if widgets::option(ui, current, name).clicked() {
                    chosen = Some(name.clone());
                }
            }
        });
    });
    if let Some(name) = chosen {
        app.flush_device(&device.serial);
        app.send(Command::Profile { action: "load", serial: device.serial.clone(), name, quiet: false });
    }
}

fn profiles(app: &mut App, ui: &mut egui::Ui, device: &Device, snap: &Snapshot) {
    let serial = device.serial.clone();
    let profiles = snap.details.get(&serial).map(|d| d.profiles.clone()).unwrap_or_default();
    let form = &mut app.device_ui;
    if form.creating && has_profile(&profiles, &form.profile_name) {
        form.creating = false;
        form.profile_name.clear();
    }
    if form.copying && has_profile(&profiles, &form.duplicate_name) {
        form.copying = false;
        form.duplicating = None;
    }

    widgets::columns(ui, 0.4, TWO_COLUMNS, |ui, column| {
        if column == 0 {
            widgets::group(ui, t("New profile"), |g| {
                g.intro(t("A device's first profile keeps what it has now; later ones start from the default settings, with no button bindings and Snap Tap off. Changes to the active profile, bindings included, are kept as you make them. Up to ten per device."));
                g.custom(|ui| ui.horizontal(|ui| {
                    let name = app.device_ui.profile_name.trim().to_string();
                    let save_width = 136.0;
                    let field = widgets::text_field(ui, &mut app.device_ui.profile_name, t("Profile name, e.g. Night"), ui.available_width() - save_width - theme::SPACING);
                    app.device_ui.creating &= !field.changed();
                    let enter = field.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter));
                    // A name taken already would be refused, and look like the answer.
                    let free = !name.is_empty() && !has_profile(&profiles, &name);
                    let save = ui.add(Button::primary(t("Create")).icon(icon::ADD).width(save_width).enabled(free));
                    if (save.clicked() || enter) && free {
                        app.device_ui.creating = true;
                        app.flush_device(&serial);
                        app.send(Command::ProfileCreate { serial: serial.clone(), name, source: None });
                    }
                }));
            });
            widgets::group(ui, t("Switching by app"), |g| {
                let mut auto = app.settings.auto_switch;
                if g.switch(t("Switch profiles by app"), t("Link a profile to a game or app, and it is applied whenever that app is in front."), &mut auto) {
                    app.settings.auto_switch = auto;
                    app.save_settings();
                }
            });
            return;
        }
        let count = profiles.len().to_string();
        widgets::headed_group(
            ui,
            t("Profiles"),
            |ui| {
                widgets::chip(ui, &count);
            },
            |g| {
                if profiles.is_empty() {
                    g.custom(|ui| widgets::empty_state(ui, t("None yet."), t("Create one, then switch between them in one click."), |_| {}));
                }
                // A row each, between the group's hairlines: no box in a box.
                for profile in &profiles {
                    g.custom(|ui| profile_row(app, ui, &serial, profile, &profiles));
                }
            },
        );
    });
}

fn profile_row(app: &mut App, ui: &mut egui::Ui, serial: &str, profile: &serde_json::Value, profiles: &[serde_json::Value]) {
    let name = profile["name"].as_str().unwrap_or_default().to_string();
    let saved = profile["saved"].as_str().unwrap_or_default();
    let is_default = app.settings.default_profiles.get(serial) == Some(&name);
    let is_active = profile["active"] == true;
    ui.vertical(|ui| {
        ui.set_width(ui.available_width());
        ui.spacing_mut().item_spacing.y = 6.0;
        ui.horizontal(|ui| {
            ui.vertical(|ui| {
                ui.spacing_mut().item_spacing.y = 2.0;
                ui.horizontal(|ui| {
                    ui.label(RichText::new(&name).font(theme::bold(14.5)).color(TEXT));
                    if is_active {
                        widgets::badge(ui, t("Active"), theme::INFO);
                    }
                    if is_default {
                        widgets::badge(ui, t("Default"), ACCENT);
                    }
                });
                let when = saved.split('.').next().unwrap_or(saved).replace('T', " ");
                ui.label(widgets::faint(tf("saved {}", &[&when])));
            });
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                ui.spacing_mut().item_spacing.x = 6.0;
                if ui.add(IconButton::new(icon::DELETE, t("Delete")).danger().size(32.0)).clicked() {
                    app.send(Command::Profile { action: "delete", serial: serial.to_string(), name: name.clone(), quiet: false });
                    app.settings.app_rules.retain(|r| !(r.serial == serial && r.profile == name));
                    if is_default {
                        app.settings.default_profiles.remove(serial);
                    }
                    app.save_settings();
                }
                let star = if is_default { icon::STAR_FILLED } else { icon::STAR };
                let hint = if is_default { t("Not the default") } else { t("Make default: the profile to go back to when no linked app is in front") };
                if ui.add(IconButton::new(star, hint).on(is_default).size(32.0)).clicked() {
                    if is_default {
                        app.settings.default_profiles.remove(serial);
                    } else {
                        app.settings.default_profiles.insert(serial.to_string(), name.clone());
                    }
                    app.save_settings();
                }
                if ui.add(IconButton::new(icon::COPY, t("Duplicate")).size(32.0)).clicked() {
                    app.device_ui.duplicating = Some((serial.to_string(), name.clone()));
                    app.device_ui.duplicate_name.clear();
                    app.device_ui.copying = false;
                }
                if ui.add(Button::secondary(t("Apply")).icon(icon::CHECK).min_width(110.0)).clicked() {
                    app.flush_device(serial);
                    app.send(Command::Profile { action: "load", serial: serial.to_string(), name: name.clone(), quiet: false });
                }
            });
        });
        if app.device_ui.duplicating.as_ref().is_some_and(|(s, p)| s == serial && *p == name) {
            duplicate_row(app, ui, serial, &name, profiles);
        }
        // The apps that switch to it.
        ui.horizontal_wrapped(|ui| {
            ui.spacing_mut().item_spacing = vec2(6.0, 6.0);
            let linked: Vec<String> = app.settings.app_rules.iter().filter(|r| r.serial == serial && r.profile == name).map(|r| r.exe.clone()).collect();
            ui.label(widgets::faint(if linked.is_empty() { t("No app linked") } else { t("Linked apps:") }));
            for exe in &linked {
                Frame::new().fill(theme::WELL).stroke(Stroke::new(1.0_f32, BORDER)).corner_radius(CornerRadius::same(4)).inner_margin(Margin { left: 8, right: 2, top: 1, bottom: 1 }).show(ui, |ui| {
                    ui.horizontal(|ui| {
                        ui.spacing_mut().item_spacing.x = 4.0;
                        widgets::icon(ui, icon::APP, 11.0, TEXT_DIM);
                        ui.label(RichText::new(exe).size(12.5).color(TEXT));
                        if ui.add(IconButton::new(icon::CLOSE, t("Unlink")).size(20.0)).clicked() {
                            app.settings.app_rules.retain(|r| !(r.serial == serial && r.profile == name && &r.exe == exe));
                            app.save_settings();
                        }
                    });
                });
            }
            if ui.add(Button::ghost(t("Link an app")).icon(icon::LINK).small()).clicked() {
                app.device_ui.linking = Some(name.clone());
                app.device_ui.apps = openrazer_studio_core::process::windowed_apps();
                app.device_ui.app_name.clear();
            }
        });
    });
}

/// Naming the copy of `source`, inline under its row.
fn duplicate_row(app: &mut App, ui: &mut egui::Ui, serial: &str, source: &str, profiles: &[serde_json::Value]) {
    ui.horizontal(|ui| {
        let copy = app.device_ui.duplicate_name.trim().to_string();
        let buttons = 96.0 + 110.0 + theme::SPACING;
        let field = widgets::text_field(ui, &mut app.device_ui.duplicate_name, t("Name of the copy"), ui.available_width() - buttons - theme::SPACING);
        app.device_ui.copying &= !field.changed();
        let enter = field.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter));
        let free = !copy.is_empty() && !has_profile(profiles, &copy);
        let create = ui.add(Button::primary(t("Duplicate")).icon(icon::COPY).width(110.0).enabled(free));
        if (create.clicked() || enter) && free {
            app.device_ui.copying = true;
            app.flush_device(serial);
            app.send(Command::ProfileCreate { serial: serial.to_string(), name: copy, source: Some(source.to_string()) });
        }
        if ui.add(Button::secondary(t("Cancel")).width(96.0)).clicked() {
            app.device_ui.duplicating = None;
            app.device_ui.copying = false;
        }
    });
}

/// Choosing the app a profile follows -- one on screen now, a typed name, or
/// a file -- in a dialog over the page.
fn link_app_dialog(app: &mut App, ui: &mut egui::Ui) {
    let Some(profile) = app.device_ui.linking.clone() else { return };
    let Some(serial) = app.selected.clone() else { return };
    let mut chosen: Option<String> = None;
    let mut cancel = false;
    let frame = Frame::new().fill(theme::SURFACE).stroke(Stroke::new(1.0_f32, theme::BORDER_HI)).corner_radius(CornerRadius::same(theme::RADIUS)).shadow(theme::shadow()).inner_margin(Margin::same(20));
    let modal = egui::Modal::new(egui::Id::new("link-app")).frame(frame).show(ui.ctx(), |ui| {
        ui.set_width(500.0);
        ui.spacing_mut().item_spacing.y = 10.0;
        ui.label(RichText::new(tf("Link an app to “{}”", &[&profile])).font(theme::bold(17.0)).color(TEXT));
        widgets::help(ui, t("Whenever this app is in front, the profile is applied."));
        ui.label(RichText::new(t("Apps open now")).font(theme::bold(13.5)).color(TEXT));
        egui::ScrollArea::vertical().max_height(150.0).show(ui, |ui| {
            ui.horizontal_wrapped(|ui| {
                ui.spacing_mut().item_spacing = vec2(6.0, 6.0);
                let apps: Vec<String> = app.device_ui.apps.iter().filter(|exe| exe.as_str() != openrazer_studio_core::install::APP_EXE && exe.as_str() != "explorer.exe").cloned().collect();
                if apps.is_empty() {
                    ui.label(widgets::faint(t("None found")));
                }
                for exe in apps {
                    if ui.add(Button::secondary(&exe).icon(icon::APP).small()).clicked() {
                        chosen = Some(exe);
                    }
                }
            });
        });
        ui.label(RichText::new(t("Or by its file name")).font(theme::bold(13.5)).color(TEXT));
        ui.horizontal(|ui| {
            widgets::text_field(ui, &mut app.device_ui.app_name, "game.exe", ui.available_width() - 200.0);
            let name = app.device_ui.app_name.trim().to_lowercase();
            if ui.add(Button::secondary(t("Add")).width(84.0).enabled(!name.is_empty())).clicked() {
                chosen = Some(name);
            }
            if ui.add(Button::secondary(t("Browse")).icon(icon::FOLDER).width(100.0)).clicked() {
                if let Some(path) = rfd::FileDialog::new().add_filter(t("Programs"), &["exe"]).set_title(t("Which program switches to this profile?")).pick_file() {
                    chosen = path.file_name().map(|n| n.to_string_lossy().to_lowercase());
                }
            }
        });
        ui.add_space(4.0);
        widgets::divider(ui);
        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
            if ui.add(Button::secondary(t("Cancel")).min_width(96.0)).clicked() {
                cancel = true;
            }
        });
    });
    if modal.should_close() {
        cancel = true;
    }
    if let Some(exe) = chosen {
        // One profile per app and device: a new link replaces an old one.
        app.settings.app_rules.retain(|r| !(r.serial == serial && r.exe.eq_ignore_ascii_case(&exe)));
        app.settings.app_rules.push(AppRule { exe, serial: serial.clone(), profile });
        app.device_ui.linking = None;
        app.save_settings();
    } else if cancel {
        app.device_ui.linking = None;
    }
}

// -- about --------------------------------------------------------------------------------------

fn about(app: &mut App, ui: &mut egui::Ui, device: &Device, snap: &Snapshot) {
    let caps = snap.details.get(&device.serial).and_then(|d| d.caps.clone()).unwrap_or_default();
    widgets::columns(ui, 0.55, TWO_COLUMNS, |ui, column| {
        if column == 0 {
            widgets::group(ui, t("Details"), |g| {
                if device.images.len() > 1 {
                    // Nothing the device reports tells its colours apart.
                    let mut colour = app.settings.colours.get(&device.serial).cloned().unwrap_or_else(|| {
                        let default = device.image.as_ref();
                        device.images.iter().find(|(_, url)| Some(url) == default).map_or_else(|| device.images[0].0.clone(), |(c, _)| c.clone())
                    });
                    let mut chosen = None;
                    g.field(t("Colour"), t("Which picture to show: the device cannot tell."), |ui| {
                        widgets::select(ui, ("device-colour", &device.serial), colour.clone(), 200.0, |ui| {
                            for (name, _) in &device.images {
                                if widgets::option(ui, *name == colour, name).clicked() {
                                    chosen = Some(name.clone());
                                }
                            }
                        });
                    });
                    if let Some(name) = chosen {
                        colour = name;
                        app.settings.colours.insert(device.serial.clone(), colour);
                        app.save_settings();
                    }
                }
                // The name in full on a line of its own; the short facts together.
                g.value(t("Name"), &device.name);
                let mut facts: Vec<(&str, String)> = vec![
                    (t("Type"), kind_label(&device.kind).to_string()),
                    (t("USB id"), format!("1532:{:04X}", device.pid)),
                    (t("Serial"), device.serial.clone()),
                    (t("Firmware"), device.firmware.clone().unwrap_or_else(|| "—".into())),
                ];
                if let Some(dims) = caps["matrix_dimensions"].as_array().filter(|d| d.len() == 2) {
                    facts.push((t("LED matrix"), format!("{} × {}", dims[0], dims[1])));
                }
                if caps["transport"]["path"].as_str().is_some() {
                    facts.push((t("Connected through"), if caps["protocol"] == "razer-ble" { "Bluetooth LE" } else { "USB" }.to_string()));
                }
                if caps["transport"]["path"] == "libusb-win32" {
                    facts.push((t("Driver"), t("libusb-win32 filter").to_string()));
                }
                if let Some(address) = caps["bluetooth_address"].as_str() {
                    // As Windows shows it in Bluetooth settings: AA:BB:CC:DD:EE:FF.
                    let pairs: Vec<&str> = (0..address.len()).step_by(2).filter_map(|i| address.get(i..i + 2)).collect();
                    facts.push((t("Bluetooth address"), pairs.join(":")));
                }
                g.facts(&facts);
                if caps["transport"]["path"] == "libusb-win32" {
                    let busy = snap.busy;
                    g.field(t("Remove the driver"), t("Takes the filter off this mouse. It keeps working, with the settings it has until it is unplugged."), |ui| {
                        if ui.add_enabled(!busy, Button::secondary(t("Remove")).small()).clicked() {
                            app.send(Command::Driver { install: false });
                        }
                    });
                }
            });
            return;
        }
        widgets::group(ui, t("What it can do"), |g| {
            g.custom(|ui| {
                ui.horizontal_wrapped(|ui| {
                    ui.spacing_mut().item_spacing = vec2(6.0, 6.0);
                    let flags = [
                        ("dpi", t("DPI")),
                        ("dpi_stages", t("DPI stages")),
                        ("poll_rate", t("Polling rate")),
                        ("battery", t("Battery")),
                        ("idle_time", t("Sleep timer")),
                        ("game_mode", t("Game mode")),
                        ("keyswitch_optimization", t("Keyswitch optimization")),
                        ("dedicated_macro_keys", t("Macro keys")),
                        ("custom_frame", t("Per-key lighting")),
                        ("software_effects", t("Live effects")),
                        ("scroll_mode", t("Scroll modes")),
                    ];
                    for (key, name) in flags {
                        if caps[key] == true {
                            widgets::chip(ui, name);
                        }
                    }
                });
            });
        });
        // A device with no lighting has no heading for it either.
        if let Some(zones) = caps["zones"].as_object().filter(|z| !z.is_empty()) {
            widgets::group(ui, t("Lighting zones"), |g| {
                let facts: Vec<(&str, String)> = zones
                    .iter()
                    .map(|(zone, info)| (super::effects::part_label(zone, device), tf("{} effects", &[&info["effects"].as_array().map_or(0, Vec::len)])))
                    .collect();
                g.facts(&facts);
            });
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn profiles_are_found_as_the_daemon_finds_them() {
        let profiles = vec![json!({ "name": "Desktop", "active": false }), json!({ "name": "Gaming", "active": true })];
        assert_eq!(active_profile(&profiles), Some("Gaming"));
        // A daemon from before active profiles sends no flag at all.
        assert_eq!(active_profile(&[json!({ "name": "Desktop" })]), None);
        assert!(has_profile(&profiles, " gaming "));
        assert!(!has_profile(&profiles, "Night"));
    }
}
