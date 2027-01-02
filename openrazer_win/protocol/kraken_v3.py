"""The Kraken V3's lighting, 1532:0549 (issue #77).

A Kraken by name only.  The older ones expose their lighting controller's RAM
(:mod:`openrazer_win.protocol.kraken`); this one is told what to show in one
13-byte output report, id 0x40, which the kernel driver sends as SET_REPORT to
interface 3::

    40 01 01 0F  00 00                    dark
    40 01 01 0F  01 01  R G B             static
    40 01 01 0F  02 00                    breathing, random colours
    40 01 01 0F  02 01  R G B             breathing, one colour
    40 01 01 0F  02 02  R G B  R G B      breathing, two colours
    40 01 01 0F  03 00                    spectrum
    40 01 00 0F  08                       direct mode: show what 03 sends
    40 03 00  R G B                       the colour for direct mode
    40 02 00 0F  LL                       brightness, 0 to 255

Where this comes from:

- openrazer/openrazer#2999 (open) has every line of it for this product id, and
  its author says they tried it on the headset.
- openrazer/openrazer#2981 (open), for the Kraken V3 HyperSense (1532:0533),
  tried on hardware too, and OpenRGB's RazerKrakenV3Controller, from USB
  captures, agree on the report id and length, the commands, the effect numbers
  and where the colours and the brightness go.
- Only #2999 has breathing in random colours.
- The sources differ over byte 3: 0x0F in #2999, and 0x00 in #2981.  It looks
  like a mask of zones, which is a guess.  0x0F is what was tried on this
  product id, so it is what is sent.

The headset answers none of these and nothing reads them back.  It does answer
the older Krakens' memory read, which is how its firmware version is asked for.
"""
from __future__ import annotations

from typing import Optional, Sequence

#: Only what somebody asked for and #2999 was tried on.  The HyperSense (0x0533)
#: is close, but has byte 3 different.
PRODUCT_IDS = frozenset((0x0549,))

#: The collection to write to, as in the doctor output of issue #77: the
#: headset's volume keys' (Consumer Control), on interface 3.
INTERFACE = 3
USAGE_PAGE = 0x000C

REPORT_ID = 0x40
#: With the report id.  Windows wants the collection's longest report (62
#: bytes) whichever one is sent; the channel pads it.
REPORT_SIZE = 13

#: The pause after each report, from #2981; #2999 makes none.
SETTLE_SECONDS = 0.015

BRIGHTNESS_MAX = 255

#: Byte 3: which lights, most likely (see above).
LIGHTS = 0x0F


class Command:
    """Byte 1."""

    EFFECT = 0x01
    BRIGHTNESS = 0x02
    COLOUR = 0x03


class Effect:
    """Byte 4 of the effect command."""

    NONE = 0x00
    STATIC = 0x01
    BREATHING = 0x02
    SPECTRUM = 0x03
    DIRECT = 0x08


def _report(*values: int) -> bytes:
    return bytes((REPORT_ID,) + values).ljust(REPORT_SIZE, b'\x00')


def _effect(effect: int, colours: Sequence[Sequence[int]] = ()) -> bytes:
    """An effect and its colours, as many as byte 5 says."""
    flat = [value for colour in colours for value in tuple(colour)[:3]]
    return _report(Command.EFFECT, 0x01, LIGHTS, effect, len(colours), *flat)


def none() -> bytes:
    return _effect(Effect.NONE)


def static(colour: Sequence[int]) -> bytes:
    return _effect(Effect.STATIC, [colour])


def spectrum() -> bytes:
    return _effect(Effect.SPECTRUM)


def breathing(colours: Sequence[Sequence[int]] = ()) -> bytes:
    """Random colours when given none, otherwise one or two."""
    if len(colours) > 2:
        raise ValueError('the Kraken V3 breathes in two colours at most')
    return _effect(Effect.BREATHING, colours)


def direct_mode() -> bytes:
    """Show what :func:`direct_colour` sends, until another effect is set."""
    return _report(Command.EFFECT, 0x00, LIGHTS, Effect.DIRECT)


def direct_colour(colour: Sequence[int]) -> bytes:
    """The one light's colour; the controller has a single LED (OpenRGB)."""
    return _report(Command.COLOUR, 0x00, *tuple(colour)[:3])


def brightness(level: int) -> bytes:
    if not 0 <= level <= BRIGHTNESS_MAX:
        raise ValueError('brightness goes from 0 to {0}'.format(BRIGHTNESS_MAX))
    return _report(Command.BRIGHTNESS, 0x00, LIGHTS, level)


# -- firmware version ---------------------------------------------------------

#: The older Krakens' request and the input report it is answered with.
READ_REPORT_ID = 0x04
REPLY_REPORT_ID = 0x05
_READ_EEPROM = 0x20
_FIRMWARE_ADDRESS = 0x0030
_FIRMWARE_LENGTH = 2


def read_firmware() -> bytes:
    return bytes((READ_REPORT_ID, _READ_EEPROM, _FIRMWARE_LENGTH,
                  _FIRMWARE_ADDRESS >> 8, _FIRMWARE_ADDRESS & 0xFF))


def is_reply(report: bytes) -> bool:
    """By its id alone: the headset sends 23 bytes, which Windows pads to 62."""
    return len(report) > 2 and report[0] == REPLY_REPORT_ID


def firmware(reply: bytes) -> Optional[str]:
    """``v20.10`` from ``05 20 10 ..``: the kernel driver prints the two in hex."""
    if not any(reply[1:3]):
        return None
    return 'v{0:x}.{1:x}'.format(reply[1], reply[2])
