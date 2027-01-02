//! Where each key of a Razer keyboard physically is.
//!
//! Razer keyboards address their LEDs as a matrix of rows and columns; a full
//! size board is 6 x 22, with the numpad in the last columns and M1-M5 in
//! column 0 on boards that have macro keys.  The matrix says nothing about
//! the size or place of a key, so this table does, in key units (1u = one
//! letter key), for the standard full-size board.  Smaller boards use the
//! same matrix positions, so clipping the table to their columns gives a
//! tenkeyless board, and so on.

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct KeyCap {
    pub row: u8,
    pub col: u8,
    pub x: f32,
    pub y: f32,
    pub w: f32,
    pub h: f32,
    pub label: &'static str,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, serde::Serialize, serde::Deserialize)]
pub enum Variant {
    /// The long left Shift and the backslash above Enter.
    Ansi,
    /// The tall Enter and an extra key beside a short left Shift.
    Iso,
}

#[derive(Clone, Debug, Default)]
pub struct Layout {
    pub keys: Vec<KeyCap>,
    pub width: f32,
    pub height: f32,
}

/// `(row, column, x, y, width, height, label)` for keys every board shares.
#[rustfmt::skip]
const COMMON: &[(u8, u8, f32, f32, f32, f32, &str)] = &[
    (0, 1, 0.0, 0.0, 1.0, 1.0, "Esc"),
    (0, 3, 2.0, 0.0, 1.0, 1.0, "F1"), (0, 4, 3.0, 0.0, 1.0, 1.0, "F2"), (0, 5, 4.0, 0.0, 1.0, 1.0, "F3"), (0, 6, 5.0, 0.0, 1.0, 1.0, "F4"),
    (0, 7, 6.5, 0.0, 1.0, 1.0, "F5"), (0, 8, 7.5, 0.0, 1.0, 1.0, "F6"), (0, 9, 8.5, 0.0, 1.0, 1.0, "F7"), (0, 10, 9.5, 0.0, 1.0, 1.0, "F8"),
    (0, 11, 11.0, 0.0, 1.0, 1.0, "F9"), (0, 12, 12.0, 0.0, 1.0, 1.0, "F10"), (0, 13, 13.0, 0.0, 1.0, 1.0, "F11"), (0, 14, 14.0, 0.0, 1.0, 1.0, "F12"),
    (0, 15, 15.25, 0.0, 1.0, 1.0, "PrtSc"), (0, 16, 16.25, 0.0, 1.0, 1.0, "ScrLk"), (0, 17, 17.25, 0.0, 1.0, 1.0, "Pause"),

    (1, 1, 0.0, 1.25, 1.0, 1.0, "`"), (1, 2, 1.0, 1.25, 1.0, 1.0, "1"), (1, 3, 2.0, 1.25, 1.0, 1.0, "2"), (1, 4, 3.0, 1.25, 1.0, 1.0, "3"),
    (1, 5, 4.0, 1.25, 1.0, 1.0, "4"), (1, 6, 5.0, 1.25, 1.0, 1.0, "5"), (1, 7, 6.0, 1.25, 1.0, 1.0, "6"), (1, 8, 7.0, 1.25, 1.0, 1.0, "7"),
    (1, 9, 8.0, 1.25, 1.0, 1.0, "8"), (1, 10, 9.0, 1.25, 1.0, 1.0, "9"), (1, 11, 10.0, 1.25, 1.0, 1.0, "0"), (1, 12, 11.0, 1.25, 1.0, 1.0, "-"),
    (1, 13, 12.0, 1.25, 1.0, 1.0, "="), (1, 14, 13.0, 1.25, 2.0, 1.0, "Backspace"),
    (1, 15, 15.25, 1.25, 1.0, 1.0, "Ins"), (1, 16, 16.25, 1.25, 1.0, 1.0, "Home"), (1, 17, 17.25, 1.25, 1.0, 1.0, "PgUp"),
    (1, 18, 18.5, 1.25, 1.0, 1.0, "Num"), (1, 19, 19.5, 1.25, 1.0, 1.0, "/"), (1, 20, 20.5, 1.25, 1.0, 1.0, "*"), (1, 21, 21.5, 1.25, 1.0, 1.0, "-"),

    (2, 1, 0.0, 2.25, 1.5, 1.0, "Tab"), (2, 2, 1.5, 2.25, 1.0, 1.0, "Q"), (2, 3, 2.5, 2.25, 1.0, 1.0, "W"), (2, 4, 3.5, 2.25, 1.0, 1.0, "E"),
    (2, 5, 4.5, 2.25, 1.0, 1.0, "R"), (2, 6, 5.5, 2.25, 1.0, 1.0, "T"), (2, 7, 6.5, 2.25, 1.0, 1.0, "Y"), (2, 8, 7.5, 2.25, 1.0, 1.0, "U"),
    (2, 9, 8.5, 2.25, 1.0, 1.0, "I"), (2, 10, 9.5, 2.25, 1.0, 1.0, "O"), (2, 11, 10.5, 2.25, 1.0, 1.0, "P"), (2, 12, 11.5, 2.25, 1.0, 1.0, "["),
    (2, 13, 12.5, 2.25, 1.0, 1.0, "]"),
    (2, 15, 15.25, 2.25, 1.0, 1.0, "Del"), (2, 16, 16.25, 2.25, 1.0, 1.0, "End"), (2, 17, 17.25, 2.25, 1.0, 1.0, "PgDn"),
    (2, 18, 18.5, 2.25, 1.0, 1.0, "7"), (2, 19, 19.5, 2.25, 1.0, 1.0, "8"), (2, 20, 20.5, 2.25, 1.0, 1.0, "9"), (2, 21, 21.5, 2.25, 1.0, 2.0, "+"),

    (3, 1, 0.0, 3.25, 1.75, 1.0, "Caps"), (3, 2, 1.75, 3.25, 1.0, 1.0, "A"), (3, 3, 2.75, 3.25, 1.0, 1.0, "S"), (3, 4, 3.75, 3.25, 1.0, 1.0, "D"),
    (3, 5, 4.75, 3.25, 1.0, 1.0, "F"), (3, 6, 5.75, 3.25, 1.0, 1.0, "G"), (3, 7, 6.75, 3.25, 1.0, 1.0, "H"), (3, 8, 7.75, 3.25, 1.0, 1.0, "J"),
    (3, 9, 8.75, 3.25, 1.0, 1.0, "K"), (3, 10, 9.75, 3.25, 1.0, 1.0, "L"), (3, 11, 10.75, 3.25, 1.0, 1.0, ";"), (3, 12, 11.75, 3.25, 1.0, 1.0, "'"),
    (3, 18, 18.5, 3.25, 1.0, 1.0, "4"), (3, 19, 19.5, 3.25, 1.0, 1.0, "5"), (3, 20, 20.5, 3.25, 1.0, 1.0, "6"),

    (4, 3, 2.25, 4.25, 1.0, 1.0, "Z"), (4, 4, 3.25, 4.25, 1.0, 1.0, "X"), (4, 5, 4.25, 4.25, 1.0, 1.0, "C"), (4, 6, 5.25, 4.25, 1.0, 1.0, "V"),
    (4, 7, 6.25, 4.25, 1.0, 1.0, "B"), (4, 8, 7.25, 4.25, 1.0, 1.0, "N"), (4, 9, 8.25, 4.25, 1.0, 1.0, "M"), (4, 10, 9.25, 4.25, 1.0, 1.0, ","),
    (4, 11, 10.25, 4.25, 1.0, 1.0, "."), (4, 12, 11.25, 4.25, 1.0, 1.0, "/"), (4, 14, 12.25, 4.25, 2.75, 1.0, "Shift"),
    (4, 16, 16.25, 4.25, 1.0, 1.0, "↑"),
    (4, 18, 18.5, 4.25, 1.0, 1.0, "1"), (4, 19, 19.5, 4.25, 1.0, 1.0, "2"), (4, 20, 20.5, 4.25, 1.0, 1.0, "3"), (4, 21, 21.5, 4.25, 1.0, 2.0, "Enter"),

    (5, 1, 0.0, 5.25, 1.25, 1.0, "Ctrl"), (5, 2, 1.25, 5.25, 1.25, 1.0, "Win"), (5, 3, 2.5, 5.25, 1.25, 1.0, "Alt"),
    (5, 7, 3.75, 5.25, 6.25, 1.0, ""), (5, 11, 10.0, 5.25, 1.25, 1.0, "Alt"), (5, 12, 11.25, 5.25, 1.25, 1.0, "Fn"),
    (5, 13, 12.5, 5.25, 1.25, 1.0, "Menu"), (5, 14, 13.75, 5.25, 1.25, 1.0, "Ctrl"),
    (5, 15, 15.25, 5.25, 1.0, 1.0, "←"), (5, 16, 16.25, 5.25, 1.0, 1.0, "↓"), (5, 17, 17.25, 5.25, 1.0, 1.0, "→"),
    (5, 19, 18.5, 5.25, 2.0, 1.0, "0"), (5, 20, 20.5, 5.25, 1.0, 1.0, "."),
];

#[rustfmt::skip]
const ANSI: &[(u8, u8, f32, f32, f32, f32, &str)] = &[
    (2, 14, 13.5, 2.25, 1.5, 1.0, "\\"),
    (3, 14, 12.75, 3.25, 2.25, 1.0, "Enter"),
    (4, 1, 0.0, 4.25, 2.25, 1.0, "Shift"),
];

#[rustfmt::skip]
const ISO: &[(u8, u8, f32, f32, f32, f32, &str)] = &[
    (3, 13, 12.75, 3.25, 1.0, 1.0, "#"),
    (3, 14, 13.75, 2.25, 1.25, 2.0, "Enter"),
    (4, 1, 0.0, 4.25, 1.25, 1.0, "Shift"),
    (4, 2, 1.25, 4.25, 1.0, 1.0, "\\"),
];

/// Where the lights past a board's keys are, and which way they are numbered.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Place {
    /// Down the left side of the keys.
    Left,
    /// Up the right side of the keys.
    Right,
    /// Round the front, below the keys, from the left to the right.
    Front,
}

