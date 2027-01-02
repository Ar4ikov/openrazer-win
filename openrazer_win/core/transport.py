"""Talking to a Razer device over Windows HID.

The Linux driver reaches the device with ``usb_control_msg`` addressed to a
specific USB interface.  Windows exposes each interface (and each top-level
collection within it) as its own HID device path, so the equivalent is to open
the collection whose path carries the matching ``&mi_XX`` and whose report
descriptor declares a 90-byte feature report.
"""
from __future__ import annotations

import logging
import collections
import threading
import time
from typing import Optional

from ..hid.base import HidDeviceInfo, HidError
from ..protocol import barracuda, blackshark, blackshark_v3x, kraken_v3
from ..protocol.report import REPORT_SIZE, RazerReport, RazerReportError, Status

logger = logging.getLogger(__name__)

#: How many lines of a Barracuda X's traffic are kept for its owner to look at.
TRACE_LENGTH = 200

#: HID feature buffers carry a leading report-id byte.
FEATURE_BUFFER_SIZE = REPORT_SIZE + 1

#: The ARGB accessory protocol uses a single 320-byte report instead.
ARGB_REPORT_SIZE = 320
ARGB_BUFFER_SIZE = ARGB_REPORT_SIZE + 1
ARGB_FEATURE_REPORT_ID = 0x5B

#: The Kraken family writes 37-byte output reports rather than feature reports,
#: on interface 3.
KRAKEN_REPORT_SIZE = 37
KRAKEN_INTERFACE = 3

#: ``razer_send_payload`` retries five times, 10 ms apart.
MAX_ATTEMPTS = 5
RETRY_DELAY = 0.010

#: Windows' HID stack adds its own scheduling latency, so never sleep for less
#: than this between SET_REPORT and GET_REPORT even when the driver says 600us.
MIN_WAIT = 0.001

#: How often, at most, the log says another program is talking to a device.
FOREIGN_WARNING_INTERVAL = 600.0


class DeviceNotFound(Exception):
    """No HID collection on this machine matches the request."""


class ForeignReplyError(RazerReportError):
    """Every try was answered with the reply to some other command.

    The device keeps one reply buffer, and a GET_REPORT reads whatever is in it.
    The daemon holds its lock across all its tries, so nothing of its own can
    come in between; another program writing to the same device can (issue #59:
    OpenRGB, with its own Razer support, streaming lighting frames).
    """


def is_control_interface(info: HidDeviceInfo) -> bool:
    """True when this collection declares the 90-byte Razer feature report."""
    return info.feature_length == FEATURE_BUFFER_SIZE


def is_argb_interface(info: HidDeviceInfo) -> bool:
    return info.feature_length == ARGB_BUFFER_SIZE


def is_kraken_interface(info: HidDeviceInfo) -> bool:
    """The collection that accepts the Kraken's 37-byte output report."""
    return info.output_length == KRAKEN_REPORT_SIZE


def select_kraken_interface(candidates: list):
    """Pick the collection to write Kraken RAM through.

    The kernel addresses interface 3 explicitly, so prefer it, but fall back to
    any collection declaring an output report of the right size -- collection
    numbering varies between the Kraken generations.
    """
    usable = [info for info in candidates if is_kraken_interface(info)]
    if not usable:
        return None
    exact = [info for info in usable if info.interface == KRAKEN_INTERFACE]
    pool = exact or usable
    return sorted(pool, key=lambda i: (i.interface or 0, i.collection or 0))[0]


def is_kraken_v3_interface(info: HidDeviceInfo) -> bool:
    """The collection that takes the Kraken V3's lighting report.

    Its volume keys' (Consumer Control): Windows puts every report the
    interface declares outside its telephone collection there.
    """
    return (info.interface == kraken_v3.INTERFACE
            and info.usage_page == kraken_v3.USAGE_PAGE
            and info.output_length >= kraken_v3.REPORT_SIZE)


def is_blackshark_interface(info: HidDeviceInfo) -> bool:
    """A vendor collection that takes the BlackShark's 64-byte reports."""
    return (info.usage_page >= 0xFF00
            and info.output_length >= blackshark.REPORT_SIZE
            and info.input_length >= blackshark.REPORT_SIZE)


