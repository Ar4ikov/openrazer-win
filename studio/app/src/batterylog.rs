//! What each device's battery last said, and when it was last charged, kept
//! across restarts (issue #30).
//!
//! A wireless mouse switched off behind its receiver reports 0%, which says
//! nothing about its battery. The last real reading is shown instead, marked
//! as such, until the mouse answers again.

use openrazer_studio_core::{paths, tf};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Reading {
    pub level: f64,
    /// When it was read, in seconds since 1970.
    pub at: u64,
    /// The device's own name, for when it is not listed.
    pub name: String,
    pub pid: u16,
}

/// When a device was last charged, and what to.
///
/// - A device that says it is charging has been charged when it stops saying
///   so. Its level is read [`Charge::SETTLING`] seconds later, as a battery
///   reads high until it has rested after charging, and once before that,
///   [`Charge::PRELIMINARY`] seconds on, to have something to show.
/// - One that doesn't say, or was charged while nobody was looking, has been
///   charged if it reads [`Charge::RISE`] points above the lowest since its
///   last charge, and still does after [`Charge::RISE_LASTS`] seconds: a
///   rested battery reads a little higher for a while when switched back on.
///
/// The rules and their numbers are tehpingwin's, found by living with a few mice.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Charge {
    /// The level it was charged to, in percent; 0 until a first charge is seen.
    pub level: u8,
    /// When that was, in seconds since 1970.
    pub at: u64,
    /// Whether the battery has yet to rest, and `level` to be read for good.
    pub preliminary: bool,
    /// The lowest level since.
    low: Option<u8>,
    state: State,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Serialize, Deserialize)]
enum State {
    #[default]
    Discharging,
    Charging,
    /// Off the charger since then.
    Settling(u64),
    /// Reading higher than it did since then, with no charging seen.
    Risen(u64),
}

impl Charge {
    /// Points above the low that make a charge of a rise.
    pub const RISE: u8 = 6;
    pub const RISE_LASTS: u64 = 60 * 60;
    pub const PRELIMINARY: u64 = 20;
    pub const SETTLING: u64 = 10 * 60;

    fn charged(&mut self, level: u8, at: u64, preliminary: bool) {
        (self.level, self.at, self.preliminary) = (level, at, preliminary);
        if !preliminary {
            self.low = Some(level);
            self.state = State::Discharging;
        }
    }

    /// Take in a reading made at `now`. Whether anything changed by it.
    fn observe(&mut self, level: u8, charging: bool, now: u64) -> bool {
        let before = self.clone();
        let low = self.low.unwrap_or(level);
        self.low = Some(low);
        if charging {
            self.state = State::Charging;
            return *self != before;
        }
        match self.state {
            State::Charging => self.state = State::Settling(now),
            State::Settling(since) => {
                let rested = now.saturating_sub(since);
                if rested >= Self::SETTLING {
                    self.charged(level, since, false);
                } else if rested >= Self::PRELIMINARY && self.at != since {
                    self.charged(level, since, true);
                }
            }
            State::Risen(_) if level < low.saturating_add(Self::RISE) => {
                // No charge: rested, it read higher for a while.
                self.low = Some(low.min(level));
                self.state = State::Discharging;
            }
            State::Risen(since) => {
                if now.saturating_sub(since) >= Self::RISE_LASTS {
                    self.charged(level, since, false);
                }
            }
            State::Discharging if level >= low.saturating_add(Self::RISE) => self.state = State::Risen(now),
            State::Discharging => self.low = Some(low.min(level)),
        }
        *self != before
    }

