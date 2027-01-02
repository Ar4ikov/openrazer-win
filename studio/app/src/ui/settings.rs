//! Settings: how Studio starts and behaves, the daemon, repair and removal.
//!
//! One section at a time, picked in a menu down the left as in the web apps
//! people know; each section is groups of rows from `widgets`, so it is drawn
//! as a list or as cards, whichever look is chosen in the strip at the top.

use super::app::{scroll, App, Page};
use super::battery;
use crate::overlay::Place;
use crate::worker::{Command, DaemonState, Snapshot};
use egui::{vec2, Align, Frame, Layout, Margin, RichText, Stroke};
use openrazer_studio_core::i18n::Lang;
use openrazer_studio_core::install::{self, COMMUNITY, REPOSITORY};
use openrazer_studio_core::theme::{self, icon, ACCENT, BORDER, SURFACE, TEXT_DIM, TEXT_FAINT};
use openrazer_studio_core::widgets::{self, Button, IconButton, Look, Standing};
use openrazer_studio_core::{t, tf};

pub const VERSION: &str = env!("CARGO_PKG_VERSION");

/// Where people vote for the look to keep.
pub const LOOK_VOTE: &str = "https://github.com/Ar4ikov/openrazer-win/discussions/62";

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Section {
    #[default]
    General,
    Startup,
    Notifications,
    Daemon,
    Maintenance,
    Experimental,
    About,
}

#[derive(Default)]
pub struct SettingsUi {
    pub section: Section,
}

impl SettingsUi {
    /// Open a section by the name the screenshot hook uses.
    pub fn open(&mut self, name: &str) {
        self.section = match name {
            "startup" => Section::Startup,
            "notifications" => Section::Notifications,
            "daemon" => Section::Daemon,
            "maintenance" => Section::Maintenance,
            "experimental" => Section::Experimental,
            "about" => Section::About,
            _ => Section::General,
        };
    }
}

fn sections() -> [(Section, &'static str, &'static str); 7] {
    [
        (Section::General, icon::SETTINGS, t("General")),
        (Section::Startup, icon::POWER, t("Startup and tray")),
        (Section::Notifications, icon::BELL, t("Notifications")),
        (Section::Daemon, icon::TOOLS, t("Daemon")),
        (Section::Maintenance, icon::WRENCH, t("Maintenance")),
        (Section::Experimental, icon::BULB, t("Experimental")),
        (Section::About, icon::INFO, t("About")),
    ]
}

fn uptime(seconds: f64) -> String {
    let s = seconds as u64;
    match s {
        0..=59 => tf("{} s", &[&s]),
        60..=3599 => tf("{} min", &[&(s / 60)]),
        _ => tf("{} h {} min", &[&(s / 3600), &(s % 3600 / 60)]),
    }
}

pub fn page(app: &mut App, ui: &mut egui::Ui, snap: &Snapshot) {
    widgets::page_header(ui, t("Settings"), t("How Studio starts and behaves, and the daemon behind it."), |_| {});
    look_strip(app, ui);
    ui.add_space(theme::GAP);
    let items = sections();
    if ui.available_width() >= 760.0 {
        ui.horizontal_top(|ui| {
            ui.allocate_ui_with_layout(vec2(200.0, ui.available_height()), Layout::top_down(Align::Min), |ui| {
                ui.set_width(200.0);
                widgets::side_nav(ui, &items, &mut app.settings_ui.section);
            });
            ui.add_space(28.0);
            ui.vertical(|ui| section(app, ui, snap));
        });
    } else {
        // Too narrow for a menu beside the page: the sections as tabs above it.
        let tabs: Vec<(Section, &str)> = items.iter().map(|(s, _, label)| (*s, *label)).collect();
        widgets::tabs(ui, &tabs, &mut app.settings_ui.section);
        ui.add_space(theme::GAP);
        section(app, ui, snap);
    }
}

