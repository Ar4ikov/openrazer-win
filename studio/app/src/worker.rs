//! Everything that talks to the daemon, off the UI thread.
//!
//! The window must never wait on the daemon: a Bluetooth call can take
//! seconds. So the UI sends commands down a channel, one worker thread runs
//! them against the daemon in order, and what comes back lands in a shared
//! snapshot the UI reads every frame.

use openrazer_studio_core::rpc::{Client, RpcError};
use openrazer_studio_core::{t, tf};
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

/// How often the device list and daemon state are refreshed.
const POLL: Duration = Duration::from_millis(2000);
/// Battery levels change slowly, and reading them wakes wireless devices.
const BATTERY_POLL: Duration = Duration::from_secs(30);
/// How often to look for Razer Synapse and for devices the port cannot drive.
const SLOW_POLL: Duration = Duration::from_secs(10);

/// What Razer's own software runs as, by version.  Any of them fights the
/// daemon over the same devices.
const SYNAPSE: [&str; 9] = [
    "razer synapse 3.exe",
    "razer synapse service.exe",
    "razer synapse service process.exe",
    "razerappengine.exe",
    "razer central.exe",
    "rzsynapse.exe",
    "razer chroma sdk server.exe",
    "razer chroma sdk service.exe",
    "gamemanagerservice3.exe",
];

#[derive(Clone, Debug, Default)]
pub enum DaemonState {
    #[default]
    Connecting,
    NotRunning(String),
    Running(Value),
}

#[derive(Clone, Debug, Default)]
pub struct Device {
    pub serial: String,
    pub name: String,
    pub kind: String,
    pub pid: u16,
    pub image: Option<String>,
    /// A picture per colour it is sold in, when it cannot say which it is.
    pub images: Vec<(String, String)>,
    pub firmware: Option<String>,
}

#[derive(Clone, Debug, Default)]
pub struct Detail {
    pub caps: Option<Value>,
    pub battery: Option<f64>,
    /// When `battery` is the last real reading rather than what the device
    /// says now (it says 0% while switched off), when it was taken (issue #30).
    pub battery_seen: Option<u64>,
    pub charging: Option<bool>,
    pub dpi: Option<(i64, i64)>,
    pub dpi_stages: Option<(i64, Vec<(i64, i64)>)>,
    pub poll_rate: Option<i64>,
    /// The scroll wheel's mode, and its acceleration and Smart Reel switches.
    pub scroll_mode: Option<i64>,
    pub scroll_acceleration: Option<bool>,
    pub smart_reel: Option<bool>,
    /// How strong acceleration and Smart Reel are and the modes the mode
    /// button goes through, on a mouse that takes them (issue #41).
    pub scroll_wheel: Option<Value>,
    /// The sensor's rotation and lift-off distances, on a mouse that has them.
    pub sensor: Option<Value>,
    /// The wireless receiver's three indicator LED modes (0 off, 1 battery,
    /// 2 link quality, 3 polling rate, 4 DPI stage), when it has them.
    pub dongle_leds: Option<Value>,
    /// The receiver's radio link, 1 red to 4 green.
    pub link_quality: Option<i64>,
    pub idle_time: Option<i64>,
    pub low_battery: Option<f64>,
    pub game_mode: Option<bool>,
    /// "typing" or "gaming", on a keyboard that has the choice.
    pub keyswitch: Option<String>,
    pub brightness: HashMap<String, f64>,
    pub profiles: Vec<Value>,
    pub macros: Option<Value>,
    /// A headset's own sound settings.
    pub audio: Option<Value>,
    /// Onboard button memory, for mice that have it:
    /// `{ profiles, profile, buttons: [{id, name}], bindings: { normal: [..], hypershift: [..] }, macros }`,
    /// the bindings in the same order as the buttons, the macros by id as bindings spell it.
    pub onboard: Option<Value>,
    /// Why `onboard` could not be read, and the profile asked for. Never both:
    /// bindings read earlier may no longer be what the mouse holds.
    pub onboard_error: Option<(String, Option<i64>)>,
}

#[derive(Clone, Debug)]
pub struct Toast {
    pub text: String,
    pub error: bool,
    pub at: Instant,
}

#[derive(Clone, Debug, Default)]
pub struct Snapshot {
    pub daemon: DaemonState,
    pub devices: Vec<Device>,
    pub details: HashMap<String, Detail>,
    /// The daemon's saved lighting state, keyed by serial.
    pub persistence: Value,
    pub keys: Value,
    /// Host-drawn effects running, serial -> effect name.
    pub software: HashMap<String, String>,
    /// ... and what each was given.
    pub software_options: HashMap<String, Value>,
    pub toast: Option<Toast>,
    /// Bumped whenever the saved state changes, so the UI can reload from it.
    pub generation: u64,
    pub busy: bool,
    /// Why the daemon could not be started, until it is.
    pub start_error: Option<crate::daemon::StartError>,
    /// A Python that could run the daemon once openrazer-win is in it.
    pub python: Option<std::path::PathBuf>,
    /// Installing Python or the package: what is happening, and how far.
    pub setup: Option<(String, Option<f32>)>,
    /// Razer Synapse processes running now.
    pub synapse: Vec<(u32, String)>,
    /// Razer devices plugged in that the port has no data for.
    pub unsupported: Vec<(u16, String)>,
    /// Razer devices plugged in that the port knows, but Windows gives no
    /// way to set up (issue #29).
    pub unreachable: Vec<(u16, String)>,
    /// The daemon's integrations: the accent colour, Chroma games.
    pub integrations: Value,
    /// Every battery's last reading and last charge, connected or not.
    pub batteries: crate::batterylog::BatteryLog,
    /// Snap Tap, as the daemon has it.
    pub snaptap: Value,
    /// Why the daemon refused the last change to the programs Snap Tap stays
    /// out of. The panel shows it under the box, where the name was typed.
    pub snaptap_deny_error: Option<String>,
}

