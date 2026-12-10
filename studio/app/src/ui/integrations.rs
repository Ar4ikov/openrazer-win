//! Integrations: what besides Studio can light the devices.
//!
//! A catalogue first, as the integration pages of web apps are: a tile (or a
//! row, in the list look) for each integration with how it stands, then the
//! ideas not built yet. Each integration opens a page of its own: its switch
//! in the header, its settings in the main column, how it works and its limits
//! beside them. Nothing here pretends to work: an idea is listed as an idea,
//! with a way to vote for it.

use super::app::{scroll, App};
use crate::chroma;
use crate::worker::{Command, Snapshot};
use egui::{CornerRadius, Frame, Margin, RichText, Stroke};
use openrazer_studio_core::install::REPOSITORY;
use openrazer_studio_core::theme::{self, icon, BORDER, TEXT, TEXT_DIM};
use openrazer_studio_core::widgets::{Button, Group, Standing, Tile};
use openrazer_studio_core::{t, tf, widgets};
use serde_json::Value;
use std::path::Path;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Which {
    Games,
    OpenRgb,
    Accent,
    Music,
    Developers,
}

const ALL: [Which; 5] = [Which::Games, Which::OpenRgb, Which::Accent, Which::Music, Which::Developers];

#[derive(Default)]
pub struct IntegrationsUi {
    /// The integration whose page is open; the catalogue when none.
    pub shown: Option<Which>,
    pub search: String,
}

impl IntegrationsUi {
    /// Open an integration's page by the name the screenshot hook uses.
    pub fn open(&mut self, name: &str) {
        self.shown = match name {
            "chroma" | "games" => Some(Which::Games),
            "openrgb" => Some(Which::OpenRgb),
            "accent" => Some(Which::Accent),
            "music" => Some(Which::Music),
            "api" | "developers" => Some(Which::Developers),
            _ => None,
        };
    }
}

/// Where an idea is suggested or voted for: the Ideas category of Discussions.
fn ideas_link(title: &str) -> String {
    format!("{REPOSITORY}/discussions/new?category=ideas&title=Integration:%20{}", title.replace(' ', "%20"))
}

/// Integrations that are only ideas so far: (name, what it would do).
fn ideas() -> [(&'static str, &'static str); 8] {
    [
        ("Discord", t("Calls, mentions and a muted microphone shown on the keyboard.")),
        (t("Screen ambience"), t("Devices glowing in the colours at the edges of the screen.")),
        ("OBS Studio", t("A key that lights up while recording or streaming.")),
        (t("Notifications"), t("A flash for a low battery, a message, or a finished download.")),
        ("Philips Hue", t("Room lights matching the desk.")),
        ("Nanoleaf", t("Panels on the wall in step with the keyboard.")),
        ("WLED", t("LED strips behind the monitor or desk.")),
        ("Home Assistant", t("Devices and effects as switches and lights in a smart home.")),
    ]
}

/// Whether the running daemon has the integration `name` and, if so, whether
/// it is on. None from a daemon older than the integration.
fn known(status: &Value, name: &str) -> Option<bool> {
    status[name].is_object().then(|| status[name]["enabled"] == true)
}

/// What the catalogue and the header say of an integration.
struct Face {
    glyph: &'static str,
    title: &'static str,
    text: &'static str,
    standing: Standing,
    state: String,
    /// Whether it is on, for those the daemon switches; None for the others,
    /// and for a daemon too old to have it.
    on: Option<bool>,
}

impl Face {
    fn tile(&self) -> Tile<'_> {
        Tile { glyph: self.glyph, title: self.title, text: self.text, standing: self.standing, state: &self.state }
    }
}

/// How a switched integration stands, by what the daemon says of it.
fn switched(have: Option<bool>, problem: Option<String>, running: String) -> (Standing, String) {
    match (have, problem) {
        (None, _) => (Standing::Problem, t("Needs a newer daemon").to_string()),
        (Some(false), _) => (Standing::Off, t("Off").to_string()),
        (Some(true), Some(problem)) => (Standing::Problem, problem),
        (Some(true), None) => (Standing::On, running),
    }
}