    /// "Charged to 98%, 3 h ago".
    pub fn text(&self, now: u64) -> Option<String> {
        if self.level == 0 {
            return None;
        }
        let when = ago(self.at, now);
        Some(if self.preliminary { tf("Charged to about {}%, {}", &[&self.level, &when]) } else { tf("Charged to {}%, {}", &[&self.level, &when]) })
    }
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
#[serde(default)]
pub struct BatteryLog {
    pub devices: BTreeMap<String, Reading>,
    pub charges: BTreeMap<String, Charge>,
}

/// What the daemon calls a device that has not answered for its serial yet.
fn stand_in(pid: u16) -> String {
    format!("RZ1532{pid:04X}")
}

fn path() -> PathBuf {
    paths::studio_dir().join("battery.json")
}

pub fn now() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

impl BatteryLog {
    pub fn load() -> BatteryLog {
        std::fs::read_to_string(path()).ok().and_then(|text| serde_json::from_str(&text).ok()).unwrap_or_default()
    }

    pub fn save(&self) {
        let _ = std::fs::create_dir_all(paths::studio_dir());
        if let Ok(text) = serde_json::to_string_pretty(self) {
            let _ = paths::write_atomic(&path(), text.as_bytes());
        }
    }

    /// The serial `serial`'s battery is filed under. A mouse asleep as the
    /// daemon starts goes by a stand-in until it answers: it is taken for the
    /// one remembered with the same product id, if there is only one.
    pub fn key<'a>(&'a self, serial: &'a str, pid: u16) -> &'a str {
        if serial != stand_in(pid) {
            return serial;
        }
        let mut same = self.devices.iter().filter(|(known, reading)| reading.pid == pid && *known != serial);
        match (same.next(), same.next()) {
            (Some((known, _)), None) => known,
            _ => serial,
        }
    }

    /// Take one reading in. Returns what to show: the reading itself, or the
    /// last real one with when it was taken, when this one is no reading.
    /// And whether there is something new to write to disk.
    pub fn take(&mut self, serial: &str, name: &str, pid: u16, level: Option<f64>, charging: bool, at: u64) -> (Option<f64>, Option<u64>, bool) {
        let key = self.key(serial, pid).to_string();
        match level {
            Some(level) if level > 0.0 => {
                let reading = Reading { level, at, name: name.into(), pid };
                // Written when the percentage moves, not at every poll.
                let moved = self.devices.get(&key).is_none_or(|r| r.level.round() != level.round() || r.name != name || r.pid != pid);
                self.devices.insert(key.clone(), reading);
                let charged = self.charges.entry(key).or_default().observe(level.round().clamp(1.0, 100.0) as u8, charging, at);
                (Some(level), None, moved || charged)
            }
            _ => match self.devices.get(&key) {
                Some(last) => (Some(last.level), Some(last.at), false),
                None => (level, None, false),
            },
        }
    }

