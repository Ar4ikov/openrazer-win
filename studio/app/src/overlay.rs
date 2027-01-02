//! Small cards over everything else that never take the keyboard: the DPI and
//! profile hint (issue #60) and the low-battery warning.
//!
//! These were egui windows at first. An egui window is made hidden, painted
//! and then shown, and showing it that way makes it the active one: a game lost
//! the keyboard at every press of the DPI button, and a white square flashed
//! where the window was before its first frame. So a card is a layered window
//! of its own instead. It is never active (`WS_EX_NOACTIVATE`, and shown with
//! `SW_SHOWNOACTIVATE`), clicks go through it unless it wants them, and Windows
//! is handed the finished picture with its alpha (`UpdateLayeredWindow`), so
//! there is no moment with nothing in it.
//!
//! A card has a thread, which owns its window. Nothing runs while no card is
//! up: the thread waits for a message, and after [`REST`] it ends and takes the
//! window, the picture and the fonts with it. While a card slides in or out the
//! thread paces itself by the desktop's own frames; once in place it is a
//! picture Windows composes by itself. A game in exclusive fullscreen is not
//! composed, and covers a card; there is no way round that without reaching
//! into the game.

use egui::{pos2, vec2, CornerRadius, Margin, Rect, Shadow, Stroke, StrokeKind, UiBuilder, Vec2};
use openrazer_studio_core::t;
use openrazer_studio_core::theme::{self, BORDER_HI, SURFACE};
use serde::{Deserialize, Serialize};
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::{Duration, Instant};

use crate::offscreen::{with_margin, Canvas, Picture};

/// Where on the screen a card goes.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub enum Place {
    TopLeft,
    Top,
    TopRight,
    BottomLeft,
    #[default]
    Bottom,
    BottomRight,
}

/// What is to be shown, and until when.
#[derive(Clone)]
pub struct Card {
    /// In points, without the shadow round it.
    pub size: Vec2,
    pub place: Place,
    pub until: Instant,
    pub padding: Margin,
    pub draw: Arc<dyn Fn(&mut egui::Ui) + Send + Sync>,
    /// Called when the card is clicked, which also puts it away. Only on an
    /// overlay made clickable.
    pub on_click: Option<Arc<dyn Fn() + Send + Sync>>,
}

/// Room round the card for its shadow.
const MARGIN: f32 = 22.0;
/// How far a card stays from the edges of the screen.
const EDGE: f32 = 32.0;
/// How long a card takes to come in and to go, and how far it slides.
const IN: Duration = Duration::from_millis(170);
const OUT: Duration = Duration::from_millis(230);
const SLIDE: f32 = 18.0;
/// How long the thread stays after its last card.
#[cfg_attr(not(windows), allow(dead_code))]
const REST: Duration = Duration::from_secs(30);

/// One place cards come up in: a new card takes over from the one showing.
pub struct Overlay {
    shared: Arc<Shared>,
}

struct Shared {
    state: Mutex<State>,
    clickable: bool,
}

#[derive(Default)]
struct State {
    card: Option<Card>,
    /// Counts the cards, so the thread can tell a new one.
    version: u64,
    thread: Thread,
}

#[derive(Default, PartialEq)]
#[cfg_attr(not(windows), allow(dead_code))]
enum Thread {
    #[default]
    None,
    Starting,
    /// Waiting for messages, under this id.
    Running(u32),
}

fn lock(shared: &Shared) -> MutexGuard<'_, State> {
    shared.state.lock().unwrap_or_else(|e| e.into_inner())
}

impl Place {
    pub const ALL: [Place; 6] = [Place::TopLeft, Place::Top, Place::TopRight, Place::BottomLeft, Place::Bottom, Place::BottomRight];

    pub fn label(self) -> &'static str {
        match self {
            Place::TopLeft => t("Top left"),
            Place::Top => t("Top centre"),
            Place::TopRight => t("Top right"),
            Place::BottomLeft => t("Bottom left"),
            Place::Bottom => t("Bottom centre"),
            Place::BottomRight => t("Bottom right"),
        }
    }
}

impl Overlay {
    pub fn new(clickable: bool) -> Overlay {
        Overlay { shared: Arc::new(Shared { state: Mutex::new(State::default()), clickable }) }
    }