/// The two looks, and where to say which is better.
fn look_strip(app: &mut App, ui: &mut egui::Ui) {
    Frame::new()
        .fill(SURFACE)
        .stroke(Stroke::new(1.0_f32, BORDER))
        .corner_radius(theme::RADIUS)
        .inner_margin(Margin::symmetric(14, 8))
        .show(ui, |ui| {
            let width = ui.available_width();
            // Right to left first, so that the words take what is left and are
            // cut short rather than pushing the switch out of the window.
            ui.allocate_ui_with_layout(vec2(width, 32.0), Layout::right_to_left(Align::Center), |ui| {
                ui.set_min_size(vec2(width, 32.0));
                ui.spacing_mut().item_spacing.x = 10.0;
                widgets::link_button(ui, t("Vote"), LOOK_VOTE);
                let mut look = app.settings.look;
                if widgets::segmented(ui, &[(Look::List, t("List").to_string()), (Look::Cards, t("Cards").to_string())], &mut look) {
                    app.settings.look = look;
                    app.save_settings();
                }
                ui.with_layout(Layout::left_to_right(Align::Center), |ui| {
                    ui.spacing_mut().item_spacing.x = 10.0;
                    widgets::icon(ui, icon::LAYERS, 15.0, ACCENT);
                    ui.add(egui::Label::new(RichText::new(t("Studio has two layouts for now. Try both, then vote for the one to keep.")).size(13.0).color(TEXT_DIM)).truncate());
                });
            });
        });
}

fn section(app: &mut App, ui: &mut egui::Ui, snap: &Snapshot) {
    let (title, subtitle): (String, &str) = match app.settings_ui.section {
        Section::General => (t("General").into(), t("Language, profiles and updates.")),
        Section::Startup => (t("Startup and tray").into(), t("How Studio starts, and what it does with its window closed.")),
        Section::Notifications => (t("Notifications").into(), t("When and how Studio tells you a battery is low.")),
        Section::Daemon => (t("Daemon").into(), t("The background service that owns the devices. Studio is only a window onto it, so your lighting carries on with Studio closed.")),
        Section::Maintenance => (t("Maintenance").into(), t("A report for an issue, repairing Studio and removing it.")),
        Section::Experimental => (t("Experimental").into(), t("Features still being tried out. They are off until you turn them on, and may change or go.")),
        Section::About => (format!("OpenRazer Studio {VERSION}"), t("Razer device control without Synapse: a user-space port of OpenRazer to Windows. No account, no cloud, nothing sent anywhere.")),
    };
    scroll(ui, "settings", |ui| {
        widgets::reading_column(ui, |ui| {
            ui.spacing_mut().item_spacing.y = 4.0;
            ui.label(RichText::new(title).font(theme::bold(20.0)));
            ui.add(egui::Label::new(RichText::new(subtitle).size(13.0).color(TEXT_DIM)).wrap());
            ui.add_space(theme::GAP - 4.0);
            ui.spacing_mut().item_spacing.y = theme::GAP;
            match app.settings_ui.section {
                Section::General => general(app, ui),
                Section::Startup => startup(app, ui, snap),
                Section::Notifications => notifications(app, ui),
                Section::Daemon => daemon(app, ui, snap),
                Section::Maintenance => maintenance(app, ui, snap),
                Section::Experimental => experimental(app, ui, snap),
                Section::About => about(app, ui),
            }
        });
    });
}

fn language_name(lang: Lang) -> &'static str {
    match lang {
        Lang::Zh => "简体中文",
        Lang::Ru => "Русский",
        Lang::En => "English",
        Lang::System => t("As Windows"),
    }
}

fn general(app: &mut App, ui: &mut egui::Ui) {
    widgets::group(ui, t("Interface"), |g| {
        let mut chosen = None;
        let current = app.settings.language;
        g.row(t("Language"), "", |ui| {
            widgets::select(ui, "language", language_name(current), 200.0, |ui| {
                for lang in [Lang::Zh, Lang::Ru, Lang::En, Lang::System] {
                    if widgets::option(ui, lang == current, language_name(lang)).clicked() {
                        chosen = Some(lang);
                    }
                }
            });
        });
        if let Some(language) = chosen {
            app.settings.language = language;
            openrazer_studio_core::i18n::set(language);
            // Chinese needs a font with CJK glyphs, and the language may have
            // just been switched to it.
            theme::install_fonts(g.ui.ctx());
            app.save_settings();
        }
    });
    widgets::group(ui, t("Profiles"), |g| {
        let mut auto = app.settings.auto_switch;
        if g.toggle(t("Switch profiles by app"), t("Profiles linked to an app are applied while it is in front. Links are made on each device's Profiles tab."), &mut auto) {
            app.settings.auto_switch = auto;
            app.save_settings();
        }
    });
    widgets::group(ui, t("Updates"), |g| {
        let mut updates = app.settings.check_updates;
        if g.toggle(t("Look for updates"), t("About once a day, asks GitHub whether a newer release is out. Nothing is sent, and nothing is downloaded until you say so."), &mut updates) {
            app.settings.check_updates = updates;
            app.save_settings();
        }
        g.value(t("Version"), VERSION);
        g.actions(|ui| {
            if ui.add(Button::secondary(t("Updates")).icon(icon::SYNC)).clicked() {
                app.page = Page::Updates;
            }
        });
    });
}