fn face(which: Which, status: &Value) -> Face {
    match which {
        Which::Games => {
            let chroma = &status["chroma"];
            let have = known(status, "chroma");
            let blocked = have == Some(true) && chroma["listening"] != true && chroma["error"].is_string();
            let running = chroma["showing"].as_str().map_or_else(|| t("Ready").to_string(), |game| tf("Showing {}", &[&game]));
            let (standing, state) = switched(have, blocked.then(|| t("Port taken").to_string()), running);
            Face { glyph: icon::GAME, title: t("Games with Razer Chroma"), text: t("Games made for Razer Chroma light your devices as they would with Synapse."), standing, state, on: have }
        }
        Which::OpenRgb => {
            let openrgb = &status["openrgb"];
            let have = known(status, "openrgb");
            let port = openrgb["port"].as_u64().unwrap_or(6742);
            let busy = have == Some(true) && openrgb["listening"] != true && openrgb["error"].is_string();
            let clients: Vec<&str> = openrgb["clients"].as_array().map(|c| c.iter().filter_map(Value::as_str).collect()).unwrap_or_default();
            let running = if clients.is_empty() { tf("Port {} · nothing connected", &[&port]) } else { tf("Port {} · {}", &[&port, &clients.join(", ")]) };
            let (standing, state) = switched(have, busy.then(|| tf("Port {} in use", &[&port])), running);
            Face { glyph: icon::PALETTE, title: "OpenRGB", text: t("OpenRGB and programs built on its SDK see and light every device here."), standing, state, on: have }
        }
        Which::Accent => {
            let have = known(status, "accent");
            let (standing, state) = switched(have, None, t("On").to_string());
            Face { glyph: icon::SCREEN, title: t("Windows accent colour"), text: t("Every device in the colour Windows is set to, following it when it changes."), standing, state, on: have }
        }
        Which::Music => Face { glyph: icon::MUSIC, title: t("Music and sound"), text: t("Keys that pulse with whatever is playing."), standing: Standing::Plain, state: t("Built in").to_string(), on: None },
        Which::Developers => {
            let running = openrazer_studio_core::rpc::Endpoint::read().is_some();
            let (standing, state) = if running { (Standing::On, t("Running")) } else { (Standing::Off, t("Not running")) };
            Face { glyph: icon::CODE, title: t("For your own scripts"), text: t("The daemon's local API, for Python and the command line."), standing, state: state.to_string(), on: None }
        }
    }
}

pub fn page(app: &mut App, ui: &mut egui::Ui, snap: &Snapshot) {
    match app.integrations_ui.shown {
        Some(which) => detail(app, ui, snap, which),
        None => catalogue(app, ui, snap),
    }
}

