"""The Barracuda X (2022) protocol.

Not a BlackShark's, though the registers will look familiar.  The headset's
USB-C receiver is a tunnel: host and headset pass each other *frames*, cut into
chunks that travel in 64-byte HID reports on interface 3.  Requests have to
leave through the interface's interrupt OUT endpoint -- a SET_REPORT is not
answered -- and everything the receiver says comes back as input reports::

    host:    50 41 FAMILY SEQ LEN PAYLOAD        (family 0x06: LEN is 16 bits)
    device:  50 49 FAMILY SEQ xx xx xx xx LEN16 DATA

A frame from the device may be longer than one report, and then goes on in the
next without a header of its own.  The receiver acknowledges a request with a
frame of family 1 that echoes its sequence number; what was asked for follows
in a frame numbered by a counter of the receiver's own, so an answer is told
by coming after its acknowledgment.  The headset's registers, family 8, are
answered without one, and only while the receiver has been told to pass
requests on to the headset.

Upstream has no driver for it.  This follows leag/razer-barracuda (MIT), whose
kernel driver and notes worked the tunnel out on the hardware; the layout of
the register frames it took from TarikTopalovic/razer-barracuda-2.4-linux.
Only the default and game presets were tried on a headset there: the rest of
the registers come from Razer's own software and are as yet unproven over USB.

The headset was sold with two receivers, 1532:0552 and 1532:0550, which pass
on the same frames in different reports: see :class:`Framing` and
:class:`CheckedFraming`.  What is said here of 0550 was found by others on
their own receivers, and nobody here has one: nightdevx/barracuda-x-battery
(MIT; battery, cable and every setting below), AEmirhannn's
razer-barracuda-x-linux (facts only; its pull request #1 has each setting
written and read back), and the captures in LiuYaGuang702's
Razer-Barracuda-X-Meter (MIT) and in battery-hub issue #120.
"""
from __future__ import annotations

import binascii
from typing import Optional, Sequence

#: The receivers; the headset has no data on its own cable.
PID_WIRELESS = 0x0552
PID_WIRELESS_CHECKED = 0x0550

REPORT_SIZE = 64
INTERFACE = 3

_TUNNEL = 0x80
_HOST = b'\x50\x41'
_DEVICE = b'\x50\x49'

#: A frame from the device: ten bytes, then as many as its last two say.
FRAME_HEADER = 10
FRAME_MAX = 256

#: Sequence numbers go round in this range.
SEQUENCE_FIRST = 0x60
SEQUENCE_LAST = 0x7F


class Family:
    ACK = 0x01
    #: Not asked for anything but how much may be read at once.
    DIAG = 0x06
    #: The headset's registers.
    CUSTOMER = 0x08
    #: The receiver itself.
    LINK = 0x0E


class Link:
    """What the receiver is asked; it answers ``COMMAND VALUE``."""

    GET_ROUTE = 0xE0
    SET_ROUTE = 0xE1
    #: 1 with a headset on and linked, 0 without.
    GET_LINK = 0xE3
    GET_TRANSPORT = 0xE6


#: Where requests for the headset end up: at the receiver, or passed on.
ROUTE_LOCAL = 0x00
ROUTE_REMOTE = 0x01
#: The bit of the transport status that says the headset can be passed things.
TRANSPORT_HEADSET = 0x08

#: Razer's software sends this before it asks for settings, and is told 240.
READ_MAX_LEN = bytes((0x25, 0x34, 0x12, 0x5A, 0x5A, 0x01, 0x00, 0x00, 0x00,
                      0xF0, 0x00, 0x00, 0x00))
READ_MAX_LEN_RESULT = bytes((0xF0, 0x00, 0x00, 0x00))


class Register:
    """The headset's registers, by the id that reads them."""

    EQ_PRESET = 0x13
    EQ_BANDS = 0x15
    LINK = 0x20
    BATTERY = 0x21
    DO_NOT_DISTURB = 0x27
    CHARGING = 0x2A
    IDLE_MINUTES = 0x2C


#: Set on a register to write it rather than read it.
WRITE = 0x80

_OP_GET = 0x00
_OP_REPLY = 0x01
#: What the headset says unasked: its battery, its cable, its link.
_OP_REPORT = 0x02