    /// Forget a device's battery; it is back when the device is.
    pub fn forget(&mut self, key: &str) {
        self.devices.remove(key);
        self.charges.remove(key);
    }
}

/// "5 min ago", "3 h ago", "2 days ago".
pub fn ago(at: u64, now: u64) -> String {
    let minutes = now.saturating_sub(at) / 60;
    if minutes < 60 {
        tf("{} min ago", &[&minutes.max(1)])
    } else if minutes < 48 * 60 {
        tf("{} h ago", &[&(minutes / 60)])
    } else {
        tf("{} days ago", &[&(minutes / (24 * 60))])
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn reading(level: f64, at: u64, pid: u16) -> Reading {
        Reading { level, at, name: "Mouse".into(), pid }
    }

    #[test]
    fn zero_from_a_switched_off_mouse_shows_the_last_real_level() {
        let mut log = BatteryLog::default();
        log.devices.insert("A".into(), reading(55.0, 100, 1));
        assert_eq!(log.take("A", "Mouse", 1, Some(0.0), false, 900), (Some(55.0), Some(100), false));
        assert_eq!(log.take("A", "Mouse", 1, None, false, 900), (Some(55.0), Some(100), false));
        // Never seen: nothing better to show than what it says.
        assert_eq!(log.take("B", "Mouse", 1, Some(0.0), false, 900), (Some(0.0), None, false));
        assert!(log.charges.is_empty(), "no reading says nothing about a charge");
    }

    #[test]
    fn it_is_written_when_the_percentage_moves() {
        let mut log = BatteryLog::default();
        assert!(log.take("A", "Mouse", 1, Some(55.0), false, 100).2);
        assert!(!log.take("A", "Mouse", 1, Some(55.2), false, 130).2);
        assert!(log.take("A", "Mouse", 1, Some(54.0), false, 160).2);
    }

    #[test]
    fn the_file_of_an_older_studio_still_reads() {
        let log: BatteryLog = serde_json::from_str(r#"{ "devices": { "A": { "level": 55.0, "at": 100 } } }"#).unwrap();
        assert_eq!(log.devices["A"].level, 55.0);
        assert!(log.charges.is_empty());
        let text = serde_json::to_string(&log).unwrap();
        assert_eq!(serde_json::from_str::<BatteryLog>(&text).unwrap().devices, log.devices);
    }

    #[test]
    fn a_stand_in_is_the_only_remembered_device_of_its_kind() {
        let mut log = BatteryLog::default();
        log.devices.insert("PM1".into(), reading(55.0, 100, 0x007B));
        assert_eq!(log.key("RZ1532007B", 0x007B), "PM1");
        assert_eq!(log.key("PM9", 0x007B), "PM9", "a serial is a serial");
        assert_eq!(log.key("RZ1532007A", 0x007A), "RZ1532007A", "another kind");
        log.devices.insert("PM2".into(), reading(80.0, 100, 0x007B));
        assert_eq!(log.key("RZ1532007B", 0x007B), "RZ1532007B", "one of the two");
    }

    #[test]
    fn a_charge_is_read_after_the_battery_has_rested() {
        let mut charge = Charge::default();
        charge.observe(30, false, 1000);
        charge.observe(60, true, 2000);
        assert!(charge.observe(97, false, 3000));
        assert_eq!((charge.level, charge.text(3000)), (0, None), "moments after, it reads high");
        charge.observe(97, false, 3010);
        assert_eq!(charge.level, 0);
        charge.observe(96, false, 3030);
        assert_eq!((charge.level, charge.at, charge.preliminary), (96, 3000, true));
        charge.observe(95, false, 3060);
        assert_eq!(charge.level, 96, "the one preliminary reading");
        charge.observe(94, false, 3600);
        assert_eq!((charge.level, charge.at, charge.preliminary), (94, 3000, false));
        // Going down from there changes nothing, and neither does sleeping.
        assert!(charge.observe(93, false, 9000), "the new low");
        charge.observe(96, false, 99_000);
        assert_eq!((charge.level, charge.at), (94, 3000));
    }

    #[test]
    fn back_on_the_charger_starts_over() {
        let mut charge = Charge::default();
        charge.observe(30, true, 1000);
        charge.observe(60, false, 2000);
        charge.observe(59, false, 2030);
        assert!(charge.preliminary);
        charge.observe(61, true, 2100);
        charge.observe(99, false, 5000);
        charge.observe(98, false, 5600);
        assert_eq!((charge.level, charge.at, charge.preliminary), (98, 5000, false));
    }

    #[test]
    fn a_rise_nobody_saw_is_a_charge_if_it_lasts() {
        let mut charge = Charge::default();
        charge.observe(40, false, 0);
        charge.observe(90, false, 10_000);
        assert_eq!(charge.level, 0, "not yet");
        charge.observe(89, false, 10_000 + Charge::RISE_LASTS);
        assert_eq!((charge.level, charge.at, charge.preliminary), (89, 10_000, false));

        // Switched back on, a rested battery reads higher and falls back.
        let mut charge = Charge::default();
        charge.observe(40, false, 0);
        charge.observe(46, false, 1000);
        charge.observe(43, false, 2000);
        charge.observe(44, false, 2000 + Charge::RISE_LASTS);
        assert_eq!(charge.level, 0);
        // A few points are not a rise at all.
        charge.observe(45, false, 9000);
        assert_eq!(charge.state, State::Discharging);
    }

    #[test]
    fn ages_read_as_people_say_them() {
        assert!(ago(0, 30).contains('1'));
        assert!(ago(0, 3 * 3600).contains('3'));
        assert!(ago(0, 3 * 86_400).contains('3'));
    }
}
