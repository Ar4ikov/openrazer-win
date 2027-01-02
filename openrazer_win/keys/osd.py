"""DPI changes a mouse reports by itself, for Studio's on-screen hints (issue #60).

A Razer mouse in normal mode tells the host when its DPI button (or the
clutch) changes the DPI: input report 0x05 whose first data byte is 0x02,
``05 02 XH XL YH YL ...``, on the generic-desktop collection with no usage on
interface 1 -- the same kind of collection a keyboard's macro keys report on.
Seen in normal mode on a Viper V4 Pro, a Naga V2 Pro and a Naga V3 Pro by
rztray (MIT), RazerTux (GPL-2.0) and neuron, and by testers of issue #60 on a
Basilisk V3 and a Basilisk V3 X HyperSpeed; upstream's driver does not parse
it.  The report says no stage, only the DPI, and it also comes after a wake and
after the host writes a DPI.  So an event is tagged ``host`` when it follows a
DPI write of ours, and ``same`` when it repeats the DPI last known for that
mouse, as a wireless mouse waking from its own sleep does.  Neither is a button
press.  The DPI last known is the one in its last report; a ``get_dpi`` a client
made anyway only counts until the first report, and again after a write of
ours.  While a clutch is held, ``get_dpi`` may answer with the stage's DPI and
not the clutch's: taken for the last one, it would make the report of letting
go look like a repeat.

Reading it is passive: nothing is sent to the mouse, and the mouse stays in
normal mode.  Driver mode would hand its DPI and profile buttons to the host
-- upstream reverted exactly that for the Basilisk V3, as it killed them.

The macro-key service only reads keyboards it has put in driver mode, so mice
get this watcher of their own.  It reads nothing until a client asks for
events, and lets go of the mice again once nobody has asked for a while: with
Studio's hints switched off, no handle is held and no thread runs.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Callable, Optional

from ..hid.base import HidError
from ..protocol.report import VENDOR_ID

logger = logging.getLogger(__name__)

#: How many events are kept: a client that asks five times a second misses none.
RING = 32
#: Seconds without a call after which the mice are no longer read.
IDLE = 10.0
#: An event this soon after a DPI write of ours is most likely its echo.
HOST_ECHO = 0.3
#: Seconds before a mouse whose readers all failed is opened again.
REOPEN = 3.0
#: The longest a client may have its question wait for an event; under IDLE, so
#: the mice stay read meanwhile.
MAX_WAIT = 5.0

#: Device calls that change the DPI the mouse reports.
DPI_WRITES = frozenset({'set_dpi', 'set_dpi_stages', 'set_active_onboard_profile', 'restore'})


def is_dpi_collection(info) -> bool:
    """The generic-desktop collection with no usage, where report 0x05 arrives.

    Narrower than the macro keys' test: never a vendor page, whose handles
    carry the control channel."""
    return bool(info.input_length) and info.usage_page == 0x0001 and info.usage == 0x0000


def parse_dpi(report: bytes) -> Optional[tuple]:
    """``(x, y)`` from a ``05 02`` report, or ``None`` for any other report."""
    if not report or len(report) < 6 or report[0] != 0x05 or report[1] != 0x02:
        return None
    x = report[2] << 8 | report[3]
    y = report[4] << 8 | report[5]
    if not x and not y:
        return None
    return x, y


def _is_mouse(device) -> bool:
    return getattr(device, 'type', None) == 'mouse' and bool(getattr(device, 'serial', None))


class _Watch:
    """The readers open on one mouse."""

    def __init__(self, device):
        self.device = device
        self.stop = threading.Event()
        self.readers: list = []
        self.alive = 0
        #: When the last reader ended on an error, if they all have.
        self.ended: Optional[float] = None


class OsdWatch:
    """Keeps the last DPI changes mice reported, for :meth:`events`."""

    def __init__(self, backend, devices: Callable[[], list],
                 clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time, idle: float = IDLE):
        self.backend = backend
        self._devices = devices
        self._clock = clock
        self._wall = wall
        self.idle = idle
        self._lock = threading.RLock()
        #: Told of every event, for the calls that wait for one.
        self._arrived = threading.Condition(self._lock)
        # One opening at a time: the RPC threads and the hot-plug poll all sync.
        self._opening = threading.Lock()
        self._events: deque = deque(maxlen=RING)
        self._seq = 0
        self._asked: Optional[float] = None
        #: serial -> :class:`_Watch`.
        self._watches: dict = {}
        #: serial -> paths that would not open, not tried again while it stays.
        self._failed: dict = {}
        #: serial -> when the host last wrote a DPI to it.
        self._writes: dict = {}
        #: serial -> the DPI it was last known to have, ``(x, y)``.
        self._last: dict = {}
        #: Serials whose last known DPI the mouse itself reported.
        self._reported: set = set()

    # -- what clients see ----------------------------------------------------
    def events(self, since: Optional[int] = None, wait: float = 0.0) -> dict:
        """DPI changes after ``since``: ``{seq, events: [{seq, serial, kind, x, y,
        time, host, same}]}``.  A first call, without ``since``, only gets ``seq``, so a
        client does not show a change made before it looked.  With nothing new, the
        answer may take up to `wait` seconds, and comes as soon as there is.
        Every call keeps the mice read for :data:`IDLE` seconds more."""
        with self._lock:
            self._asked = self._clock()
        self.sync()
        with self._lock:
            if since is None:
                return {'seq': self._seq, 'events': []}
            if wait > 0:
                # stop() forgets who asked, which ends the wait as well.
                self._arrived.wait_for(lambda: self._seq > since or self._asked is None,
                                       min(wait, MAX_WAIT))
            seq = self._seq
            return {'seq': seq, 'events': [dict(e) for e in self._events if e['seq'] > since]}

    def host_wrote(self, serial: str) -> None:
        """Note that the host just changed `serial`'s DPI: the report that
        follows is tagged ``host`` rather than taken for a button press."""
        with self._lock:
            self._writes[serial] = self._clock()
            self._reported.discard(serial)

    def dpi_read(self, serial: str, dpi) -> None:
        """A client read `serial`'s DPI.  Nothing is sent for this: it is the
        answer to a call made anyway, kept so a report that repeats it is
        tagged ``same``.  What the mouse reported itself is not replaced."""
        try:
            x, y = (int(v) for v in dpi)
        except (TypeError, ValueError):
            return
        with self._lock:
            if serial not in self._reported:
                self._last[serial] = (x, y)

    @property
    def watching(self) -> list:
        """Serials of the mice being read now."""
        with self._lock:
            return sorted(s for s, w in self._watches.items() if w.alive)

    # -- readers -------------------------------------------------------------
    def sync(self) -> None:
        """Open the mice now attached, close those gone, or close them all once
        nobody has asked for a while.  Called with every request and by the
        daemon's hot-plug poll."""
        with self._lock:
            wanted = self._asked is not None and self._clock() - self._asked <= self.idle
        if not wanted:
            self.stop()
            return
        mice = {d.serial: d for d in self._devices() if _is_mouse(d)}
        now = self._clock()
        with self._lock:
            for serial, watch in list(self._watches.items()):
                gone = mice.get(serial) is not watch.device
                stale = watch.ended is not None and now - watch.ended >= REOPEN
                if gone or stale:
                    self._close(serial)
            for serial in list(self._failed):
                if serial not in mice:
                    del self._failed[serial]
            for table in (self._writes, self._last):
                for serial in list(table):
                    if serial not in mice:
                        del table[serial]
            todo = [d for s, d in mice.items() if s not in self._watches]
        if todo:
            with self._opening:
                for device in todo:
                    self._open(device)

    def forget(self, device) -> None:
        """Let go of `device`'s readers, to be opened again on the next call:
        after the PC slept its handles may be dead."""
        with self._lock:
            for serial, watch in list(self._watches.items()):
                if watch.device is device:
                    self._close(serial)

    def stop(self) -> None:
        with self._lock:
            self._asked = None
            for serial in list(self._watches):
                self._close(serial)
            self._arrived.notify_all()

    def _close(self, serial: str) -> None:
        watch = self._watches.pop(serial, None)
        # It may change its DPI while nobody reads: what it said last is no
        # better than what it answers next.
        self._reported.discard(serial)
        if watch is not None:
            watch.stop.set()

    def _open(self, device) -> None:
        serial = device.serial
        watch = _Watch(device)
        # The scan that found the device already listed its collections.
        collections = getattr(device, 'hid_collections', None)
        if collections is None:
            try:
                collections = self.backend.enumerate(vendor_id=VENDOR_ID, product_id=device.pid)
            except (HidError, OSError):
                collections = []
        with self._lock:
            if serial in self._watches:      # another request got there first
                return
            failed = set(self._failed.get(serial, ()))
        refused = set()
        for info in collections:
            if not is_dpi_collection(info) or info.path in failed:
                continue
            try:
                watch.readers.append(self.backend.open_input(info))
            except (HidError, OSError, AttributeError) as error:
                refused.add(info.path)
                logger.debug('cannot read %s for DPI changes: %s', info.describe(), error)
        with self._lock:
            self._failed.setdefault(serial, set()).update(refused)
            # stop() may have run while the readers opened: nobody wants them now.
            wanted = self._asked is not None and self._clock() - self._asked <= self.idle
            if serial in self._watches or not wanted:
                for reader in watch.readers:
                    reader.close()
                return
            watch.alive = len(watch.readers)
            # Kept even with no reader, so a mouse that has no such collection
            # is not looked at again with every request.
            self._watches[serial] = watch
        for reader in watch.readers:
            threading.Thread(target=self._read_loop, args=(watch, reader),
                             name='osd-{0}'.format(serial), daemon=True).start()
        if watch.readers:
            logger.debug('reading DPI changes of %s', device.name)

    def _read_loop(self, watch: _Watch, reader) -> None:
        failed = False
        try:
            while not watch.stop.is_set():
                try:
                    report = reader.read(0.5)
                except (HidError, OSError):
                    failed = True
                    return
                if report is None or watch.stop.is_set():
                    continue
                dpi = parse_dpi(report)
                if dpi is not None:
                    self._record(watch.device.serial, dpi)
        finally:
            try:
                reader.close()
            except Exception:  # noqa: BLE001 - closing a dead handle
                pass
            with self._lock:
                watch.alive -= 1
                if failed and watch.alive <= 0:
                    watch.ended = self._clock()

    def _record(self, serial: str, dpi: tuple) -> None:
        with self._lock:
            wrote = self._writes.get(serial)
            host = wrote is not None and self._clock() - wrote <= HOST_ECHO
            # A wireless mouse waking from its own sleep reports the DPI it had.
            same = self._last.get(serial) == tuple(dpi)
            self._last[serial] = tuple(dpi)
            self._reported.add(serial)
            self._seq += 1
            self._events.append({'seq': self._seq, 'serial': serial, 'kind': 'dpi',
                                 'x': dpi[0], 'y': dpi[1], 'time': self._wall(),
                                 'host': host, 'same': same})
            self._arrived.notify_all()