/// A run of LEDs in one matrix row: `count` of them from column `first`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Run {
    pub row: u8,
    pub first: u8,
    pub count: u8,
    pub place: Place,
    /// How many of them are on each side before the run turns a corner,
    /// with one LED in the corner itself; 0 for a run with no corners.
    pub side: u8,
}

/// Where a board's matrix is not the standard one.
///
/// The BlackWidow V4 and V4 Pro put a column of their own before Esc: the
/// dial (or M6) and the macro keys are in column 1, and every other key is a
/// column later than on any other board.  Their media keys are in the
/// matrix too, and rows 6 and 7 are the underglow.  The BlackWidow V3 Pro
/// has no macro column, so Esc is in column 0 and every key a column earlier;
/// so have the Huntsman V2, the DeathStalker V2 and the BlackWidow V4
/// Tenkeyless, as OpenRGB lays them out, some with a gap in a row.
#[derive(Debug)]
pub struct Board {
    /// First matrix row of the six ordinary key rows, below any top controls.
    pub first_key_row: u8,
    /// Parts of a row that move left one column (standard row, first, last).
    pub left: &'static [(u8, u8, u8)],
    /// How many columns later than usual the keys start.
    pub shift: i8,
    /// Rows with a gap: `(row, column)`, from which standard column on the
    /// keys of that row are where every other board has them.
    pub back: &'static [(u8, u8)],
    /// Keys of the standard layout the board has no light for.
    pub unlit: &'static [(u8, u8)],
    /// The macro keys: their matrix column, the key above them and their
    /// names from the top.
    pub macros: Option<(u8, &'static str, [&'static str; 5])>,
    /// Keys of its own, as `COMMON` has them: placed from Esc, matrix columns as they are.
    pub extra: &'static [(u8, u8, f32, f32, f32, f32, &'static str)],
    /// The lights past the keys.  Cells of those rows in no run are not wired.
    pub runs: &'static [Run],
    /// Where the logo is in the matrix.
    pub logo: Logo,
}