def select_blackshark_interface(candidates: list):
    """Pick the collection to talk to a BlackShark V2 HyperSpeed through."""
    usable = [info for info in candidates if is_blackshark_interface(info)]
    if not usable:
        return None

    def preference(info: HidDeviceInfo) -> tuple:
        pages = (blackshark.USAGE_PAGE, blackshark.OTHER_USAGE_PAGE)
        return (pages.index(info.usage_page) if info.usage_page in pages else len(pages),
                info.interface != blackshark.INTERFACE, info.collection or 0)
    return sorted(usable, key=preference)[0]


def is_blackshark_v3x_interface(info: HidDeviceInfo) -> bool:
    """The vendor collection that declares the BlackShark V3 X's feature report."""
    return (info.usage_page >= 0xFF00
            and info.feature_length == blackshark_v3x.REPORT_SIZE)


def select_blackshark_v3x_interface(candidates: list):
    """Pick the collection to talk to a BlackShark V3 X through."""
    usable = [info for info in candidates if is_blackshark_v3x_interface(info)]
    if not usable:
        return None
    return sorted(usable, key=lambda i: (i.interface or 0, i.collection or 0))[0]


def is_barracuda_interface(info: HidDeviceInfo) -> bool:
    """A collection that takes and gives the Barracuda X's 64-byte reports."""
    return (info.output_length >= barracuda.REPORT_SIZE
            and info.input_length >= barracuda.REPORT_SIZE)


def select_barracuda_interface(candidates: list):
    """Pick the collection to talk to a Barracuda X's receiver through.

    The vendor collection on interface 3.  Nobody has said how Windows cuts
    that interface up -- its play/pause button is on a report of its own -- so
    failing a vendor collection, any with reports of the right size will do.
    """
    usable = [info for info in candidates if is_barracuda_interface(info)]
    if not usable:
        return None
    return sorted(usable, key=lambda i: (i.usage_page < 0xFF00,
                                         i.interface != barracuda.INTERFACE,
                                         i.interface or 0, i.collection or 0))[0]


def select_control_interface(candidates: list, preferred_index: Optional[int] = None):
    """Pick the collection to send control reports to.

    Prefers the interface number the kernel driver addresses; falls back to any
    collection that declares the right feature report length.
    """
    controls = [info for info in candidates if is_control_interface(info)]
    if not controls:
        return None
    if preferred_index is not None:
        exact = [info for info in controls if info.interface == preferred_index]
        if exact:
            # Lowest collection number first, mirroring enumeration order.
            return sorted(exact, key=lambda i: (i.collection or 0))[0]
    return sorted(controls, key=lambda i: (i.interface or 0, i.collection or 0))[0]