fn startup(app: &mut App, ui: &mut egui::Ui, snap: &Snapshot) {
    widgets::group(ui, t("At sign-in"), |g| {
        let mut autostart = app.autostart;
        let hint = match crate::daemon::autostart_taken() {
            Some(_) if !autostart => t("Something else starts at sign-in now (the classic control panel or the command line); turning this on takes over from it."),
            _ => t("Sits in the tray at sign-in and keeps your devices set up."),
        };
        if g.toggle(t("Start with Windows"), hint, &mut autostart) {
            match crate::daemon::set_autostart(autostart) {
                Ok(()) => app.autostart = autostart,
                Err(error) => app.toast(error, true),
            }
        }
    });
    widgets::group(ui, t("Window"), |g| {
        let mut tray = app.settings.close_to_tray;
        if g.toggle(t("Keep running in the tray when closed"), t("Closing the window hides it; quit from the tray icon. Needed for switching profiles by app."), &mut tray) {
            app.settings.close_to_tray = tray;
            app.save_settings();
        }
    });
    tray(app, ui, snap);
}

/// The devices in the tray: what each is called there, and whether it is there.
fn tray(app: &mut App, ui: &mut egui::Ui, snap: &Snapshot) {
    let entries = battery::entries(snap);
    if entries.is_empty() {
        return;
    }
    widgets::group(ui, t("Batteries in the tray"), |g| {
        g.intro(t("What hovering over the tray icon and its menu show. Give a device a shorter name there, or leave it out."));
        let mut icons = app.settings.tray_battery_icons;
        if g.toggle(t("Battery icons"), t("An icon of its own in the tray for each device shown here, with its charge as a number: red when low, green while charging, grey while it is away."), &mut icons) {
            app.settings.tray_battery_icons = icons;
            app.save_settings();
        }
        for entry in &entries {
            let listed = snap.devices.iter().any(|device| battery::key(snap, device) == entry.key);
            let level = entry.level.map_or("—".to_string(), |level| format!("{level:.0}%"));
            let state = match entry.seen {
                Some(at) if !entry.live => format!("{level}, {}", crate::batterylog::ago(at, crate::batterylog::now())),
                _ if entry.charging => format!("{level}, {}", t("charging")),
                _ => level,
            };
            let mut shown = !app.settings.tray_hidden.contains(&entry.key);
            let mut name = app.settings.tray_names.get(&entry.key).cloned().unwrap_or_default();
            let (mut changed, mut forget) = (false, false);
            g.row_wide(&entry.name, &state, 360.0, |ui| {
                // Right to left: the switch at the edge, like every other switch.
                changed |= widgets::toggle(ui, &mut shown).changed();
                // Only what isn't here: a device that is comes straight back.
                if !listed {
                    forget = ui.add(IconButton::new(icon::DELETE, t("Forget this device")).danger()).clicked();
                }
                changed |= widgets::text_field(ui, &mut name, &entry.name, 220.0).changed();
            });
            if changed {
                match shown {
                    true => app.settings.tray_hidden.remove(&entry.key),
                    false => app.settings.tray_hidden.insert(entry.key.clone()),
                };
                match name.trim().is_empty() {
                    true => app.settings.tray_names.remove(&entry.key),
                    false => app.settings.tray_names.insert(entry.key.clone(), name),
                };
                app.save_settings();
            }
            if forget {
                app.settings.tray_hidden.remove(&entry.key);
                app.settings.tray_names.remove(&entry.key);
                app.save_settings();
                app.send(Command::ForgetBattery(entry.key.clone()));
            }
        }
    });
}

