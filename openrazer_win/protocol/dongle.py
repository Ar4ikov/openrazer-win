"""Settings of a HyperSpeed Gen-2 wireless receiver not in upstream OpenRazer.

Class 0x07 of the control protocol.  The three indicator LEDs (07/95 read,
07/15 write) come from upstream through the recipe table; what is here is the
link quality read, 07/96, checked on a Viper V4 Pro's dongle by rztray (MIT,
protocol.md section 3.12) and read on the reporter's own dongle as 4 (green).
"""
from __future__ import annotations

from .report import RazerReport

COMMAND_CLASS = 0x07

#: Read with 0x80 added: 1 red, 2 orange, 3 yellow, 4 green.
LINK_QUALITY = 0x96
LINK_QUALITY_RANGE = (1, 4)

#: The mode codes of the three indicator LEDs (upstream razerchromacommon.c).
LED_MODES = {'off': 0, 'battery': 1, 'link': 2, 'polling': 3, 'dpi': 4}
LED_CHOICES = tuple(LED_MODES)


def link_quality_request() -> RazerReport:
    return RazerReport(COMMAND_CLASS, LINK_QUALITY | 0x80, 0x01)