pub enum Command {
    Refresh,
    Rescan,
    LoadDevice(String),
    ReadAudio(String),
    Call { serial: String, method: String, args: Vec<Value>, zone: Option<String>, then: Then },
    Software { serial: String, effect: String, options: Value },
    /// `quiet` for the automatic switch, which should not pop a toast every
    /// time a game comes to the front.
    Profile { action: &'static str, serial: String, name: String, quiet: bool },
    /// A new profile, from the defaults or as a copy of `source`, switched to.
    ProfileCreate { serial: String, name: String, source: Option<String> },
    MacroSet { serial: String, key: String, action: Value },
    MacroDelete { serial: String, key: String },
    MacroRecordStart { serial: String, key: String },
    MacroRecordStop { serial: String },
    MacroPlay { serial: String, key: String },
    /// Read one onboard profile's bindings; `None` for the active one.
    ButtonsLoad { serial: String, profile: Option<i64> },
    ButtonsBackup { serial: String, profile: i64, path: std::path::PathBuf },
    ButtonsRestore { serial: String, path: std::path::PathBuf },
    StartDaemon,
    StopDaemon,
    RestartDaemon,
    /// Fetch and open the Python installer, then install openrazer-win.
    InstallPython,
    /// Install openrazer-win into the Python already here.
    InstallPackage,
    /// End Razer Synapse's processes that this user may end.
    CloseSynapse,
    /// Put libusb-win32's filter driver on the DeathAdder 3.5G, or take it off
    /// (issue #29). Asks for administrator rights.
    Driver { install: bool },
    /// Switch one of the daemon's integrations on or off; OpenRGB's also to another port.
    Integration { name: String, enabled: bool, port: Option<u16> },
    /// Forget the battery of a device that is not connected.
    ForgetBattery(String),
    /// Change Snap Tap: whichever of `snaptap.set`'s parameters are given.
    SnapTap(Value),
}

/// What to re-read after a call succeeds.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Then {
    Nothing,
    Lighting,
    Performance,
    Power,
    Keyboard,
    Audio,
    /// The onboard profile on screen.
    Buttons,
}

pub type Shared = Arc<Mutex<Snapshot>>;

pub fn spawn(shared: Shared, repaint: impl Fn() + Send + 'static) -> Sender<Command> {
    let (tx, rx) = std::sync::mpsc::channel();
    // Studio is how most people start the daemon. Queued before the thread
    // exists, so it runs ahead of the first poll.
    let _ = tx.send(Command::StartDaemon);
    std::thread::Builder::new()
        .name("daemon".into())
        .spawn(move || {
            Worker { shared, client: None, battery_at: HashMap::new(), batteries: crate::batterylog::BatteryLog::load(), slow_at: None, repaint: Box::new(repaint) }.run(rx)
        })
        .expect("the worker thread starts");
    tx
}

struct Worker {
    shared: Shared,
    client: Option<Client>,
    battery_at: HashMap<String, Instant>,
    /// The last real battery reading of each device.
    batteries: crate::batterylog::BatteryLog,
    slow_at: Option<Instant>,
    repaint: Box<dyn Fn() + Send>,
}

impl Worker {
    fn run(mut self, rx: Receiver<Command>) {
        self.shared.lock().unwrap().batteries = self.batteries.clone();
        let mut last_poll = Instant::now() - POLL;
        loop {
            let wait = POLL.saturating_sub(last_poll.elapsed());
            match rx.recv_timeout(wait) {
                Ok(command) => {
                    self.set_busy(true);
                    self.handle(command);
                    self.set_busy(false);
                }
                Err(RecvTimeoutError::Timeout) => {}
                Err(RecvTimeoutError::Disconnected) => return,
            }
            if last_poll.elapsed() >= POLL {
                self.poll();
                last_poll = Instant::now();
            }
            (self.repaint)();
        }
    }

    fn set_busy(&self, busy: bool) {
        self.shared.lock().unwrap().busy = busy;
        (self.repaint)();
    }

    fn toast(&self, text: impl Into<String>, error: bool) {
        self.shared.lock().unwrap().toast = Some(Toast { text: text.into(), error, at: Instant::now() });
    }

    /// A connected client, connecting first if need be.
    fn client(&mut self) -> Result<&mut Client, RpcError> {
        if self.client.is_none() {
            self.client = Some(Client::connect()?);
        }
        Ok(self.client.as_mut().unwrap())
    }

    /// Run `f` against the daemon, dropping the connection if it broke.
    fn with<T>(&mut self, f: impl FnOnce(&mut Client) -> Result<T, RpcError>) -> Result<T, RpcError> {
        let result = match self.client() {
            Ok(client) => f(client),
            Err(error) => Err(error),
        };
        if let Err(RpcError::Unavailable(_)) = &result {
            self.client = None;
        }
        result
    }

