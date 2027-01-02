"""A mouse's sensor settings: rotation, lift-off distances and dynamic sensitivity.

Class 0x0B of the control protocol.  Upstream OpenRazer does not implement it;
what is here was read out of a capture of Synapse setting up a Basilisk V4 Pro
(issue #31), and agrees with razerqdhid's notes on the Basilisk V3 and with
other projects' on mice with the same generation of sensor (freenapse,
rztray), which also give the ranges and the reads.  The dynamic sensitivity
commands (0x10/0x11 and their reads) are from rztray's protocol notes, checked
on a Viper V4 Pro on firmware 1.3.
"""
from __future__ import annotations

from typing import Optional, Tuple

from .report import RazerReport

COMMAND_CLASS = 0x0B

#: Commands that set; the read of each is the same with 0x80 added.
STATE, CONFIG, LIFT, ROTATION = 0x03, 0x05, 0x0B, 0x14
DYNAMIC_STATE, DYNAMIC_MODE = 0x10, 0x11

#: How long the arguments of each command are, as Synapse sends them.
SIZES = {STATE: 0x03, CONFIG: 0x0A, LIFT: 0x04, ROTATION: 0x03,
         DYNAMIC_STATE: 0x02, DYNAMIC_MODE: 0x02}

#: The first two arguments of the distance commands: no surface of its own,
#: and the sensor's id.
HEADER = bytes((0x00, 0x04))

#: Kept by the mouse, not just until it is switched off.
VARSTORE = 0x01

#: Lift modes: one distance for both, and one for each.
MODE_SYMMETRIC, MODE_ASYMMETRIC = 0x01, 0x04

#: What Synapse offers, inclusive.  Distances are levels, not millimetres,
#: but for the symmetric one, which is 1 to 3 mm.
ROTATION_RANGE = (-44, 44)
DISTANCE_RANGE = (1, 3)
LIFT_OFF_RANGE = (2, 26)
LANDING_RANGE = (1, 25)

#: Dynamic sensitivity curves, by the code the mouse reports.  ``custom`` is a
#: curve of one's own: the mouse reads it back, but writing one is not here.
DYNAMIC_MODES = {'classic': 0, 'natural': 1, 'jump': 2, 'custom': 3}
DYNAMIC_CHOICES = ('off', 'classic', 'natural', 'jump')


def _within(value, limits: Tuple[int, int], what: str) -> int:
    number = int(value)
    low, high = limits
    if not low <= number <= high:
        raise ValueError('{0} is {1} to {2}, not {3!r}'.format(what, low, high, value))
    return number


def rotation_args(degrees) -> bytes:
    """Rotated by `degrees`; 0 is how the mouse comes."""
    degrees = _within(degrees, ROTATION_RANGE, 'sensor rotation')
    return bytes((VARSTORE, 0x01, degrees & 0xFF))


def distance_steps(distance) -> list:
    """``(command, arguments)`` for one distance, lifting and landing alike."""
    distance = _within(distance, DISTANCE_RANGE, 'lift-off distance')
    return [(STATE, HEADER + b'\x01'),
            (LIFT, HEADER + bytes((MODE_SYMMETRIC, distance - 1)))]


def cutoff_steps(lift_off, landing) -> list:
    """``(command, arguments)`` for a distance each, in Synapse's order."""
    lift_off = _within(lift_off, LIFT_OFF_RANGE, 'lift-off distance')
    landing = _within(landing, LANDING_RANGE, 'landing distance')
    if landing >= lift_off:
        raise ValueError('the landing distance ({0}) has to be below the lift-off distance '
                         '({1})'.format(landing, lift_off))
    return [(STATE, HEADER + b'\x01'),
            (LIFT, HEADER + bytes((MODE_ASYMMETRIC, 0x00))),
            (CONFIG, HEADER + bytes((lift_off - 1, landing - 1)))]


def dynamic_steps(mode) -> list:
    """``(command, arguments)`` for a dynamic sensitivity mode, or off.

    On sends the curve after switching the mode on, as Synapse does; off
    sends only the switch.
    """
    if mode == 'off':
        return [(DYNAMIC_STATE, bytes((VARSTORE, 0)))]
    if mode not in DYNAMIC_CHOICES:
        raise ValueError('dynamic sensitivity is one of {0}, not {1!r}'.format(
            ', '.join(DYNAMIC_CHOICES), mode))
    return [(DYNAMIC_STATE, bytes((VARSTORE, 1))),
            (DYNAMIC_MODE, bytes((VARSTORE, DYNAMIC_MODES[mode])))]


def request(command: int, args: bytes) -> RazerReport:
    """One command as a report; `command` with 0x80 added reads."""
    report = RazerReport(COMMAND_CLASS, command, SIZES[command & 0x7F])
    report.set_arguments(0, args)
    return report


def read_rotation(args: bytes) -> int:
    """Degrees, from the arguments of the rotation's read; 0 when it is off."""
    if not args[1]:
        return 0
    return args[2] - 0x100 if args[2] & 0x80 else args[2]


def read_dynamic_state(args: bytes) -> bool:
    """Whether dynamic sensitivity is on, from its switch's read."""
    return bool(args[1])


def read_dynamic_mode(args: bytes) -> Optional[str]:
    """The curve's name from its read; None when it is one not known here."""
    return next((name for name, code in DYNAMIC_MODES.items() if code == args[1]), None)


def read_lift(args: bytes) -> Tuple[int, int]:
    """``(mode, value)`` from the arguments of the lift mode's read."""
    return args[2], args[3]


def read_cutoff(args: bytes) -> Optional[Tuple[int, int]]:
    """``(lift_off, landing)`` from the arguments of the distances' read.

    The reply has a byte of its own before the two, which the write does not.
    None when they are not distances Synapse would have set.
    """
    lift_off, landing = args[3] + 1, args[4] + 1
    if not (LIFT_OFF_RANGE[0] <= lift_off <= LIFT_OFF_RANGE[1]
            and LANDING_RANGE[0] <= landing < lift_off):
        return None
    return lift_off, landing
