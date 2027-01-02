"""Keyboards whose LED matrix is not laid out like every other Razer board's.

A Razer keyboard's matrix has Esc at row 0, column 1 and M1-M5 down column 0,
and everything here that places a key -- the reactive effects, what a game
draws through Chroma -- counts on it.  The BlackWidow V4 and V4 Pro do not:
column 1 is theirs for the dial (or M6) and the macro keys, numbered from the
bottom, and every other key is one column further on (issue #19).  The
BlackWidow V3 Pro has no macro column at all: Esc is in column 0, and every
other key one column nearer (issue #36).  So have the Huntsman V2, the
DeathStalker V2 and the BlackWidow V4 Tenkeyless, as OpenRGB lays them out;
on some of them a row has a gap, past which the keys are back where every
other board has them.  The tenkeyless Huntsman V3 Pro has its keys where every
other board has them, in a matrix as wide as a full-size one: the numpad's
columns are there and light nothing.
"""
from __future__ import annotations

from typing import Optional, Tuple

#: Full-size Low-profile HyperSpeed (openrazer/openrazer#2700, issue #69).
#: Individual LED tests on 02C9 put Esc at (1, 1), W at (3, 2), A at
#: (4, 2) and Space at (6, 6). Only parts of each row move one column
#: left. Keep these standard column ranges in sync with Studio's layout.rs.
_LOW_PROFILE = (0x02C9, 0x02CC)
_LOW_PROFILE_LEFT = {
    0: ((3, 10),),
    1: ((1, 13),),
    2: ((1, 14),),
    3: ((1, 1),),
    4: ((1, 14),),
    5: ((1, 17), (19, 19)),
}

#: Product id -> how many columns later than usual the keys start.
KEY_COLUMN_SHIFT = {
    0x025A: -1,     # BlackWidow V3 Pro, on the cable
    0x025C: -1,     # BlackWidow V3 Pro, on its receiver
    0x026B: -1,     # Huntsman V2 Tenkeyless
    0x026C: -1,     # Huntsman V2
    0x0287: 1,      # BlackWidow V4
    0x028D: 1,      # BlackWidow V4 Pro
    0x0290: -1,     # DeathStalker V2 Pro, on its receiver
    0x0292: -1,     # DeathStalker V2 Pro, on the cable
    0x0295: -1,     # DeathStalker V2
    0x0296: -1,     # DeathStalker V2 Pro Tenkeyless, on its receiver
    0x0298: -1,     # DeathStalker V2 Pro Tenkeyless, on the cable
    0x02D2: -1,     # BlackWidow V4 Low-profile Tenkeyless, on its receiver
    0x02D4: -1,     # BlackWidow V4 Low-profile Tenkeyless, on the cable
    0x02D5: -1,     # BlackWidow V4 Tenkeyless, on its receiver
    0x02D7: -1,     # BlackWidow V4 Tenkeyless, on the cable
}

#: The rows with a gap: row -> the standard column from which the keys are
#: where every other board has them.  Backspace on the DeathStalker V2; F9,
#: Insert, Delete, the up arrow and the space bar on the V4 Tenkeyless.
_V4_TKL_BACK = {0: 11, 1: 15, 2: 15, 4: 15, 5: 6}
KEYS_BACK_FROM = {
    0x0295: {1: 14},
    0x02D2: _V4_TKL_BACK, 0x02D4: _V4_TKL_BACK, 0x02D5: _V4_TKL_BACK, 0x02D7: _V4_TKL_BACK,
}

#: Keys of the standard matrix a board has no light for.  The DeathStalker V2
#: Pro Tenkeyless has none over Print Screen, Scroll Lock and Pause.
_NO_PRINT_SCREEN = frozenset(((0, 15), (0, 16), (0, 17)))

#: Tenkeyless boards upstream gives a 6 x 22 matrix.  OpenRGB has the Huntsman
#: V3 Pro TKL as 6 x 19, with Esc in column 1, two buttons and a dial over
#: Insert, Home and Page Up, and no Print Screen; the 8KHz and Low-profile
#: models are taken to be the same, which nobody has checked key by key.  What
#: the Huntsman V3 HE Magnetic has there is not known, so it keeps the usual.
_NO_NUMPAD = frozenset((row, column) for row in range(1, 6) for column in range(18, 22))
_HUNTSMAN_V3_PRO_TKL = (0x02A7, 0x02D0, 0x02E6)

KEYS_UNLIT = {0x0296: _NO_PRINT_SCREEN, 0x0298: _NO_PRINT_SCREEN, 0x02EA: _NO_NUMPAD}
KEYS_UNLIT.update((pid, _NO_NUMPAD | _NO_PRINT_SCREEN) for pid in _HUNTSMAN_V3_PRO_TKL)

#: Where the standard matrix has the logo, which is not a key and does not
#: move with them, and product id -> where this board has it, or None for a
#: board with no logo in its matrix.
LOGO = (0, 20)
LOGO_CELLS = {0x025A: (3, 14), 0x025C: (3, 14)}
LOGO_CELLS.update((pid, None) for pid, shift in KEY_COLUMN_SHIFT.items()
                  if shift < 0 and pid not in LOGO_CELLS)
