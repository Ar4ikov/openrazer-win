//! The window's life outside egui: one instance, the tray icon, show and hide.
//!
//! Showing and hiding go straight through Win32 rather than egui viewport
//! commands, which need a frame to run and so would wait forever on a window
//! that is out of sight.
//!
//! "Hidden in the tray" is not a hidden window. A hidden window gets no paint
//! messages, and eframe, once anything asks for a repaint, polls for the paint
//! that never comes: a whole CPU core for as long as the window stays hidden
//! (issue #28). So the window is parked instead: minimized, which keeps paint
//! messages coming, and made a tool window, which keeps it off the taskbar and
//! out of Alt+Tab. Windows keeps minimized windows off the screen.

use openrazer_studio_core::t;

pub const WINDOW_TITLE: &str = "OpenRazer Studio";

#[cfg(windows)]
mod win {
    use super::WINDOW_TITLE;
    use std::ffi::c_void;
    use windows_sys::Win32::Foundation::{GetLastError, ERROR_ALREADY_EXISTS, HWND, POINT, RECT};
    use windows_sys::Win32::Graphics::Dwm::{
        DwmGetWindowAttribute, DwmSetWindowAttribute, DWMWA_CLOAKED, DWMWA_EXTENDED_FRAME_BOUNDS, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND,
    };
    use windows_sys::Win32::System::Threading::CreateMutexW;
    use windows_sys::Win32::UI::Shell::{
        Shell_NotifyIconW, NIF_ICON, NIF_INFO, NIF_TIP, NIIF_WARNING, NIM_ADD, NIM_DELETE, NIM_MODIFY, NIM_SETVERSION, NOTIFYICONDATAW,
        NOTIFYICON_VERSION_4,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        CreateWindowExW, DestroyWindow, FindWindowW, GetWindow, GetWindowLongPtrW, GetWindowPlacement, IsIconic, IsWindowVisible, LoadIconW,
        SetForegroundWindow, SetWindowLongPtrW, SetWindowPlacement, ShowWindow, SystemParametersInfoW, GWL_EXSTYLE, GW_HWNDPREV, HWND_MESSAGE,
        IDI_WARNING, SPI_GETWORKAREA, SW_HIDE, SW_RESTORE, SW_SHOW, SW_SHOWMINNOACTIVE, WINDOWPLACEMENT, WPF_SETMINPOSITION, WS_EX_APPWINDOW,
        WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_EX_TRANSPARENT,
    };

    fn wide(text: &str) -> Vec<u16> {
        text.encode_utf16().chain(std::iter::once(0)).collect()
    }

    fn find(title: &str) -> Option<HWND> {
        let title = wide(title);
        let hwnd = unsafe { FindWindowW(std::ptr::null(), title.as_ptr()) };
        if hwnd.is_null() {
            None
        } else {
            Some(hwnd)
        }
    }

    fn window() -> Option<HWND> {
        find(WINDOW_TITLE)
    }

    /// True if this is the only control panel in the session.
    pub fn claim_single_instance() -> bool {
        let name = wide("Local\\openrazer-studio");
        unsafe {
            let handle = CreateMutexW(std::ptr::null(), 0, name.as_ptr());
            // Deliberately never closed: held for the life of the process.
            !handle.is_null() && GetLastError() != ERROR_ALREADY_EXISTS
        }
    }

    /// Whether the window is parked. Read from the window itself: another
    /// Studio process may be the one showing it.
    fn parked(hwnd: HWND) -> bool {
        unsafe { GetWindowLongPtrW(hwnd, GWL_EXSTYLE) as u32 & WS_EX_TOOLWINDOW != 0 }
    }