/// Where a board's logo lights, in its matrix.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Logo {
    /// At row 0, column 20, as on most boards.
    Usual,
    At(u8, u8),
    /// Not in the matrix: that cell, if anything, is a key.
    Unlit,
}

impl Logo {
    pub fn cell(self) -> Option<(u8, u8)> {
        match self {
            Logo::Usual => Some((0, 20)),
            Logo::At(row, col) => Some((row, col)),
            Logo::Unlit => None,
        }
    }
}

/// Previous, play, next and mute, over the numpad.
#[rustfmt::skip]
const MEDIA_KEYS: &[(u8, u8, f32, f32, f32, f32, &str)] = &[
    (0, 19, 18.6, 0.05, 0.9, 0.9, "Prev"), (0, 20, 19.55, 0.05, 0.9, 0.9, "Play"),
    (0, 21, 20.5, 0.05, 0.9, 0.9, "Next"), (0, 22, 21.45, 0.05, 0.9, 0.9, "Mute"),
];

/// The same on the BlackWidow V3 Pro, where the last is the dial.
#[rustfmt::skip]
const V3_PRO_MEDIA_KEYS: &[(u8, u8, f32, f32, f32, f32, &str)] = &[
    (0, 18, 18.87, 0.14, 0.72, 0.72, "Prev"), (0, 19, 19.87, 0.14, 0.72, 0.72, "Play"),
    (0, 20, 20.88, 0.14, 0.72, 0.72, "Next"), (0, 21, 22.1, -0.05, 1.1, 1.1, "Mute"),
];

/// The Huntsman V2's, a column nearer than the BlackWidow V4's.
#[rustfmt::skip]
const HUNTSMAN_V2_MEDIA_KEYS: &[(u8, u8, f32, f32, f32, f32, &str)] = &[
    (0, 17, 18.6, 0.05, 0.9, 0.9, "Prev"), (0, 18, 19.55, 0.05, 0.9, 0.9, "Play"),
    (0, 19, 20.5, 0.05, 0.9, 0.9, "Next"), (0, 20, 21.45, 0.05, 0.9, 0.9, "Mute"),
];

const SIDE_GLOW: [Run; 2] = [Run { row: 6, first: 0, count: 9, place: Place::Left, side: 0 }, Run { row: 6, first: 9, count: 9, place: Place::Right, side: 0 }];

/// As its owner's photo of it shows (issue #36), with every key of Studio's
/// layout lit but two; the media keys and the logo are where OpenRGB has them.
static BLACKWIDOW_V3_PRO: Board = Board { extra: V3_PRO_MEDIA_KEYS, logo: Logo::At(3, 14), ..NO_MACRO_COLUMN };

/// A board whose Esc is in column 0, as OpenRGB has it: nothing past the
/// keys, and no logo in the matrix.
const NO_MACRO_COLUMN: Board = Board { first_key_row: 0, left: &[], shift: -1, back: &[], unlit: &[], macros: None, extra: &[], runs: &[], logo: Logo::Unlit };

static HUNTSMAN_V2: Board = Board { extra: HUNTSMAN_V2_MEDIA_KEYS, ..NO_MACRO_COLUMN };

/// The Huntsman V2 Tenkeyless, and the DeathStalker V2 Pro.
static PLAIN_NO_MACRO_COLUMN: Board = NO_MACRO_COLUMN;

