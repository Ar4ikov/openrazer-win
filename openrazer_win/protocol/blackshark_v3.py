"""The BlackShark V3 family: V3 Pro, V3 and their Xbox editions (issues #39, #68, #72).

A request is the BlackShark V2 HyperSpeed's to the last byte
(:func:`.blackshark.request`), sent to the vendor collection on interface 5.
What comes back differs, and so do most of the registers::

    byte        request          reply            said unasked
    1  status   00               02 = done        02
    8           00               00 (V2: 80)      00
    9  target   80 headset       as asked         00
                00 receiver
    11 kind     00               01               02
    12 count    n                n                n
    13..        data             data             data
    62          XOR of bytes 0 to 61

The headset reports its mute button, battery and link by itself with the same
register number a reply has; only the kind byte tells them apart.  Every data
byte being 0xFF is how the receiver answers for a headset that is switched off.

Nobody here has one of these.  The facts are from a USB capture of a V3 Pro
(1532:0577) in issue #39, and from projects tested on the hardware:
openrazer/openrazer#2794 (057A, 0577, 0576; not merged), HeadsetControl issue
#661 (0577, with frames compared to Synapse's), RiskRunner0/blackshark-linux
(0577, 0A55), iiKovu/blackctl (0A55), Stealthee/Lynapse2 (0577) and
HeyOkay/HaloBattery (0A55 and 0A4E on Windows).  Only facts are taken from
them, no code.

Left out on purpose: register 0x1E, which was the equalizer's switch on the V2
and here chooses between stereo and spatial sound, with the two values swapped
between editions depending on whom one asks; and the microphone's equalizer,
where the sources disagree.
"""
from __future__ import annotations

from typing import Optional, Sequence

from . import blackshark
# The curve is coded as on the V3 X: a sign bit and a size, -6 to 6 dB.
from .blackshark_v3x import (  # noqa: F401
    EQ_FREQUENCIES, EQ_MAX_DB, EQ_MIN_DB, decode_bands, encode_bands,
)
from .blackshark import (  # noqa: F401
    DOMAIN_HEADSET, DOMAIN_LOCAL, REPORT_ID, REPORT_SIZE, USAGE_PAGE, WRITE,
    ProtocolError, Status, Unsupported,
)

#: The receivers, and the headset itself on its cable.
PID_PRO_WIRELESS = 0x0577
PID_PRO_WIRED = 0x0576
PID_V3_WIRELESS = 0x057A
PID_PRO_XBOX_WIRELESS = 0x0A55
PID_PRO_XBOX_WIRED = 0x0A4E
PID_V3_XBOX_WIRELESS = 0x0A58
# The cables of the V3 (0579) and the V3 for Xbox (0A51) are left out: who a
# request on them is for is not settled in any source.
PRODUCT_IDS = frozenset((PID_PRO_WIRELESS, PID_PRO_WIRED, PID_V3_WIRELESS,
                         PID_PRO_XBOX_WIRELESS, PID_PRO_XBOX_WIRED, PID_V3_XBOX_WIRELESS))
WIRED_PRODUCT_IDS = frozenset((PID_PRO_WIRED, PID_PRO_XBOX_WIRED))
PRO_PRODUCT_IDS = frozenset((PID_PRO_WIRELESS, PID_PRO_WIRED,
                             PID_PRO_XBOX_WIRELESS, PID_PRO_XBOX_WIRED))
#: Only read from.  The V3 for Xbox has the same interface and reports as the
#: others (issue #68, openrazer/openrazer#2953), which makes it likely to
#: speak the same way; nobody has had an answer out of one yet.
READ_ONLY_PRODUCT_IDS = frozenset((PID_V3_XBOX_WIRELESS,))

INTERFACE = 5

_STATUS = 1
_LENGTH = 6
_TARGET = 9
_COMMAND = 10
_KIND = 11
_COUNT = 12
_DATA = 13
_CHECKSUM = 62

_REPLY = 0x01
_PUSH = 0x02

#: What stands for every value of a headset that is switched off.
OFF = 0xFF