    /// Change the extended style. The taskbar only notices while the window
    /// is hidden, hence the SW_HIDE first.
    fn set_tool_window(hwnd: HWND, tool: bool) {
        unsafe {
            ShowWindow(hwnd, SW_HIDE);
            let style = GetWindowLongPtrW(hwnd, GWL_EXSTYLE) as u32;
            let style = if tool { (style | WS_EX_TOOLWINDOW) & !WS_EX_APPWINDOW } else { style & !WS_EX_TOOLWINDOW };
            SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style as isize);
        }
    }

    pub fn show() {
        if let Some(hwnd) = window() {
            unsafe {
                if parked(hwnd) {
                    set_tool_window(hwnd, false);
                    ShowWindow(hwnd, SW_RESTORE);
                } else if IsIconic(hwnd) != 0 {
                    ShowWindow(hwnd, SW_RESTORE);
                } else {
                    ShowWindow(hwnd, SW_SHOW);
                }
                SetForegroundWindow(hwnd);
            }
        }
    }

    /// A window's edges as they are seen, without the invisible border around them.
    fn edges(hwnd: HWND) -> Option<RECT> {
        let mut rect = RECT { left: 0, top: 0, right: 0, bottom: 0 };
        let size = std::mem::size_of::<RECT>() as u32;
        let got = unsafe { DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS as u32, (&raw mut rect).cast::<c_void>(), size) };
        (got >= 0).then_some(rect)
    }

    /// Whether `hwnd` is an ordinary window lying over `ours`: not the
    /// taskbar, the tray's own flyout or an overlay, which are always on top.
    fn in_the_way(hwnd: HWND, ours: &RECT) -> bool {
        unsafe {
            if IsWindowVisible(hwnd) == 0 || IsIconic(hwnd) != 0 {
                return false;
            }
            let style = GetWindowLongPtrW(hwnd, GWL_EXSTYLE) as u32;
            if style & (WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT) != 0 {
                return false;
            }
            // On another virtual desktop, or an app Windows has suspended.
            let mut cloaked = 0u32;
            DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED as u32, (&raw mut cloaked).cast::<c_void>(), 4);
            if cloaked != 0 {
                return false;
            }
        }
        edges(hwnd).is_some_and(|r| r.left < ours.right && ours.left < r.right && r.top < ours.bottom && ours.top < r.bottom)
    }

    /// A click on the tray icon: the window goes back to the tray if it is in
    /// plain sight, and comes up if it is not.
    pub fn toggle() {
        let in_sight = window().is_some_and(|hwnd| {
            let shown = unsafe { !parked(hwnd) && IsWindowVisible(hwnd) != 0 && IsIconic(hwnd) == 0 };
            shown && edges(hwnd).is_some_and(|ours| {
                let above = |hwnd| Some(unsafe { GetWindow(hwnd, GW_HWNDPREV) }).filter(|hwnd| !hwnd.is_null());
                // Windows come and go while they are walked: not for ever.
                !std::iter::successors(above(hwnd), |hwnd| above(*hwnd)).take(1000).any(|hwnd| in_the_way(hwnd, &ours))
            })
        });
        if in_sight {
            hide();
        } else {
            show();
        }
    }

    /// Windows 11's round corners on the window called `title`, which has no frame to have them.
    pub fn round_corners(title: &str) {
        if let Some(hwnd) = find(title) {
            let round = DWMWCP_ROUND;
            unsafe { DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE as u32, (&raw const round).cast::<c_void>(), 4) };
        }
    }

    /// Where a window of `size` points goes at the bottom of the main display, above the taskbar.
    pub fn above_taskbar(size: egui::Vec2, pixels_per_point: f32) -> Option<egui::Pos2> {
        let mut area = RECT { left: 0, top: 0, right: 0, bottom: 0 };
        // SAFETY: SPI_GETWORKAREA writes the one RECT it is given.
        let got = unsafe { SystemParametersInfoW(SPI_GETWORKAREA, 0, (&raw mut area).cast(), 0) };
        if got == 0 || pixels_per_point <= 0.0 {
            return None;
        }
        let point = |pixels: i32| pixels as f32 / pixels_per_point;
        Some(egui::pos2((point(area.left) + point(area.right) - size.x) / 2.0, point(area.bottom) - size.y - 48.0))
    }

    fn copy(into: &mut [u16], text: &str) {
        let text: Vec<u16> = text.encode_utf16().take(into.len() - 1).collect();
        into[..text.len()].copy_from_slice(&text);
    }

    /// A Windows notification: a warning icon is in the tray for as long as it
    /// is up. On a thread of its own, which owns the window behind the icon.
    pub fn notify(title: &str, text: &str) {
        let (title, text) = (title.to_owned(), text.to_owned());
        std::thread::spawn(move || {
            let class = wide("STATIC");
            // SAFETY: a message-only window of a class Windows has, made, used
            // and destroyed on this thread; NOTIFYICONDATAW is plain data whose
            // empty state is all zeroes.
            unsafe {
                let nothing = std::ptr::null_mut();
                let hwnd = CreateWindowExW(0, class.as_ptr(), std::ptr::null(), 0, 0, 0, 0, 0, HWND_MESSAGE, nothing, nothing, std::ptr::null());
                if hwnd.is_null() {
                    return;
                }
                let mut data: NOTIFYICONDATAW = std::mem::zeroed();
                data.cbSize = std::mem::size_of::<NOTIFYICONDATAW>() as u32;
                data.hWnd = hwnd;
                data.uID = 1;
                // The icon first: a notification asked for along with it is often dropped.
                data.uFlags = NIF_ICON | NIF_TIP;
                data.hIcon = LoadIconW(nothing, IDI_WARNING);
                copy(&mut data.szTip, &title);
                if Shell_NotifyIconW(NIM_ADD, &data) != 0 {
                    data.Anonymous.uVersion = NOTIFYICON_VERSION_4;
                    Shell_NotifyIconW(NIM_SETVERSION, &data);
                    data.uFlags = NIF_INFO;
                    data.dwInfoFlags = NIIF_WARNING;
                    copy(&mut data.szInfoTitle, &title);
                    copy(&mut data.szInfo, &text);
                    Shell_NotifyIconW(NIM_MODIFY, &data);
                    std::thread::sleep(std::time::Duration::from_secs(15));
                    Shell_NotifyIconW(NIM_DELETE, &data);
                }
                DestroyWindow(hwnd);
            }
        });
    }

    /// Put the window in the tray. See the top of this file for why it is
    /// parked, not hidden.
    pub fn hide() {
        if let Some(hwnd) = window() {
            if parked(hwnd) {
                return;
            }
            set_tool_window(hwnd, true);
            // Minimized where it cannot be seen: a minimized tool window would
            // otherwise sit as a stub in the screen's bottom-left corner.
            unsafe {
                let mut place: WINDOWPLACEMENT = std::mem::zeroed();
                place.length = std::mem::size_of::<WINDOWPLACEMENT>() as u32;
                GetWindowPlacement(hwnd, &mut place);
                place.flags = WPF_SETMINPOSITION;
                place.ptMinPosition = POINT { x: -32000, y: -32000 };
                place.showCmd = SW_SHOWMINNOACTIVE as u32;
                SetWindowPlacement(hwnd, &place);
            }
        }
    }
}