/// Backspace is where other boards have it, and so the keys past it.
static DEATHSTALKER_V2: Board = Board { back: &[(1, 14)], ..NO_MACRO_COLUMN };

/// No light over Print Screen, Scroll Lock and Pause.
static DEATHSTALKER_V2_PRO_TKL: Board = Board { unlit: &[(0, 15), (0, 16), (0, 17)], ..NO_MACRO_COLUMN };

/// From F9, Insert, Delete, the up arrow and the space bar on, the keys are
/// where other boards have them.
static BLACKWIDOW_V4_TKL: Board = Board { back: &[(0, 11), (1, 15), (2, 15), (4, 15), (5, 6)], ..NO_MACRO_COLUMN };

/// Illuminated buttons on the full-size Low-profile, relative to Esc.
#[rustfmt::skip]
const LOW_PROFILE_CONTROLS: &[(u8, u8, f32, f32, f32, f32, &str)] = &[
    (0, 2, 2.1, -1.05, 0.8, 0.8, "M1"), (0, 3, 3.1, -1.05, 0.8, 0.8, "M2"),
    (0, 4, 4.1, -1.05, 0.8, 0.8, "M3"), (0, 5, 5.1, -1.05, 0.8, 0.8, "M4"),
    (0, 15, 15.35, -1.05, 0.8, 0.8, "Prev"), (0, 16, 16.35, -1.05, 0.8, 0.8, "Play"),
    (0, 17, 17.35, -1.05, 0.8, 0.8, "Next"),
    (1, 18, 18.6, 0.1, 0.8, 0.8, "2.4G"), (1, 19, 19.6, 0.1, 0.8, 0.8, "BT"),
    (1, 20, 20.6, 0.1, 0.8, 0.8, "A*"), (1, 21, 21.6, 0.1, 0.8, 0.8, "Bat"),
];

/// Full-size Low-profile (issue #69). LED tests on the receiver put
/// W and A in the same matrix column, with Space at (6, 6). Match the
/// standard column ranges in openrazer_win/devices/layouts.py.
static BLACKWIDOW_V4_LOW_PROFILE: Board = Board {
    first_key_row: 1,
    extra: LOW_PROFILE_CONTROLS,
    shift: 0,
    left: &[(0, 3, 10), (1, 1, 13), (2, 1, 14), (3, 1, 1), (4, 1, 14), (5, 1, 17), (5, 19, 19)],
    ..NO_MACRO_COLUMN
};

/// The numpad's cells: in the matrix of these tenkeyless boards, and dark.
#[rustfmt::skip]
const NO_NUMPAD: &[(u8, u8)] = &[
    (1, 18), (1, 19), (1, 20), (1, 21), (2, 18), (2, 19), (2, 20), (2, 21), (3, 18), (3, 19), (3, 20),
    (4, 18), (4, 19), (4, 20), (4, 21), (5, 19), (5, 20),
];

/// The same, and Print Screen, Scroll Lock and Pause.
#[rustfmt::skip]
const NO_NUMPAD_OR_PRINT_SCREEN: &[(u8, u8)] = &[
    (0, 15), (0, 16), (0, 17),
    (1, 18), (1, 19), (1, 20), (1, 21), (2, 18), (2, 19), (2, 20), (2, 21), (3, 18), (3, 19), (3, 20),
    (4, 18), (4, 19), (4, 20), (4, 21), (5, 19), (5, 20),
];

/// The Huntsman V3 Pro Tenkeyless, as OpenRGB has it: two buttons and the
/// dial where others have Print Screen and the two after it.  Its 8KHz and
/// Low-profile models are taken to be the same.  The cells are also in
/// openrazer_win/devices/layouts.py.
static HUNTSMAN_V3_PRO_TKL: Board = Board {
    shift: 0,
    unlit: NO_NUMPAD_OR_PRINT_SCREEN,
    extra: &[(0, 15, 15.35, 0.1, 0.8, 0.8, "Game"), (0, 16, 16.35, 0.1, 0.8, 0.8, "Play"), (0, 18, 17.25, 0.0, 1.0, 1.0, "Dial")],
    ..NO_MACRO_COLUMN
};

/// The Huntsman V3 HE Magnetic Tenkeyless: what is over its Insert, Home and
/// Page Up is not known, so those keep their usual names.
static NO_NUMPAD_BOARD: Board = Board { shift: 0, unlit: NO_NUMPAD, ..NO_MACRO_COLUMN };

static BLACKWIDOW_V4: Board = Board {
    first_key_row: 0,
    left: &[],
    shift: 1,
    back: &[],
    unlit: &[],
    macros: Some((1, "M6", ["M5", "M4", "M3", "M2", "M1"])),
    extra: MEDIA_KEYS,
    runs: &SIDE_GLOW,
    logo: Logo::Unlit,
};

static BLACKWIDOW_V4_PRO: Board = Board {
    first_key_row: 0,
    left: &[],
    shift: 1,
    back: &[],
    unlit: &[],
    macros: Some((1, "Dial", ["M5", "M4", "M3", "M2", "M1"])),
    extra: MEDIA_KEYS,
    // Round the wrist rest: three down its left side, one in the corner,
    // twelve along the front, the other corner and three up the right
    // side, as its owner found them (issue #19).
    runs: &[SIDE_GLOW[0], SIDE_GLOW[1], Run { row: 7, first: 0, count: 20, place: Place::Front, side: 3 }],
    logo: Logo::Unlit,
};