fn notifications(app: &mut App, ui: &mut egui::Ui) {
    let on = widgets::group(ui, t("Low battery"), |g| {
        let mut on = app.settings.low_battery_warning;
        if g.toggle(t("Warn about a low battery"), t("Once each time a device runs down. Studio has to be running, the tray will do."), &mut on) {
            app.settings.low_battery_warning = on;
            app.save_settings();
        }
        if !on {
            return false;
        }
        let (mut warn_at, mut rearm_at) = (f64::from(app.settings.low_battery_warn_at), f64::from(app.settings.low_battery_rearm_at));
        let mut changed = false;
        g.row_wide(t("Warn at"), "", 360.0, |ui| {
            changed |= widgets::slider_field(ui, "low-warn-at", &mut warn_at, battery::WARN_AT, 1.0, 0, "%", 88.0);
        });
        g.row_wide(t("Warn again after"), t("The charge a device has to reach before it is warned about again."), 360.0, |ui| {
            changed |= widgets::slider_field(ui, "low-rearm-at", &mut rearm_at, battery::REARM_AT, 1.0, 0, "%", 88.0);
        });
        if changed {
            app.settings.low_battery_warn_at = warn_at.round() as u8;
            // Further up than the warning, or a level wavering there would keep warning.
            app.settings.low_battery_rearm_at = rearm_at.round().max(warn_at.round() + 5.0) as u8;
            app.save_settings();
        }
        true
    });
    if !on {
        return;
    }
    widgets::group(ui, t("How you are told"), |g| {
        let mut popup = app.settings.low_battery_popup;
        if g.toggle(t("Show it on screen"), t("A small window over everything else, at the bottom of the main display. A click closes it."), &mut popup) {
            app.settings.low_battery_popup = popup;
            app.save_settings();
        }
        if popup {
            let mut seconds = f64::from(app.settings.low_battery_popup_seconds);
            g.row_wide(t("Stays for"), "", 360.0, |ui| {
                if widgets::slider_field(ui, "low-seconds", &mut seconds, battery::SECONDS, 1.0, 0, t("s"), 88.0) {
                    app.settings.low_battery_popup_seconds = seconds.round() as u16;
                    app.save_settings();
                }
            });
        }
        let mut system = app.settings.low_battery_system_notification;
        if g.toggle(t("Windows notification"), t("Shown by Windows itself, and silenced by Do not disturb."), &mut system) {
            app.settings.low_battery_system_notification = system;
            app.save_settings();
        }
    });
}