class Transport:
    """A serialised request/response channel to one device."""

    def __init__(self, backend, info: HidDeviceInfo, wait_us: int = 600,
                 argb_info: Optional[HidDeviceInfo] = None,
                 kraken_info: Optional[HidDeviceInfo] = None):
        self._backend = backend
        self.info = info
        self.argb_info = argb_info
        self.kraken_info = kraken_info
        self.wait = max(wait_us / 1_000_000.0, MIN_WAIT)
        self._lock = threading.RLock()
        self._handle = None
        self._argb_handle = None
        self._kraken_handle = None
        self._foreign_warned_at: Optional[float] = None

    # -- lifecycle ---------------------------------------------------------
    def open(self) -> None:
        with self._lock:
            if self._handle is None:
                self._handle = self._backend.open(self.info)

    def reset(self) -> None:
        """Open the control handle afresh on the next transfer (after sleep)."""
        with self._lock:
            self._drop_handle()

    def _drop_handle(self) -> None:
        """Let go of the control handle; the next transfer opens a new one.

        A handle can die under us: after sleep or hibernation Windows may take
        the device away and give it back at the same path, and every transfer
        on the old handle then fails for as long as the daemon keeps it.
        """
        handle, self._handle = self._handle, None
        if handle is not None:
            try:
                handle.close()
            except Exception:  # noqa: BLE001 - it is being thrown away
                logger.debug('error closing a failed handle', exc_info=True)

    def _warn_foreign(self, response: RazerReport) -> None:
        now = time.monotonic()
        if (self._foreign_warned_at is not None
                and now - self._foreign_warned_at < FOREIGN_WARNING_INTERVAL):
            return
        self._foreign_warned_at = now
        logger.warning(
            '%s (%04x:%04x) keeps answering commands this daemon did not send (%s): another '
            'program is most likely talking to it at the same time, such as OpenRGB with its '
            'own Razer support, Razer Synapse or SignalRGB. Close it, or let it reach the '
            'device through the daemon (OpenRGB: untick its Razer devices and connect its '
            'SDK Client to the daemon)', self.info.product or 'device', self.info.vendor_id,
            self.info.product_id, response.describe())

    def close(self) -> None:
        with self._lock:
            for attribute in ('_handle', '_argb_handle', '_kraken_handle'):
                handle = getattr(self, attribute)
                if handle is not None:
                    try:
                        handle.close()
                    except Exception:  # pragma: no cover - best effort
                        logger.debug('error closing %s', attribute, exc_info=True)
                    setattr(self, attribute, None)

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        self.close()

    # -- transfers ---------------------------------------------------------
    def send_payload(self, request: RazerReport, want_response: bool = True,
                     *, wait: Optional[float] = None) -> Optional[RazerReport]:
        """Send a report and read the reply, retrying like the kernel driver.

        ``busy`` acknowledges receipt, not completion: a Huntsman may still
        echo the request's arguments until the final reply is ready. Poll that
        reply without resending, before the next command can overwrite it.

        A device still busy after the polls has accepted the command all the
        same, so that counts as success, as it does in ``razer_send_payload``.
        """
        with self._lock:
            self.open()
            last_error: Optional[Exception] = None
            response: Optional[RazerReport] = None
            # Tries that got a reply, and those whose reply was to another command.
            answered = foreign = 0

            for attempt in range(MAX_ATTEMPTS, 0, -1):
                try:
                    self.open()
                    self._handle.send_feature_report(b'\x00' + request.pack())
                    time.sleep(self.wait if wait is None else wait)
                    if not want_response:
                        return None
                    for poll in range(MAX_ATTEMPTS):
                        raw = self._handle.get_feature_report(FEATURE_BUFFER_SIZE)
                        response = RazerReport.unpack(raw[1:])
                        if not request.matches(response) or response.status != Status.BUSY:
                            break
                        if poll < MAX_ATTEMPTS - 1:
                            time.sleep(RETRY_DELAY)
                except HidError as error:
                    last_error = error
                    logger.debug('transfer failed (%d attempts left): %s', attempt - 1, error)
                    self._drop_handle()
                    time.sleep(RETRY_DELAY)
                    continue

                answered += 1
                if not request.matches(response):
                    if (response.command_class, response.command_id) != (
                            request.command_class, request.command_id):
                        foreign += 1
                    last_error = RazerReportError(
                        'response does not match request: {0}'.format(response.describe()))
                    time.sleep(RETRY_DELAY)
                    continue

                if response.status == Status.SUCCESSFUL:
                    return response
                if response.status == Status.BUSY:
                    # Not an error in the kernel driver either: which devices
                    # stay busy over a command that worked is not known, and an
                    # error here would fail every one of them.
                    logger.debug('still busy after %d reads: %s', MAX_ATTEMPTS,
                                 response.describe())
                    return response

                last_error = RazerReportError(
                    'device replied {0}'.format(Status.name(response.status)),
                    status=response.status)
                if response.status == Status.NOT_SUPPORTED:
                    break  # retrying an unsupported command never helps
                time.sleep(RETRY_DELAY)

            if answered and foreign == answered and response is not None:
                self._warn_foreign(response)
                raise ForeignReplyError(
                    'the device kept answering a command this daemon did not send ({0}): '
                    'another program is most likely talking to it at the same time, such '
                    'as OpenRGB with its own Razer support, Razer Synapse or '
                    'SignalRGB'.format(response.describe()))
            if isinstance(last_error, RazerReportError):
                raise last_error
            raise RazerReportError(
                'no usable response from device: {0}'.format(last_error))

    def send_kraken(self, reports, settle: float = 0.0) -> None:
        """Write a sequence of Kraken RAM reports, in order.

        The controller commits each write slowly, so the caller supplies the
        settle time the driver uses -- 15 ms per byte written.
        """
        if self.kraken_info is None:
            raise DeviceNotFound('device has no Kraken control interface')
        with self._lock:
            if self._kraken_handle is None:
                self._kraken_handle = self._backend.open(self.kraken_info)
            for report in reports:
                self._kraken_handle.send_output_report(bytes(report))
                if settle:
                    time.sleep(settle)

    def send_argb(self, channel: int, colours: bytes) -> None:
        """Send an addressable-RGB frame (``razer_send_argb_msg``)."""
        if self.argb_info is None:
            raise DeviceNotFound('device has no ARGB interface')
        with self._lock:
            if self._argb_handle is None:
                self._argb_handle = self._backend.open(self.argb_info)
            led_count = len(colours) // 3
            report = bytearray(ARGB_REPORT_SIZE)
            report[0] = 0x04 if channel < 5 else 0x84
            report[1] = channel
            report[2] = channel
            report[3] = 0x00
            report[4] = max(led_count - 1, 0)
            report[5:5 + len(colours)] = colours[:ARGB_REPORT_SIZE - 5]
            self._argb_handle.send_feature_report(bytes((ARGB_FEATURE_REPORT_ID,)) + bytes(report))