/// What is particular to the board with this USB product id.
pub fn board(pid: u64) -> Option<&'static Board> {
    match pid {
        // On the cable, and on its receiver.
        0x025A | 0x025C => Some(&BLACKWIDOW_V3_PRO),
        0x026C => Some(&HUNTSMAN_V2),
        0x026B | 0x0290 | 0x0292 => Some(&PLAIN_NO_MACRO_COLUMN),
        0x0295 => Some(&DEATHSTALKER_V2),
        0x0296 | 0x0298 => Some(&DEATHSTALKER_V2_PRO_TKL),
        0x02C9 | 0x02CC => Some(&BLACKWIDOW_V4_LOW_PROFILE),
        // The BlackWidow V4 Tenkeyless, and its low-profile model.
        0x02D2 | 0x02D4 | 0x02D5 | 0x02D7 => Some(&BLACKWIDOW_V4_TKL),
        0x02A7 | 0x02D0 | 0x02E6 => Some(&HUNTSMAN_V3_PRO_TKL),
        0x02EA => Some(&NO_NUMPAD_BOARD),
        0x0287 => Some(&BLACKWIDOW_V4),
        0x028D => Some(&BLACKWIDOW_V4_PRO),
        _ => None,
    }
}

impl Board {
    /// The matrix column of the key at standard column `col` of `row`, if the
    /// board has a light there.
    pub fn column(&self, row: u8, col: u8) -> Option<u8> {
        if self.unlit.contains(&(row, col)) {
            return None;
        }
        if self.past_gap(row, col) {
            return Some(col);
        }
        if self.moves_left(row, col) {
            return col.checked_sub(1);
        }
        col.checked_add_signed(self.shift)
    }

    /// The standard column of the key at matrix column `col` of `row`.
    pub fn standard(&self, row: u8, col: u8) -> i16 {
        if self.moves_left(row, col.saturating_add(1)) {
            col as i16 + 1
        } else if self.past_gap(row, col) {
            col as i16
        } else {
            col as i16 - self.shift as i16
        }
    }

    fn moves_left(&self, row: u8, col: u8) -> bool {
        self.left.iter().any(|&(r, first, last)| r == row && (first..=last).contains(&col))
    }

    fn past_gap(&self, row: u8, col: u8) -> bool {
        self.back.iter().any(|&(r, from)| r == row && col >= from)
    }

    /// The macro column `gap` left of the board and `width` wide, with the
    /// key above it, in this board's matrix.
    pub fn macro_keys(&self, gap: f32, width: f32, rows: usize) -> Vec<KeyCap> {
        let Some((col, above, names)) = self.macros else { return Vec::new() };
        let mut keys: Vec<KeyCap> = macro_keys(gap, width, rows).into_iter().enumerate().map(|(i, k)| KeyCap { col, label: names[i], ..k }).collect();
        if rows >= 6 && !above.is_empty() {
            keys.push(KeyCap { row: 0, col, x: -gap - width, y: 0.0, w: width, h: 1.0, label: above });
        }
        keys
    }

    /// The board's own keys, on a board of `rows` x `columns`.
    pub fn own_keys(&self, rows: usize, columns: usize) -> Vec<KeyCap> {
        self.extra
            .iter()
            .filter(|(row, col, ..)| rows >= 6 && (*row as usize) < rows && (*col as usize) < columns)
            .map(|&(row, col, x, y, w, h, label)| KeyCap { row, col, x, y, w, h, label })
            .collect()
    }
}

/// M1-M5, `gap` key units left of the board and `width` wide, on keyboards
/// that have them.  Boards differ in both, so the editor looks for them.
pub fn macro_keys(gap: f32, width: f32, rows: usize) -> Vec<KeyCap> {
    const NAMES: [&str; 5] = ["M1", "M2", "M3", "M4", "M5"];
    let shift = if rows == 5 { 1 } else { 0 };
    (0..5u8)
        .filter(|i| ((i + 1 - shift) as usize) < rows)
        .map(|i| KeyCap { row: i + 1 - shift, col: 0, x: -gap - width, y: 1.25 + i as f32, w: width, h: 1.0, label: NAMES[i as usize] })
        .collect()
}

/// The keys of a keyboard whose matrix is `rows` x `columns`.
///
/// A five-row matrix is a board without a function row: its rows are the
/// physical rows below one.  Keys beyond the matrix are left off, so a 6 x 18
/// board comes out tenkeyless.
pub fn keyboard(rows: usize, columns: usize, variant: Variant, macro_column: bool) -> Layout {
    keyboard_on(rows, columns, variant, macro_column, None)
}