    fn poll(&mut self) {
        if self.slow_at.is_none_or(|at| at.elapsed() >= SLOW_POLL) {
            self.slow_at = Some(Instant::now());
            self.slow_poll();
        }
        let version = self.with(|c| c.call("daemon.version", json!({})));
        let info = match version {
            Ok(info) => info,
            Err(error) => {
                let mut shared = self.shared.lock().unwrap();
                shared.daemon = DaemonState::NotRunning(error.to_string());
                shared.devices.clear();
                return;
            }
        };
        let devices = self.with(|c| c.call("devices.list", json!({}))).unwrap_or(Value::Null);
        let keys = self.with(|c| c.call("keys.status", json!({}))).unwrap_or(Value::Null);
        let effects = self.with(|c| c.call("effect.status", json!({}))).unwrap_or(Value::Null);
        let integrations = self.with(|c| c.call("integration.status", json!({}))).unwrap_or(Value::Null);
        let snaptap = self.with(|c| c.call("snaptap.status", json!({}))).unwrap_or(Value::Null);
        let devices: Vec<Device> = devices.as_array().map(|rows| rows.iter().map(parse_device).collect()).unwrap_or_default();
        let software = effects
            .get("active")
            .and_then(Value::as_object)
            .map(|active| active.iter().filter_map(|(serial, effect)| Some((serial.clone(), effect.as_str()?.to_string()))).collect())
            .unwrap_or_default();
        let software_options = effects
            .get("options")
            .and_then(Value::as_object)
            .map(|options| options.iter().map(|(serial, o)| (serial.clone(), o.clone())).collect())
            .unwrap_or_default();

        let new: Vec<String> = {
            let mut shared = self.shared.lock().unwrap();
            let first = !matches!(shared.daemon, DaemonState::Running(_));
            shared.daemon = DaemonState::Running(info);
            shared.keys = keys;
            shared.software = software;
            shared.software_options = software_options;
            shared.integrations = integrations;
            shared.snaptap = snaptap;
            let new = devices.iter().filter(|d| first || !shared.details.contains_key(&d.serial)).map(|d| d.serial.clone()).collect();
            shared.devices = devices;
            new
        };
        if !new.is_empty() {
            self.load_persistence();
        }
        for serial in new {
            self.load_device(&serial);
        }
        self.poll_batteries();
        self.poll_onboard_profiles();
    }

    fn slow_poll(&mut self) {
        let synapse: Vec<(u32, String)> = openrazer_studio_core::process::list(false)
            .into_iter()
            .filter(|p| SYNAPSE.contains(&p.name.to_lowercase().as_str()))
            .map(|p| (p.pid, p.name))
            .collect();
        let rows = self.with(|c| c.call("devices.unsupported", json!({}))).ok().and_then(|v| v.as_array().cloned()).unwrap_or_default();
        let row = |r: &Value| (r["pid"].as_u64().unwrap_or(0) as u16, r["product"].as_str().unwrap_or("").to_string());
        let (unreachable, unsupported): (Vec<&Value>, Vec<&Value>) = rows.iter().partition(|r| r["reason"] == "windows");
        let mut shared = self.shared.lock().unwrap();
        shared.synapse = synapse;
        shared.unsupported = unsupported.into_iter().map(row).collect();
        shared.unreachable = unreachable.into_iter().map(row).collect();
    }

    fn poll_batteries(&mut self) {
        let due: Vec<String> = {
            let shared = self.shared.lock().unwrap();
            shared
                .devices
                .iter()
                .filter(|d| shared.details.get(&d.serial).and_then(|x| x.caps.as_ref()).is_some_and(|caps| caps["battery"] == true))
                .map(|d| d.serial.clone())
                .filter(|serial| self.battery_at.get(serial).is_none_or(|at| at.elapsed() >= BATTERY_POLL))
                .collect()
        };
        for serial in due {
            self.battery_at.insert(serial.clone(), Instant::now());
            self.read_power(&serial, false);
        }
    }

    fn load_persistence(&mut self) {
        if let Ok(state) = self.with(|c| c.call("daemon.persistence", json!({}))) {
            let mut shared = self.shared.lock().unwrap();
            shared.persistence = state;
            shared.generation += 1;
        }
    }

    fn load_device(&mut self, serial: &str) {
        let caps = match self.with(|c| c.call("device.capabilities", json!({ "serial": serial }))) {
            Ok(caps) => caps,
            Err(_) => return,
        };
        self.update(serial, |d| d.caps = Some(caps.clone()));
        self.read_lighting(serial, &caps);
        self.read_performance(serial, &caps);
        self.read_power(serial, true);
        self.read_keyboard(serial, &caps);
        self.read_profiles(serial);
        self.read_macros(serial, &caps);
        self.read_audio(serial);
        self.read_buttons(serial, &caps, None);
        self.battery_at.insert(serial.to_string(), Instant::now());
    }

