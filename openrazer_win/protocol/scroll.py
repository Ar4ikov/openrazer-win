"""The finer settings of a Basilisk V4 Pro's wheel (issue #41).

Upstream OpenRazer has scroll acceleration and Smart-Reel as switches only.
Synapse also sets how strong each is and which of the wheel's modes its mode
button cycles through.  What is here was read out of Synapse's traffic to a
Basilisk V4 Pro (basilisk-v4-pro-macos, MIT), and agrees with two other open
projects that drive the same generation of mice (secbird, rztray).

Each is ``[store, value]``, two bytes, with the read the same command with
0x80 added; the store is the profile the mouse keeps it in, as for the
switches.
"""
from __future__ import annotations

from typing import Iterable, List

from .report import RazerReport

#: Command class and id of each setting.
ACCELERATION_LEVEL = (0x02, 0x22)
SMART_REEL_LEVEL = (0x02, 0x23)
CYCLED_MODES = (0x15, 0x0B)

SIZE = 0x02

#: Synapse's slider has five stops: low, medium and high are 0, 2 and 4.
LEVEL_RANGE = (0, 4)

#: The wheel's modes (tactile, free spin, tactile with twice the steps), each a
#: bit in what the mode button cycles through.
MODE_BITS = {0: 0x01, 1: 0x02, 2: 0x04}

#: The profile a setting goes to when the mouse does not say which is active.
DEFAULT_STORE = 0x01


def request(command: tuple, store: int, value: int = 0, read: bool = False) -> RazerReport:
    command_class, command_id = command
    report = RazerReport(command_class, command_id | (0x80 if read else 0), SIZE)
    report.set_arguments(0, bytes((store & 0xFF, value & 0xFF)))
    return report


def level(value) -> int:
    """`value` as a level byte, or ValueError for one Synapse does not offer."""
    if type(value) is bool or not isinstance(value, int) or not LEVEL_RANGE[0] <= value <= LEVEL_RANGE[1]:
        raise ValueError('a level is {0} to {1}, not {2!r}'.format(LEVEL_RANGE[0], LEVEL_RANGE[1], value))
    return value


def mask(modes: Iterable) -> int:
    """The mode button's set of modes as a byte; ValueError if it leaves none."""
    modes = list(modes)
    bits = 0
    for mode in modes:
        if type(mode) is bool or mode not in MODE_BITS:
            raise ValueError('the wheel modes are {0}, not {1!r}'.format(sorted(MODE_BITS), mode))
        bits |= MODE_BITS[mode]
    if not bits:
        raise ValueError('the mode button needs at least one mode to switch to')
    return bits


def modes(byte: int) -> List[int]:
    """The modes in a read mask.  A mouse that was never told any reads 0:
    its button then goes through all of them."""
    found = [mode for mode, bit in sorted(MODE_BITS.items()) if byte & bit]
    return found or sorted(MODE_BITS)