class DockedMouseTransport:
    """Borrow the dock's handle and its lock for a whole request and reply.

    The radio needs 31 ms before the first read (RAZER_ACCESSORY_MOUSE_WAIT_MIN_US
    in openrazer/openrazer#2817), not the dock's own much shorter delay.
    """

    wait = 0.031
    argb_info = None

    def __init__(self, dock: Transport):
        self._dock = dock
        self.info = dock.info
        self.send_argb = dock.send_argb
        self._closed = False

    def send_payload(self, request: RazerReport,
                     want_response: bool = True) -> Optional[RazerReport]:
        with self._dock._lock:
            if self._closed:
                raise RazerReportError('docked mouse disconnected')
            request.transaction_id = 0x1F
            # Drain even a write's reply before the dock can be queried again.
            # After Transport's bounded polls a BUSY echo is not mouse data.
            response = self._dock.send_payload(request, wait=self.wait)
            if response.status == Status.BUSY:
                raise RazerReportError('docked mouse still busy', status=Status.BUSY)
            if response.transaction_id != request.transaction_id:
                raise RazerReportError('reply was not from the docked mouse')
            return response if want_response else None

    def close(self) -> None:
        with self._dock._lock:
            self._closed = True  # only the dock owns the HID handle


class ReportChannel:
    """Requests sent as output reports and answered with input reports.

    `interrupt`: write to the interrupt endpoint (``WriteFile``) rather than
    with a SET_REPORT on the control pipe -- what a device with an OUT endpoint
    of its own, like the BlackShark V2 Pro's receiver, is spoken to with.
    """

    def __init__(self, backend, info: HidDeviceInfo, timeout: float = 0.8,
                 interrupt: bool = False):
        self._backend = backend
        self.info = info
        self.timeout = timeout
        self.interrupt = interrupt
        self._lock = threading.Lock()
        self._writer = None
        self._reader = None

    @property
    def emulated(self) -> bool:
        """Whether this channel speaks to the emulator rather than hardware."""
        return getattr(self._backend, 'name', '') == 'fake'

    def _open(self) -> None:
        if self._reader is None:
            # Before anything is sent: input reports are only queued
            # for a handle that is already open.
            self._reader = self._backend.open_input(self.info)
        if self._writer is None:
            self._writer = self._backend.open(self.info)

    def _put(self, report: bytes) -> None:
        padded = report.ljust(self.info.output_length, b'\x00')
        if self.interrupt:
            self._writer.write_output_report(padded)
        else:
            self._writer.send_output_report(padded)

    def send(self, report: bytes) -> None:
        """Send `report` and wait for nothing."""
        with self._lock:
            try:
                self._open()
                self._put(report)
            except (HidError, OSError):
                self._close()
                raise

    #: As many reports left over from before as are looked through at a time.
    _STALE = 64

    def exchange(self, report: bytes, accept, timeout: Optional[float] = None,
                 stale=None) -> Optional[bytes]:
        """Send `report` and return the first input report `accept` takes.

        ``None`` if none came in time.  Windows keeps input reports for every
        handle on a collection, so what Synapse asks for arrives here too, and
        anything left over from an earlier request is still queued: both are
        passed over rather than taken for the answer.

        `stale`: for a device whose replies cannot be told from older ones.  It
        is shown every report already waiting, and none of those is the answer.
        """
        with self._lock:
            try:
                self._open()
                for _ in range(self._STALE if stale is not None else 0):
                    waiting = self._reader.read(0)
                    if waiting is None:
                        break
                    stale(waiting)
                self._put(report)
                deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
                while True:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        return None
                    answer = self._reader.read(left)
                    if answer is not None and accept(answer):
                        return answer
            except (HidError, OSError):
                # The receiver was pulled out, say.  Start afresh next time.
                self._close()
                raise

    def _close(self) -> None:
        for attribute in ('_writer', '_reader'):
            handle = getattr(self, attribute)
            if handle is not None:
                try:
                    handle.close()
                except Exception:  # pragma: no cover - best effort
                    logger.debug('error closing %s', attribute, exc_info=True)
                setattr(self, attribute, None)

    def reset(self) -> None:
        """Open the collection afresh on the next request (after sleep)."""
        self.close()

    def close(self) -> None:
        with self._lock:
            self._close()