    /// Put `card` up, in place of the one that is. `ctx` is Studio's own
    /// egui, for its fonts.
    pub fn show(&self, ctx: &egui::Context, card: Card) {
        let mut state = lock(&self.shared);
        state.card = Some(card);
        state.version += 1;
        match state.thread {
            Thread::Running(id) => win::wake(id),
            Thread::Starting => {}
            Thread::None => {
                let (shared, ctx) = (self.shared.clone(), ctx.clone());
                let started = std::thread::Builder::new().name("overlay".into()).spawn(move || win::run(&shared, &ctx)).is_ok();
                state.thread = if started { Thread::Starting } else { Thread::None };
            }
        }
    }

    /// Let the card go now.
    pub fn dismiss(&self) {
        let mut state = lock(&self.shared);
        if let Some(card) = &mut state.card {
            card.until = Instant::now();
        }
        if let Thread::Running(id) = state.thread {
            win::wake(id);
        }
    }
}

/// `card` as a picture, with its shadow, at `scale` pixels a point.
pub fn picture(canvas: &mut Canvas, card: &Card, scale: f32) -> Picture {
    canvas.draw(with_margin(card.size, MARGIN), scale, |ui| {
        let rect = Rect::from_min_size(pos2(MARGIN, MARGIN), card.size);
        let corners = CornerRadius::same(theme::RADIUS);
        let shadow = Shadow { offset: [0, 4], blur: 18, spread: 0, color: egui::Color32::from_black_alpha(110) };
        ui.painter().add(shadow.as_shape(rect, corners));
        ui.painter().rect(rect, corners, SURFACE, Stroke::new(1.0_f32, BORDER_HI), StrokeKind::Inside);
        let inside = rect - card.padding;
        ui.allocate_new_ui(UiBuilder::new().max_rect(inside), |ui| (card.draw)(ui));
    })
}

/// How far in a card is: it comes and goes at its own pace, and turns round
/// from wherever it is when the next one comes while it is going.
#[derive(Default)]
struct Motion {
    /// 0 out of sight, 1 in place.
    level: f32,
}

impl Motion {
    /// `passed` later. True while there is more to come.
    fn step(&mut self, passed: Duration, wanted: bool) -> bool {
        let by = |whole: Duration| passed.as_secs_f32() / whole.as_secs_f32();
        self.level = if wanted { (self.level + by(IN)).min(1.0) } else { (self.level - by(OUT)).max(0.0) };
        self.level != if wanted { 1.0 } else { 0.0 }
    }

    fn jump(&mut self, wanted: bool) {
        self.level = if wanted { 1.0 } else { 0.0 };
    }

    fn alpha(&self) -> u8 {
        (self.level * 255.0).round() as u8
    }

    /// How much of the slide is still ahead, fast at first and slow at the end.
    fn away(&self) -> f32 {
        (1.0 - self.level).powi(3)
    }
}

/// The part of a screen a card may be in, in pixels, and its pixels a point.
#[derive(Clone, Copy, Debug, PartialEq)]
struct Screen {
    left: i32,
    top: i32,
    right: i32,
    bottom: i32,
    scale: f32,
}

impl Screen {
    /// Where the corner of a picture of a card of `size` goes, and the way it
    /// slides in from: down the screen or up it.
    fn corner(&self, place: Place, size: Vec2) -> (i32, i32, f32) {
        let pixels = |points: f32| (points * self.scale).round() as i32;
        let whole = with_margin(size, MARGIN);
        let (width, height) = (pixels(whole.x), pixels(whole.y));
        let near = pixels(EDGE - MARGIN);
        let (left, middle, right) = (self.left + near, (self.left + self.right - width) / 2, self.right - near - width);
        let (top, bottom) = (self.top + near, self.bottom - near - height);
        match place {
            Place::TopLeft => (left, top, -1.0),
            Place::Top => (middle, top, -1.0),
            Place::TopRight => (right, top, -1.0),
            Place::BottomLeft => (left, bottom, 1.0),
            Place::Bottom => (middle, bottom, 1.0),
            Place::BottomRight => (right, bottom, 1.0),
        }
    }
}

/// The size of a card with its name and figures, for those that have both.
pub const SIZE: Vec2 = vec2(260.0, 84.0);