fn catalogue(app: &mut App, ui: &mut egui::Ui, snap: &Snapshot) {
    widgets::page_header(ui, t("Integrations"), t("What else can light your devices: games, OpenRGB, Windows and your own scripts."), |ui| {
        widgets::link_button(ui, t("Suggest an integration"), &ideas_link(""));
    });
    let width = ui.available_width().min(1080.0);
    ui.allocate_ui_with_layout(egui::vec2(width, 0.0), egui::Layout::left_to_right(egui::Align::Center), |ui| {
        widgets::text_field(ui, &mut app.integrations_ui.search, t("Search integrations"), 320.0);
    });
    ui.add_space(theme::GAP);
    let query = app.integrations_ui.search.trim().to_lowercase();
    let matches = |title: &str, text: &str| query.is_empty() || title.to_lowercase().contains(&query) || text.to_lowercase().contains(&query);
    let faces: Vec<(Which, Face)> = ALL.iter().map(|&w| (w, face(w, &snap.integrations))).filter(|(_, f)| matches(f.title, f.text)).collect();
    let ideas: Vec<(&str, &str)> = ideas().into_iter().filter(|(name, text)| matches(name, text)).collect();
    scroll(ui, "integrations", |ui| {
        ui.allocate_ui_with_layout(egui::vec2(width, 0.0), egui::Layout::top_down(egui::Align::Min), |ui| {
            ui.set_width(width);
            ui.spacing_mut().item_spacing.y = theme::GAP;
            if faces.is_empty() && ideas.is_empty() {
                widgets::empty_state(ui, t("Nothing matches"), t("Try another word, or suggest the integration you are looking for."), |ui| {
                    widgets::link_button(ui, t("Suggest an integration"), &ideas_link(&app.integrations_ui.search));
                });
                return;
            }
            if !faces.is_empty() {
                widgets::caption(ui, t("Works now"));
                let tiles: Vec<Tile> = faces.iter().map(|(_, f)| f.tile()).collect();
                if let Some(index) = widgets::tiles(ui, &tiles) {
                    app.integrations_ui.shown = Some(faces[index].0);
                }
            }
            if !ideas.is_empty() {
                ui.add_space(8.0);
                widgets::group(ui, t("Ideas"), |g| {
                    g.intro(t("Not built yet. Vote for what should come first, or suggest something else: each goes to the project's Discussions."));
                    for (name, text) in &ideas {
                        g.row(name, text, |ui| {
                            widgets::link_button(ui, t("I want this"), &ideas_link(name));
                        });
                    }
                });
            }
        });
    });
}

fn detail(app: &mut App, ui: &mut egui::Ui, snap: &Snapshot, which: Which) {
    let face = face(which, &snap.integrations);
    let width = ui.available_width().min(1080.0);
    let mut on = face.on.unwrap_or(false);
    let (back, flipped) = ui
        .allocate_ui_with_layout(egui::vec2(width, 0.0), egui::Layout::top_down(egui::Align::Min), |ui| {
            ui.set_width(width);
            widgets::detail_header(ui, t("Integrations"), &face.tile(), face.on.map(|_| &mut on))
        })
        .inner;
    if back {
        app.integrations_ui.shown = None;
        return;
    }
    if flipped {
        let name = match which {
            Which::Games => "chroma",
            Which::OpenRgb => "openrgb",
            _ => "accent",
        };
        app.send(Command::Integration { name: name.into(), enabled: on, port: None });
    }
    ui.add_space(theme::GAP);
    let status = snap.integrations.clone();
    scroll(ui, "integration", |ui| {
        ui.allocate_ui_with_layout(egui::vec2(width, 0.0), egui::Layout::top_down(egui::Align::Min), |ui| {
            ui.set_width(width);
            widgets::columns(ui, 0.62, 820.0, |ui, column| {
                ui.spacing_mut().item_spacing.y = theme::GAP;
                match (which, column) {
                    (Which::Games, 0) => games(app, ui, &status),
                    (Which::Games, _) => games_side(ui),
                    (Which::OpenRgb, 0) => openrgb(app, ui, &status),
                    (Which::OpenRgb, _) => openrgb_side(ui),
                    (Which::Accent, 0) => accent(ui, &status),
                    (Which::Accent, _) => accent_side(ui),
                    (Which::Music, 0) => music(ui),
                    (Which::Music, _) => {}
                    (Which::Developers, 0) => developers(ui),
                    (Which::Developers, _) => developers_side(ui),
                }
            });
        });
    });
}

/// A daemon without the integration: what to do about it, instead of settings.
fn too_old(ui: &mut egui::Ui) {
    widgets::group(ui, t("Not available"), |g| {
        g.warning(t("The daemon running now is older than this integration. Restart it from Settings › Daemon; if it is still missing, update Studio."));
    });
}

fn games(app: &mut App, ui: &mut egui::Ui, status: &Value) {
    let Some(on) = known(status, "chroma") else { return too_old(ui) };
    let chroma = &status["chroma"];
    if on && chroma["listening"] != true && chroma["error"].is_string() {
        widgets::group(ui, t("Port taken"), |g| {
            g.warning(t("Razer Synapse holds the port games look for. Close it, then switch this off and on again."));
        });
    }
    widgets::group(ui, t("Games"), |g| game_list(app, g));
}

