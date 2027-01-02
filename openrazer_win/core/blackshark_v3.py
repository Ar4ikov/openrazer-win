"""The BlackShark V3 family: V3 Pro, V3, and their Xbox editions (issues #39, #68, #72).

Its own class rather than a kind of :class:`~.blackshark.BlackSharkDevice`.  The
requests are the V2 HyperSpeed's, but the registers behind them are not: what
turned the equalizer on there chooses stereo or spatial sound here, so a method
inherited by oversight would change something nobody asked it to.

Three things the sources warn of shape this class:

* **Asking for the battery too often drops the link.**  On the plain V3 a
  question every two seconds made the headset restart (openrazer/openrazer#2794),
  and Studio asks for what is on its page every three.  So answers are kept for
  a while here, and whether the headset is on is never found out by its battery.
* **A headset that is off answers with 0xFF** through its receiver; silence is
  a fault.
* **A setting sent just after the headset comes on is acknowledged and lost**
  (RiskRunner0/blackshark-linux#51), so those wait, and what
  can be read back is.

Everything set here is stored in the headset and works without the PC, so
nothing is written to it when it is found.
"""
from __future__ import annotations

import collections
import logging
import threading
import time
from typing import Callable, Optional, Sequence

from ..devices.database import DeviceInfo
from ..devices.recipes import NotSupported
from ..hid.base import HidError
from ..protocol import blackshark_v3 as protocol
from ..protocol.blackshark_v3 import Command
from .device import DeviceError
from .persistence import Persistence
from .transport import ReportChannel

logger = logging.getLogger(__name__)

#: How long a headset that just came on is given before it is sent a setting.
LINK_UP_SECONDS = 6.0
#: How long after the device turned up its charging state is first asked for.
#: HeadsetControl #661 has one case, on Windows, of a receiver asked a second
#: after it was plugged in that said nothing more until it was plugged in again.
ARRIVAL_SECONDS = 3.0
#: How long sidetone, the sleep timer and the equalizer are remembered.  What
#: the headset's own buttons change it reports; this is for other programs.
SETTINGS_SECONDS = 300.0
#: A setting read back is given this many looks, this far apart, to be there.
READ_BACK_TRIES = 5
READ_BACK_SECONDS = 0.1

#: How many requests and reports ``openrazer-win headset trace`` can show.
TRACE_LENGTH = 200

#: Seconds: how long a battery answer is kept, how long a question that failed
#: is not asked again, and how long the link and the mute button are believed.
Pace = collections.namedtuple('Pace', 'battery retry live')
PRO_PACE = Pace(battery=60.0, retry=15.0, live=2.0)
#: The plain V3 is the one whose link drops, and how much talk it bears is not
#: known.  Five minutes is what other tools settled on.
QUIET_PACE = Pace(battery=300.0, retry=60.0, live=10.0)

#: What is said of a slot this port has no name for: one of the user's others.
OTHER_PRESET = 'other'


def _now() -> float:
    return time.monotonic()


class HeadsetOff(DeviceError):
    """The receiver answered, for a headset that is not there."""


class NoReply(DeviceError):
    """Nothing answered at all."""


class Refused(DeviceError):
    """An answer that says no, or that cannot be right."""