class Command:
    """The registers, by the id that reads them; with ``WRITE`` set it writes.

    For the headset unless it says otherwise.
    """

    #: Asked of the receiver, four numbers: its own version.
    FIRMWARE = 0x02
    EQ_BANDS = 0x15
    #: Written as 1 before every sidetone level, as Synapse does.
    SIDETONE = 0x18
    SIDETONE_LEVEL = 0x19
    #: Asked of the receiver: whether the headset is there.  The read is from
    #: one source (HeadsetControl), on a V3 Pro.
    LINK = 0x20
    BATTERY = 0x21
    CHARGING = 0x2A
    IDLE_MINUTES = 0x2C
    #: Where the mute button stands.  No source has seen it written.
    MIC_MUTED = 0x55
    EQ_SLOT = 0x60
    EQ_EDIT = 0x61
    DONGLE_LED = 0x66
    #: Written after a changed curve, as in the capture of issue #39;
    #: HeadsetControl finds it makes no difference.
    EQ_COMMIT = 0x6B


#: Reads that name an equalizer slot, which the reply repeats first.
_SLOTTED = frozenset((Command.EQ_BANDS, Command.EQ_SLOT))

#: The factory curves, by the slot each is kept in.
EQ_PRESETS = {'default': 0, 'game': 1, 'movie': 2, 'music': 3, 'esports': 4}
#: Slots 5 to 8 are the user's own.  This port keeps its curve in the first.
CUSTOM_SLOT = 5
LAST_SLOT = 8
EQ_EDIT_BEGIN = 1
EQ_EDIT_END = 2
#: A slot is described by six bytes: slot, type, whether the headset's button
#: stops at it, whether it is the one playing, one unknown, whether it was edited.
EQ_SLOT_LENGTH = 6
EQ_SLOT_ACTIVE = 3

SIDETONE_MAX = 15
#: What sidetone comes on at when the headset was never seen with a level:
#: this port's choice, the middle of the range.
SIDETONE_DEFAULT = 8
BATTERY_MAX = 100
#: What Synapse offers.  0 is never, which the plain V3 does not have
#: (blackctl, Lynapse2); nobody has tried other times.
IDLE_MINUTES = (0, 15, 30, 45, 60)
IDLE_MINUTES_NO_NEVER = (15, 30, 45, 60)

#: What the receiver's light shows; it cannot be put out.  The V2 HyperSpeed
#: counts these from 1, and asks its receiver rather than the headset.
DONGLE_LED_MODES = {'link': 0, 'battery': 1, 'warning': 2}


def request(target: int, command: int, data: Sequence[int] = ()) -> bytes:
    """Build one request.  Synapse numbers none of them, and nor does this."""
    return blackshark.request(0, target, command, data)


def _well_formed(report: bytes, kind: int) -> bool:
    if len(report) < REPORT_SIZE or report[0] != REPORT_ID or report[_KIND] != kind:
        return False
    if report[_COUNT] > blackshark.MAX_PAYLOAD or report[_LENGTH] != 4 + report[_COUNT]:
        return False
    checksum = 0
    for byte in report[:_CHECKSUM]:
        checksum ^= byte
    return report[_CHECKSUM] == checksum


def payload(report: bytes) -> bytes:
    """The data a report carries."""
    return bytes(report[_DATA:_DATA + report[_COUNT]])


def answers(report: bytes, target: int, command: int, data: Sequence[int] = ()) -> bool:
    """Whether `report` is the reply to that request, rather than something
    the headset said by itself or the answer to another program."""
    if not _well_formed(report, _REPLY):
        return False
    if report[_TARGET] != target or report[_COMMAND] != command:
        return False
    if command in _SLOTTED and report[_STATUS] == Status.OK:
        # With the headset off the slot can be 0xFF like the rest of it.
        said = payload(report)
        return said[:1] == bytes(data[:1]) or is_off(said)
    return True


def is_off(data: bytes) -> bool:
    """Whether that is what the receiver says for a headset that is not there.

    All of it has to be 0xFF, but for the slot a question named: one such byte
    in an answer whose other bytes mean something is not the same.
    """
    return bool(data) and set(data[1:] or data) == {OFF}


def push(report: bytes) -> Optional[tuple]:
    """``(register, data)`` of what the headset said unasked, or ``None``."""
    if not _well_formed(report, _PUSH):
        return None
    return report[_COMMAND], payload(report)


def result(report: bytes, command: int) -> bytes:
    """What a reply carries, or the reason it carries nothing.

    Done is 2 here as on the V2 HyperSpeed.  No source has seen another
    status; they are taken to mean the same as there.
    """
    return blackshark.result(report, command)