#[cfg(not(windows))]
mod win {
    pub fn claim_single_instance() -> bool {
        true
    }
    pub fn show() {}
    pub fn hide() {}
    pub fn toggle() {}
    pub fn round_corners(_title: &str) {}
    pub fn notify(_title: &str, _text: &str) {}
    pub fn above_taskbar(_size: egui::Vec2, _pixels_per_point: f32) -> Option<egui::Pos2> {
        None
    }
}

pub use win::{above_taskbar, claim_single_instance, hide, notify, round_corners, show, toggle};

/// The program's icon: a green ring with a bright core, drawn rather than
/// shipped, so the tray, the window and the executable all agree.
pub fn icon_rgba(size: u32) -> Vec<u8> {
    let mut pixels = vec![0u8; (size * size * 4) as usize];
    let s = size as f32;
    let c = (s - 1.0) / 2.0;
    let mix = |from: [f32; 3], to: [f32; 3], t: f32| [0, 1, 2].map(|i| from[i] + (to[i] - from[i]) * t);
    for y in 0..size {
        for x in 0..size {
            let d = ((x as f32 - c).powi(2) + (y as f32 - c).powi(2)).sqrt();
            // Antialiased "inside a circle of this radius".
            let inside = |radius: f32| (radius - d + 0.5).clamp(0.0, 1.0);
            let mut colour = [18.0, 22.0, 28.0];
            colour = mix(colour, [68.0, 214.0, 44.0], inside(s * 0.44) * (1.0 - inside(s * 0.31)));
            colour = mix(colour, [184.0, 255.0, 168.0], inside(s * 0.15));
            let i = ((y * size + x) * 4) as usize;
            pixels[i] = colour[0] as u8;
            pixels[i + 1] = colour[1] as u8;
            pixels[i + 2] = colour[2] as u8;
            pixels[i + 3] = (inside(s * 0.48) * 255.0) as u8;
        }
    }
    pixels
}

