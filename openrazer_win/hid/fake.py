"""An in-process Razer device emulator.

Used by the test suite and by ``openrazer-win --demo``, so the daemon, client
library, CLI and tray can all be exercised end to end without hardware.  The
emulator implements enough of the vendor protocol to be indistinguishable from
a real device at the transport level: it validates the CRC, echoes the command
class and id back, and keeps per-LED state so reads return what was written.
"""
from __future__ import annotations

import itertools
import queue
from typing import Optional

from ..protocol import barracuda, blackshark, blackshark_v3, blackshark_v3x, kraken_v3
from ..protocol.report import REPORT_SIZE, RazerReport, Status, calculate_crc
from .base import HidDeviceInfo, HidError

_SERIAL_COUNTER = itertools.count(1)


class FakeHeadset:
    """The registers of a BlackShark V2 HyperSpeed, and its way of answering."""

    def __init__(self, serial: str, wired: bool):
        self.serial = serial
        self.wired = wired
        #: Off means the receiver is there and the headset does not answer it.
        self.switched_on = True
        self.registers = {
            blackshark.Command.FIRMWARE: bytes((1, 7, 0, 0)),
            blackshark.Command.EQ_PRESET: b'\x00',
            blackshark.Command.EQ_BANDS: bytes(10),
            blackshark.Command.SIDETONE: b'\x01',
            blackshark.Command.SIDETONE_LEVEL: b'\x05',
            blackshark.Command.EQ_ENABLED: b'\x01',
            blackshark.Command.BATTERY: b'\x55',
            blackshark.Command.DO_NOT_DISTURB: b'\x00',
            blackshark.Command.CHARGING: b'\x01' if wired else b'\x00',
            blackshark.Command.IDLE_MINUTES: b'\x1e',
            blackshark.Command.MIC_MUTED: b'\x00',
            blackshark.Command.DONGLE_LED: b'\x01',
        }
        #: Every request, for a test to look at the order they came in.
        self.requests: list = []
        #: Set to a status to make every command fail with it.
        self.force_status: Optional[int] = None
        #: Firmware without the receiver's link register (0x20).
        self.rf_link_supported = True

    def answer(self, data: bytes) -> Optional[bytes]:
        """The input report `data` draws, or ``None`` if nothing would reply."""
        if len(data) != blackshark.REPORT_SIZE or data[0] != blackshark.REPORT_ID:
            raise HidError('bad BlackShark report')
        checksum = 0
        for byte in data[:62]:
            checksum ^= byte
        if data[62] != checksum:
            return None         # the microcontroller drops these without a word
        domain, command, count = data[9], data[10], data[12]
        payload = bytes(data[13:13 + count])
        self.requests.append((domain, command, payload))
        local = domain == blackshark.DOMAIN_LOCAL
        if not self.wired and not local and not self.switched_on:
            return None

        if self.force_status is not None:
            status, body = self.force_status, b'\x00'
        elif command & blackshark.WRITE:
            status, body = self._write(command & ~blackshark.WRITE, payload)
        else:
            status, body = self._read(command)
        reply = bytearray(blackshark.REPORT_SIZE)
        reply[0] = blackshark.REPORT_ID
        reply[1] = status
        reply[2] = data[2]
        reply[6] = 4 + len(body)
        reply[8] = 0x80
        # On the cable the headset signs its replies as it would on the radio.
        reply[9] = blackshark.DOMAIN_HEADSET if self.wired else domain
        reply[10] = command
        reply[11] = 1
        reply[12] = len(body)
        reply[13:13 + len(body)] = body
        for byte in reply[1:62]:
            reply[62] ^= byte
        return bytes(reply)

    def _read(self, command: int) -> tuple:
        if command == blackshark.Command.SERIAL:
            return blackshark.Status.OK, self.serial.encode('ascii')[:16].ljust(16, b'\x00')
        if command == blackshark.Command.RF_LINK:
            if self.wired or not self.rf_link_supported:
                return blackshark.Status.UNSUPPORTED, b''
            return blackshark.Status.OK, bytes((1 if self.switched_on else 0,))
        if command == blackshark.Command.DONGLE_LED and self.wired:
            return blackshark.Status.UNSUPPORTED, b''
        if command in self.registers:
            return blackshark.Status.OK, self.registers[command]
        return blackshark.Status.UNSUPPORTED, b''

    def _write(self, command: int, payload: bytes) -> tuple:
        if command not in self.registers:
            return blackshark.Status.UNSUPPORTED, b'\x01'
        if command == blackshark.Command.EQ_BANDS:
            payload = bytes((byte - 5) & 0xFF for byte in payload)
        self.registers[command] = payload
        return blackshark.Status.OK, b'\x00'


class FakeHeadsetV3X:
    """What a BlackShark V3 X keeps, and its way of answering."""

    def __init__(self, serial: str, wired: bool):
        self.serial = serial
        self.wired = wired
        #: Off means the receiver is there with no headset to pass things on to.
        self.switched_on = True
        self.firmware = (1, 0, 14)
        self.battery = 85
        self.charging = wired
        self.idle_seconds = 600
        self.power_saving = False
        self.sidetone = 0
        self.noise_cancelling = False
        self.preset = 0
        #: Each preset keeps a curve of its own.
        self.curves = {preset: [0] * len(blackshark_v3x.EQ_FREQUENCIES)
                       for preset in blackshark_v3x.EQ_PRESETS.values()}
        #: Every request, as (class, command, arguments), in the order they came.
        self.requests: list = []
        #: What a receiver took for a headset that was off, and never passed on.
        self.lost: list = []
        #: Set to a status to make every command answer with it.
        self.force_status: Optional[int] = None
        #: How many reads come too soon, and get the reply before this one.
        self.slow = 0
        self._reply = bytes(blackshark_v3x.REPORT_SIZE)
        self._previous = self._reply

    def set_feature(self, data: bytes) -> None:
        if len(data) != blackshark_v3x.REPORT_SIZE or data[0] != blackshark_v3x.REPORT_ID:
            raise HidError('bad BlackShark V3 X report')
        if data[62] != blackshark_v3x.checksum(data):
            return              # dropped without a word
        command_class, command = data[7], data[8]
        arguments = bytes(data[9:9 + data[6]])
        self.requests.append((command_class, command, arguments))
        status, body = self._run(command_class, command, arguments)
        reply = bytearray(blackshark_v3x.REPORT_SIZE)
        reply[0] = blackshark_v3x.REPORT_ID
        reply[1] = status
        reply[2] = data[2]
        reply[6] = len(body)
        reply[7] = command_class
        reply[8] = command
        reply[9:9 + len(body)] = body
        reply[62] = blackshark_v3x.checksum(reply)
        self._previous, self._reply = self._reply, bytes(reply)

    def get_feature(self, length: int, report_id: int) -> bytes:
        if report_id != blackshark_v3x.REPORT_ID:
            raise HidError('unexpected report id 0x{0:02x}'.format(report_id))
        if self.slow:
            self.slow -= 1
            return self._previous[:length]
        return self._reply[:length]

    def _run(self, command_class: int, command: int, arguments: bytes) -> tuple:
        status = blackshark_v3x.Status
        if self.force_status is not None:
            return self.force_status, b''
        reading = bool(command & blackshark_v3x.READ)
        command &= ~blackshark_v3x.READ
        linked = self.wired or self.switched_on
        if command_class == blackshark_v3x.Class.INFO:
            # The receiver answers these itself, with zeroes for a headset it
            # has not heard from.
            answers = {
                blackshark_v3x.Command.SERIAL: self.serial.encode('ascii')[:22].ljust(22, b'\x00'),
                blackshark_v3x.Command.FIRMWARE: bytes(self.firmware) + b'\x00',
            }
            if not reading or command not in answers:
                return status.UNSUPPORTED, b''
            return status.OK, answers[command] if linked else bytes(len(answers[command]))
        if reading:
            body = self._read(command_class, command)
            if body is None:
                return status.UNSUPPORTED, b''
            # Well formed and all 0xFF is what a headset out of reach looks like.
            return status.OK, body if linked else b'\xff' * len(body)
        if not linked:
            self.lost.append((command_class, command, arguments))
            return status.OK, arguments
        if not self._write(command_class, command, arguments):
            return status.UNSUPPORTED, b''
        return status.OK, arguments

    def _read(self, command_class: int, command: int) -> Optional[bytes]:
        cls, cmd = blackshark_v3x.Class, blackshark_v3x.Command
        return {
            (cls.POWER, cmd.BATTERY): bytes((0, self.battery)),
            (cls.POWER, cmd.CHARGING): bytes((0, self.charging)),
            (cls.POWER, cmd.SLEEP): bytes((self.idle_seconds >> 8, self.idle_seconds & 0xFF)),
            (cls.POWER, cmd.POWER_SAVING): bytes((0, self.power_saving)),
            (cls.AUDIO, cmd.EQ_PRESET): bytes((0, 1, 0, self.preset)),
            (cls.AUDIO, cmd.EQ_BANDS): bytes((0, 1)) + blackshark_v3x.encode_bands(
                self.curves[self.preset]),
            (cls.AUDIO, cmd.SIDETONE): bytes((0, 3, self.sidetone)),
            (cls.AUDIO, cmd.NOISE_CANCELLING): bytes((0, self.noise_cancelling)),
        }.get((command_class, command))

    def _write(self, command_class: int, command: int, arguments: bytes) -> bool:
        cls, cmd = blackshark_v3x.Class, blackshark_v3x.Command
        key = (command_class, command)
        if key == (cls.POWER, cmd.SLEEP):
            seconds = (arguments[0] << 8) | arguments[1]
            if seconds < 300:
                return False        # nothing under five minutes, and no "never"
            self.idle_seconds = seconds
        elif key == (cls.POWER, cmd.POWER_SAVING):
            self.power_saving = bool(arguments[1])
        elif key == (cls.AUDIO, cmd.EQ_PRESET):
            self.preset = arguments[3]
        elif key == (cls.AUDIO, cmd.EQ_BANDS):
            self.curves[self.preset] = blackshark_v3x.decode_bands(arguments[2:12])
        elif key == (cls.AUDIO, cmd.SIDETONE):
            self.sidetone = arguments[2]
        elif key == (cls.AUDIO, cmd.NOISE_CANCELLING):
            self.noise_cancelling = bool(arguments[1])
        else:
            return False
        return True