fn game_list(app: &mut App, g: &mut Group) {
    let available = chroma::available();
    g.intro(t("Most games look for Razer's SDK beside their program, and find it only once it is put there."));
    if !available {
        g.warning(t("This build of Studio has no Chroma DLL to give games; the one installed from a release has."));
    }
    let mut removed = None;
    for (index, game) in app.settings.chroma_games.iter().enumerate() {
        let path = Path::new(game);
        let name = path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_else(|| game.clone());
        let given = chroma::given(path);
        g.row(&name, game, |ui| {
            if ui.add(Button::ghost(t("Remove")).icon(icon::DELETE)).clicked() {
                removed = Some(index);
            }
        });
        if !given {
            g.warning(t("Updated or moved: add it again"));
        }
    }
    if app.settings.chroma_games.is_empty() {
        g.custom(|ui| {
            ui.label(RichText::new(t("No games added yet.")).size(13.0).color(TEXT_DIM));
        });
    }
    g.actions(|ui| {
        if ui.add(Button::primary(t("Add a game…")).icon(icon::ADD).enabled(available)).clicked() {
            if let Some(path) = rfd::FileDialog::new().add_filter(t("Programs"), &["exe"]).set_title(t("Which game should light your devices?")).pick_file() {
                match chroma::give(&path) {
                    Ok(()) => {
                        let path = path.display().to_string();
                        if !app.settings.chroma_games.contains(&path) {
                            app.settings.chroma_games.push(path);
                            app.save_settings();
                        }
                        app.toast(t("The game can light your devices from its next start"), false);
                    }
                    Err(error) => app.toast(tf("Could not add it: {}", &[&error]), true),
                }
            }
        }
    });
    if let Some(index) = removed {
        let game = app.settings.chroma_games.remove(index);
        app.save_settings();
        match chroma::take_back(Path::new(&game)) {
            Ok(()) => app.toast(t("Removed from beside the game"), false),
            Err(error) => app.toast(tf("Could not remove it: {}", &[&error]), true),
        }
    }
}

fn games_side(ui: &mut egui::Ui) {
    widgets::group(ui, t("How it works"), |g| {
        g.intro(t("Games made for Razer Chroma light your devices as they would with Synapse: health, ammunition, the keys a game uses."));
        g.note(t("While a game shows something, it has the devices; when it closes, your own lighting comes back."));
    });
    widgets::group(ui, t("Limits"), |g| {
        g.note(t("Leave out games with anti-cheat, such as online shooters: it may take a file it does not know for a cheat. Games built on Razer's newer SDK check that the file is Razer's own, and light nothing here."));
    });
}

/// OpenRGB's SDK server, answered by the daemon: OpenRGB sees the devices here.
fn openrgb(app: &mut App, ui: &mut egui::Ui, status: &Value) {
    let Some(enabled) = known(status, "openrgb") else { return too_old(ui) };
    let openrgb = &status["openrgb"];
    let port = openrgb["port"].as_u64().unwrap_or(6742);
    let busy = enabled && openrgb["listening"] != true && openrgb["error"].is_string();
    widgets::group(ui, t("Connection"), |g| {
        if busy {
            g.warning(&tf("Port {} is in use, most likely by OpenRGB's own SDK server. Stop that server, or choose another port below.", &[&port]));
        }
        g.row(t("Port"), t("In OpenRGB, add 127.0.0.1 and this port under SDK Client. 6742 is OpenRGB's own."), |ui| {
            let mut value = port as f64;
            if widgets::number_field(ui, "openrgb-port", &mut value, 1.0..=65535.0, 0, "", 90.0) {
                app.send(Command::Integration { name: "openrgb".into(), enabled, port: Some(value as u16) });
            }
        });
        let clients: Vec<&str> = openrgb["clients"].as_array().map(|c| c.iter().filter_map(Value::as_str).collect()).unwrap_or_default();
        g.value(t("Connected"), &if clients.is_empty() { t("nothing").to_string() } else { clients.join(", ") });
    });
    widgets::group(ui, t("In OpenRGB"), |g| {
        g.note(t("In OpenRGB's settings, under Supported Devices, untick its Razer entries, so that no device is driven by two programs at once."));
    });
}