#: Equalizer presets kept in the headset, by name.
EQ_PRESETS = {'flat': 0, 'game': 7, 'music': 8, 'movie': 9, 'custom': 255}
EQ_FREQUENCIES = (31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
#: Steps rather than decibels: nobody has measured what one is worth.
EQ_MIN = -5
EQ_MAX = 5
_EQ_OFFSET = 5

BATTERY_MAX = 100
#: The only sleep timers it takes, in minutes; 0 is never.
IDLE_MINUTES = (0, 5, 15, 30, 45, 60)


class ProtocolError(Exception):
    """A reply that says the request failed."""


class Framing:
    """How 1532:0552 puts the stream into reports: ``01 80 COUNT`` and COUNT bytes.

    Report 2 on the same interface is its play/pause button.
    """

    report_id = 0x01
    #: How many bytes of a report come before the frame, on the way out.
    header = 3
    #: Whether it has to be asked if it took what was written.
    needs_ack = False

    @property
    def max_frame(self) -> int:
        """The longest frame one report takes."""
        return REPORT_SIZE - self.header

    def wrap(self, frame: bytes) -> bytes:
        """The report that carries one frame to the receiver."""
        if len(frame) > self.max_frame:
            raise ValueError('request too long: {0} bytes, and {1} fit'.format(
                len(frame), self.max_frame))
        report = bytearray(REPORT_SIZE)
        report[0] = self.report_id
        report[1] = _TUNNEL
        report[2] = len(frame)
        report[self.header:self.header + len(frame)] = frame
        return bytes(report)

    def unwrap(self, report: bytes) -> Optional[bytes]:
        """The piece of the stream in an input report.

        ``None`` for a report that is not part of the stream, the play/pause
        button's for one.  ``ValueError`` for one that cannot be right.
        """
        if not report or report[0] != self.report_id:
            return None
        if len(report) < 2 or report[1] != _TUNNEL:
            raise ValueError('not a tunnel report')
        return self._piece(report, 2)

    @staticmethod
    def _piece(report: bytes, count_at: int) -> bytes:
        """What the count at `count_at` covers, and none of what follows it."""
        start = count_at + 1
        if (len(report) < start or report[count_at] > REPORT_SIZE - start
                or len(report) < start + report[count_at]):
            raise ValueError('bad report length')
        return bytes(report[start:start + report[count_at]])

    def used(self, report: bytes) -> bytes:
        """The part of an outgoing report that says something, for the trace."""
        return report[:self.header + report[2]]


class CheckedFraming(Framing):
    """How 1532:0550 does: report 2, with a checksum out and none back.

    Out it is ``02 80 COUNT CRC16`` and the frame, where the checksum is
    CRC-16/XMODEM over the whole report with its own two bytes zero, low byte
    first.  In it is ``02 COUNT`` and the stream; what follows COUNT bytes is
    left over from an earlier report.  After each write the receiver is asked
    with a GET_REPORT whether it took it: ``02 4F`` is yes and ``02 46`` is
    busy, send it again.

    From nightdevx/barracuda-x-battery, mehdibouchami's
    razer-barracuda-x-battery and the log in issue #54 of
    fuyue521/Wireless-Device-Battery-Monitor-CN, whose bytes this makes again.
    Others (nanomad/openbarracuda) send no checksum and do not ask, and say
    that works too; this is the stricter of the two.
    """

    report_id = 0x02
    header = 5
    needs_ack = True
    TAKEN = 0x4F
    BUSY = 0x46

    def wrap(self, frame: bytes) -> bytes:
        report = bytearray(super().wrap(frame))
        report[3:5] = self.checksum(report)
        return bytes(report)

    @staticmethod
    def checksum(report: bytes) -> bytes:
        """The two bytes that go in the report, whatever is there now."""
        blank = bytes(report[:3]) + b'\x00\x00' + bytes(report[5:])
        return binascii.crc_hqx(blank, 0).to_bytes(2, 'little')

    def unwrap(self, report: bytes) -> Optional[bytes]:
        if not report or report[0] != self.report_id:
            return None
        return self._piece(report, 1)


PLAIN = Framing()
CHECKED = CheckedFraming()
FRAMINGS = {PID_WIRELESS: PLAIN, PID_WIRELESS_CHECKED: CHECKED}
PRODUCT_IDS = frozenset(FRAMINGS)


def next_sequence(sequence: int) -> int:
    """The sequence number after `sequence`."""
    if sequence < SEQUENCE_FIRST or sequence >= SEQUENCE_LAST:
        return SEQUENCE_FIRST
    return sequence + 1


def host_frame(family: int, sequence: int, payload: Sequence[int]) -> bytes:
    """One request as a frame, before it goes into a report."""
    data = bytes(payload)
    # The one family with a length of two bytes starts its payload a byte later.
    length = len(data).to_bytes(2 if family == Family.DIAG else 1, 'little')
    return _HOST + bytes((family, sequence & 0xFF)) + length + data


def request(family: int, sequence: int, payload: Sequence[int],
            framing: Framing = PLAIN) -> bytes:
    """Build one request, ready to write to the interrupt endpoint."""
    return framing.wrap(host_frame(family, sequence, payload))


def get(register: int) -> bytes:
    """The payload that reads a register."""
    return bytes((register, _OP_GET, 0x00))


def put(register: int, value: Sequence[int]) -> bytes:
    """The payload that writes one."""
    data = bytes(value)
    return bytes((register | WRITE, 0x00, len(data))) + data


class Reassembler:
    """Puts the frames back together from the reports they arrive in.

    Other reports, the play/pause button's for one, may come in between two
    halves of a frame and are let by.  After anything that cannot be right the
    stream starts again at the next report, rather than be searched for
    something that looks like a header.
    """

    def __init__(self, framing: Framing = PLAIN):
        self._framing = framing
        self._frame = bytearray()
        self._expected = 0

    def reset(self) -> None:
        self._frame.clear()
        self._expected = 0

    def feed(self, report: bytes) -> list:
        """Take one input report; return the frames it completed."""
        frames: list = []
        try:
            piece = self._framing.unwrap(report)
        except ValueError:
            self.reset()
            return frames
        for byte in piece or b'':
            self._frame.append(byte)
            used = len(self._frame)
            if used <= 2 and byte != _DEVICE[used - 1]:
                self.reset()
                return frames
            if used == FRAME_HEADER:
                self._expected = FRAME_HEADER + self._frame[8] + (self._frame[9] << 8)
                if self._expected > FRAME_MAX:
                    self.reset()
                    return frames
            if used >= FRAME_HEADER and used == self._expected:
                frames.append(bytes(self._frame))
                self.reset()
        return frames


def ack(frame: bytes, family: int, sequence: int) -> Optional[bytes]:
    """What the acknowledgment of that request carries; ``None`` if `frame` is not it."""
    if (len(frame) < 13 or frame[2] != Family.ACK or frame[10] != family
            or frame[11] != (sequence | 0x80) & 0xFF):
        return None
    if frame[12]:
        raise ProtocolError('the receiver refused the request (status 0x{0:02x})'.format(
            frame[12]))
    return bytes(frame[13:])


def link_reply(frame: bytes, command: int) -> Optional[int]:
    """The value the receiver gives for `command`; ``None`` if `frame` is not that."""
    if (len(frame) != 12 or frame[2] != Family.LINK or frame[8] != 2 or frame[9] != 0
            or frame[10] != command):
        return None
    return frame[11]


def register_reply(frame: bytes, register: int) -> Optional[bytes]:
    """What the headset answers for `register`; ``None`` if `frame` is not that.

    `register` with :data:`WRITE` set is the answer to a write.  What the
    headset reports unasked has another byte where a reply has 1, and is never
    taken for one: it may be older than the question.
    """
    if (len(frame) < 13 or frame[2] != Family.CUSTOMER or frame[9] != 0
            or frame[10] != register or frame[11] != _OP_REPLY):
        return None
    length = frame[12]
    if len(frame) != 13 + length or frame[8] != 3 + length:
        return None
    return bytes(frame[13:])


def notification(frame: bytes) -> Optional[tuple]:
    """``(register, value)`` for what the headset reports unasked, else ``None``."""
    if (len(frame) != 14 or frame[2] != Family.CUSTOMER or frame[8] != 4 or frame[9] != 0
            or frame[11] != _OP_REPORT or frame[12] != 1):
        return None
    return frame[10], frame[13]


def encode_bands(gains: Sequence[int]) -> bytes:
    """Ten bands, the way a write wants them: 0 to 10, with 5 in the middle."""
    if len(gains) != len(EQ_FREQUENCIES):
        raise ValueError('the equalizer has {0} bands, not {1}'.format(
            len(EQ_FREQUENCIES), len(gains)))
    for gain in gains:
        if not EQ_MIN <= gain <= EQ_MAX:
            raise ValueError('a band goes from {0} to {1}, not {2}'.format(
                EQ_MIN, EQ_MAX, gain))
    return bytes(int(gain) + _EQ_OFFSET for gain in gains)


def decode_bands(payload: bytes) -> list:
    """Ten bands from a read."""
    if len(payload) != len(EQ_FREQUENCIES):
        raise ProtocolError('expected {0} equalizer bands, got {1}'.format(
            len(EQ_FREQUENCIES), len(payload)))
    if any(byte > EQ_MAX + _EQ_OFFSET for byte in payload):
        raise ProtocolError('equalizer bands out of range: {0}'.format(list(payload)))
    return [byte - _EQ_OFFSET for byte in payload]