/// ... on `board`, where that is not a standard one.  `complete` adds the
/// macro column and the board's own keys; without them it is the keys every
/// board has, to fit onto a photo.
pub fn keyboard_on(rows: usize, columns: usize, variant: Variant, complete: bool, board: Option<&Board>) -> Layout {
    let shift_down = rows == 5;
    let extra = match variant {
        Variant::Ansi => ANSI,
        Variant::Iso => ISO,
    };
    let mut keys: Vec<KeyCap> = Vec::new();
    for &(row, col, x, y, w, h, label) in COMMON.iter().chain(extra) {
        let matrix_row = if shift_down {
            if row == 0 {
                continue;
            }
            row - 1
        } else {
            row + board.map_or(0, |b| b.first_key_row)
        };
        let first = shift_down && row == 1 && col == 1;
        let col = match board {
            Some(board) => match board.column(row, col) {
                Some(col) => col,
                None => continue,
            },
            None => col,
        };
        if matrix_row as usize >= rows || col as usize >= columns {
            continue;
        }
        let label = if first { "Esc" } else { label };
        keys.push(KeyCap { row: matrix_row, col, x, y, w, h, label });
    }
    if complete {
        let lift = if shift_down { 1.25 } else { 0.0 };
        match board {
            Some(board) => {
                keys.extend(board.macro_keys(0.25, 1.0, rows.min(6)).into_iter().map(|k| KeyCap { y: k.y - lift, ..k }));
                keys.extend(board.own_keys(rows, columns));
            }
            None => keys.extend(macro_keys(0.2, 1.0, rows.min(6)).into_iter().map(|k| KeyCap { y: k.y - lift, ..k })),
        }
    }
    normalise(keys)
}

/// `layout` with `keys` added beside it.
pub fn with_keys(layout: &Layout, keys: &[KeyCap]) -> Layout {
    let mut all = layout.keys.clone();
    all.extend_from_slice(keys);
    // Measured as before: the board's own width, which the logo is centred on.
    Layout { keys: all, width: layout.width, height: layout.height }
}

/// Shift the keys so the board starts at 0,0, and measure it.
fn normalise(mut keys: Vec<KeyCap>) -> Layout {
    if keys.is_empty() {
        return Layout::default();
    }
    let left = keys.iter().map(|k| k.x).fold(f32::INFINITY, f32::min);
    let top = keys.iter().map(|k| k.y).fold(f32::INFINITY, f32::min);
    for key in &mut keys {
        key.x -= left;
        key.y -= top;
    }
    let width = keys.iter().map(|k| k.x + k.w).fold(0.0, f32::max);
    let height = keys.iter().map(|k| k.y + k.h).fold(0.0, f32::max);
    Layout { keys, width, height }
}