#[cfg(windows)]
mod win {
    use super::{lock, picture, Motion, Screen, Shared, Thread, REST, SLIDE};
    use crate::offscreen::{Canvas, Picture};
    use std::ffi::c_void;
    use std::time::{Duration, Instant};
    use windows_sys::Win32::Foundation::{HWND, POINT, RECT, SIZE};
    use windows_sys::Win32::Graphics::Dwm::DwmFlush;
    use windows_sys::Win32::Graphics::Gdi::{
        CreateCompatibleDC, CreateDIBSection, DeleteDC, DeleteObject, GetMonitorInfoW, MonitorFromWindow, SelectObject, AC_SRC_ALPHA, AC_SRC_OVER,
        BITMAPINFO, BITMAPINFOHEADER, BI_RGB, BLENDFUNCTION, DIB_RGB_COLORS, HBITMAP, HDC, HGDIOBJ, MONITORINFO, MONITOR_DEFAULTTOPRIMARY,
    };
    use windows_sys::Win32::System::Threading::GetCurrentThreadId;
    use windows_sys::Win32::UI::HiDpi::{GetDpiForMonitor, MDT_EFFECTIVE_DPI};
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        CreateWindowExW, DestroyWindow, DispatchMessageW, GetClassNameW, GetForegroundWindow, GetWindowRect, MsgWaitForMultipleObjectsEx,
        PeekMessageW, PostThreadMessageW, SetWindowPos, ShowWindow, SystemParametersInfoW, UpdateLayeredWindow, HWND_TOPMOST, MSG,
        MWMO_INPUTAVAILABLE, PM_REMOVE, QS_ALLINPUT, SPI_GETCLIENTAREAANIMATION, SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE, SW_HIDE,
        SW_SHOWNOACTIVATE, ULW_ALPHA, WM_APP, WM_LBUTTONUP, WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_EX_TRANSPARENT,
        WS_POPUP,
    };

    /// Have the thread look at what it should be showing.
    pub fn wake(thread: u32) {
        // SAFETY: a message with no pointers; a thread that is gone is an error we can ignore.
        unsafe { PostThreadMessageW(thread, WM_APP, 0, 0) };
    }

    /// The life of an overlay's thread, from its first card to [`REST`] after its last.
    pub fn run(shared: &Shared, ctx: &egui::Context) {
        let Some(mut window) = Window::new(shared.clickable) else {
            lock(shared).thread = Thread::None;
            return;
        };
        let mut canvas = Canvas::new(ctx.fonts(|fonts| fonts.lock().fonts.definitions().clone()));
        // SAFETY: no arguments, cannot fail. The thread can take messages by
        // now: making a window gave it a queue.
        lock(shared).thread = Thread::Running(unsafe { GetCurrentThreadId() });

        let mut motion = Motion::default();
        let (mut drawn, mut spot) = (0, (0, 0, 0.0));
        let (mut moving, mut before, mut idle_since) = (false, Instant::now(), Instant::now());
        loop {
            let clicked = window.pump();
            let (version, card) = {
                let mut state = lock(shared);
                if clicked {
                    if let Some(card) = &mut state.card {
                        card.until = Instant::now();
                    }
                }
                (state.version, state.card.clone())
            };
            let now = Instant::now();
            let wanted = card.as_ref().is_some_and(|card| card.until > now);
            if let Some(card) = &card {
                if clicked {
                    if let Some(on_click) = &card.on_click {
                        on_click();
                    }
                }
                if wanted && version != drawn {
                    let screen = screen();
                    window.load(&picture(&mut canvas, card, screen.scale));
                    let (x, y, from) = screen.corner(card.place, card.size);
                    spot = (x, y, from * SLIDE * screen.scale);
                    drawn = version;
                }
            }
            if animated() {
                let passed = if moving { now - before } else { Duration::ZERO };
                moving = motion.step(passed, wanted);
            } else {
                motion.jump(wanted);
                moving = false;
            }
            before = now;
            if wanted || moving {
                window.present(spot.0, spot.1 + (spot.2 * motion.away()).round() as i32, motion.alpha());
                idle_since = now;
            } else {
                window.hide();
            }
            if moving {
                next_frame();
            } else if let (true, Some(card)) = (wanted, &card) {
                wait(card.until - now);
            } else if idle_since.elapsed() < REST {
                wait(REST - idle_since.elapsed());
            } else {
                let mut state = lock(shared);
                // A card that came in just now has a thread: this one.
                if state.version == version {
                    state.thread = Thread::None;
                    state.card = None;
                    return;
                }
            }
        }
    }

    /// Until a message comes, or `time` has passed.
    fn wait(time: Duration) {
        // Rounded up, or the last millisecond would be spent going round.
        let time = time.as_millis().min(60_000) as u32 + 1;
        // SAFETY: waits for no handles, only for messages.
        unsafe { MsgWaitForMultipleObjectsEx(0, std::ptr::null(), time, QS_ALLINPUT, MWMO_INPUTAVAILABLE) };
    }

    /// Until the desktop has been drawn once more.
    fn next_frame() {
        let start = Instant::now();
        // SAFETY: no arguments; it fails where nothing composes the desktop.
        let flushed = unsafe { DwmFlush() } >= 0;
        if !flushed || start.elapsed() < Duration::from_millis(1) {
            std::thread::sleep(Duration::from_millis(8));
        }
    }

    /// Whether Windows' own windows slide and fade: "Animation effects" in its settings.
    fn animated() -> bool {
        let mut on = 1i32;
        // SAFETY: writes the one BOOL it is given.
        let got = unsafe { SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, (&raw mut on).cast(), 0) };
        // Off over Remote Desktop, where the test still has to see it move.
        got == 0 || on != 0 || cfg!(test)
    }

    /// The screen the window in front is on: all of it under a game that
    /// covers it, and without the taskbar otherwise.
    fn screen() -> Screen {
        // SAFETY: each call gets structures of its own to fill, sized as it
        // asks, and a window that is gone by now is an error it returns.
        unsafe {
            let front = GetForegroundWindow();
            let monitor = MonitorFromWindow(front, MONITOR_DEFAULTTOPRIMARY);
            let mut info: MONITORINFO = std::mem::zeroed();
            info.cbSize = std::mem::size_of::<MONITORINFO>() as u32;
            if GetMonitorInfoW(monitor, &mut info) == 0 {
                return Screen { left: 0, top: 0, right: 1920, bottom: 1080, scale: 1.0 };
            }
            let area = if covers(front, &info.rcMonitor) { info.rcMonitor } else { info.rcWork };
            let (mut dpi, mut same) = (96, 96);
            if GetDpiForMonitor(monitor, MDT_EFFECTIVE_DPI, &mut dpi, &mut same) < 0 {
                dpi = 96;
            }
            Screen { left: area.left, top: area.top, right: area.right, bottom: area.bottom, scale: dpi as f32 / 96.0 }
        }
    }

    /// Whether `window` takes up the whole of `monitor`, and is not the desktop, which does too.
    fn covers(window: HWND, monitor: &RECT) -> bool {
        let mut rect = RECT { left: 0, top: 0, right: 0, bottom: 0 };
        let mut class = [0u16; 32];
        // SAFETY: writes the RECT, and no more of the name than there is room for.
        let length = unsafe {
            if window.is_null() || GetWindowRect(window, &mut rect) == 0 {
                return false;
            }
            GetClassNameW(window, class.as_mut_ptr(), class.len() as i32)
        };
        let class = String::from_utf16_lossy(&class[..length.max(0) as usize]);
        let all = rect.left <= monitor.left && rect.top <= monitor.top && rect.right >= monitor.right && rect.bottom >= monitor.bottom;
        all && !["Progman", "WorkerW"].contains(&class.as_str())
    }

    /// A layered window and the picture in it. Made, used and destroyed on one thread.
    struct Window {
        hwnd: HWND,
        dc: HDC,
        bitmap: HBITMAP,
        /// The bitmap's pixels: blue, green, red and alpha.
        bits: *mut u8,
        /// What `dc` came with, to be put back before it goes.
        old: HGDIOBJ,
        size: SIZE,
        shown: bool,
    }

    impl Window {
        fn new(clickable: bool) -> Option<Window> {
            /// A label that wants clicks. One that does not says it is not
            /// there at all when asked what is under the mouse.
            const SS_NOTIFY: u32 = 0x0100;
            let class: Vec<u16> = "STATIC\0".encode_utf16().collect();
            let style = WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST;
            let (style, notify) = if clickable { (style, SS_NOTIFY) } else { (style | WS_EX_TRANSPARENT, 0) };
            // SAFETY: a hidden window of a class Windows has, with no parent or data.
            unsafe {
                let nothing = std::ptr::null_mut();
                let hwnd = CreateWindowExW(style, class.as_ptr(), std::ptr::null(), WS_POPUP | notify, 0, 0, 0, 0, nothing, nothing, nothing, std::ptr::null());
                if hwnd.is_null() {
                    return None;
                }
                let dc = CreateCompatibleDC(nothing);
                if dc.is_null() {
                    DestroyWindow(hwnd);
                    return None;
                }
                Some(Window { hwnd, dc, bitmap: nothing, bits: std::ptr::null_mut(), old: nothing, size: SIZE { cx: 0, cy: 0 }, shown: false })
            }
        }

        /// Take the messages that have come. True if the window was clicked.
        fn pump(&self) -> bool {
            let mut clicked = false;
            // SAFETY: a zeroed MSG is a valid one, and each is used before the next.
            unsafe {
                let mut message: MSG = std::mem::zeroed();
                while PeekMessageW(&mut message, std::ptr::null_mut(), 0, 0, PM_REMOVE) != 0 {
                    clicked |= message.hwnd == self.hwnd && message.message == WM_LBUTTONUP;
                    DispatchMessageW(&message);
                }
            }
            clicked
        }

        fn load(&mut self, picture: &Picture) {
            let (width, height) = (picture.width as i32, picture.height as i32);
            // SAFETY: the bitmap is made `width` x `height` at four bytes a
            // pixel, which is the room `bits` points to and what is written;
            // the one before it leaves the DC before it is deleted.
            unsafe {
                if self.size.cx != width || self.size.cy != height {
                    let mut info: BITMAPINFO = std::mem::zeroed();
                    info.bmiHeader = BITMAPINFOHEADER {
                        biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
                        biWidth: width,
                        biHeight: -height, // the first row at the top
                        biPlanes: 1,
                        biBitCount: 32,
                        biCompression: BI_RGB,
                        ..std::mem::zeroed()
                    };
                    let mut bits: *mut c_void = std::ptr::null_mut();
                    let bitmap = CreateDIBSection(self.dc, &info, DIB_RGB_COLORS, &mut bits, std::ptr::null_mut(), 0);
                    if bitmap.is_null() || bits.is_null() {
                        return;
                    }
                    let before = SelectObject(self.dc, bitmap);
                    if self.bitmap.is_null() {
                        self.old = before;
                    } else {
                        DeleteObject(self.bitmap);
                    }
                    self.bitmap = bitmap;
                    self.bits = bits.cast();
                    self.size = SIZE { cx: width, cy: height };
                }
                let into = std::slice::from_raw_parts_mut(self.bits, picture.rgba.len());
                for (to, from) in into.chunks_exact_mut(4).zip(picture.rgba.chunks_exact(4)) {
                    to.copy_from_slice(&[from[2], from[1], from[0], from[3]]);
                }
            }
        }

        /// The picture with its corner at `x`, `y`, and the window over every other.
        fn present(&mut self, x: i32, y: i32, alpha: u8) {
            let blend = BLENDFUNCTION { BlendOp: AC_SRC_OVER as u8, BlendFlags: 0, SourceConstantAlpha: alpha, AlphaFormat: AC_SRC_ALPHA as u8 };
            let (to, from) = (POINT { x, y }, POINT { x: 0, y: 0 });
            // SAFETY: a window and a DC of this thread's own; the structures outlive the calls.
            unsafe {
                UpdateLayeredWindow(self.hwnd, std::ptr::null_mut(), &to, &self.size, self.dc, &from, 0, &blend, ULW_ALPHA);
                if !self.shown {
                    SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOACTIVATE | SWP_NOMOVE | SWP_NOSIZE);
                    ShowWindow(self.hwnd, SW_SHOWNOACTIVATE);
                    self.shown = true;
                }
            }
        }

        fn hide(&mut self) {
            if self.shown {
                // SAFETY: a window of this thread's own.
                unsafe { ShowWindow(self.hwnd, SW_HIDE) };
                self.shown = false;
            }
        }
    }

    impl Drop for Window {
        fn drop(&mut self) {
            // SAFETY: each was made by this window and is let go of once, the
            // bitmap after the DC no longer holds it.
            unsafe {
                DestroyWindow(self.hwnd);
                if !self.bitmap.is_null() {
                    SelectObject(self.dc, self.old);
                    DeleteObject(self.bitmap);
                }
                DeleteDC(self.dc);
            }
        }
    }
}