def _onboard_seed() -> dict:
    """Onboard memory as read from a real Basilisk V3 (fw 1.x, 2026-11-16).

    Bindings are ``(profile, button, layer) -> (fn, size, data)``.  Profile 0 is
    the live copy of the active one, so every profile starts out the same.
    """
    buttons = [1, 2, 3, 5, 4, 0x34, 0x35, 0x60, 0x0F, 0x0E, 0x6A, 9, 10]
    special = {
        (3, 1): (0x03, 3, (0x16, 0x15, 0x01)),
        (0x34, 0): (0x03, 3, (0x3C, 0xAE, 0x01)), (0x34, 1): (0x0E, 3, (0x68, 0x00, 0x14)),
        (0x35, 0): (0x03, 3, (0x03, 0x6D, 0x01)), (0x35, 1): (0x0E, 3, (0x69, 0x00, 0x14)),
        (0x60, 0): (0x06, 1, (0x06,)), (0x60, 1): (0x06, 1, (0x06,)),
        (0x0F, 0): (0x02, 2, (0x00, 0xE0)), (0x0F, 1): (0x06, 5, (0x05, 0x01, 0x90, 0x01, 0x90)),
        (0x0E, 0): (0x07, 1, (0x04,)), (0x0E, 1): (0x07, 1, (0x04,)),
        (0x6A, 0): (0x12, 1, (0x01,)), (0x6A, 1): (0x12, 1, (0x01,)),
    }
    bindings = {}
    for profile in range(5):
        for button in buttons:
            for layer in (0, 1):
                fn, size, data = special.get((button, layer), (0x01, 1, (button,)))
                bindings[(profile, button, layer)] = (fn, size, bytes(data).ljust(5, b'\0'))
    macros = {  # id -> (name, event bytes), as the same mouse stores them
        0x1615: ('Macro 6', bytes.fromhex('01e3012b022b02e31114')),
        0x3CAE: ('Macro 2', bytes.fromhex('01e001e30150025002e3110302e01114')),
        0x036D: ('Macro 4', bytes.fromhex('01e001e3014f024f02e3110302e01114')),
    }
    return {'max': 5, 'active': 1, 'profiles': [1, 2, 3, 4],
            'names': {2: '1', 3: '2', 4: 'TEJAS-LOQ-Default'},
            'buttons': buttons, 'bindings': bindings, 'macros': macros}


def _single_profile_seed() -> dict:
    """Onboard memory of a mouse with no profile button: the Viper Ultimate.

    It lists no profiles and cannot say which is active; its bindings are
    profile 0 alone (issue #24, as the reporter's unit answers).
    """
    buttons = [1, 2, 3, 4, 5, 6, 7, 0x60, 9, 10]
    # The right-hand pair does what the left-hand one does: back and forward.
    does = {6: (0x01, 4), 7: (0x01, 5), 0x60: (0x06, 6)}
    bindings = {}
    for button in buttons:
        fn, arg = does.get(button, (0x01, button))
        for layer in (0, 1):
            bindings[(0, button, layer)] = (fn, 1, bytes((arg,)).ljust(5, b'\0'))
    return {'max': 0, 'active': None, 'profiles': [], 'names': {},
            'buttons': buttons, 'bindings': bindings, 'macros': {}}


#: Products whose onboard memory has no profile list.
SINGLE_PROFILE_PIDS = frozenset({0x007A, 0x007B})

#: Products with one onboard profile that answer the active-profile read with
#: a failure: the Viper V4 Pro, cable and receiver (rztray, checked on fw 1.3).
VIPER_V4_ONBOARD_PIDS = frozenset({0x00E5, 0x00E6})


def _viper_v4_seed() -> dict:
    """Onboard memory of a Viper V4 Pro: one profile, eight buttons.

    It lists profile 1 but refuses to say which profile is active (status
    FAILURE), so the only listed profile is taken as the one in use.  Buttons
    and bindings are the ones its own panel reported in rztray's checks.
    """
    buttons = [1, 2, 3, 4, 5, 0x60, 9, 10]
    does = {0x60: (0x06, 6)}
    bindings = {}
    for button in buttons:
        fn, arg = does.get(button, (0x01, button))
        for layer in (0, 1):
            bindings[(1, button, layer)] = (fn, 1, bytes((arg,)).ljust(5, b'\0'))
            bindings[(0, button, layer)] = bindings[(1, button, layer)]
    return {'max': 1, 'active': None, 'active_fails': True, 'profiles': [1],
            'names': {}, 'buttons': buttons, 'bindings': bindings, 'macros': {}}


def _basilisk_v4_pro_seed() -> dict:
    """Onboard memory of a Basilisk V4 Pro fresh from the factory (discussion #75).

    The ids and the normal layer are what fn-milans/Serpentine and
    DhanwanthParameswar/basilisk-v4-pro-macos read on real units, each with the
    length byte the mouse gives: the wheel tilt says 1 and uses three bytes.
    Assumed here: the order of the list, which no source gives (the Basilisk V4
    HyperSpeed's is followed), and a Hypershift layer that repeats the normal one.
    """
    factory = {
        0x01: (0x01, 1, (0x01,)), 0x02: (0x01, 1, (0x02,)), 0x03: (0x01, 1, (0x03,)),
        0x04: (0x01, 1, (0x04,)), 0x05: (0x01, 1, (0x05,)),
        0x34: (0x0E, 1, (0x68, 0x00, 0x14)), 0x35: (0x0E, 1, (0x69, 0x00, 0x14)),
        0x60: (0x06, 1, (0x06,)), 0x6A: (0x12, 1, (0x01,)), 0x0E: (0x07, 1, (0x04,)),
        0x39: (0x0C, 1, (0x39,)), 0x80: (0x00, 1, (0x00,)),
        0x09: (0x01, 1, (0x09,)), 0x0A: (0x01, 1, (0x0A,)),
    }
    bindings = {(profile, button, layer): (fn, size, bytes(data).ljust(5, b'\0'))
                for button, (fn, size, data) in factory.items()
                for profile in (0, 1) for layer in (0, 1)}
    return {'max': 5, 'active': 1, 'profiles': [1], 'names': {},
            'buttons': list(factory), 'bindings': bindings, 'macros': {}}


#: Products with the Basilisk V4 Pro's buttons: on the cable and on its receiver.
BASILISK_V4_PRO_PIDS = frozenset({0x00E2, 0x00E3})

#: Mice that ignore the plain DPI command and only go by the DPI stages of
#: their active profile: the Basilisk V4 Pro, wired and on its receiver
#: (openrazer/openrazer#2975).  A DPI write leaves them as they were, and the
#: DPI they report is the active stage's.
STAGE_DPI_PIDS = frozenset({0x00E2, 0x00E3})


#: Onboard-memory commands (class 0x02 bindings, 0x05 profiles, 0x06 macro reads).
ONBOARD_COMMANDS = frozenset(((0x02, 0x84), (0x02, 0x8C), (0x02, 0x0C),
                              (0x05, 0x81), (0x05, 0x84), (0x05, 0x88), (0x05, 0x04),
                              (0x06, 0x8B), (0x06, 0x8C), (0x06, 0x88), (0x06, 0x89)))