    /// Every binding of one onboard profile, both layers, and the mouse's
    /// macros; `None` picks the active profile.
    fn read_buttons(&mut self, serial: &str, caps: &Value, profile: Option<i64>) {
        if caps["onboard_buttons"] != true {
            return;
        }
        // The page says it is reading again, instead of showing the last error.
        self.update(serial, |d| d.onboard_error = None);
        let read = |worker: &mut Self| -> Result<Value, RpcError> {
            let profiles = worker.with(|c| c.device(serial, "get_onboard_profiles", vec![], None))?;
            let profile = profile_to_read(&profiles, profile);
            let buttons = worker.with(|c| c.device(serial, "get_buttons", vec![], None))?;
            let mut bindings = Map::new();
            for layer in ["normal", "hypershift"] {
                let mut row = vec![];
                for button in buttons.as_array().into_iter().flatten() {
                    let args = vec![json!(profile), button["id"].clone(), json!(layer)];
                    row.push(worker.with(|c| c.device(serial, "get_button_binding", args, None))?);
                }
                bindings.insert(layer.into(), Value::Array(row));
            }
            // What each macro does, keyed as bindings spell its id ("1615").
            let macros: Map<String, Value> = worker
                .with(|c| c.device(serial, "get_onboard_macros", vec![], None))
                .ok()
                .and_then(|list| list.as_array().cloned())
                .unwrap_or_default()
                .into_iter()
                .filter_map(|m| Some((format!("{:04x}", m["id"].as_i64()?), m)))
                .collect();
            Ok(json!({ "profiles": profiles, "profile": profile, "buttons": buttons, "bindings": bindings, "macros": macros }))
        };
        match read(self) {
            Ok(onboard) => self.update(serial, |d| d.onboard = Some(onboard)),
            // Said on the page and not as a toast: there is room for one, and it may
            // be telling what became of the rebind that led to this read.
            Err(error) => self.update(serial, |d| {
                d.onboard = None;
                d.onboard_error = Some((tf("Could not read the buttons: {}", &[&error]), profile));
            }),
        }
    }

    fn onboard_profile(&self, serial: &str) -> Option<i64> {
        let shared = self.shared.lock().unwrap();
        shared.details.get(serial)?.onboard.as_ref()?["profile"].as_i64()
    }

    /// The profile button on the mouse switches profiles without telling anyone,
    /// so ask which one is active (a single short read) and follow it.
    fn poll_onboard_profiles(&mut self) {
        let loaded: Vec<(String, Value, Value)> = {
            let shared = self.shared.lock().unwrap();
            shared
                .details
                .iter()
                .filter_map(|(serial, d)| Some((serial.clone(), d.onboard.clone()?, d.caps.clone()?)))
                .collect()
        };
        for (serial, onboard, caps) in loaded {
            // A failed read is left for the next tick: no toast every two seconds.
            let now = self.with(|c| c.device(&serial, "get_active_onboard_profile", vec![], None)).ok();
            if profile_switched(&onboard, now.as_ref().and_then(Value::as_i64)) {
                if let Some(profile) = now.as_ref().and_then(Value::as_i64) {
                    // Shown only while on-screen hints are on (issue #60).
                    crate::ui::osd::profile_changed(&serial, profile, None);
                }
                self.read_buttons(&serial, &caps, None);
            }
        }
    }

    fn update(&self, serial: &str, f: impl FnOnce(&mut Detail)) {
        let mut shared = self.shared.lock().unwrap();
        f(shared.details.entry(serial.to_string()).or_default());
    }

    fn caps(&self, serial: &str) -> Option<Value> {
        self.shared.lock().unwrap().details.get(serial).and_then(|d| d.caps.clone())
    }

    fn read_lighting(&mut self, serial: &str, caps: &Value) {
        let zones: Vec<String> = caps["zones"]
            .as_object()
            .map(|zones| zones.iter().filter(|(_, z)| z["brightness"] == true).map(|(name, _)| name.clone()).collect())
            .unwrap_or_default();
        for zone in zones {
            if let Ok(level) = self.with(|c| c.device(serial, "get_brightness", vec![], Some(&zone))) {
                if let Some(level) = level.as_f64() {
                    self.update(serial, |d| {
                        d.brightness.insert(zone.clone(), level);
                    });
                }
            }
        }
    }

    fn read_performance(&mut self, serial: &str, caps: &Value) {
        if caps["dpi"] == true {
            if let Ok(dpi) = self.with(|c| c.device(serial, "get_dpi", vec![], None)) {
                let pair = (dpi[0].as_i64().unwrap_or(0), dpi[1].as_i64().unwrap_or(0));
                self.update(serial, |d| d.dpi = Some(pair));
            }
        }
        if caps["dpi_stages"] == true {
            if let Ok(stages) = self.with(|c| c.device(serial, "get_dpi_stages", vec![], None)) {
                let active = stages[0].as_i64().unwrap_or(1);
                let list = stages[1]
                    .as_array()
                    .map(|rows| rows.iter().map(|s| (s[0].as_i64().unwrap_or(0), s[1].as_i64().unwrap_or(0))).collect())
                    .unwrap_or_default();
                self.update(serial, |d| d.dpi_stages = Some((active, list)));
            }
        }
        if caps["poll_rate"] == true {
            if let Ok(rate) = self.with(|c| c.device(serial, "get_poll_rate", vec![], None)) {
                self.update(serial, |d| d.poll_rate = rate.as_i64());
            }
        }
        if caps["scroll_mode"] == true {
            if let Ok(mode) = self.with(|c| c.device(serial, "get_scroll_mode", vec![], None)) {
                self.update(serial, |d| d.scroll_mode = mode.as_i64());
            }
        }
        if caps["scroll_acceleration"] == true {
            if let Ok(on) = self.with(|c| c.device(serial, "get_scroll_acceleration", vec![], None)) {
                self.update(serial, |d| d.scroll_acceleration = on.as_bool());
            }
        }
        if caps["scroll_smart_reel"] == true {
            if let Ok(on) = self.with(|c| c.device(serial, "get_scroll_smart_reel", vec![], None)) {
                self.update(serial, |d| d.smart_reel = on.as_bool());
            }
        }
        if caps["scroll_wheel"].is_object() {
            if let Ok(wheel) = self.with(|c| c.device(serial, "get_scroll_wheel", vec![], None)) {
                self.update(serial, |d| d.scroll_wheel = Some(wheel));
            }
        }
        if caps["sensor"].is_object() {
            if let Ok(sensor) = self.with(|c| c.device(serial, "get_sensor", vec![], None)) {
                self.update(serial, |d| d.sensor = Some(sensor));
            }
        }
        if caps["dongle_leds"].is_object() {
            if let Ok(leds) = self.with(|c| c.device(serial, "get_hyperpolling_wireless_dongle_multi_indicator_led_modes", vec![], None)) {
                self.update(serial, |d| d.dongle_leds = Some(leds));
            }
        }
        if caps["link_quality"].is_array() {
            if let Ok(quality) = self.with(|c| c.device(serial, "get_dongle_link_quality", vec![], None)) {
                self.update(serial, |d| d.link_quality = quality.as_i64());
            }
        }
    }