#[cfg(not(windows))]
mod win {
    pub fn wake(_thread: u32) {}
    pub fn run(shared: &super::Shared, _ctx: &egui::Context) {
        super::lock(shared).thread = super::Thread::None;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const DESK: Screen = Screen { left: 0, top: 0, right: 2560, bottom: 1400, scale: 1.0 };

    #[test]
    fn a_card_keeps_the_same_distance_from_every_edge() {
        let size = vec2(260.0, 84.0);
        for scale in [1.0, 1.5, 2.0] {
            let screen = Screen { scale, ..DESK };
            let seen = |place| {
                let (x, y, _) = screen.corner(place, size);
                let px = |points: f32| points * scale;
                // The card's own edges, inside the room for its shadow.
                let (left, top) = (x as f32 + px(MARGIN), y as f32 + px(MARGIN));
                (left, top, 2560.0 - (left + px(size.x)), 1400.0 - (top + px(size.y)))
            };
            let near = |a: f32, b: f32| (a - b).abs() <= 1.5;
            let edge = EDGE * scale;
            assert!(near(seen(Place::TopLeft).0, edge) && near(seen(Place::TopLeft).1, edge));
            assert!(near(seen(Place::BottomRight).2, edge) && near(seen(Place::BottomRight).3, edge));
            let (left, _, right, bottom) = seen(Place::Bottom);
            assert!(near(left, right) && near(bottom, edge), "{left} {right} {bottom}");
        }
    }

    #[test]
    fn a_card_on_a_second_screen_stays_on_it() {
        let second = Screen { left: -1920, top: 200, right: 0, bottom: 1240, scale: 1.0 };
        for place in [Place::TopLeft, Place::Top, Place::TopRight, Place::BottomLeft, Place::Bottom, Place::BottomRight] {
            let (x, y, from) = second.corner(place, SIZE);
            assert!((-1920..0).contains(&x) && (200..1240).contains(&y), "{place:?} at {x}, {y}");
            assert_eq!(from > 0.0, y > 700, "it comes from the edge it is at");
        }
    }

    #[test]
    fn a_card_comes_in_and_goes_and_then_there_is_nothing_to_do() {
        let frame = Duration::from_millis(7);
        let mut motion = Motion::default();
        let mut frames = 0;
        while motion.step(frame, true) {
            frames += 1;
            assert!(frames < 60);
        }
        assert!((20..=26).contains(&frames), "{frames}");
        assert_eq!((motion.alpha(), motion.away()), (255, 0.0));
        assert!(!motion.step(frame, true));
        motion.step(OUT / 2, false);
        let half = motion.level;
        assert!((half - 0.5).abs() < 0.01);
        // The next one comes while it goes: it turns round from there.
        motion.step(Duration::from_millis(1), true);
        assert!(motion.level > half && motion.level < 0.6);
        while motion.step(frame, false) {}
        assert_eq!(motion.alpha(), 0);
    }

    /// Puts cards on the real screen for a few seconds, to be watched:
    /// `cargo test -- --ignored on_the_screen`. The window in front stays in front.
    #[cfg(windows)]
    #[test]
    #[ignore]
    fn on_the_screen() {
        use windows_sys::Win32::UI::WindowsAndMessaging::GetForegroundWindow;
        // SAFETY: no arguments, cannot fail.
        let front = || unsafe { GetForegroundWindow() } as usize;
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let _ = ctx.run(egui::RawInput::default(), |_| {});
        let overlay = Overlay::new(false);
        let before = front();
        for (place, text) in [(Place::Bottom, "400 DPI"), (Place::Bottom, "800 DPI"), (Place::TopRight, "1600 DPI")] {
            let draw = move |ui: &mut egui::Ui| {
                ui.label(egui::RichText::new(text).font(theme::heavy(22.0)));
            };
            overlay.show(&ctx, Card { size: SIZE, place, until: Instant::now() + Duration::from_millis(900), padding: Margin::symmetric(18, 12), draw: Arc::new(draw), on_click: None });
            let shown = Instant::now();
            while shown.elapsed() < Duration::from_millis(600) {
                assert_eq!(front(), before, "a card took the keyboard");
                std::thread::sleep(Duration::from_millis(2));
            }
        }
        std::thread::sleep(Duration::from_millis(900));
        assert_eq!(front(), before);
    }

    #[test]
    fn a_picture_has_the_card_in_the_middle_and_nothing_at_its_corners() {
        let card = Card { size: SIZE, place: Place::Bottom, until: Instant::now(), padding: Margin::same(12), draw: Arc::new(|_| {}), on_click: None };
        let picture = picture(&mut Canvas::new(egui::FontDefinitions::default()), &card, 1.0);
        let pixel = |x: usize, y: usize| &picture.rgba[(y * picture.width + x) * 4..][..4];
        assert_eq!((picture.width, picture.height), (304, 128));
        assert_eq!(pixel(0, 0), [0; 4]);
        assert_eq!(pixel(152, 64), [SURFACE.r(), SURFACE.g(), SURFACE.b(), 255]);
        let shadow = pixel(152, 112);
        assert!(shadow[3] > 0 && shadow[3] < 200 && shadow[0] == 0, "{shadow:?}");
    }
}