class FakeBlackSharkV2Pro:
    """A BlackShark V2 Pro (2023)'s receiver and the headset behind it (issue #32).

    "PA" frames in, "PI" replies out, written through the interrupt endpoint.
    The headset answers only once the receiver is in remote mode, as the real
    one does after its link dozes.
    """

    def __init__(self):
        from ..protocol import blackshark_v2pro as v2pro
        self.protocol = v2pro
        #: Off means the receiver is there and the headset does not answer it.
        self.on = True
        self.remote = False
        self.registers = {0x21: 64, 0x2A: 0, 0x2C: 15, 0x18: 0, 0x19: 7, 0x27: 0, 0x55: 0,
                          0x02: 2}
        self.frames: list = []

    def write(self, data: bytes) -> list:
        v2pro = self.protocol
        self.frames.append(bytes(data))
        if data[5:7] != b'PA':
            return []
        family, length = data[7], data[9]
        body = data[10:10 + length]
        if family == v2pro.FAMILY_RECEIVER and body[:1] == bytes((v2pro.REMOTE_MODE,)):
            self.remote = body[1:2] == b'\x01'
            return []
        if family != v2pro.FAMILY_HEADSET or not self.remote or not self.on:
            return []
        register = body[0]
        if register & v2pro.WRITE:
            count = body[2]
            if count:
                self.registers[register & ~v2pro.WRITE] = body[3]
            return [self._reply(register, b'\x00')]
        value = self.registers.get(register)
        if value is None:
            return []
        return [self._reply(register, bytes((value,)) if register != 0x02 else bytes((2, 6)) + bytes(22))]

    @staticmethod
    def _reply(register: int, data: bytes) -> bytes:
        body = bytes((0x00, register, 0x01, len(data))) + data
        report = bytes((0x02, 13 + len(data), 0x50, 0x49, 0x08, 0xCE, 0x2D, 0x83, 0x03, 0x00,
                        len(body) - 1)) + body
        return report.ljust(64, b'\x00')


class FakeHeadsetV3:
    """A BlackShark V3, V3 Pro or Xbox edition, and its way of answering."""

    #: The curves the capture of issue #39 and openrazer/openrazer#2794 have for
    #: the factory slots, as the registers keep them.
    CURVES = {0: '00000000000000000000', 1: '02020505018102030303', 2: '03030381848402030303',
              3: '02020000018181030303', 4: '01018100020004040483'}

    def __init__(self, emit, product_id: int):
        self._emit = emit
        self.product_id = product_id
        self.wired = product_id in blackshark_v3.WIRED_PRODUCT_IDS
        #: Off means the receiver is there and answers 0xFF for the headset.
        self.switched_on = True
        #: Nothing comes back at all, as from a receiver that has hung.
        self.silent = False
        command = blackshark_v3.Command
        self.registers = {
            command.FIRMWARE: bytes((1, 4, 4, 0, 1, 3, 2, 0)),
            command.SIDETONE: b'\x01',
            command.SIDETONE_LEVEL: b'\x05',
            command.BATTERY: b'\x4f',
            command.CHARGING: b'\x01' if self.wired else b'\x00',
            command.IDLE_MINUTES: b'\x1e',
            command.MIC_MUTED: b'\x00',
            command.DONGLE_LED: b'\x00',
        }
        #: Slot -> its ten gains, and the five bytes that follow its number.
        self.curves = {slot: bytes.fromhex(curve) for slot, curve in self.CURVES.items()}
        self.slots = {slot: bytearray((slot, 1, int(slot == 0), 0x0A, 0)) for slot in self.CURVES}
        if product_id in blackshark_v3.PRO_PRODUCT_IDS:
            for slot in range(blackshark_v3.CUSTOM_SLOT, blackshark_v3.LAST_SLOT + 1):
                self.curves[slot] = bytes(10)
                self.slots[slot] = bytearray((slot, 0, 0, 0x0A, 0))
        self.editing = False
        #: Every request, as (target, command, data), in the order they came.
        self.requests: list = []
        #: Writes acknowledged and not kept: for a headset that is off, or for
        #: every one while `forgetful`, as just after it comes on.
        self.lost: list = []
        self.forgetful = False
        #: Register -> status, for one this unit refuses.
        self.refused: dict = {}
        #: Registers it says nothing about at all.
        self.mute_about: set = set()
        #: The receiver's link register; without it that is a refusal.
        self.link_register = True
        #: Register -> data the headset reports by itself just before its next answer.
        self.interjections: list = []

    def report(self, target: int, command: int, kind: int, data: bytes, status: int = 2) -> bytes:
        report = bytearray(blackshark_v3.REPORT_SIZE)
        report[0], report[1], report[2] = blackshark_v3.REPORT_ID, status, 0x60
        report[6] = 4 + len(data)
        report[9], report[10], report[11], report[12] = target, command, kind, len(data)
        report[13:13 + len(data)] = data
        for byte in report[:62]:
            report[62] ^= byte
        return bytes(report)

    def push(self, command: int, data: bytes) -> None:
        """Say something unasked, as a press of the mute button does."""
        self._emit(self.report(0x00, command, 2, data))

    def press_mute(self, muted: bool) -> None:
        self.registers[blackshark_v3.Command.MIC_MUTED] = bytes((muted,))
        self.push(blackshark_v3.Command.MIC_MUTED, bytes((muted,)))

    def answer(self, data: bytes) -> Optional[bytes]:
        if len(data) != blackshark_v3.REPORT_SIZE or data[0] != blackshark_v3.REPORT_ID:
            raise HidError('bad BlackShark V3 report')
        checksum = 0
        for byte in data[:62]:
            checksum ^= byte
        if data[62] != checksum or data[6] != 4 + data[12]:
            return None
        target, command, count = data[9], data[10], data[12]
        body = bytes(data[13:13 + count])
        self.requests.append((target, command, body))
        for pushed in self.interjections:
            self.push(*pushed)
        self.interjections = []
        if self.silent or command & ~blackshark_v3.WRITE in self.mute_about:
            return None
        status, reply = self._run(target, command, body)
        return self.report(target, command, 1, reply, status)

    def _run(self, target: int, command: int, body: bytes) -> tuple:
        ok, unsupported = blackshark_v3.Status.OK, blackshark_v3.Status.UNSUPPORTED
        names = blackshark_v3.Command
        register = command & ~blackshark_v3.WRITE
        if register in self.refused:
            return self.refused[register], b''
        if target == blackshark_v3.DOMAIN_LOCAL:
            if self.wired:
                return unsupported, b''
            if command == names.LINK and self.link_register:
                return ok, b'\x01\x01' if self.switched_on else b'\x00\x00'
            if command == names.FIRMWARE:
                return ok, bytes((1, 3, 3, 0))
            return unsupported, b''
        if command & blackshark_v3.WRITE:
            if not self.switched_on or self.forgetful:
                self.lost.append((register, body))
                return ok, b'\x00'
            return (ok, b'\x00') if self._write(register, body) else (ok, b'\x01')
        if not self.switched_on:
            return ok, b'\xff'
        if register == names.EQ_SLOT:
            if not body or body[0] not in self.slots:
                return unsupported, b''
            return ok, body[:1] + bytes(self.slots[body[0]])
        if register == names.EQ_BANDS:
            if not body or body[0] not in self.curves:
                return unsupported, b''
            return ok, body[:1] + self.curves[body[0]]
        if register in self.registers:
            return ok, self.registers[register]
        return unsupported, b''

    def _write(self, register: int, body: bytes) -> bool:
        names = blackshark_v3.Command
        if register == names.EQ_EDIT:
            self.editing = body == bytes((blackshark_v3.EQ_EDIT_BEGIN,))
        elif register == names.EQ_COMMIT:
            pass
        elif register == names.EQ_BANDS:
            if body[0] not in self.curves:
                return False
            self.curves[body[0]] = body[1:11]
            self.slots[body[0]][4] = 1
        elif register == names.EQ_SLOT:
            if body[0] not in self.slots:
                return False
            # Without the edit around it, it is kept and nothing is switched.
            if self.editing and body[3] == 1:
                for slot in self.slots.values():
                    slot[2] = 0
                self.slots[body[0]][:] = body[1:]
        elif register in (names.SIDETONE, names.SIDETONE_LEVEL, names.IDLE_MINUTES,
                          names.DONGLE_LED):
            self.registers[register] = body
        else:
            return False        # nothing here has been seen to take anything else
        return True