/// A Razer Tartarus or Orbweaver: four rows of five, a thumb pad and a
/// direction pad, in the positions their matrix gives (upstream's keymaps).
pub fn keypad(rows: usize, columns: usize) -> Layout {
    #[rustfmt::skip]
    const PAD: &[(u8, u8, f32, f32, f32, f32, &str)] = &[
        (0, 0, 0.0, 0.0, 1.0, 1.0, "01"), (0, 1, 1.0, 0.0, 1.0, 1.0, "02"), (0, 2, 2.0, 0.0, 1.0, 1.0, "03"), (0, 3, 3.0, 0.0, 1.0, 1.0, "04"), (0, 4, 4.0, 0.0, 1.0, 1.0, "05"),
        (1, 0, 0.0, 1.0, 1.0, 1.0, "06"), (1, 1, 1.0, 1.0, 1.0, 1.0, "07"), (1, 2, 2.0, 1.0, 1.0, 1.0, "08"), (1, 3, 3.0, 1.0, 1.0, 1.0, "09"), (1, 4, 4.0, 1.0, 1.0, 1.0, "10"),
        (2, 0, 0.0, 2.0, 1.0, 1.0, "11"), (2, 1, 1.0, 2.0, 1.0, 1.0, "12"), (2, 2, 2.0, 2.0, 1.0, 1.0, "13"), (2, 3, 3.0, 2.0, 1.0, 1.0, "14"), (2, 4, 4.0, 2.0, 1.0, 1.0, "15"),
        (3, 0, 0.25, 3.0, 1.0, 1.0, "16"), (3, 1, 1.25, 3.0, 1.0, 1.0, "17"), (3, 2, 2.25, 3.0, 1.0, 1.0, "18"), (3, 3, 3.25, 3.0, 1.0, 1.0, "19"), (3, 4, 4.25, 3.0, 1.0, 1.0, "20"),
        (2, 5, 5.25, 3.25, 1.25, 1.0, "Space"), (1, 5, 5.5, 1.75, 1.0, 1.0, "◀"), (1, 7, 7.0, 1.75, 1.0, 1.0, "▶"),
        (0, 6, 6.25, 1.0, 1.0, 0.75, "▲"), (2, 6, 6.25, 2.5, 1.0, 0.75, "▼"), (2, 7, 7.25, 3.25, 1.0, 1.0, "Mode"),
    ];
    let keys = PAD
        .iter()
        .filter(|(row, col, ..)| (*row as usize) < rows && (*col as usize) < columns)
        .map(|&(row, col, x, y, w, h, label)| KeyCap { row, col, x, y, w, h, label })
        .collect();
    normalise(keys)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn find(layout: &Layout, row: u8, col: u8) -> Option<KeyCap> {
        layout.keys.iter().copied().find(|k| k.row == row && k.col == col)
    }

    #[test]
    fn a_full_size_board_is_twenty_two_and_a_half_keys_wide() {
        let layout = keyboard(6, 22, Variant::Ansi, false);
        assert_eq!(layout.width, 22.5);
        assert_eq!(layout.height, 6.25);
        assert_eq!(find(&layout, 3, 2).unwrap().label, "A");
        assert_eq!(find(&layout, 5, 7).unwrap().w, 6.25);
        assert!(find(&layout, 3, 13).is_none(), "no ISO # key on ANSI");
    }

    #[test]
    fn no_two_keys_overlap_or_share_an_led() {
        for variant in [Variant::Ansi, Variant::Iso] {
            let layout = keyboard(6, 22, variant, true);
            for (i, a) in layout.keys.iter().enumerate() {
                for b in &layout.keys[i + 1..] {
                    assert!((a.row, a.col) != (b.row, b.col), "{a:?} and {b:?} share an LED");
                    let overlap = a.x < b.x + b.w - 0.01 && b.x < a.x + a.w - 0.01 && a.y < b.y + b.h - 0.01 && b.y < a.y + a.h - 0.01;
                    assert!(!overlap, "{a:?} overlaps {b:?}");
                }
            }
        }
    }

    #[test]
    fn a_narrower_matrix_is_a_tenkeyless_board() {
        let layout = keyboard(6, 18, Variant::Ansi, false);
        assert!(layout.keys.iter().all(|k| k.col < 18));
        assert_eq!(layout.width, 18.25);
    }

    #[test]
    fn macro_keys_sit_left_of_the_board() {
        let layout = keyboard(6, 22, Variant::Ansi, true);
        let m1 = find(&layout, 1, 0).unwrap();
        assert_eq!((m1.x, m1.label), (0.0, "M1"));
        assert_eq!(find(&layout, 1, 1).unwrap().x, 1.2);
        assert_eq!(macro_keys(0.3, 0.9, 6)[0].x, -1.2);
    }

    #[test]
    fn a_blackwidow_v4_pro_starts_a_column_late() {
        let board = board(0x028D).unwrap();
        let layout = keyboard_on(8, 23, Variant::Ansi, true, Some(board));
        // What its owner found (issue #19): the dial where Esc usually is,
        // Esc a column on, M5 beside the backtick.
        assert_eq!(find(&layout, 0, 1).unwrap().label, "Dial");
        assert_eq!(find(&layout, 0, 2).unwrap().label, "Esc");
        assert_eq!(find(&layout, 0, 4).unwrap().label, "F1");
        assert_eq!(find(&layout, 1, 1).unwrap().label, "M5");
        assert_eq!(find(&layout, 5, 1).unwrap().label, "M1");
        assert_eq!(find(&layout, 2, 3).unwrap().label, "Q");
        assert_eq!(find(&layout, 5, 8).unwrap().label, "");
        assert_eq!(find(&layout, 5, 21).unwrap().label, ".");
        assert_eq!(find(&layout, 0, 20).unwrap().label, "Play");
        assert!(find(&layout, 0, 3).is_none() && find(&layout, 1, 0).is_none());
        for (i, a) in layout.keys.iter().enumerate() {
            for b in &layout.keys[i + 1..] {
                assert!((a.row, a.col) != (b.row, b.col), "{a:?} and {b:?} share an LED");
            }
        }
        // Nine lights a side, twenty round the wrist rest, each cell once.
        let cells: Vec<(u8, u8)> = board.runs.iter().flat_map(|r| (0..r.count).map(move |i| (r.row, r.first + i))).collect();
        assert_eq!(cells.len(), 38);
        assert!(cells.iter().all(|&(row, col)| row >= 6 && col < 23));
        assert!(super::board(0x0287).unwrap().runs.len() == 2 && super::board(0x0203).is_none());
    }

    #[test]
    fn a_blackwidow_v3_pro_starts_a_column_early() {
        let board = board(0x025A).unwrap();
        let layout = keyboard_on(6, 22, Variant::Iso, true, Some(board));
        // With G and # off and the rest of the standard layout lit, its owner
        // found H, Enter, the first column, F1, the right Shift, the up
        // arrow, AltGr and the numpad's 4, 1 and 0 dark (issue #36): what
        // lights those is what the standard layout left out or has elsewhere.
        for (row, col, label) in [
            (3, 6, "H"), (3, 13, "Enter"), (0, 0, "Esc"), (1, 0, "`"), (2, 0, "Tab"), (3, 0, "Caps"), (4, 0, "Shift"), (5, 0, "Ctrl"),
            (0, 2, "F1"), (4, 13, "Shift"), (4, 15, "↑"), (5, 10, "Alt"), (3, 17, "4"), (4, 17, "1"), (5, 18, "0"), (3, 5, "G"), (3, 12, "#"),
        ] {
            assert_eq!(find(&layout, row, col).map(|k| k.label), Some(label), "{row}·{col}");
        }
        assert_eq!(find(&layout, 0, 19).unwrap().label, "Play");
        assert_eq!(board.logo, Logo::At(3, 14));
        assert!(find(&layout, 3, 14).is_none(), "the logo's own cell");
        assert!(layout.keys.iter().all(|k| k.x >= 0.0), "nothing left of Esc");
        for (i, a) in layout.keys.iter().enumerate() {
            for b in &layout.keys[i + 1..] {
                assert!((a.row, a.col) != (b.row, b.col), "{a:?} and {b:?} share an LED");
            }
        }
    }

    #[test]
    fn other_boards_without_a_macro_column_start_a_column_early() {
        // As OpenRGB has them, which had the BlackWidow V3 Pro right.
        for (pid, columns) in [(0x026C, 22), (0x026B, 18), (0x0290, 22), (0x0292, 22), (0x0295, 22), (0x0296, 17), (0x0298, 17), (0x02D2, 18), (0x02D7, 18)] {
            let board = board(pid).unwrap_or_else(|| panic!("{pid:04X}"));
            let layout = keyboard_on(6, columns, Variant::Ansi, true, Some(board));
            for (row, col, label) in [(0, 0, "Esc"), (1, 0, "`"), (3, 1, "A"), (3, 5, "G"), (5, 0, "Ctrl")] {
                assert_eq!(find(&layout, row, col).map(|k| k.label), Some(label), "{pid:04X} {row}·{col}");
            }
            // The last column of a tenkeyless board was off its matrix.
            assert!(layout.keys.iter().any(|k| k.label == "→"), "{pid:04X}");
            assert!(layout.keys.iter().all(|k| (k.col as usize) < columns));
            for (i, a) in layout.keys.iter().enumerate() {
                for b in &layout.keys[i + 1..] {
                    assert!((a.row, a.col) != (b.row, b.col), "{pid:04X}: {a:?} and {b:?} share an LED");
                }
            }
        }
    }

    #[test]
    fn past_a_gap_in_a_row_the_keys_are_where_they_always_are() {
        let deathstalker = keyboard_on(6, 22, Variant::Ansi, true, board(0x0295));
        assert_eq!(find(&deathstalker, 1, 12).unwrap().label, "=");
        assert_eq!(find(&deathstalker, 1, 14).unwrap().label, "Backspace");
        assert!(find(&deathstalker, 1, 13).is_none());
        let tkl = board(0x02D7).unwrap();
        let layout = keyboard_on(6, 18, Variant::Ansi, true, Some(tkl));
        for (row, col, label) in [
            (0, 9, "F8"), (0, 11, "F9"), (0, 17, "Pause"), (1, 13, "Backspace"), (1, 15, "Ins"), (2, 13, "\\"), (2, 15, "Del"),
            (3, 13, "Enter"), (4, 13, "Shift"), (4, 16, "↑"), (5, 2, "Alt"), (5, 7, ""), (5, 17, "→"),
        ] {
            assert_eq!(find(&layout, row, col).map(|k| k.label), Some(label), "{row}·{col}");
        }
        assert_eq!((tkl.standard(0, 9), tkl.standard(0, 11), tkl.standard(5, 2)), (10, 11, 3));
    }

    #[test]
    fn the_deathstalker_v2_pro_tenkeyless_has_no_print_screen() {
        let layout = keyboard_on(6, 17, Variant::Ansi, true, board(0x0298));
        assert!(!layout.keys.iter().any(|k| ["PrtSc", "ScrLk", "Pause"].contains(&k.label)));
        assert_eq!(find(&layout, 1, 14).unwrap().label, "Ins");
    }

    #[test]
    fn a_tenkeyless_huntsman_v3_pro_has_no_numpad_in_its_wide_matrix() {
        for pid in [0x02A7, 0x02D0, 0x02E6, 0x02EA] {
            let board = board(pid).unwrap();
            let layout = keyboard_on(6, 22, Variant::Ansi, true, Some(board));
            assert!(layout.width < 18.5, "{pid:04X} is {} wide", layout.width);
            for (row, col, label) in [(0, 1, "Esc"), (1, 1, "`"), (3, 2, "A"), (1, 17, "PgUp"), (5, 17, "→"), (5, 7, "")] {
                assert_eq!(find(&layout, row, col).map(|k| k.label), Some(label), "{pid:04X} {row}·{col}");
            }
            assert!(!layout.keys.iter().any(|k| k.label == "Num" || k.row > 0 && k.col > 17), "{pid:04X}");
            assert!(board.logo.cell().is_none());
        }
        let tkl = keyboard_on(6, 22, Variant::Iso, true, board(0x02D0));
        assert_eq!(find(&tkl, 0, 18).unwrap().label, "Dial");
        assert!(!tkl.keys.iter().any(|k| k.label == "PrtSc"));
        for (i, a) in tkl.keys.iter().enumerate() {
            for b in &tkl.keys[i + 1..] {
                assert!((a.row, a.col) != (b.row, b.col), "{a:?} and {b:?} share an LED");
            }
        }
    }

    #[test]
    fn a_standard_board_is_as_it_was() {
        assert_eq!(keyboard(6, 22, Variant::Iso, true).keys, keyboard_on(6, 22, Variant::Iso, true, None).keys);
    }

    #[test]
    fn a_five_row_board_has_no_function_row() {
        let layout = keyboard(5, 15, Variant::Ansi, false);
        let first = find(&layout, 0, 1).unwrap();
        assert_eq!((first.label, first.y), ("Esc", 0.0));
        assert!(layout.keys.iter().all(|k| !(k.label.len() > 1 && k.label.starts_with('F') && k.label[1..].chars().all(|c| c.is_ascii_digit()))));
    }
}