/// What a battery icon of its own says with its colour.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Charge {
    Normal,
    /// At or under the charge the low-battery warning comes at.
    Low,
    Charging,
    /// The last level it reported, from a device not here now.
    Offline,
}

/// A device's battery as an icon of its own in the tray (issue #45).
#[derive(Clone, Debug, PartialEq)]
pub struct BatteryIcon {
    /// What the battery is filed under.
    pub key: String,
    pub tooltip: String,
    /// 0 to 100.
    pub level: u8,
    pub charge: Charge,
}

/// The digits 0 to 9, three pixels wide and five high, a row a number.
const DIGITS: [[u8; 5]; 10] = [
    [0b111, 0b101, 0b101, 0b101, 0b111],
    [0b010, 0b110, 0b010, 0b010, 0b111],
    [0b111, 0b001, 0b111, 0b100, 0b111],
    [0b111, 0b001, 0b111, 0b001, 0b111],
    [0b101, 0b101, 0b111, 0b001, 0b001],
    [0b111, 0b100, 0b111, 0b001, 0b111],
    [0b111, 0b100, 0b111, 0b101, 0b111],
    [0b111, 0b001, 0b001, 0b001, 0b001],
    [0b111, 0b101, 0b111, 0b101, 0b111],
    [0b111, 0b101, 0b111, 0b001, 0b111],
];

/// A battery icon: `level` in square digits on a rounded tile the colour of
/// `charge`, RGBA, `SIZE` pixels a side.  Digits drawn rather than text:
/// there is no font to hand outside a frame, and at the 16 to 24 pixels the
/// tray shows them, blocks read better than letters.
pub fn battery_rgba(level: u8, charge: Charge) -> Vec<u8> {
    const SIZE: usize = 32;
    let (tile, ink) = match charge {
        Charge::Normal => ([32, 36, 42], [240, 240, 240]),
        Charge::Low => ([200, 40, 40], [255, 255, 255]),
        Charge::Charging => ([68, 214, 44], [16, 20, 24]),
        Charge::Offline => ([60, 64, 70], [150, 150, 150]),
    };
    let text = level.min(100).to_string();
    // Two digits fill the tile; "100" takes smaller ones to fit.
    let (scale, gap) = if text.len() > 2 { (3, 2) } else { (4, 4) };
    let width = text.len() * 3 * scale + (text.len() - 1) * gap;
    let (left, top) = ((SIZE - width) / 2, (SIZE - 5 * scale) / 2);
    let mut pixels = vec![0u8; SIZE * SIZE * 4];
    let radius = 7.0_f32;
    for y in 0..SIZE {
        for x in 0..SIZE {
            // How far into a rounded corner, for its edge to be smooth.
            let corner = |p: usize| (radius - (p as f32 + 0.5)).max((p as f32 + 0.5) - (SIZE as f32 - radius)).max(0.0);
            let (dx, dy) = (corner(x), corner(y));
            let alpha = (radius - (dx * dx + dy * dy).sqrt() + 0.5).clamp(0.0, 1.0);
            let i = (y * SIZE + x) * 4;
            pixels[i..i + 3].copy_from_slice(&tile);
            pixels[i + 3] = (alpha * 255.0) as u8;
        }
    }
    for (n, digit) in text.bytes().map(|b| usize::from(b - b'0')).enumerate() {
        let x0 = left + n * (3 * scale + gap);
        for (row, bits) in DIGITS[digit].iter().enumerate() {
            for column in 0..3 {
                if bits & (0b100 >> column) == 0 {
                    continue;
                }
                for y in top + row * scale..top + (row + 1) * scale {
                    for x in x0 + column * scale..x0 + (column + 1) * scale {
                        let i = (y * SIZE + x) * 4;
                        pixels[i..i + 3].copy_from_slice(&ink);
                    }
                }
            }
        }
    }
    pixels
}