    fn read_power(&mut self, serial: &str, settings: bool) {
        let Some(caps) = self.caps(serial) else { return };
        if caps["battery"] == true {
            let level = self.with(|c| c.device(serial, "get_battery_level", vec![], None)).ok().and_then(|v| v.as_f64());
            let charging = self.with(|c| c.device(serial, "is_charging", vec![], None)).ok().and_then(|v| v.as_bool());
            let device = self.shared.lock().unwrap().devices.iter().find(|d| d.serial == serial).cloned();
            if let Some(device) = device {
                let (shown, seen, moved) = self.batteries.take(serial, &device.name, device.pid, level, charging == Some(true), crate::batterylog::now());
                if moved {
                    self.batteries.save();
                }
                self.shared.lock().unwrap().batteries = self.batteries.clone();
                self.update(serial, |d| {
                    d.battery = shown;
                    d.battery_seen = seen;
                    d.charging = charging.or(d.charging);
                });
            }
            if settings {
                if let Ok(threshold) = self.with(|c| c.device(serial, "get_low_battery_threshold", vec![], None)) {
                    self.update(serial, |d| d.low_battery = threshold.as_f64());
                }
            }
        }
        if settings && caps["idle_time"] == true {
            if let Ok(idle) = self.with(|c| c.device(serial, "get_idle_time", vec![], None)) {
                self.update(serial, |d| d.idle_time = idle.as_i64());
            }
        }
    }

    fn read_audio(&mut self, serial: &str) {
        if self.caps(serial).is_some_and(|caps| caps["audio"].is_object()) {
            // An error is shown, not the last answer: a receiver that had
            // stopped answering looked like a headset switched off (issue #57).
            let audio = match self.with(|c| c.device(serial, "get_audio", vec![], None)) {
                Ok(audio) => audio,
                Err(error) => json!({ "connected": false, "error": error.to_string() }),
            };
            self.update(serial, |d| d.audio = Some(audio));
        }
    }

    fn read_keyboard(&mut self, serial: &str, caps: &Value) {
        if caps["game_mode"] == true {
            if let Ok(on) = self.with(|c| c.device(serial, "get_game_mode", vec![], None)) {
                self.update(serial, |d| d.game_mode = on.as_bool());
            }
        }
        if caps["keyswitch_optimization"] == true {
            if let Ok(mode) = self.with(|c| c.device(serial, "get_keyswitch_optimization", vec![], None)) {
                self.update(serial, |d| d.keyswitch = mode.as_str().map(str::to_string));
            }
        }
    }

    /// Read back what switching profiles changed on the device.
    fn after_switch(&mut self, serial: &str) {
        if let Some(caps) = self.caps(serial) {
            // A profile switches more than the lighting: the keyswitch mode,
            // DPI and polling rate, Snap Tap and the bindings.
            self.read_lighting(serial, &caps);
            self.read_performance(serial, &caps);
            self.read_keyboard(serial, &caps);
        }
        if let Ok(status) = self.with(|c| c.call("snaptap.status", json!({}))) {
            self.shared.lock().unwrap().snaptap = status;
        }
        // And what its keys and buttons are bound to (issue #44).
        self.reload_macros(serial);
        // The effect the daemon draws now is the new profile's: the per-key
        // page takes its layers from it, and with the last profile's still
        // here it showed those, and saved them into this one (issue #19).
        self.read_software();
        // Last: the new generation is what has the page take up the values
        // just read, so they have to be there first.
        self.load_persistence();
    }

    /// Which effect the daemon draws on each device, and with what.
    fn read_software(&mut self) {
        if let Ok(status) = self.with(|c| c.call("effect.status", json!({}))) {
            let mut shared = self.shared.lock().unwrap();
            shared.software = status["active"]
                .as_object()
                .map(|a| a.iter().filter_map(|(s, e)| Some((s.clone(), e.as_str()?.to_string()))).collect())
                .unwrap_or_default();
            shared.software_options = status["options"].as_object().map(|o| o.iter().map(|(s, v)| (s.clone(), v.clone())).collect()).unwrap_or_default();
        }
    }