fn openrgb_side(ui: &mut egui::Ui) {
    widgets::group(ui, t("How it works"), |g| {
        g.intro(t("OpenRGB, and programs built on its SDK, see every device here and light it: key by key in Direct mode, or with one of the device's own effects."));
        g.note(t("While a program draws in Direct mode, it has the device; when it disconnects, your own lighting comes back. An effect it chooses, such as Static or Wave, is kept."));
        g.actions(|ui| {
            widgets::link_button(ui, "openrgb.org", "https://openrgb.org/");
        });
    });
}

fn accent(ui: &mut egui::Ui, status: &Value) {
    if known(status, "accent").is_none() {
        return too_old(ui);
    }
    widgets::group(ui, t("Colour"), |g| {
        g.row(t("The colour now"), "", |ui| {
            let colour = crate::accent::colour();
            // Right to left: the code at the edge, the colour beside it.
            ui.label(widgets::dim(super::effects::hex(colour)));
            widgets::swatch(ui, colour, 26.0, false);
        });
        g.note(t("One device or one ear can follow it on its own too: choose Windows accent colour as its effect, under Lighting."));
    });
}

fn accent_side(ui: &mut egui::Ui) {
    widgets::group(ui, t("How it works"), |g| {
        g.intro(t("Every device in the colour Windows is set to, following it when it changes."));
    });
}

/// The Music effect: no switch here, it is chosen like any other effect.
fn music(ui: &mut egui::Ui) {
    widgets::group(ui, t("How to use it"), |g| {
        g.intro(t("Keys that pulse with whatever is playing."));
        g.note(t("Choose it as the effect, under Lighting."));
    });
}

/// The daemon's API, which is there whenever the daemon is.
fn developers(ui: &mut egui::Ui) {
    let endpoint = openrazer_studio_core::rpc::Endpoint::read().map(|e| format!("{}:{}", e.host, e.port));
    let code = |ui: &mut egui::Ui, text: &str| {
        Frame::new().fill(theme::WELL).stroke(Stroke::new(1.0_f32, BORDER)).corner_radius(CornerRadius::same(4)).inner_margin(Margin::symmetric(8, 4)).show(ui, |ui| {
            ui.add(egui::Label::new(RichText::new(text).monospace().size(12.5).color(TEXT)).truncate());
        });
    };
    widgets::group(ui, t("Use it from"), |g| {
        g.row_wide(t("Python"), "", 560.0, |ui| code(ui, "from openrazer_win.client import DeviceManager"));
        g.row_wide(t("Command line"), "", 560.0, |ui| code(ui, "openrazer-win effect static ff0000"));
        g.note(t("Both come with pip install openrazer-win; Studio's installer brings the command line too."));
    });
    widgets::group(ui, t("Endpoint"), |g| {
        let address = endpoint.unwrap_or_else(|| t("the daemon is not running").to_string());
        g.row_wide(t("Address"), "", 560.0, |ui| code(ui, &address));
        g.note(&tf("The address and the token are in {}", &[&openrazer_studio_core::rpc::Endpoint::path().display()]));
        g.actions(|ui| {
            widgets::link_button(ui, t("Documentation"), "https://ar4ikov.github.io/openrazer-win/");
            widgets::link_button(ui, t("Examples"), &format!("{REPOSITORY}/tree/main/examples"));
        });
    });
}

fn developers_side(ui: &mut egui::Ui) {
    widgets::group(ui, t("How it works"), |g| {
        g.intro(t("Everything Studio does goes through the daemon's local API, which any program on this PC can use: JSON-RPC over a loopback port, with a token only your account can read."));
    });
}