pub enum TrayAction {
    Open,
    /// The icon was clicked.
    Toggle,
    RestartDaemon,
    Quit,
}

/// The tray icon and its menu.  Must be built on the UI thread and kept alive.
pub struct Tray {
    icon: tray_icon::TrayIcon,
    menu: tray_icon::menu::Menu,
    /// The devices' lines at the top of the menu, and the line under them.
    rows: Vec<tray_icon::menu::MenuItem>,
    divider: tray_icon::menu::PredefinedMenuItem,
    /// The batteries with icons of their own, as each was last drawn.
    batteries: Vec<(BatteryIcon, tray_icon::TrayIcon)>,
}

impl Tray {
    pub fn new(on_action: impl Fn(TrayAction) + Send + Sync + 'static) -> Option<Tray> {
        use tray_icon::menu::{Menu, MenuEvent, MenuItem, PredefinedMenuItem};
        use tray_icon::{Icon, MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};

        let open = MenuItem::new(t("Open OpenRazer Studio"), true, None);
        let restart = MenuItem::new(t("Restart the daemon"), true, None);
        let quit = MenuItem::new(t("Quit"), true, None);
        let menu = Menu::new();
        menu.append_items(&[&open, &restart, &PredefinedMenuItem::separator(), &quit]).ok()?;
        let icon = Icon::from_rgba(icon_rgba(32), 32, 32).ok()?;
        let tray = TrayIconBuilder::new()
            .with_menu(Box::new(menu.clone()))
            .with_tooltip(WINDOW_TITLE)
            .with_icon(icon)
            .with_menu_on_left_click(false)
            .build()
            .ok()?;

        let on_action = std::sync::Arc::new(on_action);
        let (open_id, restart_id, quit_id) = (open.id().clone(), restart.id().clone(), quit.id().clone());
        let menu_action = on_action.clone();
        let on_menu: std::sync::Arc<dyn Fn(MenuEvent) + Send + Sync> = std::sync::Arc::new(move |event: MenuEvent| {
            if event.id == open_id {
                menu_action(TrayAction::Open);
            } else if event.id == restart_id {
                menu_action(TrayAction::RestartDaemon);
            } else if event.id == quit_id {
                menu_action(TrayAction::Quit);
            }
        });
        MenuEvent::set_event_handler(Some(on_menu));
        TrayIconEvent::set_event_handler(Some(move |event: TrayIconEvent| {
            if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                on_action(TrayAction::Toggle);
            }
        }));
        Some(Tray { icon: tray, menu, rows: Vec::new(), divider: PredefinedMenuItem::separator(), batteries: Vec::new() })
    }

    /// Show `wanted`, each as an icon of its own beside Studio's; one no
    /// longer wanted goes.  A click on one opens Studio, as on Studio's own:
    /// that handler is the same for every icon.
    pub fn set_batteries(&mut self, wanted: &[BatteryIcon]) {
        use tray_icon::{Icon, TrayIconBuilder};

        self.batteries.retain(|(shown, _)| wanted.iter().any(|w| w.key == shown.key));
        for battery in wanted {
            let picture = || Icon::from_rgba(battery_rgba(battery.level, battery.charge), 32, 32).ok();
            match self.batteries.iter_mut().find(|(shown, _)| shown.key == battery.key) {
                Some((shown, _)) if shown == battery => {}
                Some((shown, icon)) => {
                    if (shown.level, shown.charge) != (battery.level, battery.charge) {
                        let _ = icon.set_icon(picture());
                    }
                    if shown.tooltip != battery.tooltip {
                        let _ = icon.set_tooltip(Some(&battery.tooltip));
                    }
                    *shown = battery.clone();
                }
                None => {
                    let Some(picture) = picture() else { continue };
                    if let Ok(icon) = TrayIconBuilder::new().with_icon(picture).with_tooltip(&battery.tooltip).build() {
                        self.batteries.push((battery.clone(), icon));
                    }
                }
            }
        }
    }

    /// Show each device's line at the top of the menu, and in the tooltip.
    pub fn set_devices(&mut self, lines: &[String]) {
        use tray_icon::menu::MenuItem;

        let _ = self.icon.set_tooltip(Some(tooltip(lines)));
        if !self.rows.is_empty() && lines.is_empty() {
            let _ = self.menu.remove(&self.divider);
        }
        for row in self.rows.drain(lines.len().min(self.rows.len())..) {
            let _ = self.menu.remove(&row);
        }
        for (row, line) in self.rows.iter().zip(lines) {
            row.set_text(line);
        }
        let had = self.rows.len();
        for (i, line) in lines.iter().enumerate().skip(had) {
            // To be read, not clicked.
            let row = MenuItem::new(line, false, None);
            if self.menu.insert(&row, i).is_err() {
                break;
            }
            self.rows.push(row);
        }
        if had == 0 && !self.rows.is_empty() {
            let _ = self.menu.insert(&self.divider, self.rows.len());
        }
    }
}