fn daemon(app: &mut App, ui: &mut egui::Ui, snap: &Snapshot) {
    let (standing, state) = match &snap.daemon {
        DaemonState::Running(info) if info["state"] == "starting" => (Standing::Problem, t("Starting: finding devices")),
        DaemonState::Running(_) => (Standing::On, t("Running")),
        DaemonState::NotRunning(_) => (Standing::Problem, t("Not running")),
        DaemonState::Connecting => (Standing::Off, t("Connecting…")),
    };
    widgets::switched_group(ui, t("State"), standing, state, None, |g| match &snap.daemon {
        DaemonState::Running(info) => {
            let version = info["version"].as_str().unwrap_or("?");
            let handled = snap.keys["devices"].as_array().map_or(0, |d| d.iter().filter(|x| x["handled"] == true).count());
            g.facts(&[
                (t("Version"), version.to_string()),
                (t("Up for"), uptime(info["uptime"].as_f64().unwrap_or(0.0))),
                (t("Devices"), format!("{}", info["devices"])),
                (t("Macro keys"), if snap.keys["running"] == true { tf("on: {} keyboard(s) handled", &[&handled]) } else { t("off").into() }),
            ]);
            g.value(t("Device data"), &tf("from OpenRazer {}", &[&info["upstream"].as_str().unwrap_or("?")]));
            g.value(t("Process"), &format!("{}", info["pid"]));
            if version != "?" && version != VERSION {
                g.warning(&tf("The daemon is version {}; Studio is {}. If you just upgraded, restart the daemon.", &[&version, &VERSION]));
            }
            if let Some(pending) = info["pending"].as_array().filter(|p| !p.is_empty()) {
                let names: Vec<&str> = pending.iter().filter_map(|p| p.as_str()).collect();
                g.value(t("Waiting for"), &tf("{} (found, not answering yet; retrying)", &[&names.join(", ")]));
            }
            let busy = snap.busy;
            g.actions(|ui| {
                if ui.add(Button::secondary(t("Restart")).icon(icon::REFRESH)).clicked() {
                    app.send(Command::RestartDaemon);
                }
                if ui.add(Button::secondary(t("Stop")).icon(icon::POWER)).clicked() {
                    app.send(Command::StopDaemon);
                }
                if ui.add(Button::secondary(t("Look for devices")).icon(icon::DEVICES)).clicked() {
                    app.send(Command::Rescan);
                }
                if busy {
                    ui.add(egui::Spinner::new().size(14.0).color(TEXT_FAINT));
                }
            });
        }
        DaemonState::NotRunning(reason) => {
            g.warning(reason);
            g.actions(|ui| {
                if ui.add(Button::primary(t("Start the daemon")).icon(icon::PLAY)).clicked() {
                    app.send(Command::StartDaemon);
                }
            });
        }
        DaemonState::Connecting => g.intro(t("Connecting to the daemon…")),
    });
    widgets::group(ui, t("Files"), |g| {
        g.row(t("The daemon's log"), t("What it did and what went wrong. Attach it to an issue when something does not work."), |ui| {
            if ui.add(Button::secondary(t("Open")).icon(icon::TEXT)).clicked() {
                let _ = std::process::Command::new("notepad").arg(crate::daemon::log_path()).spawn();
            }
        });
        g.row(t("The data folder"), t("Profiles, macros and settings."), |ui| {
            if ui.add(Button::secondary(t("Open")).icon(icon::FOLDER)).clicked() {
                let dir = openrazer_studio_core::paths::data_dir();
                let _ = std::fs::create_dir_all(&dir);
                let _ = std::process::Command::new("explorer").arg(&dir).spawn();
            }
        });
    });
}

fn maintenance(app: &mut App, ui: &mut egui::Ui, snap: &Snapshot) {
    widgets::group(ui, t("Report a problem"), |g| {
        g.row(t("Report"), t("Versions, devices and the daemon's log, in a text file you can read before sending"), |ui| {
            if ui.add(Button::secondary(t("Save a report…")).icon(icon::SAVE)).clicked() {
                let report = crate::report::build(snap);
                if let Some(path) = rfd::FileDialog::new().set_file_name("openrazer-report.txt").add_filter("Text", &["txt"]).save_file() {
                    match std::fs::write(&path, report) {
                        Ok(()) => app.toast(tf("Saved {}", &[&path.display()]), false),
                        Err(error) => app.toast(error.to_string(), true),
                    }
                }
            }
        });
        g.actions(|ui| {
            widgets::link_button(ui, t("Report a problem"), &format!("{REPOSITORY}/issues/new/choose"));
        });
    });
    let installed = app.installed.clone();
    widgets::group(ui, t("Repair"), |g| match &installed {
        Some(installed) => {
            g.value(t("Installed"), &tf("version {} in {}", &[&installed.version, &installed.dir.display()]));
            g.intro(t("Repair puts back any missing or damaged file, the Start menu entry and starting with Windows, and sets aside settings files that no longer read. Your profiles and macros are kept."));
            g.footer(t("Also in Windows Settings › Apps"), |ui| {
                if ui.add(Button::secondary(t("Repair Studio")).icon(icon::WRENCH)).clicked() {
                    run_setup(app, installed, "--repair");
                }
            });
        }
        None => {
            g.intro(t("This copy of Studio is not installed, so there is nothing to repair or remove: delete the folder it is in when you are done with it."));
            g.actions(|ui| {
                widgets::link_button(ui, t("Get the installer"), install::RELEASES);
            });
        }
    });
    danger(app, ui, installed.as_ref());
}