LOGO_CELLS.update((pid, None) for pid in _HUNTSMAN_V3_PRO_TKL + (0x02EA,))

#: The four media keys over the numpad, which these boards have in their
#: matrix where others have nothing.  The volume roller beside them has no
#: light of its own (issue #19): ``None`` keeps a turn of it from lighting
#: the key the standard map has it on.
_MEDIA_KEYS = {
    'MEDIA_BACK': (0, 19), 'MEDIA_PLAY': (0, 20), 'MEDIA_FORWARD': (0, 21),
    'MUTE': (0, 22), 'VOL_UP': None, 'VOL_DOWN': None,
}

#: The BlackWidow V3 Pro's, whose dial does have a light; turning it lights that.
_V3_PRO_KEYS = {
    'MEDIA_BACK': (0, 18), 'MEDIA_PLAY': (0, 19), 'MEDIA_FORWARD': (0, 20),
    'MUTE': (0, 21), 'VOL_UP': (0, 21), 'VOL_DOWN': (0, 21),
}

#: The Huntsman V2's, one column nearer than the V4's.  Whether its dial has
#: a light is not known.
_HUNTSMAN_V2_KEYS = {
    'MEDIA_BACK': (0, 17), 'MEDIA_PLAY': (0, 18), 'MEDIA_FORWARD': (0, 19),
    'MUTE': (0, 20), 'VOL_UP': None, 'VOL_DOWN': None,
}

#: The tenkeyless Huntsman V3 Pro's, from OpenRGB.  Its dial is reported not
#: to light in direct mode on the full-size board (OpenRGB #4598); a cell that
#: lights nothing does no harm, so it is there.
_HUNTSMAN_V3_PRO_TKL_KEYS = {
    'MEDIA_BACK': None, 'MEDIA_PLAY': (0, 16), 'MEDIA_FORWARD': None,
    'MUTE': (0, 18), 'VOL_UP': (0, 18), 'VOL_DOWN': (0, 18),
}

#: Illuminated controls on the top of the full-size Low-profile. The
#: roller itself has no LED. The observed ANSI backslash is above Enter.
_LOW_PROFILE_KEYS = {
    'MEDIA_BACK': (0, 15), 'MEDIA_PLAY': (0, 16), 'MEDIA_FORWARD': (0, 17),
    'MUTE': None, 'VOL_UP': None, 'VOL_DOWN': None, 'BACKSLASH': (3, 13),
}

#: Product id -> keys of its own, by the name a press of them goes by, at the
#: matrix cell they light, or None for a key that lights nothing.  The dial is the V4 Pro's, where the V4 has M6.
BOARD_KEYS = {
    0x025A: dict(_V3_PRO_KEYS),
    0x025C: dict(_V3_PRO_KEYS),
    0x026C: dict(_HUNTSMAN_V2_KEYS),
    0x0287: dict(_MEDIA_KEYS),
    0x028D: dict(_MEDIA_KEYS, DIAL=(0, 1)),
    0x02C9: _LOW_PROFILE_KEYS,
    0x02CC: _LOW_PROFILE_KEYS,
}
BOARD_KEYS.update((pid, _HUNTSMAN_V3_PRO_TKL_KEYS) for pid in _HUNTSMAN_V3_PRO_TKL)


def board_keys(pid: Optional[int]) -> dict:
    """Keys only this board has, or that it has somewhere of its own."""
    return BOARD_KEYS.get(pid, {}) if pid is not None else {}


def key_column_shift(pid: Optional[int]) -> int:
    return KEY_COLUMN_SHIFT.get(pid, 0) if pid is not None else 0


def has_custom_layout(pid: Optional[int]) -> bool:
    return pid in KEY_COLUMN_SHIFT or pid in _LOW_PROFILE or pid in KEYS_UNLIT


def key_cell(pid: Optional[int], row: int, column: int) -> Optional[Tuple[int, int]]:
    """Where the key at ``(row, column)`` of the standard matrix is on `pid`.

    None for a key this board has not got.
    """
    if pid in _LOW_PROFILE:
        if column == 0:
            # M1-M4 are above F1-F4 on this model.
            return (0, row + 1) if 1 <= row <= 4 else None
        if (row, column) == LOGO:
            return None
        # Skip the unused SDK cell just before a shifted run so it
        # cannot share the first key's address.
        for first, last in _LOW_PROFILE_LEFT.get(row, ()):
            if column == first - 1:
                return None
            if first <= column <= last:
                return row + 1, column - 1
        return row + 1, column
    shift = key_column_shift(pid)
    if not shift and pid not in KEYS_UNLIT:
        return row, column
    if (row, column) == LOGO and pid in LOGO_CELLS:
        return LOGO_CELLS[pid]
    if (row, column) in KEYS_UNLIT.get(pid, ()):
        return None
    if column == 0:
        if shift <= 0:
            return None         # no macro column
        # The macro column: M6 or the dial on top, then M5 down to M1.
        return (6 - row if 1 <= row <= 5 else row), shift
    if column >= KEYS_BACK_FROM.get(pid, {}).get(row, column + 1):
        shift = 0               # past the gap in this row
    cell = (row, column + shift)
    return None if cell == LOGO_CELLS.get(pid) else cell    # nothing but the logo is there
