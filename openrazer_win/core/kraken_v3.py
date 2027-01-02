"""The Kraken V3: one light, and a headset that remembers nothing about it.

Beside :class:`~openrazer_win.core.kraken.KrakenDevice` rather than a kind of
it: it takes other reports (:mod:`openrazer_win.protocol.kraken_v3`).  What it
says it can do has the same shape, so Studio, the Chroma bridge and the command
line treat the two alike.

The lights are not stored in the headset.  openrazer/openrazer#2981 found that
its sibling, the HyperSense, loses them with its power and when the PC sleeps;
this one is taken to do the same.  So both the effect and the brightness are
kept here and sent again when it is found and after a sleep.

Nobody had run any of this on Windows when it was written (issue #77).  What is
not proven is that the headset takes its 13-byte report padded to the 62 bytes
Windows asks for.
"""
from __future__ import annotations

import logging
import time
from typing import Optional, Sequence

from ..devices.database import DeviceInfo
from ..devices.recipes import NotSupported, RecipeTable
from ..hid.base import HidError
from ..protocol import kraken_v3 as protocol
from .device import DeviceError, RazerDevice, _clamp, _rgb_bytes
from .persistence import Persistence
from .transport import ReportChannel

logger = logging.getLogger(__name__)

EFFECTS = ('none', 'static', 'spectrum', 'breath_random', 'breath_single', 'breath_dual',
           'custom')

ZONE = 'backlight'

#: How long the firmware version is waited for.  It is only there to be shown.
FIRMWARE_TIMEOUT = 0.5

#: ``ReportChannel.interrupt`` -> what the log calls it.
PIPES = {False: 'the control pipe (HidD_SetOutputReport)',
         True: 'the interrupt pipe (WriteFile)'}