class FeatureChannel:
    """Requests sent as feature reports and answered the same way, by report id.

    The 90-byte control report works like this too, but :class:`Transport` is
    built around that report's layout and status byte; a device with a layout
    of its own only needs the two calls and the pause between them.
    """

    def __init__(self, backend, info: HidDeviceInfo, wait: float = 0.05):
        self._backend = backend
        self.info = info
        #: How long the device takes to have its reply ready.
        self.wait = wait
        self._lock = threading.Lock()
        self._handle = None

    def exchange(self, report: bytes) -> bytes:
        """Send `report` and return what the device holds for its report id after."""
        with self._lock:
            try:
                if self._handle is None:
                    self._handle = self._backend.open(self.info)
                length = self.info.feature_length
                self._handle.send_feature_report(report.ljust(length, b'\x00'))
                time.sleep(self.wait)
                return self._handle.get_feature_report(length, report[0])
            except (HidError, OSError):
                # The receiver was pulled out, say.  Start afresh next time.
                self._close()
                raise

    def _close(self) -> None:
        if self._handle is not None:
            try:
                self._handle.close()
            except Exception:  # pragma: no cover - best effort
                logger.debug('error closing the feature channel', exc_info=True)
            self._handle = None

    def close(self) -> None:
        with self._lock:
            self._close()


class ReportNotTaken(HidError):
    """A Barracuda X's receiver did not say it took the report written to it."""