    fn read_profiles(&mut self, serial: &str) {
        if let Ok(list) = self.with(|c| c.call("profile.list", json!({ "serial": serial }))) {
            let rows = list.as_array().cloned().unwrap_or_default();
            self.update(serial, |d| d.profiles = rows);
        }
    }

    fn read_macros(&mut self, serial: &str, caps: &Value) {
        // A mouse for its side buttons, which the daemon reassigns on the PC.
        if caps["type"] != "keyboard" && caps["type"] != "keypad" && caps["type"] != "mouse" && caps["dedicated_macro_keys"] != true {
            return;
        }
        if let Ok(info) = self.with(|c| c.call("macro.list", json!({ "serial": serial }))) {
            self.update(serial, |d| d.macros = Some(info));
        }
    }

    fn report<T>(&self, result: &Result<T, RpcError>, success: Option<String>) {
        match result {
            Ok(_) => {
                if let Some(text) = success {
                    self.toast(text, false);
                }
            }
            Err(error) => self.toast(error.to_string(), true),
        }
    }

    fn handle(&mut self, command: Command) {
        match command {
            Command::Refresh => self.poll(),
            Command::Rescan => {
                let result = self.with(|c| c.call("daemon.rescan", json!({})));
                self.report(&result, Some(t("Looked for devices again").into()));
                self.slow_at = None;
                self.poll();
            }
            Command::LoadDevice(serial) => {
                self.load_persistence();
                self.load_device(&serial);
            }
            Command::ReadAudio(serial) => self.read_audio(&serial),
            Command::Call { serial, method, args, zone, then } => {
                let result = self.with(|c| c.device(&serial, &method, args, zone.as_deref()));
                self.report(&result, None);
                // A refused rebind may still have changed the button (a put-back
                // that failed), so the Buttons page is re-read either way.
                if result.is_ok() || then == Then::Buttons {
                    let caps = self.caps(&serial);
                    match (then, caps) {
                        (Then::Buttons, Some(caps)) => {
                            let profile = self.onboard_profile(&serial);
                            self.read_buttons(&serial, &caps, profile);
                        }
                        (Then::Lighting, Some(caps)) => {
                            self.load_persistence();
                            self.read_lighting(&serial, &caps);
                        }
                        (Then::Performance, Some(caps)) => self.read_performance(&serial, &caps),
                        (Then::Power, _) => self.read_power(&serial, true),
                        (Then::Keyboard, Some(caps)) => self.read_keyboard(&serial, &caps),
                        (Then::Audio, _) => self.read_audio(&serial),
                        _ => {}
                    }
                }
            }
            Command::Software { serial, effect, options } => {
                let result = self.with(|c| c.call("effect.set", json!({ "serial": serial, "effect": effect, "options": options })));
                self.report(&result, None);
                self.read_software();
                self.load_persistence();
            }
            Command::Integration { name, enabled, port } => {
                let mut params = json!({ "name": name, "enabled": enabled });
                if let Some(port) = port {
                    params["port"] = json!(port);
                }
                let result = self.with(|c| c.call("integration.set", params));
                self.report(&result, None);
                if let Ok(status) = result {
                    self.shared.lock().unwrap().integrations = status;
                }
                // The accent colour, just put on every device.
                self.load_persistence();
            }
            Command::ForgetBattery(key) => {
                self.batteries.forget(&key);
                self.batteries.save();
                self.shared.lock().unwrap().batteries = self.batteries.clone();
            }
            Command::SnapTap(params) => {
                let deny = params.get("deny").is_some();
                let result = self.with(|c| c.call("snaptap.set", params));
                // A refused program name is shown under its box, anything else as a toast.
                let error = if deny { result.as_ref().err().map(ToString::to_string) } else { self.report(&result, None); None };
                let mut shared = self.shared.lock().unwrap();
                if deny {
                    shared.snaptap_deny_error = error;
                }
                if let Ok(status) = result {
                    shared.snaptap = status;
                }
            }
            Command::Profile { action, serial, name, quiet } => {
                let method = format!("profile.{action}");
                let result = self.with(|c| c.call(&method, json!({ "serial": serial, "name": name })));
                let text = match action {
                    "load" => tf("Profile “{}” applied", &[&name]),
                    _ => tf("Profile “{}” deleted", &[&name]),
                };
                if quiet {
                    if let Err(error) = &result {
                        self.toast(error.to_string(), true);
                    }
                } else {
                    self.report(&result, Some(text));
                }
                self.read_profiles(&serial);
                if action == "load" {
                    self.after_switch(&serial);
                }
            }
            Command::ProfileCreate { serial, name, source } => {
                let result = self.with(|c| c.call("profile.create", json!({ "serial": serial, "name": name, "source": source })));
                self.report(&result, Some(tf("Profile “{}” created", &[&name])));
                self.read_profiles(&serial);
                // Even after an error: the profile may have been made and
                // switched to half way, and the page should show what is there.
                self.after_switch(&serial);
            }
            Command::MacroSet { serial, key, action } => {
                let result = self.with(|c| c.call("macro.set", json!({ "serial": serial, "key": key, "action": action })));
                self.report(&result, Some(tf("{} saved", &[&key])));
                self.reload_macros(&serial);
            }
            Command::MacroDelete { serial, key } => {
                let result = self.with(|c| c.call("macro.delete", json!({ "serial": serial, "key": key })));
                self.report(&result, Some(tf("{} is back to its default", &[&key])));
                self.reload_macros(&serial);
            }
            Command::MacroRecordStart { serial, key } => {
                let result = self.with(|c| c.call("macro.record_start", json!({ "serial": serial, "key": key })));
                self.report(&result, Some(tf("Recording {}: type the macro, then press Stop", &[&key])));
                self.reload_macros(&serial);
            }
            Command::MacroRecordStop { serial } => {
                let result = self.with(|c| c.call("macro.record_stop", json!({})));
                match &result {
                    Ok(Value::Null) => self.toast(t("Nothing was recorded; the key is back to its default"), false),
                    Ok(saved) => {
                        let count = saved["events"].as_array().map_or(0, Vec::len);
                        self.toast(tf("Recorded {} key events", &[&count]), false)
                    }
                    Err(error) => self.toast(error.to_string(), true),
                }
                self.reload_macros(&serial);
            }
            Command::MacroPlay { serial, key } => {
                let result = self.with(|c| c.call("macro.play", json!({ "serial": serial, "key": key })));
                self.report(&result, None);
            }
            Command::ButtonsLoad { serial, profile } => {
                if let Some(caps) = self.caps(&serial) {
                    self.read_buttons(&serial, &caps, profile);
                }
            }
            Command::ButtonsBackup { serial, profile, path } => {
                match self.with(|c| c.device(&serial, "backup_button_bindings", vec![json!(profile)], None)) {
                    Ok(doc) => {
                        let text = serde_json::to_string_pretty(&doc).unwrap_or_default();
                        match std::fs::write(&path, text) {
                            Ok(()) => self.toast(tf("Profile {} backed up to {}", &[&profile, &path.display()]), false),
                            Err(error) => self.toast(tf("Could not save the backup: {}", &[&error]), true),
                        }
                    }
                    Err(error) => self.toast(error.to_string(), true),
                }
            }
            Command::ButtonsRestore { serial, path } => {
                let doc = std::fs::read_to_string(&path)
                    .map_err(|e| e.to_string())
                    .and_then(|text| serde_json::from_str::<Value>(&text).map_err(|e| e.to_string()));
                match doc {
                    Err(error) => self.toast(tf("Could not read {}: {}", &[&path.display(), &error]), true),
                    Ok(doc) => {
                        let result = self.with(|c| c.device(&serial, "restore_button_bindings", vec![doc.clone()], None));
                        match &result {
                            Ok(count) => self.toast(tf("{} bindings restored", &[&count.as_i64().unwrap_or(0)]), false),
                            Err(error) => self.toast(error.to_string(), true),
                        }
                        if let Some(caps) = self.caps(&serial) {
                            self.read_buttons(&serial, &caps, doc["profile"].as_i64());
                        }
                    }
                }
            }
            Command::StartDaemon => self.start_daemon(false),
            Command::StopDaemon => {
                let result = crate::daemon::stop();
                self.client = None;
                match result {
                    Ok(()) => self.toast(t("Daemon stopped"), false),
                    Err(error) => self.toast(error, true),
                }
                self.poll();
            }
            Command::RestartDaemon => self.start_daemon(true),
            Command::InstallPython => {
                let result = self.install_python().and_then(|python| self.install_package(&python));
                self.finish_setup(result);
            }
            Command::InstallPackage => {
                let result = match crate::pysetup::find_python() {
                    Some(python) => self.install_package(&python),
                    None => Err(t("No Python 3.9 or newer was found.").to_string()),
                };
                self.finish_setup(result);
            }
            Command::Driver { install } => {
                self.shared.lock().unwrap().busy = true;
                let action = if install { "install" } else { "remove" };
                let outcome = crate::daemon::run_cli(&["driver", action, "--json"]);
                self.shared.lock().unwrap().busy = false;
                match outcome {
                    Ok((true, _, _)) => self.toast(if install { t("The driver is installed. The mouse can be set up now.") } else { t("The driver is off the mouse") }, false),
                    Ok((false, out, err)) => {
                        let said = serde_json::from_str::<Value>(out.trim()).ok().and_then(|v| v["error"].as_str().map(str::to_string));
                        let text = said.unwrap_or_else(|| err.trim().trim_start_matches("error:").trim().to_string());
                        self.toast(tf("The driver could not be changed: {}", &[&text]), true);
                    }
                    Err(error) => self.toast(error, true),
                }
                let _ = self.with(|c| c.call("daemon.rescan", json!({})));
                self.slow_at = None;
                self.poll();
            }
            Command::CloseSynapse => {
                let running = self.shared.lock().unwrap().synapse.clone();
                let mut refused = 0;
                for (pid, _) in &running {
                    if !openrazer_studio_core::process::terminate(*pid) {
                        refused += 1;
                    }
                }
                if refused == 0 {
                    self.toast(t("Razer Synapse was closed"), false);
                } else {
                    self.toast(t("Some of Synapse runs as a Windows service, which only an administrator can stop"), true);
                }
                self.slow_at = None;
            }
        }
    }