class FakeBarracuda:
    """A Barracuda X's receiver, the headset behind it, and their way of answering.

    With :data:`barracuda.CHECKED` it is the 1532:0550 one.  That one leaves
    everything but its route and the headset's registers unanswered: nobody
    has said what it does with the rest, so nothing may depend on it.
    """

    #: The play/pause button going down, on the report it has to itself.
    MEDIA_PRESS = bytes((0x02, 0x00, 0x02, 0x00, 0x00))
    #: The transport status with a headset linked, as one gave it.
    TRANSPORT = 0x1B

    def __init__(self, emit=None, framing=barracuda.PLAIN):
        self.framing = framing
        self._checked = framing is barracuda.CHECKED
        #: The play/pause button of this receiver.  Report 2 is taken on the
        #: 0550, whose button is on a three-byte report; its id is a guess.
        self.media_press = bytes((0x01, 0x02, 0x00)) if self._checked else self.MEDIA_PRESS
        #: What the next writes are answered with when asked for; those that
        #: are not taken go no further.  Taken, once there are none left, and
        #: ``None`` for a GET_REPORT that fails.
        self.statuses: list = []
        self._status: Optional[int] = None
        #: Every report written to the 0550 one, as it came.
        self.written: list = []
        #: Put all the frames of an answer in one report, as it was captured.
        self.joined = False
        #: Acknowledge being told to pass requests on with no headset there.
        #: Not known, so both have to work.
        self.acks_when_off = True
        #: What a report is filled up with after its last byte that counts.
        self._left_over = bytes(barracuda.REPORT_SIZE)
        #: Where what it says unasked goes: the queue of input reports.
        self._emit = emit or (lambda report: None)
        self._switched_on = True
        #: Where requests for the headset go; they are only passed on at 1.
        self.route = barracuda.ROUTE_LOCAL
        register = barracuda.Register
        self.registers = {
            register.EQ_PRESET: b'\x00',
            register.EQ_BANDS: bytes((5,)) * 10,
            register.BATTERY: b'\x55',
            register.DO_NOT_DISTURB: b'\x00',
            register.CHARGING: b'\x00',
            register.IDLE_MINUTES: b'\x0f',
        }
        #: Every request, as (family, payload), in the order they came.
        self.requests: list = []
        #: Cut every frame of a reply in two, across two input reports.
        self.split = False
        #: Input reports that arrive ahead of every reply, and between the two
        #: halves of one that is split.  Only another report id can come in the
        #: middle of a frame; a notification there would be part of it.
        self.before_reply: list = []
        self.inside_reply: list = []
        #: Requests that draw nothing at all, as (family, first payload byte).
        self.silent: set = set()
        #: Draws nothing at all for any request, as a receiver left hours with
        #: its headset off was seen to (issue #57).
        self.asleep = False
        #: Registers whose writes are taken, answered as done, and not kept.
        self.forgetful: set = set()
        #: Told to change the route, the receiver says yes and does not.
        self.stuck_route = False
        #: What the read length is answered with: 240, as the reference saw,
        #: or 0, as a receiver on Windows said (issue #21).
        self.read_length_result = barracuda.READ_MAX_LEN_RESULT
        #: Set to a status to have every request acknowledged with it.
        self.force_status: Optional[int] = None
        #: The receiver numbers what it sends itself.
        self._counter = 0xC0

    # -- the headset ---------------------------------------------------------
    @property
    def switched_on(self) -> bool:
        """Off means the receiver is there with no headset linked to it."""
        return self._switched_on

    @switched_on.setter
    def switched_on(self, value: bool) -> None:
        value = bool(value)
        if value == self._switched_on:
            return
        self._switched_on = value
        # The receiver says so at once, twice over.
        if not self._checked:
            self._emit(self.report(self._link_frame(barracuda.Link.GET_LINK, int(value))))
        self._emit(self._pack(self.notification(barracuda.Register.LINK, int(value))))

    def change(self, register: int, value: int) -> None:
        """The battery or the cable changes, and the headset says so unasked."""
        self.registers[register] = bytes((value,))
        self._emit(self._pack(self.notification(register, value)))

    # -- frames --------------------------------------------------------------
    def _frame(self, family: int, data: bytes) -> bytes:
        self._counter = (self._counter + 1) & 0xFF
        return (bytes((0x50, 0x49, family, self._counter, 0, 0, 0, 0,
                       len(data) & 0xFF, len(data) >> 8)) + data)

    def _link_frame(self, command: int, value: int) -> bytes:
        return self._frame(barracuda.Family.LINK, bytes((command, value)))

    def notification(self, register: int, value: int) -> bytes:
        """The frame the headset sends unasked when `register` changes."""
        return self._frame(barracuda.Family.CUSTOMER, bytes((register, 0x02, 0x01, value)))

    @staticmethod
    def report(chunk: bytes) -> bytes:
        """One input report carrying `chunk` of the stream."""
        return (bytes((barracuda.PLAIN.report_id, 0x80, len(chunk))) + chunk).ljust(
            barracuda.REPORT_SIZE, b'\x00')

    def _pack(self, chunk: bytes) -> bytes:
        """As :meth:`report`, in this receiver's own way.

        The 0550 one does not clear what the last report left behind
        (battery-hub issue #120).
        """
        if not self._checked:
            return self.report(chunk)
        head = bytes((self.framing.report_id, len(chunk))) + chunk
        self._left_over = head + self._left_over[len(head):]
        return self._left_over

    def _reports(self, frames: list) -> list:
        reports = list(self.before_reply) if frames else []
        if self.joined and frames:
            return reports + [self._pack(b''.join(frames))]
        for frame in frames:
            if self.split:
                # Inside the header, where a careless reader would trip.
                reports.append(self._pack(frame[:7]))
                reports.extend(self.inside_reply)
                reports.append(self._pack(frame[7:]))
            else:
                reports.append(self._pack(frame))
        return reports

    # -- answering -----------------------------------------------------------
    def answer(self, data: bytes) -> None:
        """A SET_REPORT, which the real receiver lets go by unanswered."""
        raise HidError('the Barracuda X takes its reports on the interrupt endpoint')

    def write(self, data: bytes) -> list:
        """The input reports that `data`, written to the interrupt endpoint, draws."""
        header = self.framing.header
        if (len(data) != barracuda.REPORT_SIZE or data[0] != self.framing.report_id
                or data[1] != 0x80 or data[header:header + 2] != b'\x50\x41'):
            raise HidError('bad Barracuda report')
        if self._checked:
            self.written.append(bytes(data))
            if self._crc(data) != data[3] | data[4] << 8:
                raise HidError('bad Barracuda checksum')
            self._status = self.statuses.pop(0) if self.statuses else self.framing.TAKEN
            if self._status is not None and self._status != self.framing.TAKEN:
                return []
        frame = data[header:header + data[2]]
        family, sequence = frame[2], frame[3]
        start = 6 if family == barracuda.Family.DIAG else 5
        length = frame[4] | (frame[5] << 8 if start == 6 else 0)
        if data[2] != start + length or any(data[header + data[2]:]):
            raise HidError('bad Barracuda report length')
        payload = bytes(frame[start:start + length])
        self.requests.append((family, payload))
        if self.asleep or not payload or (family, payload[0]) in self.silent:
            return []
        if self._checked and not self._answers(family, payload):
            return []
        if family == barracuda.Family.LINK:
            return self._reports(self._link(sequence, payload))
        if family == barracuda.Family.DIAG:
            good = payload == barracuda.READ_MAX_LEN
            return self._reports([self._ack(family, sequence, 0 if good else 1,
                                            self.read_length_result if good else b'')])
        if family == barracuda.Family.CUSTOMER:
            return self._reports(self._customer(payload))
        return []

    def get_input(self, length: int, report_id: int) -> bytes:
        """A GET_REPORT for input: whether the 0550 receiver took the last write."""
        if not self._checked or self._status is None or report_id != self.framing.report_id:
            raise HidError('nothing to say about the last write')
        return bytes((report_id, self._status)).ljust(length, b'\x00')

    @staticmethod
    def _crc(data: bytes) -> int:
        """CRC-16/XMODEM bit by bit, to check the port's rather than use it."""
        crc = 0
        for byte in bytes(data[:3]) + b'\x00\x00' + bytes(data[5:]):
            crc ^= byte << 8
            for _ in range(8):
                crc = (crc << 1 ^ (0x1021 if crc & 0x8000 else 0)) & 0xFFFF
        return crc

    def _answers(self, family: int, payload: bytes) -> bool:
        """Whether the 0550 receiver is known to answer that."""
        if family == barracuda.Family.CUSTOMER:
            return True
        return (family == barracuda.Family.LINK and payload[0] == barracuda.Link.SET_ROUTE
                and (self._switched_on or self.acks_when_off))

    def _ack(self, family: int, sequence: int, status: int = 0, result: bytes = b'') -> bytes:
        if self.force_status is not None:
            status, result = self.force_status, b''
        return self._frame(barracuda.Family.ACK,
                           bytes((family, sequence | 0x80, status)) + result)

    def _link(self, sequence: int, payload: bytes) -> list:
        link = barracuda.Link
        command = payload[0]
        frames = [self._ack(barracuda.Family.LINK, sequence)]
        if self.force_status:
            return frames
        if command == link.GET_LINK:
            value = int(self._switched_on)
        elif command == link.GET_TRANSPORT:
            value = self.TRANSPORT if self._switched_on else 0x00
        elif command == link.GET_ROUTE:
            value = self.route
        elif command == link.SET_ROUTE and len(payload) == 2:
            if not self.stuck_route:
                self.route = payload[1]
            value = payload[1]
        else:
            return frames
        frames.append(self._link_frame(command, value))
        return frames

    def _customer(self, payload: bytes) -> list:
        # Nothing answers unless the receiver passes it on and there is a
        # headset to pass it to; and the headset is never acknowledged.
        link = barracuda.Register.LINK
        if self._checked and self.route == barracuda.ROUTE_REMOTE and payload == (
                barracuda.get(link)):
            return [self._frame(barracuda.Family.CUSTOMER,
                                bytes((link, 0x01, 0x01, int(self._switched_on))))]
        if self.route != barracuda.ROUTE_REMOTE or not self._switched_on:
            return []
        if len(payload) < 3 or payload[1] != 0 or len(payload) != 3 + payload[2]:
            return []
        register, value = payload[0], payload[3:]
        if not register & barracuda.WRITE:
            if register not in self.registers or value:
                return []
            body = self.registers[register]
        else:
            body = bytes((0 if self._store(register & ~barracuda.WRITE, value) else 1,))
        return [self._frame(barracuda.Family.CUSTOMER,
                            bytes((register, 0x01, len(body))) + body)]

    def _store(self, register: int, value: bytes) -> bool:
        names = barracuda.Register
        allowed = {
            names.EQ_PRESET: len(value) == 1 and value[0] in barracuda.EQ_PRESETS.values(),
            names.EQ_BANDS: len(value) == 10 and all(byte <= 10 for byte in value),
            names.DO_NOT_DISTURB: len(value) == 1 and value[0] <= 1,
            names.IDLE_MINUTES: len(value) == 1 and value[0] in barracuda.IDLE_MINUTES,
        }
        if not allowed.get(register, False):
            return False
        if register not in self.forgetful:
            self.registers[register] = bytes(value)
        return True