class BlackSharkV3Device:
    """A BlackShark V3, V3 Pro or Xbox edition, on its receiver or its cable."""

    def __init__(self, info: DeviceInfo, channel: ReportChannel,
                 persistence: Optional[Persistence] = None):
        self.info = info
        self.channel = channel
        self.persistence = persistence or Persistence()
        self.wired = info.pid in protocol.WIRED_PRODUCT_IDS
        self.pro = info.pid in protocol.PRO_PRODUCT_IDS
        self.read_only = info.pid in protocol.READ_ONLY_PRODUCT_IDS
        self.pace = PRO_PACE if self.pro else QUIET_PACE
        self._lock = threading.RLock()
        self._capabilities: Optional[dict] = None
        #: What has been asked for: key -> (when, the answer, or what went wrong).
        self._known: dict = {}
        self._arrived = _now()
        #: Whether the headset was there when last it was certain, what the last
        #: look said (``None``: no telling), and when that was.
        self._linked: Optional[bool] = None
        self._link_said: Optional[bool] = None
        self._link_at: Optional[float] = None
        #: When the headset was last seen to come on.
        self._up_at: Optional[float] = None
        #: Whether the receiver has the link register; one source says so.
        self._has_link_register = not self.wired
        #: The level to go back to when sidetone is switched on again.
        self._sidetone_level = protocol.SIDETONE_DEFAULT
        self._trace: collections.deque = collections.deque(maxlen=TRACE_LENGTH)

    # -- identity ----------------------------------------------------------
    @property
    def name(self) -> str:
        return self.info.name

    @property
    def type(self) -> str:
        return self.info.type

    @property
    def pid(self) -> int:
        return self.info.pid

    @property
    def vid(self) -> int:
        return self.info.vid

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return '<BlackSharkV3Device {0} {1:04x}:{2:04x}>'.format(
            self.name, self.vid, self.pid)

    @property
    def serial(self) -> str:
        # The serial it gives is 0xFF before the headset is there, and was all
        # zeroes on one unit (HaloBattery); a name that came and went with that
        # would lose every saved setting.
        return 'RZ{0:04X}{1:04X}'.format(self.vid, self.pid)

    @property
    def firmware_version(self) -> str:
        """The receiver's version; on the cable, the headset's.

        The daemon asks at every listing until it has one, so a failure is
        remembered as well.
        """
        with self._lock:
            return self._remember('firmware', float('inf'), self._read_firmware)

    def _read_firmware(self) -> str:
        # The headset gives two versions in one answer (Lynapse2).  Which of
        # them is which is not settled, so on the cable it is the first.
        raw = self._exchange(
            protocol.DOMAIN_HEADSET if self.wired else protocol.DOMAIN_LOCAL, Command.FIRMWARE)
        if len(raw) < 4 or protocol.OFF in raw[:4]:
            raise Refused('{0}: firmware version not known yet'.format(self.name))
        return 'v{0}.{1}.{2}.{3}'.format(*raw[:4])

    # -- capabilities ------------------------------------------------------
    @property
    def _presets(self) -> dict:
        """The equalizer presets offered, by the slot each is in."""
        if self.read_only:
            return {}
        if self.pro:
            return dict(protocol.EQ_PRESETS, custom=protocol.CUSTOM_SLOT)
        # Whether the plain V3 has slots of the user's own is disputed: #2794
        # saw one, blackctl allows only the factory ones.
        return dict(protocol.EQ_PRESETS)

    @property
    def _idle_minutes(self) -> tuple:
        if self.read_only:
            return ()
        return protocol.IDLE_MINUTES if self.pro else protocol.IDLE_MINUTES_NO_NEVER

    @property
    def _led_modes(self) -> dict:
        """What the receiver's light can show.  Seen on a V3 Pro only, and
        blackctl's Xbox edition of it; the plain V3 waits for somebody to say."""
        return protocol.DONGLE_LED_MODES if self.pro and not self.wired else {}

    def capabilities(self) -> dict:
        if self._capabilities is None:
            sleeps = [minutes * 60 for minutes in self._idle_minutes]
            self._capabilities = {
                'name': self.info.name,
                'type': self.info.type,
                'vid': self.info.vid,
                'pid': self.info.pid,
                'image': self.info.image,
                'protocol': 'blackshark-v3',
                'zones': {},
                'matrix': False,
                'matrix_dimensions': None,
                'dedicated_macro_keys': False,
                'dpi': False, 'dpi_stages': False, 'max_dpi': None,
                'poll_rate': False, 'supported_poll_rates': [],
                'battery': True, 'idle_time': bool(sleeps),
                'game_mode': False, 'macro_mode': False, 'keyboard_layout': False,
                'keyswitch_optimization': False,
                'scroll_mode': False, 'custom_frame': False, 'software_effects': False,
                'readback': True,
                'audio': {
                    'sidetone_max': 0 if self.read_only else protocol.SIDETONE_MAX,
                    'equalizer_presets': list(self._presets),
                    # Only a curve of one's own has bands to set.
                    'equalizer_frequencies': (list(protocol.EQ_FREQUENCIES)
                                              if 'custom' in self._presets else []),
                    'equalizer_range': [protocol.EQ_MIN_DB, protocol.EQ_MAX_DB],
                    'equalizer_switch': False,
                    'dongle_led_modes': list(self._led_modes),
                },
                'transport': {
                    'path': self.channel.info.path,
                    'interface': self.channel.info.interface,
                    'wait_us': 0,
                },
            }
            if sleeps:
                self._capabilities.update({
                    'idle_time_min': min(sleeps), 'idle_time_max': max(sleeps),
                    'idle_time_choices': sleeps,
                })
        return self._capabilities

    def has_effect(self, effect: str, zone: str = 'backlight') -> bool:
        return False

    def available_effects(self, zone: str = 'backlight') -> list:
        return []

    def supports(self, attribute: str) -> bool:
        return False

    def run(self, attribute: str, buf: bytes = b'', require_response: bool = False,
            **variables):
        raise NotSupported('{0} has no sysfs recipes'.format(self.name))

    # -- talking to it -----------------------------------------------------
    def get_trace(self) -> list:
        """What went out and came back lately, for ``openrazer-win headset trace``."""
        return list(self._trace)

    def _log(self, direction: str, report: bytes) -> None:
        text = bytes(report[:13 + report[12]] if len(report) > 12 else report).hex(' ')
        stamp = time.strftime('%H:%M:%S') + '.{0:03d}'.format(int(time.time() * 1000) % 1000)
        self._trace.append('{0} {1} {2}'.format(stamp, direction, text))
        logger.debug('blackshark v3 %s %s', direction, text)

    def _heard(self, report: bytes) -> None:
        """Look at a report for something the headset said by itself."""
        self._log('<', report)
        said = protocol.push(report)
        if said is None or not said[1]:
            return
        register, data = said
        if register == Command.BATTERY and data[0] <= protocol.BATTERY_MAX:
            self._know('battery', data[0])
        elif register == Command.MIC_MUTED and data[0] <= 1:
            self._know('muted', bool(data[0]))
        elif register == Command.EQ_SLOT:
            # The button on the headset went to another preset.
            self._known.pop('slot', None)
        elif register == Command.LINK:
            if data[0] == 1:
                self._came_up()
                self._linked = self._link_said = True
                self._link_at = _now()
            else:
                # Only the headset coming on has been seen reported: go and look.
                self._link_at = None

    def _exchange(self, target: int, command: int, data: Sequence[int] = ()) -> bytes:
        """Send one request and return what its reply carries."""
        request = protocol.request(target, command, data)

        def accept(report: bytes) -> bool:
            self._heard(report)
            return protocol.answers(report, target, command, data)

        with self._lock:
            self._log('>', request)
            try:
                # Requests are not numbered, so a reply still waiting from
                # before, or from Synapse's asking, would pass for this one's.
                reply = self.channel.exchange(request, accept, stale=self._heard)
            except (HidError, OSError) as error:
                raise DeviceError('{0}: {1}'.format(self.name, error)) from error
        if reply is None:
            raise NoReply('{0} did not answer'.format(self.name))
        if target == protocol.DOMAIN_HEADSET and protocol.is_off(protocol.payload(reply)):
            self._link_at = None
            raise self._off()
        try:
            return protocol.result(reply, command)
        except protocol.Unsupported as error:
            raise NotSupported('{0}: {1}'.format(self.name, error)) from error
        except protocol.ProtocolError as error:
            raise Refused('{0}: {1}'.format(self.name, error)) from error

    def _off(self) -> HeadsetOff:
        return HeadsetOff('{0} is switched off'.format(self.name))

    def _value(self, register: int, what: str, top: int) -> int:
        """One byte from the headset, which can be 0 to `top`."""
        answer = self._exchange(protocol.DOMAIN_HEADSET, register)
        if len(answer) != 1 or answer[0] > top:
            raise Refused('{0}: unexpected {1}: {2}'.format(
                self.name, what, answer.hex(' ') or 'nothing'))
        return answer[0]

    # -- remembering -------------------------------------------------------
    def _know(self, key: str, value) -> None:
        self._known[key] = (_now(), value, None)

    def _remember(self, key: str, seconds: float, read: Callable):
        """What `read` says, asked again only after `seconds`.

        A question that failed is put off too, as asking is what does harm.
        """
        if key in self._known:
            when, value, error = self._known[key]
            if _now() - when < (seconds if error is None else min(seconds, self.pace.retry)):
                if error is not None:
                    raise type(error)(str(error))
                return value
        try:
            value = read()
        except (DeviceError, NotSupported) as error:
            # A headset that is off, or not quite on yet, is looked for again
            # soon; only the battery is not to be asked for every time.
            if key in ('battery', 'charging') or not isinstance(error, HeadsetOff):
                self._known[key] = (_now(), None, error)
            raise
        self._know(key, value)
        return value

    # -- whether it is there -----------------------------------------------
    def _came_up(self) -> None:
        self._known.clear()
        self._up_at = _now()

    def _link(self, fresh: bool = False) -> Optional[bool]:
        """Whether the headset is there; ``None`` if nothing says so either way."""
        if not fresh and self._link_at is not None and _now() - self._link_at < self.pace.live:
            return self._link_said
        said = self._look_for_headset()
        if said is True and self._linked is False:
            self._came_up()
        elif said is False and self._linked is not False:
            self._known.clear()
        if said is not None:
            self._linked = said
        self._link_said = said
        self._link_at = _now()
        return said

    def _look_for_headset(self) -> Optional[bool]:
        answered = True
        if self._has_link_register:
            try:
                if self._exchange(protocol.DOMAIN_LOCAL, Command.LINK)[:1] == b'\x01':
                    return True
            except (DeviceError, NotSupported):
                answered = False
        # One source for that register is enough to believe a yes, which costs
        # nothing if wrong.  A no would hide a headset that works, so it is
        # checked with the headset itself: with its mute button, never its battery.
        try:
            self._know('muted', bool(self._value(Command.MIC_MUTED, 'microphone state', 1)))
            there: Optional[bool] = True
        except HeadsetOff:
            there = False
        except (Refused, NotSupported):
            there = True            # something answered
        except DeviceError:
            return None
        if not answered:
            # This receiver has no such register: no use waiting for it again.
            self._has_link_register = False
        return there

    def _present(self) -> None:
        """Fail at once for a headset known to be off."""
        if self._link() is False:
            raise self._off()

    def is_headset_connected(self) -> bool:
        """Whether the headset is on and in touch with its receiver."""
        with self._lock:
            return self._link() is True

    # -- changing it -------------------------------------------------------
    def _refuse_if_read_only(self) -> None:
        if self.read_only:
            raise NotSupported(
                '{0} can only be read for now: nobody has confirmed yet that it takes '
                'settings the way the other BlackShark V3 models do '
                '(issue #68)'.format(self.name))

    def _prepare(self) -> None:
        """What has to hold before a setting is sent: the headset is there, and
        has been for long enough to keep it."""
        self._refuse_if_read_only()
        linked = self._link(fresh=True)
        if linked is False:
            raise self._off()
        if linked is None:
            raise NoReply('{0} did not answer'.format(self.name))
        if self._up_at is not None:
            # Waited out rather than refused: an old report of the headset
            # coming on, only now read, looks the same as a new one.
            left = LINK_UP_SECONDS - (_now() - self._up_at)
            if left > 0:
                time.sleep(left)

    def _write(self, register: int, data: Sequence[int]) -> None:
        """The one way anything is written."""
        self._refuse_if_read_only()
        self._exchange(protocol.DOMAIN_HEADSET, register | protocol.WRITE, data)

    def _confirm(self, what: str, read: Callable, wanted) -> None:
        """Read a setting back: the headset acknowledges some it does not keep."""
        for attempt in range(READ_BACK_TRIES):
            if attempt:
                time.sleep(READ_BACK_SECONDS)
            try:
                if read() == wanted:
                    return
            except HeadsetOff:
                raise
            except (DeviceError, NotSupported):
                # It said it took the setting; that it will not say what it is
                # set to now is no reason to call that a failure.
                logger.debug('could not read back the %s of %s', what, self.name, exc_info=True)
                return
        raise DeviceError('{0} acknowledged the {1} and did not keep it; try again in a '
                          'few seconds'.format(self.name, what))

    # -- power -------------------------------------------------------------
    def get_battery_level(self) -> int:
        with self._lock:
            self._present()
            return self._remember('battery', self.pace.battery, lambda: self._value(
                Command.BATTERY, 'battery level', protocol.BATTERY_MAX))

    def is_charging(self) -> bool:
        with self._lock:
            self._present()
            return self._remember('charging', self.pace.battery, self._read_charging)

    def _read_charging(self) -> bool:
        left = ARRIVAL_SECONDS - (_now() - self._arrived)
        if left > 0:
            time.sleep(left)
        return bool(self._value(Command.CHARGING, 'charging state', 1))

    def get_idle_time(self) -> int:
        """Seconds before it switches itself off; 0 means it never does."""
        self._refuse_if_read_only()
        with self._lock:
            self._present()
            return 60 * self._remember('idle', SETTINGS_SECONDS, self._read_idle)

    def _read_idle(self) -> int:
        return self._value(Command.IDLE_MINUTES, 'sleep timer', protocol.OFF - 1)

    def set_idle_time(self, seconds: int) -> None:
        """One of the times Synapse offers, the nearest.

        Never is only ever asked for outright: five minutes is nearer to it
        than to fifteen, and means the opposite.
        """
        self._refuse_if_read_only()
        seconds = int(seconds)
        choices = self._idle_minutes
        if seconds < 0 or (seconds == 0 and 0 not in choices):
            raise DeviceError('{0} cannot be kept from switching itself off; it takes {1} '
                              'minutes'.format(self.name, ', '.join(str(m) for m in choices)))
        minutes = 0
        if seconds:
            minutes = min((m for m in choices if m), key=lambda m: abs(m * 60 - seconds))
        with self._lock:
            self._prepare()
            self._write(Command.IDLE_MINUTES, (minutes,))
            self._known.pop('idle', None)
            self._confirm('sleep timer', self._read_idle, minutes)
            self._know('idle', minutes)

    # -- sound -------------------------------------------------------------
    def get_audio(self) -> dict:
        """All the sound settings at once, and whether the headset is there.

        One it does not answer for is left out, as if it had none.
        """
        audio: dict = {'connected': False}
        with self._lock:
            linked = self._link()
            if linked is False:
                return audio
            if linked is None:
                # Not "switched off": a silent receiver is a fault to show.
                raise NoReply('{0} did not answer'.format(self.name))
            settings: list = [('microphone_muted', self._muted)]
            if not self.read_only:
                settings += [('sidetone_level', self.get_sidetone_level),
                             ('equalizer_preset', self.get_equalizer_preset)]
            if 'custom' in self._presets:
                # Always the custom preset's curve, whatever is playing: Studio
                # puts these on its sliders the moment that preset is chosen.
                settings.append(('equalizer_bands', self._bands))
            if self._led_modes:
                settings.append(('dongle_led', self._dongle_led))
            silent = None
            try:
                for key, read in settings:
                    try:
                        audio[key] = read()
                    except (Refused, NotSupported):
                        logger.debug('%s: no %s', self.name, key, exc_info=True)
                    except NoReply as error:
                        # One register it does not know is no reason to hide
                        # the rest: few of these were tried on every model.
                        logger.debug('%s: silence about %s', self.name, key)
                        silent = error
            except HeadsetOff:
                return {'connected': False}
            if silent is not None and len(audio) == 1 and not self.read_only:
                raise silent
            audio['connected'] = True
            if 'sidetone_level' in audio:
                audio['sidetone'] = audio['sidetone_level'] > 0
            if 'equalizer_preset' in audio:
                audio['equalizer'] = True
            return audio

    def _muted(self) -> bool:
        return self._remember('muted', self.pace.live, lambda: bool(
            self._value(Command.MIC_MUTED, 'microphone state', 1)))

    def get_microphone_muted(self) -> bool:
        """Where the headset's own mute button stands."""
        with self._lock:
            self._present()
            return self._muted()

    def _read_sidetone(self) -> int:
        return self._value(Command.SIDETONE_LEVEL, 'sidetone level', protocol.SIDETONE_MAX)

    def get_sidetone_level(self) -> int:
        self._refuse_if_read_only()
        with self._lock:
            self._present()
            level = self._remember('sidetone', SETTINGS_SECONDS, self._read_sidetone)
            if level:
                self._sidetone_level = level
            return level

    def set_sidetone_level(self, level: int) -> None:
        """Off is level 0: switching it off in its own register rests on one
        weak source."""
        self._refuse_if_read_only()
        level = int(level)
        if not 0 <= level <= protocol.SIDETONE_MAX:
            raise DeviceError('sidetone goes from 0 to {0}'.format(protocol.SIDETONE_MAX))
        with self._lock:
            self._prepare()
            self._known.pop('sidetone', None)
            self._write(Command.SIDETONE, (1,))
            self._write(Command.SIDETONE_LEVEL, (level,))
            self._confirm('sidetone level', self._read_sidetone, level)
            self._know('sidetone', level)
            if level:
                self._sidetone_level = level

    def set_sidetone(self, enabled: bool) -> None:
        """On is the level it has, or the last one it had."""
        with self._lock:
            level = self.get_sidetone_level()
            self.set_sidetone_level((level or self._sidetone_level) if enabled else 0)

    # -- the equalizer -----------------------------------------------------
    def _slot(self, slot: int) -> bytes:
        """The six bytes that describe an equalizer slot."""
        record = self._exchange(protocol.DOMAIN_HEADSET, Command.EQ_SLOT, (slot,))
        if len(record) != protocol.EQ_SLOT_LENGTH or record[0] != slot:
            raise Refused('{0}: cannot make out equalizer slot {1}: {2}'.format(
                self.name, slot, record.hex(' ')))
        return record

    def _playing(self) -> Optional[int]:
        """The slot in use.  Register 0x13 looks like it says, and is always 1
        (openrazer/openrazer#2794), so each slot is asked about itself."""
        refused = None
        answered = False
        last = protocol.LAST_SLOT if 'custom' in self._presets else max(self._presets.values())
        for slot in range(last + 1):
            try:
                record = self._slot(slot)
            except (Refused, NotSupported) as error:
                refused = error
                continue
            answered = True
            if record[protocol.EQ_SLOT_ACTIVE] == 1:
                return slot
        if refused is not None and not answered:
            raise refused
        return None

    def get_equalizer_preset(self) -> str:
        self._refuse_if_read_only()
        with self._lock:
            self._present()
            playing = self._remember('slot', SETTINGS_SECONDS, self._playing)
        return next((name for name, slot in self._presets.items() if slot == playing),
                    OTHER_PRESET)

    def _read_bands(self) -> list:
        answer = self._exchange(protocol.DOMAIN_HEADSET, Command.EQ_BANDS,
                                (protocol.CUSTOM_SLOT,))
        try:
            return protocol.decode_bands(answer[1:])
        except protocol.ProtocolError as error:
            raise Refused('{0}: {1}'.format(self.name, error)) from error

    def _bands(self) -> list:
        return list(self._remember('bands', SETTINGS_SECONDS, self._read_bands))

    def _play(self, slot: int, bands: Optional[bytes] = None) -> None:
        """Make `slot` the one in use, after giving it a curve if there is one.

        A preset is chosen by its slot alone.  Synapse sends the factory curve
        again every time, which writes over one the user has changed.
        """
        # Its own description with the one byte changed: the sources differ on
        # what some of the others are.
        record = bytearray(self._slot(slot))
        record[protocol.EQ_SLOT_ACTIVE] = 1
        self._known.pop('slot', None)
        try:
            self._write(Command.EQ_EDIT, (protocol.EQ_EDIT_BEGIN,))
            if bands is not None:
                self._known.pop('bands', None)
                self._write(Command.EQ_BANDS, bytes((slot,)) + bands)
            self._write(Command.EQ_SLOT, record)
        except Exception:
            try:
                # Not left half way through an edit.
                self._write(Command.EQ_EDIT, (protocol.EQ_EDIT_END,))
            except (DeviceError, NotSupported):
                logger.debug('could not end the equalizer edit', exc_info=True)
            raise
        self._write(Command.EQ_EDIT, (protocol.EQ_EDIT_END,))

    def set_equalizer(self, enabled: bool) -> None:
        self._refuse_if_read_only()
        if not enabled:
            raise NotSupported("{0}'s equalizer cannot be switched off; its default "
                               'preset is the plain one'.format(self.name))

    def set_equalizer_preset(self, preset: str) -> None:
        self._refuse_if_read_only()
        slots = self._presets
        if preset not in slots:
            raise DeviceError('no such preset: {0}; there is {1}'.format(
                preset, ', '.join(slots)))
        slot = slots[preset]
        with self._lock:
            self._prepare()
            self._play(slot)
            self._confirm('equalizer preset', lambda: self._slot(slot)[
                protocol.EQ_SLOT_ACTIVE], 1)
            self._know('slot', slot)

    def set_equalizer_bands(self, gains: Sequence[int]) -> None:
        """Set the custom curve, ten gains in dB, and switch to it.

        It goes in the first of the user's own slots, so the factory presets
        stay as they are and a curve kept there from before is replaced.  The
        order is pieced together from several sources: blackctl writes that
        slot on an Xbox edition, the capture of issue #39 has the rest.
        """
        self._refuse_if_read_only()
        if 'custom' not in self._presets:
            raise NotSupported('{0} has no custom curve here: whether it keeps one of '
                               'your own is not settled'.format(self.name))
        try:
            bands = protocol.encode_bands(gains)
        except ValueError as error:
            raise DeviceError(str(error)) from error
        slot = protocol.CUSTOM_SLOT
        with self._lock:
            self._prepare()
            self._play(slot, bands)
            self._write(Command.EQ_COMMIT, (slot, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0))
            wanted = protocol.decode_bands(bands)
            self._confirm('equalizer curve', self._read_bands, wanted)
            self._know('bands', wanted)

    # -- the receiver's light ----------------------------------------------
    def _dongle_led(self) -> str:
        value = self._remember('led', SETTINGS_SECONDS, lambda: self._value(
            Command.DONGLE_LED, 'receiver light', max(protocol.DONGLE_LED_MODES.values())))
        return next(name for name, code in protocol.DONGLE_LED_MODES.items() if code == value)

    def set_dongle_led(self, mode: str) -> None:
        """What the receiver's light shows.  Asked of the headset, which has to be on."""
        self._refuse_if_read_only()
        if not self._led_modes:
            raise NotSupported('{0} has no light on its receiver to set'.format(self.name))
        if mode not in self._led_modes:
            raise DeviceError('no such mode: {0}; there is {1}'.format(
                mode, ', '.join(self._led_modes)))
        with self._lock:
            self._prepare()
            self._known.pop('led', None)
            # Not read back: that read is from one source, and the light is there to see.
            self._write(Command.DONGLE_LED, (self._led_modes[mode],))

    # -- what other headsets have and this does not, yet or at all ---------
    def set_do_not_disturb(self, enabled: bool) -> None:
        raise NotSupported('{0} has no do-not-disturb mode'.format(self.name))

    # -- what the daemon asks of every device ------------------------------
    def enter_driver_mode(self, keys_handled: bool = False) -> None:
        """It has no driver mode."""

    def restore(self) -> None:
        """Its settings live in the headset, so there is nothing to put back."""

    def close(self) -> None:
        self.channel.close()