class KrakenV3Device(RazerDevice):
    """A Kraken V3, on its cable."""

    #: A :class:`ReportChannel`, where other devices have a ``Transport``.
    transport: ReportChannel

    def __init__(self, info: DeviceInfo, channel: ReportChannel,
                 persistence: Optional[Persistence] = None,
                 recipes: Optional[RecipeTable] = None):
        super().__init__(info, channel, persistence, recipes)
        #: Whether a report has gone through, which settles the pipe for good.
        self._pipe_works = False
        #: Whether the headset is showing what the colour command sends.
        self._direct = False
        #: Whether the firmware version was asked for in vain.
        self._firmware_silent = False

    # -- capability model --------------------------------------------------
    def supports(self, attribute: str) -> bool:
        """No recipe applies to it."""
        return False

    def run(self, attribute: str, buf: bytes = b'', require_response: bool = False,
            **variables):
        raise NotSupported(
            '{0} uses a protocol of its own, which has no sysfs recipes'.format(self.name))

    def has_effect(self, effect: str, zone: str = ZONE) -> bool:
        return zone == ZONE and effect in EFFECTS

    def available_effects(self, zone: str = ZONE) -> list:
        return list(EFFECTS) if zone == ZONE else []

    def capabilities(self) -> dict:
        if self._capabilities is None:
            self._capabilities = {
                'name': self.info.name,
                'type': self.info.type,
                'vid': self.info.vid,
                'pid': self.info.pid,
                'image': self.info.image,
                'protocol': 'kraken_v3',
                'zones': {ZONE: {'effects': list(EFFECTS), 'brightness': True}},
                'matrix': False,
                'matrix_dimensions': None,
                'dedicated_macro_keys': False,
                'dpi': False, 'dpi_stages': False, 'max_dpi': None,
                'poll_rate': False, 'supported_poll_rates': [],
                'battery': False, 'idle_time': False,
                'game_mode': False, 'macro_mode': False, 'keyboard_layout': False,
                'keyswitch_optimization': False,
                'scroll_mode': False, 'custom_frame': False, 'software_effects': False,
                'readback': False,
                'transport': {
                    'path': self.transport.info.path,
                    'interface': self.transport.info.interface,
                    'wait_us': int(protocol.SETTLE_SECONDS * 1000000),
                },
            }
        return self._capabilities

    # -- identity ----------------------------------------------------------
    @property
    def serial(self) -> str:
        """The name the other Krakens go by, made of the USB ids.

        The headset has a serial, but an answer that came on one start and not
        on the next would file its settings in two places.
        """
        if self._serial is None:
            self._serial = self._fallback_serial()
        return self._serial

    @property
    def firmware_version(self) -> str:
        """Asked for once: the daemon reads it every time it lists its devices,
        and a headset that does not answer would be waited for each time."""
        with self._lock:
            if self._firmware is None:
                if self._firmware_silent:
                    raise DeviceError('{0} did not say its firmware version'.format(self.name))
                try:
                    reply = self.transport.exchange(protocol.read_firmware(), protocol.is_reply,
                                                    FIRMWARE_TIMEOUT)
                except (HidError, OSError) as error:
                    # Fails at once, so it costs nothing to ask again.  It has
                    # no say in which pipe is used: that is for the lights.
                    raise DeviceError('{0}: {1}'.format(self.name, error)) from error
                version = protocol.firmware(reply) if reply is not None else None
                if version is None:
                    self._firmware_silent = True
                    raise DeviceError('{0} did not say its firmware version'.format(self.name))
                self._firmware = version
            return self._firmware

    def enter_driver_mode(self, keys_handled: bool = False) -> None:
        """It has no driver mode."""

    # -- sending -----------------------------------------------------------
    def _put(self, report: bytes, direct: bool) -> None:
        if direct and not self._direct:
            self.transport.send(protocol.direct_mode())
            time.sleep(protocol.SETTLE_SECONDS)
            self._direct = True
        self.transport.send(report)
        time.sleep(protocol.SETTLE_SECONDS)

    def _send(self, report: bytes, direct: bool = False) -> None:
        """Send a report, in direct mode if `direct`.

        The kernel driver sends these on the control pipe and OpenRGB with a
        plain write; which of the two Windows lets through is for the first
        report to find out.  Once one has worked, a failure means something
        else -- a handle that died while the PC slept, most likely -- and the
        same pipe is tried again with a new one.
        """
        with self._lock:
            tried = self.transport.interrupt
            try:
                self._put(report, direct)
            except (HidError, OSError) as error:
                self._direct = False
                self.transport.interrupt = tried if self._pipe_works else not tried
                try:
                    self._put(report, direct)
                except (HidError, OSError) as second:
                    self._direct = False
                    self.transport.interrupt = tried
                    raise DeviceError('{0}: {1}; then: {2}'.format(
                        self.name, error, second)) from second
                if not self._pipe_works:
                    logger.info('%s did not take a report on %s: %s', self.name, PIPES[tried], error)
            if not self._pipe_works:
                self._pipe_works = True
                logger.info('%s takes its lighting on %s, %d bytes at a time', self.name,
                            PIPES[self.transport.interrupt], self.transport.info.output_length)

    def _effect(self, effect: str, report: bytes, zone: str, colours: Sequence[int] = ()) -> None:
        if zone != ZONE:
            raise NotSupported('{0} has no {1} light'.format(self.name, zone))
        with self._lock:
            self._send(report, direct=effect == 'custom')
            self._direct = effect == 'custom'
        self.persistence.set(self.serial, ZONE, 'effect', effect)
        if colours:
            self.persistence.set(self.serial, ZONE, 'colors', (list(colours) + [0] * 9)[:9])

    # -- effects -----------------------------------------------------------
    def set_none(self, zone: str = ZONE) -> None:
        self._effect('none', protocol.none(), zone)

    def set_spectrum(self, zone: str = ZONE) -> None:
        self._effect('spectrum', protocol.spectrum(), zone)

    def set_static(self, red: int, green: int, blue: int, zone: str = ZONE) -> None:
        colour = _rgb_bytes(red, green, blue)
        self._effect('static', protocol.static(colour), zone, colour)

    def set_breath_random(self, zone: str = ZONE) -> None:
        self._effect('breath_random', protocol.breathing(), zone)

    def set_breath_single(self, red: int, green: int, blue: int, zone: str = ZONE) -> None:
        colour = _rgb_bytes(red, green, blue)
        self._effect('breath_single', protocol.breathing([colour]), zone, colour)

    def set_breath_dual(self, red1: int, green1: int, blue1: int,
                        red2: int, green2: int, blue2: int, zone: str = ZONE) -> None:
        first = _rgb_bytes(red1, green1, blue1)
        second = _rgb_bytes(red2, green2, blue2)
        self._effect('breath_dual', protocol.breathing([first, second]), zone, first + second)

    def set_custom(self, zone: str = ZONE, red: int = 0, green: int = 255,
                   blue: int = 0) -> None:
        """A frame of the host's own, which for one light is a colour."""
        colour = _rgb_bytes(red, green, blue)
        self._effect('custom', protocol.direct_colour(colour), zone, colour)

    # -- brightness --------------------------------------------------------
    def get_brightness(self, zone: str = ZONE) -> float:
        """What was last set; the headset cannot be asked.

        Full for one never set, which is what #2999 starts from.
        """
        state = self.persistence.saved_zone(self.serial, zone) or {}
        level = state.get('brightness')
        return 100.0 if level is None else float(level)

    def set_brightness(self, percent: float, zone: str = ZONE) -> None:
        if zone != ZONE:
            raise NotSupported('{0} has no {1} light'.format(self.name, zone))
        percent = _clamp(float(percent), 0.0, 100.0)
        self._send(protocol.brightness(int(round(percent * protocol.BRIGHTNESS_MAX / 100.0))))
        self.persistence.set(self.serial, ZONE, 'brightness', percent)

    # -- lifecycle ---------------------------------------------------------
    def restore(self) -> None:
        """Send the brightness and the effect last set here, and nothing that was not.

        Raises when the headset cannot be reached, so that the daemon tries
        again: it would stay dark otherwise.  The brightness goes first, as on
        other devices; whether the order matters to this one is not known.
        """
        # It may have lost its power since, and its mode with it.
        self._direct = False
        self._firmware_silent = False
        state = self.persistence.saved_zone(self.serial, ZONE)
        if state is None:
            return
        if state.get('brightness') is not None:
            self.set_brightness(state['brightness'])
        effect = state.get('effect')
        colours = state.get('colors') or [0, 255, 0, 0, 255, 255, 0, 0, 255]
        if effect == 'static':
            self.set_static(*colours[:3])
        elif effect == 'breath_single':
            self.set_breath_single(*colours[:3])
        elif effect == 'breath_dual':
            self.set_breath_dual(*colours[:6])
        elif effect == 'custom':
            self.set_custom(ZONE, *colours[:3])
        elif effect in ('none', 'spectrum', 'breath_random'):
            getattr(self, 'set_' + effect)()