class FakeKrakenV3:
    """A Kraken V3's lighting, as far as openrazer/openrazer#2999 describes it (issue #77).

    It keeps what it shows until its power goes, and tells nobody.  Which of
    the two pipes the real one takes reports on is not known, so either can be
    made to refuse.
    """

    #: The longest report of the collection, id included: what Windows passes
    #: both ways whichever report it is.
    REPORT_SIZE = 62

    def __init__(self, serial: str):
        self.serial = serial
        self.firmware = (0x20, 0x10)
        self.refuse_control = False
        self.refuse_interrupt = False
        #: Off means it takes the firmware request and never answers it.
        self.answers_reads = True
        #: Lighting reports in order, without the padding, and the pipe of each.
        self.reports: list = []
        self.pipes: list = []
        self.power_cycle()

    def power_cycle(self) -> None:
        """It keeps nothing of its lighting; what it starts with is a guess."""
        self.effect = 3
        self.colours: list = []
        self.brightness = 255

    def answer(self, data: bytes) -> Optional[bytes]:
        """A SET_REPORT on the control pipe."""
        if self.refuse_control:
            raise HidError('HidD_SetOutputReport failed: WinError 31')
        return self._take('control', data)

    def write(self, data: bytes) -> list:
        """What ``WriteFile`` sends."""
        if self.refuse_interrupt:
            raise HidError('WriteFile failed: WinError 1')
        reply = self._take('interrupt', data)
        return [] if reply is None else [reply]

    def _take(self, pipe: str, data: bytes) -> Optional[bytes]:
        if len(data) != self.REPORT_SIZE:
            raise HidError('the report must be {0} bytes, got {1}'.format(
                self.REPORT_SIZE, len(data)))
        if data[0] == kraken_v3.READ_REPORT_ID:
            return self._read(data)
        if data[0] != kraken_v3.REPORT_ID:
            raise HidError('unexpected report id 0x{0:02x}'.format(data[0]))
        if any(data[kraken_v3.REPORT_SIZE:]):
            raise HidError('bytes past the end of the lighting report')
        self.reports.append(bytes(data[:kraken_v3.REPORT_SIZE]))
        self.pipes.append(pipe)
        command = data[1]
        if command == 1:
            self.effect = data[4]
            self.colours = [tuple(data[6 + i * 3:9 + i * 3]) for i in range(data[5])]
        elif command == 2:
            self.brightness = data[4]
        elif command == 3 and self.effect == 8:
            self.colours = [tuple(data[3:6])]
        return None

    def _read(self, data: bytes) -> Optional[bytes]:
        if not self.answers_reads:
            return None
        memory = {0x0030: bytes(self.firmware), 0x7F00: self.serial.encode('ascii')}
        body = memory.get((data[3] << 8) | data[4], b'')[:data[2]]
        return (b'\x05' + body).ljust(self.REPORT_SIZE, b'\x00')


class FakeDeviceState:
    """Mutable state a fake device remembers between reports."""

    def __init__(self, serial: str, firmware: tuple = (1, 15)):
        self.serial = serial
        self.firmware = firmware
        self.device_mode = (0x00, 0x00)
        self.brightness: dict = {}
        self.led_state: dict = {}
        self.led_effect: dict = {}
        self.led_rgb: dict = {}
        self.dpi = (1800, 1800)
        self.dpi_stages = (1, [(800, 800), (1800, 1800), (3200, 3200)])
        #: The DPI is the active stage's, and the plain DPI command does nothing.
        self.dpi_from_stages = False
        #: A mouse that reports the DPI it is given on its event collection, as
        #: neuron saw a Naga V2 Pro do after host writes (issue #60).
        self.echo_dpi = False
        #: The wheel's mode on the newer command (class 0x02, 0x30 / 0xB0).
        self.scroll_mode = 0
        #: The wheel's settings, by (class, command, store): acceleration and
        #: Smart-Reel, on or off and how strong, and the modes the mode button
        #: cycles through.
        #: What was never written reads 0, as on a mouse fresh from the box.
        self.wheel: dict = {}
        #: Asked which modes its button goes through, say 0 whatever they are,
        #: as a Basilisk V4 Pro was seen to (issue #41).
        self.wheel_modes_unread = False
        #: The sensor (class 0x0B): on, its lift mode and value, the two levels
        #: of an asymmetric cut-off as sent, and the rotation as sent.
        self.sensor_state = 0
        self.sensor_lift = (0x01, 0x00)
        self.sensor_levels = (0x0C, 0x0B)
        self.sensor_rotation = (0x00, 0x00)
        #: Dynamic sensitivity: its switch and its curve code.
        self.sensor_dynamic_state = 0
        self.sensor_dynamic_mode = 0
        #: A mouse that says yes to a dynamic mode and keeps the one it had.
        self.ignore_dynamic = False
        #: The receiver's three indicator LEDs and its radio link quality
        #: (class 0x07; the dongle here is a Viper V4 Pro's).
        self.dongle_leds = [2, 1, 3]
        self.dongle_link_quality = 4
        #: A dongle that says yes to new LED modes and keeps the old ones.
        self.ignore_dongle_leds = False
        #: A mouse that says yes to a lift mode and keeps the one it had.
        self.ignore_lift = False
        self.poll_rate = 500
        #: The arguments of the two keyswitch optimization commands, kept apart
        #: so a test can tell a keyboard that was only sent one of them.  A
        #: keyboard starts in Typing mode.
        self.keyswitch_set = (0x00, 0x14, 0x00, 0x28, 0x00)
        self.keyswitch_store = (0x01, 0x00, 0x14, 0x00, 0x28, 0x00)
        self.battery = 0.55
        self.charging = False
        self.idle_time = 900
        self.low_battery_threshold = 0x0C
        self.frames: dict = {}
        self.sent: list = []
        self.onboard = _onboard_seed()
        #: Upcoming onboard reads answered BUSY, as a slow mouse does; the
        #: transport hands that reply back as if it were the answer.
        self.busy_reads = 0
        #: Upcoming binding reads answered with the reply to the one before, as
        #: one that came late over the radio is.
        self.stale_reads = 0
        self.last_binding_reply = None
        #: Upcoming binding writes that land, but are answered with a timeout.
        self.lost_write_answers = 0
        #: Upcoming binding writes the mouse stores wrongly.
        self.corrupt_writes = 0
        #: A mouse that acknowledges a profile switch and stays where it was.
        self.ignore_profile_switch = False


class FakeInputReader:
    """Reads the input reports a test queues on a :class:`FakeRazerDevice`."""

    def __init__(self, device: 'FakeRazerDevice', info: HidDeviceInfo):
        self.info = info
        self._device = device
        self._closed = False

    def read(self, timeout: float = 0.5) -> Optional[bytes]:
        if self._closed:
            raise HidError('reader is closed')
        try:
            report = self._device.input_reports.get(timeout=timeout)
        except queue.Empty:
            return None
        if report is None:          # the device was unplugged
            raise HidError('device disconnected')
        return report

    def close(self) -> None:
        self._closed = True