class TunnelChannel:
    """Requests written to the interrupt endpoint, answered with a stream of frames.

    The Barracuda X's receiver cuts what it says into input reports; they are
    put back together here, and whoever asked is shown each frame in turn until
    one is the answer.  How a frame goes into a report depends on which of its
    receivers it is: :data:`barracuda.FRAMINGS`.
    """

    #: As many reports left over from before as are thrown away at a time.
    _STALE = 64
    #: How often a busy receiver is written the same report, and how long after
    #: one another.  nightdevx/barracuda-x-battery and others use these.
    _WRITES = 5
    BUSY_WAIT = 0.05

    def __init__(self, backend, info: HidDeviceInfo, timeout: float = 1.5):
        self._backend = backend
        self.info = info
        #: How long an answer is waited for; the kernel driver gives it 2 s.
        self.timeout = timeout
        self._lock = threading.Lock()
        self._writer = None
        self._reader = None
        self.framing = barracuda.FRAMINGS.get(info.product_id, barracuda.PLAIN)
        self._frames = barracuda.Reassembler(self.framing)
        #: How many requests have been begun to be written, answered or not.
        self.begun = 0
        #: Shown every frame that arrives, the answer or not, when set.
        self.listener = None
        #: What went out and came back lately, for ``openrazer-win headset trace``:
        #: nobody here has the headset, so this is how its owner can show it.
        self.trace: collections.deque = collections.deque(maxlen=TRACE_LENGTH)

    def note(self, text: str) -> None:
        """Put a line of the device's own in the trace, between the frames."""
        self._remember('--', text)

    def _remember(self, direction: str, text: str) -> None:
        stamp = time.strftime('%H:%M:%S') + '.{0:03d}'.format(int(time.time() * 1000) % 1000)
        self.trace.append('{0} {1} {2}'.format(stamp, direction, text))
        logger.debug('barracuda %s %s', direction, text)

    def exchange(self, report: bytes, accept):
        """Send `report` and return what `accept` makes of the answer.

        `accept` is shown every frame that arrives and returns ``None`` for one
        that is not what it is waiting for.  ``None`` from here is nothing
        having come in time.  Reports already waiting are thrown away first:
        whatever they say, it is not about this request.
        """
        with self._lock:
            try:
                if self._reader is None:
                    # Before anything is sent: input reports are only queued
                    # for a handle that is already open.
                    self._reader = self._backend.open_input(self.info)
                if self._writer is None:
                    self._writer = self._backend.open(self.info)
                self._drain()
                self._frames.reset()
                self._remember('>', self.framing.used(report).hex(' '))
                self.begun += 1
                self._write(report)
                deadline = time.monotonic() + self.timeout
                while True:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        self._remember('--', 'nothing more in {0:.1f} s'.format(self.timeout))
                        return None
                    answer = self._reader.read(left)
                    if answer is None:
                        continue
                    answers = []
                    # Each frame of the report, and not only up to the answer:
                    # one may carry an answer and some news behind it.
                    for frame in self._frames.feed(answer):
                        self._remember('<', frame.hex(' '))
                        if self.listener is not None:
                            self.listener(frame)
                        if not answers:
                            result = accept(frame)
                            if result is not None:
                                answers.append(result)
                    if answers:
                        return answers[0]
            except ReportNotTaken:
                # Said by the receiver, or by nobody: the handles are good, and
                # if they are not the next write will say so.
                raise
            except (HidError, OSError):
                # The receiver was pulled out, say.  Start afresh next time.
                self._close()
                raise

    def _drain(self) -> None:
        """Empty the queue of reports; nothing in it answers what is asked next."""
        for _ in range(self._STALE):
            report = self._reader.read(0)
            if report is None:
                break
            if self.listener is not None:
                for frame in self._frames.feed(report):
                    self._remember('<', frame.hex(' '))
                    self.listener(frame)

    def hear(self) -> None:
        """Show the listener what has come in since the last request.

        Nothing is sent, and nothing is opened: a receiver nobody has asked
        anything yet is not being listened to.
        """
        with self._lock:
            if self._reader is None:
                return
            try:
                self._drain()
            except (HidError, OSError):
                self._close()

    def _write(self, report: bytes) -> None:
        """Write one report and, for a receiver that says so, see that it was taken."""
        padded = report.ljust(self.info.output_length, b'\x00')
        if not self.framing.needs_ack:
            self._writer.write_output_report(padded)
            return
        for attempt in range(self._WRITES):
            if attempt:
                time.sleep(self.BUSY_WAIT)
            self._writer.write_output_report(padded)
            try:
                status = self._writer.get_input_report(self.info.input_length,
                                                       self.framing.report_id)
            except (HidError, OSError) as error:
                self._remember('--', 'not said whether taken: {0}'.format(error))
                raise ReportNotTaken('the receiver did not say whether it took the '
                                     'request: {0}'.format(error)) from error
            if status[:2] == bytes((self.framing.report_id, self.framing.TAKEN)):
                self._remember('--', 'taken')
                return
            if status[:2] != bytes((self.framing.report_id, self.framing.BUSY)):
                self._remember('--', 'not taken: {0}'.format(status[:8].hex(' ')))
                raise ReportNotTaken('the receiver would not take the request')
            self._remember('--', 'busy')
        raise ReportNotTaken('the receiver stayed busy')

    def _close(self) -> None:
        for attribute in ('_writer', '_reader'):
            handle = getattr(self, attribute)
            if handle is not None:
                try:
                    handle.close()
                except Exception:  # pragma: no cover - best effort
                    logger.debug('error closing %s', attribute, exc_info=True)
                setattr(self, attribute, None)

    def close(self) -> None:
        with self._lock:
            self._close()


def open_transport(backend, vendor_id: int, product_id: int,
                   preferred_index: Optional[int] = None,
                   wait_us: int = 600) -> Transport:
    """Find and open the control interface for one device."""
    candidates = backend.enumerate(vendor_id=vendor_id, product_id=product_id)
    info = select_control_interface(candidates, preferred_index)
    if info is None:
        raise DeviceNotFound(
            'no Razer control interface for {0:04x}:{1:04x} '
            '(found {2} HID collections, none with a 90-byte feature report)'.format(
                vendor_id, product_id, len(candidates)))
    argb = next((i for i in candidates if is_argb_interface(i)), None)
    return Transport(backend, info, wait_us=wait_us, argb_info=argb)
