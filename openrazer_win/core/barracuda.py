"""The Barracuda X (2022), a headset with sound settings and no lights.

Its own class beside the BlackSharks for the same reason they are two: what it
offers is much the same, and nothing of how it is asked.  Its receiver does not
pass a question on to the headset until it is told to, and has to be told to
stop again afterwards, so every read and every write here is a small ceremony
of a dozen requests, done under one lock from start to finish.

It has less than a BlackShark: no sidetone that anyone has made sense of, no
switch on its equalizer, nothing to say about its microphone.  Everything set
here is stored in the headset and works without the PC, so nothing is written
to it when it is found.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional, Sequence

from ..devices.database import DeviceInfo
from ..devices.recipes import NotSupported
from ..hid.base import HidError
from ..protocol import barracuda as protocol
from ..protocol.barracuda import Family, Link, Register
from .device import DeviceError
from .persistence import Persistence
from .transport import ReportNotTaken, TunnelChannel

logger = logging.getLogger(__name__)

#: How long a headset that was not there is taken to be off.  Every setting read
#: while it is would otherwise ask the receiver again, and Studio reads several
#: at a time.
QUIET_SECONDS = 2.0

#: How long a receiver that said nothing at all is left alone before it is
#: asked again.  One that has gone quiet stays so until it is unplugged
#: (issue #57), and every question to it costs the whole wait for an answer.
SILENT_SECONDS = 15.0

#: The sleep timers it takes, in seconds: never, and five lengths of time.
IDLE_SECONDS = tuple(minutes * 60 for minutes in protocol.IDLE_MINUTES)

#: What the receiver goes by when Windows has no serial for it.
FALLBACK_SERIAL = 'BARX{0:04X}'


class HeadsetOff(DeviceError):
    """The receiver is there and no headset is linked to it."""


class ReceiverSilent(DeviceError):
    """The receiver answers nothing at all, not even that a request came in.

    Seen after the headset had been off for hours, with the sound still
    working: only the receiver's HID side stops, and it comes back when it is
    unplugged and plugged in again (issue #57).  Not the headset being off,
    which the receiver says when asked.
    """


class BarracudaDevice:
    """A Barracuda X, on its receiver."""

    def __init__(self, info: DeviceInfo, channel: TunnelChannel,
                 persistence: Optional[Persistence] = None):
        self.info = info
        self.channel = channel
        self.persistence = persistence or Persistence()
        self._lock = threading.RLock()
        self._sequence = 0
        self._serial: Optional[str] = None
        self._capabilities: Optional[dict] = None
        #: Until when not to bother a headset that was not there.
        self._quiet_until = 0.0
        #: Until when not to bother a receiver that said nothing at all, and
        #: whether it is in such a spell, so that it is logged once a spell.
        self._silent_until = 0.0
        self._silent = False
        #: The receiver was left passing requests on, and would not stop.
        self._route_failed = False
        #: Whether the receiver answers the read length: None until asked.
        self._read_length_heard: Optional[bool] = None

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
        return '<BarracudaDevice {0} {1:04x}:{2:04x}>'.format(
            self.name, self.vid, self.pid)

    @property
    def serial(self) -> str:
        """The serial Windows read from the receiver, or a fixed name for it.

        Nobody has found a command that asks the receiver or the headset for a
        serial.  What is left is the string in the receiver's USB descriptor,
        which is there whether the headset is on or off; a receiver without
        one always goes by the same name, product id on the end, so that it is
        the same device from one start of the daemon to the next.
        """
        if self._serial is None:
            text = ''.join(c for c in (self.channel.info.serial or '') if c.isalnum())
            self._serial = text or FALLBACK_SERIAL.format(self.pid)
        return self._serial

    @property
    def firmware_version(self) -> str:
        raise NotSupported('{0} has no known way to ask for its firmware version'.format(
            self.name))

    # -- capabilities ------------------------------------------------------
    def capabilities(self) -> dict:
        if self._capabilities is None:
            self._capabilities = {
                'name': self.info.name,
                'type': self.info.type,
                'vid': self.info.vid,
                'pid': self.info.pid,
                'image': self.info.image,
                'protocol': 'barracuda',
                'zones': {},
                'matrix': False,
                'matrix_dimensions': None,
                'dedicated_macro_keys': False,
                'dpi': False, 'dpi_stages': False, 'max_dpi': None,
                'poll_rate': False, 'supported_poll_rates': [],
                'battery': True, 'idle_time': True,
                'idle_time_max': max(IDLE_SECONDS),
                #: Not any length of time up to that: only these.
                'idle_time_choices': list(IDLE_SECONDS),
                'game_mode': False, 'macro_mode': False, 'keyboard_layout': False,
                'keyswitch_optimization': False,
                'scroll_mode': False, 'custom_frame': False, 'software_effects': False,
                'readback': True,
                'audio': {
                    'sidetone_max': 0,
                    'equalizer_presets': list(protocol.EQ_PRESETS),
                    'equalizer_frequencies': list(protocol.EQ_FREQUENCIES),
                    'equalizer_range': [protocol.EQ_MIN, protocol.EQ_MAX],
                    'dongle_led_modes': [],
                    #: It cannot be switched off; its curve is the custom
                    #: preset's, as on the BlackShark V2.
                    'equalizer_switch': False,
                    #: Steps of the headset's own, not decibels.
                    'equalizer_unit': '',
                },
                'transport': {
                    'path': self.channel.info.path,
                    'interface': self.channel.info.interface,
                    'wait_us': 0,
                },
            }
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

    # -- sending -----------------------------------------------------------
    def _request(self, family: int, payload: Sequence[int], accept: Callable):
        """Send one request; what `accept` made of the answer, ``None`` for silence.

        `accept` is given the sequence number the request went out under, and
        each frame that comes back.
        """
        self._sequence = protocol.next_sequence(self._sequence)
        sequence = self._sequence
        report = protocol.request(family, sequence, payload, self.channel.framing)
        try:
            return self.channel.exchange(report, lambda frame: accept(sequence, frame))
        except ReportNotTaken as error:
            # Only the 0550 receiver says.  A receiver that does not take what
            # it is given is at fault itself, whatever the headset is doing;
            # that this tells the two apart is inferred, not reported.
            self.channel_note(str(error))
            raise self._gone_silent() from error
        except (HidError, OSError) as error:
            raise DeviceError('{0}: {1}'.format(self.name, error)) from error
        except protocol.ProtocolError as error:
            raise DeviceError('{0}: {1}'.format(self.name, error)) from error

    def _link(self, payload: Sequence[int], accept: Callable):
        """A request to the receiver itself, as :meth:`_request`.

        Nothing coming back at all, not even an acknowledgment, is the
        receiver gone quiet; an answer that turns out not to be this
        request's is not.
        """
        heard = []

        def listen(sequence: int, frame: bytes):
            heard.append(True)
            return accept(sequence, frame)

        result = self._request(Family.LINK, payload, listen)
        if heard:
            if self._silent:
                self._silent = False
                logger.info('%s: the receiver answers again', self.name)
        elif result is None:
            raise self._gone_silent()
        return result

    def _gone_silent(self) -> ReceiverSilent:
        self._silent_until = time.monotonic() + SILENT_SECONDS
        if not self._silent:
            self._silent = True
            logger.warning('%s: the receiver has stopped answering; unplugging it and '
                           'plugging it back in wakes it up', self.name)
        return self._silent_error()

    def _silent_error(self) -> ReceiverSilent:
        return ReceiverSilent('{0}: the receiver did not answer at all; unplug it and plug '
                              'it back in'.format(self.name))

    def _ask(self, command: int) -> int:
        """Ask the receiver for one of its own values.

        The answer is numbered by the receiver and could as well be an old one;
        only the acknowledgment says which request it is for, so the answer is
        the first one after that.
        """
        acknowledged = []

        def accept(sequence: int, frame: bytes):
            if not acknowledged:
                if protocol.ack(frame, Family.LINK, sequence) is not None:
                    acknowledged.append(True)
                return None
            return protocol.link_reply(frame, command)

        value = self._link((command,), accept)
        if value is None:
            raise DeviceError('{0} did not answer'.format(self.name))
        return value

    def _set_route(self, route: int) -> None:
        """Tell the receiver where requests for the headset go, and see that it has."""
        done = self._link(
            (Link.SET_ROUTE, route),
            lambda sequence, frame: protocol.ack(frame, Family.LINK, sequence))
        if done is None:
            raise DeviceError('{0} did not answer'.format(self.name))
        if self._ask(Link.GET_ROUTE) != route:
            raise DeviceError('{0}: the receiver did not change its route'.format(self.name))

    def _read_max_length(self) -> None:
        """What Razer's software says before it asks for settings.

        Asked for longer reads, a receiver tried on Windows answered with a
        length of 0 where the one the reference project saw answered 240, and
        at times not at all (issue #21); the battery, asked without it, answers
        either way.  So the answer is noted and nothing more, and a receiver
        that once said nothing is not asked again: each time would cost the
        whole wait.
        """
        if self._read_length_heard is False:
            return
        try:
            result = self._request(
                Family.DIAG, protocol.READ_MAX_LEN,
                lambda sequence, frame: protocol.ack(frame, Family.DIAG, sequence))
        except DeviceError as error:
            self.channel_note('read length refused: {0}'.format(error))
            return
        if result is None:
            self._read_length_heard = False
            self.channel_note('read length: no answer; not asked again')
            return
        self._read_length_heard = True
        if result != protocol.READ_MAX_LEN_RESULT:
            self.channel_note('read length answered {0}'.format(result.hex(' ') or 'nothing'))

    def channel_note(self, text: str) -> None:
        note = getattr(self.channel, 'note', None)
        if note is not None:
            note(text)
        logger.debug('%s: %s', self.name, text)

    def get_trace(self) -> list:
        """The last requests and answers, oldest first, for a report."""
        return list(getattr(self.channel, 'trace', ()))

    def _off(self) -> HeadsetOff:
        self._quiet_until = time.monotonic() + QUIET_SECONDS
        return HeadsetOff('{0} is switched off'.format(self.name))

    def _reach(self) -> None:
        """Fail at once for a headset just found to be off, or a receiver just
        found to say nothing."""
        if time.monotonic() < self._silent_until:
            raise self._silent_error()
        if time.monotonic() < self._quiet_until:
            raise HeadsetOff('{0} is switched off'.format(self.name))

    def _with_headset(self, work: Callable, settings: bool = True):
        """Do `work` with the receiver passing requests on to the headset.

        The whole of it under one lock: a second caller's requests in the
        middle would go wherever the first had left the route.  The route is
        always put back, whatever `work` did, and if it will not go back
        nothing more is passed on until the receiver says it has.  `settings`
        is for everything but the battery and the cable, which Razer's software
        asks for without the preliminary that the rest needs.
        """
        with self._lock:
            self._reach()
            if self._ask(Link.GET_LINK) != 1:
                raise self._off()
            if self._route_failed:
                # Left passing things on last time.  Nothing but the receiver
                # itself saying otherwise makes it safe to go on.
                if self._ask(Link.GET_ROUTE) != protocol.ROUTE_LOCAL:
                    raise DeviceError('{0}: the receiver is still set to pass requests '
                                      'on; unplug it and plug it in again'.format(self.name))
                self._route_failed = False
            if not self._ask(Link.GET_TRANSPORT) & protocol.TRANSPORT_HEADSET:
                raise DeviceError('{0}: the receiver cannot pass requests on to the '
                                  'headset yet'.format(self.name))
            if self._ask(Link.GET_ROUTE) != protocol.ROUTE_LOCAL:
                # Left that way by whoever asked last and did not finish: a
                # daemon that was stopped half way, say.  The receiver keeps it
                # until it is unplugged, so refusing would shut the headset
                # out for as long; it is put back instead, once.
                logger.info('%s: its receiver was left passing requests on; '
                            'putting it back', self.name)
                if not self._restore_route():
                    raise DeviceError('{0}: another program is talking to the headset '
                                      'through its receiver'.format(self.name))
            try:
                self._set_route(protocol.ROUTE_REMOTE)
                if settings:
                    self._read_max_length()
                result = work()
            except BaseException:
                self._restore_route()
                raise
            if not self._restore_route():
                raise DeviceError('{0}: the receiver would not go back to answering '
                                  'for itself'.format(self.name))
            return result

    def _restore_route(self) -> bool:
        """Have the receiver answer for itself again; twice if it takes that."""
        if time.monotonic() < self._silent_until:
            # It would not hear it.  Where its route is now is asked before
            # anything is passed on again.
            self._route_failed = True
            return False
        for _attempt in range(2):
            try:
                self._set_route(protocol.ROUTE_LOCAL)
            except DeviceError as error:
                logger.debug('%s: restoring the route failed: %s', self.name, error)
                continue
            self._route_failed = False
            return True
        self._route_failed = True
        logger.warning('%s: could not set the receiver back to answering for itself',
                       self.name)
        return False

    def _read(self, work: Callable, settings: bool = True):
        """Do `work`, which only reads, as :meth:`_with_headset`."""
        return self._with_headset(work, settings)

    def _get(self, register: int) -> bytes:
        """Read a register.  Only inside :meth:`_with_headset`."""
        value = self._request(
            Family.CUSTOMER, protocol.get(register),
            lambda _sequence, frame: protocol.register_reply(frame, register))
        if value is None:
            raise DeviceError('{0} did not answer when asked for register 0x{1:02x}'.format(
                self.name, register))
        return value

    def _byte(self, register: int, what: str, allowed) -> int:
        value = self._get(register)
        if len(value) != 1 or value[0] not in allowed:
            raise DeviceError('{0}: unexpected {1} {2}'.format(self.name, what, value.hex()))
        return value[0]

    def _put(self, register: int, value: Sequence[int], what: str) -> None:
        """Write a register and see that it took.  Only inside :meth:`_with_headset`.

        The headset says a write went well when it did not always: one that is
        not there to be read back afterwards did not happen.
        """
        value = bytes(value)
        answer = self._request(
            Family.CUSTOMER, protocol.put(register, value),
            lambda _sequence, frame: protocol.register_reply(frame, register | protocol.WRITE))
        if answer is None:
            raise DeviceError('{0} did not answer when register 0x{1:02x} was set'.format(
                self.name, register))
        if answer != b'\x00':
            raise DeviceError('{0} refused the {1}'.format(self.name, what))
        if self._get(register) != value:
            raise DeviceError('{0} did not keep the {1}'.format(self.name, what))

    def is_headset_connected(self) -> bool:
        """Whether the headset is on and linked to its receiver.

        The receiver says, and does so without the headset being asked a thing.
        """
        with self._lock:
            if time.monotonic() < max(self._quiet_until, self._silent_until):
                return False
            try:
                linked = self._ask(Link.GET_LINK) == 1
            except DeviceError:
                return False
            if not linked:
                self._off()
            return linked

    # -- power -------------------------------------------------------------
    def get_battery_level(self) -> int:
        return self._read(lambda: self._byte(
            Register.BATTERY, 'battery level', range(protocol.BATTERY_MAX + 1)),
            settings=False)

    def is_charging(self) -> bool:
        """Whether its cable is in, which is all it says: not when it is full."""
        return bool(self._read(lambda: self._byte(
            Register.CHARGING, 'charging state', (0, 1)), settings=False))

    def get_idle_time(self) -> int:
        """Seconds before it switches itself off; 0 means it never does."""
        return 60 * self._read(lambda: self._byte(
            Register.IDLE_MINUTES, 'sleep timer', range(256)))

    def set_idle_time(self, seconds: int) -> None:
        seconds = int(seconds)
        if seconds not in IDLE_SECONDS:
            raise DeviceError('the sleep timer can be {0} or {1} minutes, or 0 for '
                              'never'.format(
                                  ', '.join(str(m) for m in protocol.IDLE_MINUTES[1:-1]),
                                  protocol.IDLE_MINUTES[-1]))
        self._with_headset(lambda: self._put(
            Register.IDLE_MINUTES, (seconds // 60,), 'sleep timer'))

    # -- sound -------------------------------------------------------------
    def get_audio(self) -> dict:
        """All the sound settings at once, and whether the headset is there --
        or, ``receiver_silent``, whether its receiver has stopped answering."""
        def read() -> dict:
            return {
                'connected': True,
                # Always on; said so that what shows a preset does not show "off".
                'equalizer': True,
                'equalizer_preset': self._preset(),
                'equalizer_bands': self._bands(),
                'do_not_disturb': bool(self._byte(
                    Register.DO_NOT_DISTURB, 'do-not-disturb state', (0, 1))),
            }
        try:
            return self._read(read)
        except HeadsetOff:
            return {'connected': False}
        except ReceiverSilent:
            return {'connected': False, 'receiver_silent': True}

    def _preset(self) -> str:
        value = self._byte(Register.EQ_PRESET, 'equalizer preset',
                           protocol.EQ_PRESETS.values())
        return next(name for name, code in protocol.EQ_PRESETS.items() if code == value)

    def _bands(self) -> list:
        try:
            return protocol.decode_bands(self._get(Register.EQ_BANDS))
        except protocol.ProtocolError as error:
            raise DeviceError('{0}: {1}'.format(self.name, error)) from error

    def get_equalizer_preset(self) -> str:
        return self._read(self._preset)

    def set_equalizer_preset(self, preset: str) -> None:
        if preset not in protocol.EQ_PRESETS:
            raise DeviceError('no such preset: {0}; there is {1}'.format(
                preset, ', '.join(protocol.EQ_PRESETS)))
        self._with_headset(lambda: self._put(
            Register.EQ_PRESET, (protocol.EQ_PRESETS[preset],), 'preset'))

    def set_equalizer(self, enabled: bool) -> None:
        if not enabled:
            raise NotSupported("{0}'s equalizer cannot be switched off; its flat "
                               'preset is the plain one'.format(self.name))

    def get_equalizer_bands(self) -> list:
        """The custom curve, ten bands of -5 to 5."""
        return self._read(self._bands)

    def set_equalizer_bands(self, gains: Sequence[int]) -> None:
        """Set the custom curve, ten bands of -5 to 5, and switch to it."""
        try:
            bands = protocol.encode_bands(gains)
        except ValueError as error:
            raise DeviceError(str(error)) from error

        def write() -> None:
            self._put(Register.EQ_BANDS, bands, 'equalizer curve')
            self._put(Register.EQ_PRESET, (protocol.EQ_PRESETS['custom'],), 'preset')
        self._with_headset(write)

    def set_do_not_disturb(self, enabled: bool) -> None:
        self._with_headset(lambda: self._put(
            Register.DO_NOT_DISTURB, (int(bool(enabled)),), 'do-not-disturb mode'))

    # -- what the BlackSharks have and this one does not -------------------
    def _lacks(self, what: str) -> NotSupported:
        return NotSupported('{0} has no {1}'.format(self.name, what))

    def get_microphone_muted(self) -> bool:
        raise self._lacks('way to say whether its microphone is muted')

    def set_sidetone(self, enabled: bool) -> None:
        raise self._lacks('sidetone that can be set from here')

    def set_sidetone_level(self, level: int) -> None:
        raise self._lacks('sidetone that can be set from here')

    def set_dongle_led(self, mode: str) -> None:
        raise self._lacks('light on its receiver to set')

    def set_microphone_noise_cancelling(self, enabled: bool) -> None:
        raise self._lacks('noise cancelling to switch')

    def set_power_saving(self, enabled: bool) -> None:
        raise self._lacks('power saving to switch')

    # -- what the daemon asks of every device ------------------------------
    def enter_driver_mode(self, keys_handled: bool = False) -> None:
        """It has no driver mode."""

    def restore(self) -> None:
        """Its settings live in the headset, so there is nothing to put back."""

    def close(self) -> None:
        self.channel.close()


#: How long what the 0550 receiver was last asked is good for.  Each round of
#: questions has it pass requests on for a moment, and one user of
#: krisgfx9/Wireless-Device-Battery-Monitor had a headset go mute until both
#: were restarted with rounds more often than this.  Its author blames the
#: rounds and allows one a minute; that is not proven, but it costs nothing.
ROUND_SECONDS = 60.0
#: How long it is left alone after a round that failed: twice as long after
#: each, up to this.  The same source.
ROUND_SECONDS_MAX = 1800.0


class BarracudaCheckedDevice(BarracudaDevice):
    """A Barracuda X on the 1532:0550 receiver.

    The same registers, and another ceremony.  Every tool that has been seen to
    work with this receiver only tells it to pass requests on, asks, and tells
    it to stop; nobody has said what it makes of the questions the 0552 one is
    asked before and after (the link, the transport, where its route is now),
    so none of them is sent.

    What is read is read in one round and kept, and every getter answers from
    that; Studio asks for the sound settings every three seconds and for the
    battery every thirty.  :meth:`refresh_readings`, and everything that sets
    something, goes to the headset at once.  Between rounds the receiver is
    only listened to: it says by itself when the battery, the cable or the
    link changes.
    """

    _POWER = (Register.BATTERY, Register.CHARGING)
    _SETTINGS = (Register.EQ_PRESET, Register.EQ_BANDS, Register.DO_NOT_DISTURB,
                 Register.IDLE_MINUTES)

    def __init__(self, info: DeviceInfo, channel: TunnelChannel,
                 persistence: Optional[Persistence] = None):
        super().__init__(info, channel, persistence)
        channel.listener = self._hear
        self._clock = time.monotonic
        #: Register -> what it last held.
        self._values: dict = {}
        #: Whether a session is open, and a register is asked for rather than
        #: looked up.
        self._live = False
        #: The next time a getter may open a round, and when the last one ended.
        self._due = 0.0
        self._last_round = 0.0
        self._failures = 0
        #: Why the last round failed.
        self._error: Optional[DeviceError] = None
        #: Somebody has asked for the sound settings since they were last read.
        #: The battery alone is asked for all day long; they need not be.
        self._settings_wanted = True

    def capabilities(self) -> dict:
        capabilities = super().capabilities()
        # So that the command line, where a person is asking, asks the headset.
        capabilities['cached_readings'] = True
        return capabilities

    # -- what it says by itself --------------------------------------------
    def _hear(self, frame: bytes) -> None:
        """Take note of a change the headset reports unasked."""
        said = protocol.notification(frame)
        if said is None:
            return
        register, value = said
        if register != Register.LINK and register not in self._POWER:
            return
        self._values[register] = bytes((value,))
        if register != Register.LINK or value:
            # There is a headset: no reason left to wait longer than a minute.
            # Seen for the battery and the cable; that the link says 1 when it
            # comes back is inferred from the 0 in battery-hub issue #120.
            self._failures = 0
            self._due = min(self._due, self._last_round + ROUND_SECONDS)

    # -- the session -------------------------------------------------------
    def _pass_on(self, route: int) -> bool:
        """Tell the receiver where requests go; whether it said it would.

        Its acknowledgment is all there is to go by, see the class.
        """
        def accept(sequence: int, frame: bytes) -> Optional[bool]:
            try:
                taken = protocol.ack(frame, Family.LINK, sequence)
            except protocol.ProtocolError:
                return False
            return None if taken is None else True
        return bool(self._request(Family.LINK, (Link.SET_ROUTE, route), accept))

    def _with_headset(self, work: Callable, settings: bool = True):
        """Do `work` with the receiver passing requests on, whenever that is asked."""
        with self._lock:
            try:
                return self._session(work)
            except (HeadsetOff, ReceiverSilent) as error:
                self._failed(error)
                raise

    def _session(self, work: Callable):
        begun = self.channel.begun
        passing = False
        try:
            passing = self._pass_on(protocol.ROUTE_REMOTE)
            if not passing:
                # No acknowledgment, or a refusal: what nightdevx's tool and
                # others take for the headset being off.
                raise self._off()
            self._live = True
            if not self._linked():
                raise self._off()
            result = work()
            if self._error is not None:
                self._catch_up()
            return result
        finally:
            self._live = False
            if self.channel.begun != begun:
                # Even if nothing was heard of the first request: it may have
                # been done all the same.
                self._stop_passing_on(attempts=2 if passing else 1)

    def _stop_passing_on(self, attempts: int) -> None:
        for _attempt in range(attempts):
            try:
                if self._pass_on(protocol.ROUTE_LOCAL):
                    return
            except DeviceError as error:
                self.channel_note('not set back: {0}'.format(error))
        # What was read or written is good all the same, and the next session
        # starts by setting the route in any case.
        logger.debug('%s: the receiver did not say it went back to answering for itself',
                     self.name)

    def _linked(self) -> bool:
        """Whether a headset is linked, which the register says and nothing else.

        Only one capture (LiuYaGuang702's) has it asked for, so no answer is
        not held against the headset: what is asked next will tell.
        """
        try:
            return self._byte(Register.LINK, 'link state', (0, 1)) == 1
        except ReceiverSilent:
            raise
        except DeviceError as error:
            self.channel_note('link state: {0}'.format(error))
            return True

    # -- what was read, and when to read it again --------------------------
    def _get(self, register: int) -> bytes:
        """Ask for a register in a session, and look it up outside one."""
        if self._live:
            self._values.pop(register, None)
            value = self._values[register] = super()._get(register)
            return value
        if register not in self._values:
            raise DeviceError('{0} did not answer when asked for register 0x{1:02x}'.format(
                self.name, register))
        return self._values[register]

    def _read_all(self, settings: bool) -> None:
        """Only in a session.  Without a battery level there was no answer at
        all; of the rest, what is not answered is left for its getter to say."""
        self._get(Register.BATTERY)
        registers = self._POWER[1:] + (self._SETTINGS if settings else ())
        for position, register in enumerate(registers):
            try:
                self._get(register)
            except DeviceError as error:
                self.channel_note(str(error))
                # Silence costs the whole wait, so the others are not tried.
                for other in registers[position:]:
                    self._values.pop(other, None)
                break

    def _round(self, settings: bool) -> None:
        """Read everything at once, and remember how it went."""
        self._error = None
        self._settings_wanted = False
        try:
            self._with_headset(lambda: self._read_all(settings))
        except (HeadsetOff, ReceiverSilent):
            pass        # remembered where it was raised
        except DeviceError as error:
            self._failed(error)
        else:
            self._succeeded()

    def _catch_up(self) -> None:
        """A session that worked after a round that did not: read the lot now,
        rather than go on saying the headset is off for as long as it takes."""
        try:
            self._read_all(settings=True)
        except DeviceError as error:
            self.channel_note(str(error))
        else:
            self._succeeded()

    def _succeeded(self) -> None:
        self._error = None
        self._failures = 0
        self._last_round = self._clock()
        self._due = self._last_round + ROUND_SECONDS
        if self._silent:
            self._silent = False
            logger.info('%s: the receiver answers again', self.name)

    def _failed(self, error: DeviceError) -> None:
        now = self._clock()
        if now >= self._due:
            # Only for the rounds nobody asked for: someone trying a few times
            # over must not put off the next by half an hour.
            self._failures += 1
        self._error = error
        self._settings_wanted = True
        self._last_round = now
        self._due = now + min(ROUND_SECONDS * 2 ** self._failures, ROUND_SECONDS_MAX)

    def _read(self, work: Callable, settings: bool = True):
        """Answer from the last round, and have a new one only when it is time."""
        with self._lock:
            self.channel.hear()
            if settings:
                self._settings_wanted = True
            if self._clock() >= self._due:
                self._round(self._settings_wanted)
            if self._error is not None:
                raise type(self._error)(str(self._error))
            if self._values.get(Register.LINK) == b'\x00':
                raise HeadsetOff('{0} is switched off'.format(self.name))
            return work()

    def refresh_readings(self) -> None:
        """Read everything now.  How it went is for the getters to say."""
        with self._lock:
            self._round(settings=True)

    def is_headset_connected(self) -> bool:
        """Whether the headset answered last time, and has not said it left since."""
        try:
            return self._read(lambda: True, settings=False)
        except DeviceError:
            return False


def build(info: DeviceInfo, channel: TunnelChannel,
          persistence: Optional[Persistence] = None) -> BarracudaDevice:
    """The device for whichever of its receivers this is."""
    checked = channel.framing is protocol.CHECKED
    return (BarracudaCheckedDevice if checked else BarracudaDevice)(info, channel, persistence)