/// What cannot be undone: resetting Studio's own settings, and removing it.
fn danger(app: &mut App, ui: &mut egui::Ui, installed: Option<&install::Installed>) {
    widgets::danger_group(ui, t("Danger zone"), |g| {
        g.row(t("Reset Studio's settings"), t("The library of macros, app links and window settings. Devices, profiles and key bindings are kept by the daemon and stay."), |ui| {
            let confirm = ui.ctx().data(|d| d.get_temp::<bool>(egui::Id::new("reset-confirm"))).unwrap_or(false);
            let text = if confirm { t("Click again to reset") } else { t("Reset…") };
            if ui.add(Button::danger(text).icon(icon::DELETE)).clicked() {
                if confirm {
                    app.settings = Default::default();
                    app.save_settings();
                    openrazer_studio_core::i18n::set(app.settings.language);
                    theme::install_fonts(ui.ctx());
                    app.toast(t("Studio's settings were reset"), false);
                }
                ui.ctx().data_mut(|d| d.insert_temp(egui::Id::new("reset-confirm"), !confirm));
            }
        });
        if let Some(installed) = installed {
            g.row(t("Uninstall Studio"), t("Removes Studio and the daemon. It is also in Windows Settings › Apps, and works there even when Studio itself will not start."), |ui| {
                if ui.add(Button::danger(t("Uninstall…")).icon(icon::DELETE)).clicked() {
                    run_setup(app, installed, "--uninstall");
                }
            });
        }
    });
}

/// Start the installed setup to repair or remove Studio, which closes this window.
fn run_setup(app: &mut App, installed: &install::Installed, action: &str) {
    match std::process::Command::new(installed.setup()).arg(action).spawn() {
        Ok(_) => {}
        Err(error) => app.toast(tf("Could not start {}: {}", &[&installed.setup().display(), &error]), true),
    }
}

fn experimental(app: &mut App, ui: &mut egui::Ui, snap: &Snapshot) {
    let (mut on, mut place) = (app.settings.osd, app.settings.osd_place);
    let (standing, state) = if on { (Standing::On, t("On")) } else { (Standing::Off, t("Off")) };
    let (flipped, ()) = widgets::switched_group(ui, t("DPI and profile on screen"), standing, state, Some(&mut on), |g| {
        g.intro(t("When a mouse's DPI button changes the DPI, a small hint over other windows shows the new value for a moment, and the onboard profile when that changes too. While a sensitivity clutch is held, its hint stays."));
        g.row(t("Where on the screen"), t("On the display with the window in front."), |ui| {
            widgets::select(ui, "osd-place", place.label(), 180.0, |ui| {
                for choice in Place::ALL {
                    if widgets::option(ui, choice == place, choice.label()).clicked() {
                        place = choice;
                    }
                }
            });
        });
        g.note(t("The mouse has to report the change by itself, and not every model does. A profile switch that keeps the DPI shows up to two seconds late. A game in exclusive fullscreen covers the hint; borderless does not."));
        g.warning(t("Known to work with the Basilisk V3 and the Basilisk V3 X HyperSpeed. Tell us in issue #60 how it does with your mouse."));
        g.actions(|ui| {
            widgets::link_button(ui, t("Issue #60"), &format!("{REPOSITORY}/issues/60"));
        });
    });
    if flipped || place != app.settings.osd_place {
        (app.settings.osd, app.settings.osd_place) = (on, place);
        app.save_settings();
        if on {
            super::osd::example(ui.ctx(), &app.settings, snap);
        }
    }
}

fn about(app: &mut App, ui: &mut egui::Ui) {
    widgets::group(ui, t("Links"), |g| {
        g.row(t("Source code"), "github.com/Ar4ikov/openrazer-win", |ui| {
            widgets::link_button(ui, "GitHub", REPOSITORY);
        });
        g.row(t("Community"), t("Questions, ideas, and your setups."), |ui| {
            widgets::link_button(ui, t("Discussions"), COMMUNITY);
        });
        g.row(t("Upstream"), t("The Linux driver this is a port of."), |ui| {
            widgets::link_button(ui, "OpenRazer", "https://openrazer.github.io/");
        });
        g.note(t("GPL-2.0-or-later. Not affiliated with Razer Inc. Product pictures are Razer's, shown from Razer's own site."));
        g.actions(|ui| {
            if ui.add(Button::secondary(t("Updates")).icon(icon::SYNC)).clicked() {
                app.page = Page::Updates;
            }
        });
    });
}