class FakeHidHandle:
    """A handle onto a :class:`FakeRazerDevice`."""

    def __init__(self, device: 'FakeRazerDevice', info: Optional[HidDeviceInfo] = None):
        self.info = info or device.info
        self._device = device
        self._closed = False

    def send_feature_report(self, data: bytes) -> None:
        if self._closed:
            raise HidError('handle is closed')
        self._device.feature_reports.append((self.info, bytes(data)))
        if self.info is self._device.headset_info:
            self._device.headset.set_feature(bytes(data))
            return
        if self.info.feature_length == FakeRazerDevice.ARGB_BUFFER_SIZE:
            self._device.argb_frames.append(bytes(data[1:]))
            return
        self._device.handle_set_feature(bytes(data))

    def send_output_report(self, data: bytes) -> None:
        if self._closed:
            raise HidError('handle is closed')
        if self.info is self._device.headset_info:
            answer = self._device.headset.answer(bytes(data))
            if answer is not None:
                self._device.input_reports.put(answer)
            return
        self._device.handle_output_report(bytes(data))

    def write_output_report(self, data: bytes) -> None:
        """What goes to the interrupt OUT endpoint, which few devices have."""
        if self._closed:
            raise HidError('handle is closed')
        if self.info is self._device.headset_info and hasattr(self._device.headset, 'write'):
            for report in self._device.headset.write(bytes(data)):
                self._device.input_reports.put(report)
            return
        raise HidError('no interrupt OUT endpoint on this collection')

    def get_input_report(self, length: int, report_id: int = 0x00) -> bytes:
        """A GET_REPORT for input, which only a 0550 Barracuda X answers here."""
        if self._closed:
            raise HidError('handle is closed')
        if self.info is self._device.headset_info and hasattr(self._device.headset, 'get_input'):
            return self._device.headset.get_input(length, report_id)
        raise HidError('no such input report on this collection')

    def get_feature_report(self, length: int, report_id: int = 0x00) -> bytes:
        if self._closed:
            raise HidError('handle is closed')
        if self.info is self._device.headset_info:
            return self._device.headset.get_feature(length, report_id)
        return self._device.handle_get_feature(length, report_id)

    def close(self) -> None:
        self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class FakeRazerDevice:
    """Emulates one Razer control interface."""

    #: Length of the addressable-RGB feature report, including the report id.
    ARGB_BUFFER_SIZE = 321

    #: The Kraken family's output report, including the report id.
    KRAKEN_REPORT_SIZE = 37
    #: The vendor event report: report id 0x04 and up to 15 held key codes.
    KEY_REPORT_SIZE = 16

    def __init__(self, product_id: int, name: str = 'Fake Razer Device',
                 interface: int = 1, serial: Optional[str] = None,
                 vendor_id: int = 0x1532, argb: bool = False,
                 kraken: bool = False, keys: bool = False, headset: bool = False):
        self.info = HidDeviceInfo(
            path='\\\\?\\hid#vid_{0:04x}&pid_{1:04x}&mi_{2:02x}#fake'.format(
                vendor_id, product_id, interface),
            vendor_id=vendor_id,
            product_id=product_id,
            interface=interface,
            usage_page=0xFF00,
            usage=0x0002,
            feature_length=REPORT_SIZE + 1,
            product=name,
        )
        #: Devices with addressable strips expose a second, wider collection.
        self.argb_info = HidDeviceInfo(
            path=self.info.path + '&argb',
            vendor_id=vendor_id,
            product_id=product_id,
            interface=interface,
            usage_page=0xFF00,
            usage=0x0002,
            feature_length=self.ARGB_BUFFER_SIZE,
            product=name,
        ) if argb else None
        #: Krakens are reached through an output report on their own
        #: collection, not the shared feature report.
        self.kraken_info = HidDeviceInfo(
            path=self.info.path + '&kraken',
            vendor_id=vendor_id,
            product_id=product_id,
            interface=3,
            usage_page=0xFF00,
            usage=0x0002,
            output_length=self.KRAKEN_REPORT_SIZE,
            product=name,
        ) if kraken else None
        #: A keyboard's vendor event collection, where macro keys and Fn are
        #: reported in driver mode.
        self.keys_info = HidDeviceInfo(
            path=self.info.path + '&keys',
            vendor_id=vendor_id,
            product_id=product_id,
            interface=1,
            usage_page=0x0001,
            usage=0x0000,
            input_length=self.KEY_REPORT_SIZE,
            product=name,
        ) if keys else None
        #: The Kraken V3's is its volume keys', as issue #77's doctor output has it.
        #: A BlackShark's one vendor collection.  The V2 HyperSpeed's has no
        #: feature reports; the V3 X's is where its feature report is.  The
        #: Barracuda X's is on interface 3 like the V2's; its usage page is a
        #: guess, as nobody has read the descriptor out on Windows.
        v3x = product_id in blackshark_v3x.PRODUCT_IDS
        tunnel = product_id in barracuda.PRODUCT_IDS
        v2pro = product_id == 0x0555
        v3 = product_id in blackshark_v3.PRODUCT_IDS
        kraken_v3s = product_id in kraken_v3.PRODUCT_IDS
        self.headset_info = HidDeviceInfo(
            path=self.info.path + '&headset',
            vendor_id=vendor_id,
            product_id=product_id,
            interface=(0 if v3x else blackshark_v3.INTERFACE if v3
                       else blackshark.INTERFACE),
            # As its owner's `doctor` has it (issue #78); col01 is the button's.
            collection=2 if product_id == barracuda.PID_WIRELESS_CHECKED else None,
            usage_page=(0xFF82 if v3x else 0xFF00 if (tunnel or v2pro)
                        else kraken_v3.USAGE_PAGE if kraken_v3s else blackshark.USAGE_PAGE),
            usage=0x0001,
            feature_length=blackshark_v3x.REPORT_SIZE if v3x else 0,
            input_length=FakeKrakenV3.REPORT_SIZE if kraken_v3s else blackshark.REPORT_SIZE,
            output_length=FakeKrakenV3.REPORT_SIZE if kraken_v3s else blackshark.REPORT_SIZE,
            product=name,
        ) if headset else None
        self.headset = None
        self.input_reports: queue.Queue = queue.Queue()
        self.argb_frames: list = []
        self.feature_reports: list = []
        #: Address -> bytes written, plus the raw report stream.
        self.kraken_ram: dict = {}
        self.kraken_writes: list = []
        self.state = FakeDeviceState(
            serial or 'FAKE{0:010d}'.format(next(_SERIAL_COUNTER)))
        if product_id in SINGLE_PROFILE_PIDS:
            self.state.onboard = _single_profile_seed()
        elif product_id in VIPER_V4_ONBOARD_PIDS:
            self.state.onboard = _viper_v4_seed()
        elif product_id in BASILISK_V4_PRO_PIDS:
            self.state.onboard = _basilisk_v4_pro_seed()
        self.state.dpi_from_stages = product_id in STAGE_DPI_PIDS
        if headset and v3x:
            self.headset = FakeHeadsetV3X(self.state.serial,
                                          product_id in blackshark_v3x.WIRED_PRODUCT_IDS)
        elif headset and v3:
            self.headset = FakeHeadsetV3(self.input_reports.put, product_id)
        elif headset and tunnel:
            self.headset = FakeBarracuda(self.input_reports.put,
                                         barracuda.FRAMINGS[product_id])
        elif headset and v2pro:
            self.headset = FakeBlackSharkV2Pro()
        elif headset and kraken_v3s:
            self.headset = FakeKrakenV3(self.state.serial)
        elif headset:
            self.headset = FakeHeadset(self.state.serial,
                                       product_id == blackshark.PID_WIRED)
        self._response = self._blank_response()
        #: Set to a :class:`Status` value to make every command fail.
        self.force_status: Optional[int] = None

    def hold(self, *codes: int) -> None:
        """Report `codes` as held on the vendor event collection; none releases all."""
        report = bytes((0x04,) + tuple(codes))
        self.input_reports.put(report + bytes(self.KEY_REPORT_SIZE - len(report)))

    def report_dpi(self, x: int, y: Optional[int] = None) -> None:
        """Change the DPI as the mouse's own DPI button does, and report it on
        the event collection: ``05 02 XH XL YH YL`` (issue #60)."""
        y = x if y is None else y
        self.state.dpi = (x, y)
        report = bytes((0x05, 0x02, x >> 8, x & 0xFF, y >> 8, y & 0xFF))
        self.input_reports.put(report + bytes(self.KEY_REPORT_SIZE - len(report)))

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _blank_response() -> bytes:
        return b'\x00' * (REPORT_SIZE + 1)

    @property
    def sent_reports(self) -> list:
        return self.state.sent

    # -- transport ---------------------------------------------------------
    def handle_set_feature(self, data: bytes) -> None:
        if len(data) < REPORT_SIZE + 1:
            raise HidError('short feature report: {0} bytes'.format(len(data)))
        if data[0] != 0x00:
            raise HidError('unexpected report id 0x{0:02x}'.format(data[0]))
        payload = data[1:REPORT_SIZE + 1]
        if calculate_crc(payload) != payload[88]:
            raise HidError('bad CRC')
        request = RazerReport.unpack(payload)
        self.state.sent.append(request)
        self._response = b'\x00' + self._respond(request).pack()

    def handle_get_feature(self, length: int, report_id: int = 0x00) -> bytes:
        return self._response[:length].ljust(length, b'\x00')

    def handle_output_report(self, data: bytes) -> None:
        """Record a Kraken RAM write."""
        if len(data) != self.KRAKEN_REPORT_SIZE:
            raise HidError('Kraken report must be {0} bytes, got {1}'.format(
                self.KRAKEN_REPORT_SIZE, len(data)))
        if data[0] != 0x04:
            raise HidError('unexpected Kraken report id 0x{0:02x}'.format(data[0]))
        destination, length = data[1], data[2]
        address = (data[3] << 8) | data[4]
        payload = bytes(data[5:5 + length])
        self.kraken_writes.append(
            {'destination': destination, 'address': address, 'data': payload})
        if destination == 0x40:
            self.kraken_ram[address] = payload

    # -- protocol ----------------------------------------------------------
    def _respond(self, request: RazerReport) -> RazerReport:
        response = RazerReport.unpack(request.pack())
        response.status = self.force_status or Status.SUCCESSFUL
        if self.force_status:
            return response

        cls, cmd = request.command_class, request.command_id
        state = self.state
        args = request.arguments
        if (cls, cmd) in ONBOARD_COMMANDS:
            return self._respond_onboard(request, response)

        if (cls, cmd) == (0x00, 0x82):  # get serial
            response.set_arguments(0, state.serial.encode('ascii')[:22].ljust(22, b'\x00'))
        elif (cls, cmd) == (0x00, 0x81):  # get firmware
            response.set_argument(0, state.firmware[0])
            response.set_argument(1, state.firmware[1])
        elif (cls, cmd) == (0x00, 0x84):  # get device mode
            response.set_argument(0, state.device_mode[0])
            response.set_argument(1, state.device_mode[1])
        elif (cls, cmd) == (0x00, 0x04):  # set device mode
            state.device_mode = (args[0], args[1])
        elif (cls, cmd) == (0x03, 0x03):  # set led brightness
            state.brightness[args[1]] = args[2]
        elif (cls, cmd) == (0x03, 0x83):  # get led brightness
            response.set_argument(2, state.brightness.get(args[1], 0xFF))
        elif (cls, cmd) == (0x0F, 0x04):  # extended brightness
            state.brightness[args[1]] = args[2]
        elif (cls, cmd) == (0x0F, 0x84):
            response.set_argument(2, state.brightness.get(args[1], 0xFF))
        elif (cls, cmd) == (0x03, 0x00):  # set led state
            state.led_state[args[1]] = args[2]
        elif (cls, cmd) == (0x03, 0x80):
            response.set_argument(2, state.led_state.get(args[1], 0x00))
        elif (cls, cmd) == (0x03, 0x02):  # set led effect
            state.led_effect[args[1]] = args[2]
        elif (cls, cmd) == (0x03, 0x82):
            response.set_argument(2, state.led_effect.get(args[1], 0x00))
        elif (cls, cmd) == (0x03, 0x01):  # set led rgb
            state.led_rgb[args[1]] = (args[2], args[3], args[4])
        elif (cls, cmd) == (0x03, 0x81):
            rgb = state.led_rgb.get(args[1], (0, 0, 0))
            response.set_arguments(2, rgb)
        elif (cls, cmd) == (0x04, 0x05):  # set dpi
            if not state.dpi_from_stages:
                state.dpi = ((args[1] << 8) | args[2], (args[3] << 8) | args[4])
                if state.echo_dpi and self.keys_info is not None:
                    self.report_dpi(*state.dpi)
        elif (cls, cmd) == (0x04, 0x85):  # get dpi
            dpi = state.dpi
            if state.dpi_from_stages:
                active, stages = state.dpi_stages
                dpi = stages[active - 1] if 1 <= active <= len(stages) else dpi
            response.set_argument(1, (dpi[0] >> 8) & 0xFF)
            response.set_argument(2, dpi[0] & 0xFF)
            response.set_argument(3, (dpi[1] >> 8) & 0xFF)
            response.set_argument(4, dpi[1] & 0xFF)
        elif (cls, cmd) == (0x02, 0x30):  # set scroll mode (newer command)
            state.scroll_mode = args[1]
        elif (cls, cmd) == (0x02, 0xB0):
            response.set_argument(1, state.scroll_mode)
        elif (cls, cmd) in ((0x02, 0x16), (0x02, 0x17), (0x02, 0x22), (0x02, 0x23), (0x15, 0x0B)):
            state.wheel[(cls, cmd, args[0])] = args[1]
        elif (cls, cmd) == (0x15, 0x8B) and state.wheel_modes_unread:
            response.set_argument(1, 0)
        elif (cls, cmd) in ((0x02, 0x96), (0x02, 0x97), (0x02, 0xA2), (0x02, 0xA3), (0x15, 0x8B)):
            response.set_argument(1, state.wheel.get((cls, cmd & 0x7F, args[0]), 0))
        elif (cls, cmd) == (0x0B, 0x03):  # sensor on or off
            state.sensor_state = args[2]
        elif (cls, cmd) == (0x0B, 0x83):
            response.set_argument(2, state.sensor_state)
        elif (cls, cmd) == (0x0B, 0x0B):  # lift mode
            if not state.ignore_lift:
                state.sensor_lift = (args[2], args[3])
        elif (cls, cmd) == (0x0B, 0x8B):
            response.set_arguments(2, state.sensor_lift)
        elif (cls, cmd) == (0x0B, 0x05):  # lift-off and landing levels
            state.sensor_levels = (args[2], args[3])
        elif (cls, cmd) == (0x0B, 0x85):  # ... a byte later than they are written
            response.set_arguments(2, (0x02,) + state.sensor_levels)
        elif (cls, cmd) == (0x0B, 0x14):  # sensor rotation
            state.sensor_rotation = (args[1], args[2])
        elif (cls, cmd) == (0x0B, 0x94):
            response.set_arguments(1, state.sensor_rotation)
        elif (cls, cmd) == (0x0B, 0x10):  # dynamic sensitivity on or off
            if not state.ignore_dynamic:
                state.sensor_dynamic_state = args[1]
        elif (cls, cmd) == (0x0B, 0x90):
            response.set_argument(1, state.sensor_dynamic_state)
        elif (cls, cmd) == (0x0B, 0x11):  # dynamic sensitivity curve
            if not state.ignore_dynamic:
                state.sensor_dynamic_mode = args[1]
        elif (cls, cmd) == (0x0B, 0x91):
            response.set_argument(1, state.sensor_dynamic_mode)
        elif (cls, cmd) == (0x04, 0x01):  # set dpi (byte form)
            state.dpi = (args[0] * 100, args[1] * 100)
        elif (cls, cmd) == (0x04, 0x81):
            response.set_argument(0, min(state.dpi[0] // 100, 0xFF))
            response.set_argument(1, min(state.dpi[1] // 100, 0xFF))
        elif (cls, cmd) == (0x04, 0x06):  # set dpi stages
            count = args[2]
            stages = []
            offset = 3
            for _ in range(count):
                stages.append(((args[offset + 1] << 8) | args[offset + 2],
                               (args[offset + 3] << 8) | args[offset + 4]))
                offset += 7
            state.dpi_stages = (args[1], stages)
        elif (cls, cmd) == (0x04, 0x86):  # get dpi stages
            active, stages = state.dpi_stages
            response.set_argument(1, active)
            response.set_argument(2, len(stages))
            offset = 3
            for index, (dpi_x, dpi_y) in enumerate(stages):
                response.set_argument(offset, index)
                response.set_argument(offset + 1, (dpi_x >> 8) & 0xFF)
                response.set_argument(offset + 2, dpi_x & 0xFF)
                response.set_argument(offset + 3, (dpi_y >> 8) & 0xFF)
                response.set_argument(offset + 4, dpi_y & 0xFF)
                offset += 7
        elif (cls, cmd) == (0x00, 0x05):  # set polling rate
            state.poll_rate = {0x01: 1000, 0x02: 500, 0x08: 125}.get(args[0], 500)
        elif (cls, cmd) == (0x00, 0x85):
            response.set_argument(0, {1000: 0x01, 500: 0x02, 125: 0x08}.get(
                state.poll_rate, 0x02))
        elif (cls, cmd) == (0x00, 0x40):  # set polling rate (extended)
            codes = {0x01: 8000, 0x02: 4000, 0x04: 2000, 0x08: 1000,
                     0x10: 500, 0x20: 250, 0x40: 125}
            state.poll_rate = codes.get(args[1], 500)
        elif (cls, cmd) == (0x00, 0xC0):
            # The driver reads the code back out of argument 1, matching where
            # the setter puts it.
            codes = {8000: 0x01, 4000: 0x02, 2000: 0x04, 1000: 0x08,
                     500: 0x10, 250: 0x20, 125: 0x40}
            response.set_argument(1, codes.get(state.poll_rate, 0x10))
        elif (cls, cmd) == (0x02, 0x02):  # set keyswitch optimization
            state.keyswitch_set = tuple(args[:5])
        elif (cls, cmd) == (0x02, 0x15):  # ... and its stored copy
            state.keyswitch_store = tuple(args[:6])
        elif (cls, cmd) == (0x02, 0x82):
            response.set_arguments(0, state.keyswitch_set)
        elif (cls, cmd) == (0x07, 0x80):  # battery level
            response.set_argument(1, int(round(state.battery * 255)))
        elif (cls, cmd) == (0x07, 0x84):  # charging status
            response.set_argument(1, 0x01 if state.charging else 0x00)
        elif (cls, cmd) == (0x07, 0x03):  # set idle time
            state.idle_time = (args[0] << 8) | args[1]
        elif (cls, cmd) == (0x07, 0x83):
            response.set_argument(0, (state.idle_time >> 8) & 0xFF)
            response.set_argument(1, state.idle_time & 0xFF)
        elif (cls, cmd) == (0x07, 0x01):  # low battery threshold
            state.low_battery_threshold = args[0]
        elif (cls, cmd) == (0x07, 0x81):
            response.set_argument(0, state.low_battery_threshold)
        elif (cls, cmd) == (0x07, 0x95):  # the three receiver indicator LEDs
            response.set_arguments(0, bytes(state.dongle_leds))
        elif (cls, cmd) == (0x07, 0x15):  # set the three receiver indicator LEDs
            if not state.ignore_dongle_leds:
                state.dongle_leds = [args[0], args[1], args[2]]
        elif (cls, cmd) == (0x07, 0x96):  # receiver radio link quality
            response.set_argument(0, state.dongle_link_quality)
        elif (cls, cmd) in ((0x03, 0x0B), (0x0F, 0x03), (0x03, 0x0C)):
            state.frames[len(state.frames)] = bytes(request.arguments)
        return response

    def _respond_onboard(self, request: RazerReport, response: RazerReport) -> RazerReport:
        cls, cmd, args = request.command_class, request.command_id, request.arguments
        onboard = self.state.onboard
        if cmd & 0x80 and self.state.busy_reads:
            self.state.busy_reads -= 1
            response.status = Status.BUSY  # arguments stay an echo of the request
            return response
        if (cls, cmd) == (0x05, 0x81):
            response.set_arguments(0, bytes([onboard['max'], *onboard['profiles']]))
        elif (cls, cmd) == (0x05, 0x84):
            if onboard.get('active_fails'):
                response.status = Status.FAILURE
            elif onboard['active'] is None:
                response.status = Status.NOT_SUPPORTED
            else:
                response.set_argument(0, onboard['active'])
        elif (cls, cmd) == (0x05, 0x04):
            profile = args[0]
            if profile not in onboard['profiles']:
                response.status = Status.FAILURE
            elif not self.state.ignore_profile_switch:
                onboard['active'] = profile
                for (slot, button, layer), binding in list(onboard['bindings'].items()):
                    if slot == profile:  # profile 0 becomes a copy of the new one
                        onboard['bindings'][(0, button, layer)] = binding
        elif (cls, cmd) == (0x05, 0x88):
            slot, offset = args[0], (args[1] << 8) | args[2]
            meta = bytearray(0xFA)
            name = onboard['names'].get(slot, '').encode('ascii')
            meta[0x10:0x10 + len(name)] = name
            response.set_arguments(5, bytes(meta[offset:offset + 75]))
        elif (cls, cmd) == (0x02, 0x84):
            response.set_arguments(0, bytes([len(onboard['buttons']), *onboard['buttons']]))
        elif cls == 0x06:
            self._respond_macro(cmd, args, response)
        elif (cls, cmd) == (0x02, 0x8C):
            key = (args[0], args[1], args[2])
            if key not in onboard['bindings']:
                response.status = Status.FAILURE
            else:
                fn, size, data = onboard['bindings'][key]
                response.set_arguments(3, bytes([fn, size]) + data)
                late, self.state.last_binding_reply = (self.state.last_binding_reply,
                                                       bytes(response.arguments))
                if self.state.stale_reads and late is not None:
                    self.state.stale_reads -= 1
                    response.set_arguments(0, late)
        elif (cls, cmd) == (0x02, 0x0C):
            key = (args[0], args[1], args[2])
            if key[1] not in onboard['buttons'] or key[2] not in (0, 1):
                response.status = Status.FAILURE
                return response
            data = bytes(args[5:10])
            if self.state.corrupt_writes:
                self.state.corrupt_writes -= 1
                data = bytes((data[0] ^ 0xFF,)) + data[1:]  # a byte the write did not ask for
            onboard['bindings'][key] = (args[3], args[4], data)
            if key[0] == onboard['active']:  # profile 0 mirrors the active one
                onboard['bindings'][(0,) + key[1:]] = (args[3], args[4], data)
            if self.state.lost_write_answers:
                self.state.lost_write_answers -= 1
                response.status = Status.TIMEOUT
        return response

    def _respond_macro(self, cmd: int, args, response: RazerReport) -> None:
        """Class 0x06 reads: the id list, a name block, a data size, a data chunk."""
        macros = self.state.onboard['macros']
        if cmd == 0x8B:
            offset = args[0] << 8 | args[1]
            ids = sorted(macros)[offset:offset + 32]
            payload = bytes((args[0], args[1], len(ids) >> 8, len(ids) & 0xFF))
            response.set_arguments(0, payload + b''.join(i.to_bytes(2, 'big') for i in ids))
            return
        macro_id = args[0] << 8 | args[1]
        if macro_id not in macros:
            response.status = Status.FAILURE
            return
        name, data = macros[macro_id]
        if cmd == 0x8C:
            block = bytearray(250)
            block[16:20] = len(data).to_bytes(4, 'little')
            block[20:20 + len(name)] = name.encode('utf-8')
            offset = args[3]
            response.set_arguments(4, bytes((0, 250)) + bytes(block[offset:offset + 64]))
        elif cmd == 0x88:
            response.set_arguments(2, len(data).to_bytes(4, 'big'))
        elif cmd == 0x89:
            offset, length = int.from_bytes(bytes(args[2:6]), 'big'), args[6]
            chunk = data[offset:offset + length]
            response.set_arguments(6, bytes((len(chunk),)) + chunk)


class FakeLibusb:
    """libusb-win32's ``libusb0.dll``, with its filter on the product ids in `filtered`.

    Keeps every control request sent, for tests to read (issue #29)."""

    def __init__(self, filtered=()):
        self.filtered = set(filtered)
        self.sent: list = []
        self.fail = False

    def present(self, vid: int, pid: int) -> bool:
        return vid == 0x1532 and pid in self.filtered

    def control_out(self, vid, pid, request_type, request, value, index, data, timeout_ms=1000):
        if self.fail or not self.present(vid, pid):
            raise OSError('libusb0-sys: could not open {0:04x}:{1:04x}'.format(vid, pid))
        self.sent.append((pid, request_type, request, value, index, bytes(data)))
        return len(data)


class FakeHidBackend:
    """A :class:`~openrazer_win.hid.base.HidBackend` over emulated devices."""

    name = 'fake'

    def __init__(self, devices=None, libusb=None):
        self.devices: list = list(devices or [])
        #: What the manager reaches filter-driven devices through, when set.
        self.libusb = libusb

    def add(self, device: FakeRazerDevice) -> FakeRazerDevice:
        self.devices.append(device)
        return device

    def remove(self, device: FakeRazerDevice) -> None:
        self.devices = [d for d in self.devices if d is not device]

    def enumerate(self, vendor_id=None, product_id=None) -> list:
        result = []
        for device in self.devices:
            if vendor_id is not None and device.info.vendor_id != vendor_id:
                continue
            if product_id is not None and device.info.product_id != product_id:
                continue
            result.append(device.info)
            if device.argb_info is not None:
                result.append(device.argb_info)
            if device.kraken_info is not None:
                result.append(device.kraken_info)
            if device.keys_info is not None:
                result.append(device.keys_info)
            if device.headset_info is not None:
                result.append(device.headset_info)
        return result

    def open(self, info: HidDeviceInfo) -> FakeHidHandle:
        for device in self.devices:
            if device.info.path == info.path:
                return FakeHidHandle(device)
            if device.argb_info is not None and device.argb_info.path == info.path:
                return FakeHidHandle(device, device.argb_info)
            if device.kraken_info is not None and device.kraken_info.path == info.path:
                return FakeHidHandle(device, device.kraken_info)
            if device.headset_info is not None and device.headset_info.path == info.path:
                return FakeHidHandle(device, device.headset_info)
        raise HidError('no such fake device: {0}'.format(info.path))

    def open_input(self, info: HidDeviceInfo) -> FakeInputReader:
        for device in self.devices:
            for readable in (device.keys_info, device.headset_info):
                if readable is not None and readable.path == info.path:
                    return FakeInputReader(device, info)
        raise HidError('no readable fake collection: {0}'.format(info.path))

    def device_for(self, info: HidDeviceInfo) -> Optional[FakeRazerDevice]:
        for device in self.devices:
            if device.info.path == info.path:
                return device
        return None