    fn start_daemon(&mut self, restart: bool) {
        self.client = None;
        let result = if restart { crate::daemon::restart() } else { crate::daemon::start() };
        self.client = None;
        match result {
            Ok(()) => {
                let mut shared = self.shared.lock().unwrap();
                shared.start_error = None;
                if restart {
                    shared.details.clear();
                }
                drop(shared);
                if restart {
                    self.toast(t("Daemon restarted"), false);
                }
            }
            Err(error) => {
                let python = if error.missing { crate::pysetup::find_python() } else { None };
                let mut shared = self.shared.lock().unwrap();
                shared.python = python;
                shared.start_error = Some(error);
                drop(shared);
                self.toast(t("The daemon could not be started"), true);
            }
        }
        self.poll();
    }

    fn stage(&self, text: impl Into<String>, progress: Option<f32>) {
        self.shared.lock().unwrap().setup = Some((text.into(), progress));
        (self.repaint)();
    }

    fn install_python(&mut self) -> Result<std::path::PathBuf, String> {
        let version = crate::pysetup::PYTHON_VERSION;
        self.stage(tf("Downloading Python {} from python.org…", &[&version]), Some(0.0));
        let shared = self.shared.clone();
        let repaint = &self.repaint;
        let installer = crate::pysetup::download_installer(&|fraction| {
            if let Some(stage) = shared.lock().unwrap().setup.as_mut() {
                stage.1 = Some(fraction);
            }
            repaint();
        })?;
        self.stage(tf("Finish the Python {} installer; this continues once it closes.", &[&version]), None);
        crate::pysetup::run_installer(&installer)?;
        let _ = std::fs::remove_file(&installer);
        crate::pysetup::find_python().ok_or_else(|| t("Python was installed, but cannot be found; start this program again.").to_string())
    }