/// The tray icon's tooltip: Studio's name, then each device's battery (issue
/// #30). Windows shows 127 characters at most, so as many whole lines as fit.
fn tooltip(lines: &[String]) -> String {
    let mut text = WINDOW_TITLE.to_string();
    for line in lines {
        if text.chars().count() + 1 + line.chars().count() > 127 {
            break;
        }
        text.push('\n');
        text.push_str(line);
    }
    text
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Whether the pixel at (x, y) of a battery icon is drawn in its ink.
    fn inked(pixels: &[u8], x: usize, y: usize, ink: [u8; 3]) -> bool {
        let i = (y * 32 + x) * 4;
        pixels[i..i + 3] == ink
    }

    #[test]
    fn a_battery_icon_shows_its_level_in_digits_on_a_tile() {
        let pixels = battery_rgba(42, Charge::Normal);
        assert_eq!(pixels.len(), 32 * 32 * 4);
        // Corners rounded off, the middle of the tile solid.
        assert_eq!(pixels[3], 0);
        assert_eq!(pixels[(16 * 32 + 16) * 4 + 3], 255);
        // "4" starts with a bar down its left, "2" with a bar across its top.
        let white = [240, 240, 240];
        assert!(inked(&pixels, 3, 7, white) && inked(&pixels, 3, 11, white));
        assert!((18..30).all(|x| inked(&pixels, x, 6, white)));
        assert!(!inked(&pixels, 7, 7, white));
    }

    #[test]
    fn a_full_battery_fits_three_digits_and_each_state_has_its_colour() {
        let full = battery_rgba(100, Charge::Charging);
        let ink = [16, 20, 24];
        let drawn: Vec<usize> = (0..32).filter(|&x| (0..32).any(|y| inked(&full, x, y, ink))).collect();
        assert!(drawn.first() >= Some(&0) && drawn.last() <= Some(&31));
        assert_eq!(full[(16 * 32) * 4 + 1], 214);
        assert_eq!(battery_rgba(9, Charge::Low)[(16 * 32) * 4], 200);
        assert_eq!(battery_rgba(250, Charge::Offline), battery_rgba(100, Charge::Offline));
    }

    #[test]
    fn the_tooltip_is_cut_at_a_whole_line() {
        let lines: Vec<String> = (0..9).map(|i| format!("Basilisk V3 Pro {i}: 80%")).collect();
        let tip = tooltip(&lines);
        assert!(tip.chars().count() <= 127 && tip.ends_with("80%"));
        assert_eq!(tip.lines().next(), Some(WINDOW_TITLE));
        assert_eq!(tooltip(&[]), WINDOW_TITLE);
    }
}