    fn install_package(&mut self, python: &std::path::Path) -> Result<(), String> {
        self.stage(t("Installing openrazer-win with pip…"), None);
        crate::pysetup::install_package(python)
    }

    fn finish_setup(&mut self, result: Result<(), String>) {
        self.shared.lock().unwrap().setup = None;
        match result {
            Ok(()) => self.start_daemon(false),
            Err(message) => {
                let python = crate::pysetup::find_python();
                let mut shared = self.shared.lock().unwrap();
                shared.python = python;
                shared.start_error = Some(crate::daemon::StartError { message, missing: true });
            }
        }
    }

    fn reload_macros(&mut self, serial: &str) {
        if let Ok(info) = self.with(|c| c.call("macro.list", json!({ "serial": serial }))) {
            self.update(serial, |d| d.macros = Some(info));
        }
        if let Ok(keys) = self.with(|c| c.call("keys.status", json!({}))) {
            self.shared.lock().unwrap().keys = keys;
        }
    }
}

fn parse_device(row: &Value) -> Device {
    Device {
        serial: row["serial"].as_str().unwrap_or_default().to_string(),
        name: row["name"].as_str().unwrap_or("Razer device").to_string(),
        kind: row["type"].as_str().unwrap_or("device").to_string(),
        pid: row["pid"].as_u64().unwrap_or(0) as u16,
        image: row["image"].as_str().filter(|s| !s.is_empty()).map(str::to_string),
        images: row["images"]
            .as_object()
            .map(|images| images.iter().filter_map(|(colour, url)| Some((colour.clone(), url.as_str()?.to_string()))).collect())
            .unwrap_or_default(),
        firmware: row["firmware"].as_str().map(str::to_string),
    }
}

/// Positional arguments for `device.call`.
pub fn args(values: &[i64]) -> Vec<Value> {
    values.iter().map(|v| json!(v)).collect()
}

/// The profile the page shows: the one asked for if the mouse has it, else the
/// active one. A backup can name a profile this mouse does not have.
fn profile_to_read(profiles: &Value, asked: Option<i64>) -> i64 {
    let listed = |id: &i64| profiles["profiles"].as_array().is_some_and(|all| all.iter().any(|p| p["id"].as_i64() == Some(*id)));
    asked.filter(listed).or_else(|| profiles["active"].as_i64()).unwrap_or(1)
}

/// Whether the mouse is now on another profile than the one the page last read.
fn profile_switched(onboard: &Value, now: Option<i64>) -> bool {
    now.is_some() && onboard["profiles"]["active"].as_i64() != now
}

#[cfg(test)]
mod onboard_tests {
    use super::*;

    #[test]
    fn only_a_profile_the_mouse_has_is_read() {
        let one = json!({ "active": 1, "profiles": [{ "id": 1 }, { "id": 2 }] });
        assert_eq!(profile_to_read(&one, Some(2)), 2);
        assert_eq!(profile_to_read(&one, Some(3)), 1);
        assert_eq!(profile_to_read(&one, None), 1);
        // A Viper Ultimate has profile 0 alone.
        assert_eq!(profile_to_read(&json!({ "active": 0, "profiles": [{ "id": 0 }] }), Some(0)), 0);
        assert_eq!(profile_to_read(&json!({ "active": null, "profiles": [{ "id": 1 }] }), None), 1);
    }

    #[test]
    fn a_profile_button_press_is_noticed() {
        let onboard = json!({ "profiles": { "active": 1 }, "profile": 1 });
        assert!(profile_switched(&onboard, Some(2)));
        assert!(!profile_switched(&onboard, Some(1)));
        // Firmware that cannot tell, or a read that failed: nothing to follow.
        assert!(!profile_switched(&onboard, None));
    }
}
