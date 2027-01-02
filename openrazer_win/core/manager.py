"""Finding the Razer devices attached to this machine."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import replace
from typing import Optional

from ..devices.database import DeviceDatabase, DeviceInfo, get_database
from ..devices.recipes import RecipeTable, get_recipes
from ..hid import get_backend
from ..hid.base import HidError
from .. import usbfilter
from ..protocol import (
    barracuda, blackshark, blackshark_v2pro, blackshark_v3, blackshark_v3x, kraken_v3,
    mouse_dock, razer_ble,
)
from ..protocol.report import RazerReportError, Status, VENDOR_ID
from .barracuda import BarracudaDevice
from .barracuda import build as build_barracuda
from .blackshark import BlackSharkDevice
from .blackshark_v2pro import BlackSharkV2ProDevice
from .blackshark_v3 import BlackSharkV3Device
from .blackshark_v3x import BlackSharkV3XDevice
from .deathadder35g import DeathAdder35GDevice
from .device import RazerDevice
from .kraken import KrakenDevice
from .kraken_v3 import KrakenV3Device
from .persistence import Persistence
from .transport import (
    DockedMouseTransport, FeatureChannel, ReportChannel, Transport, TunnelChannel,
    is_kraken_v3_interface,
    select_barracuda_interface, select_blackshark_interface, select_blackshark_v3x_interface,
    select_control_interface, select_kraken_interface,
)

logger = logging.getLogger(__name__)

#: How a Bluetooth device is keyed in the device table.
BLE_PREFIX = 'ble:'

#: Bluetooth devices are found by listening for advertisements, which takes
#: seconds -- far too slow to repeat at the hot-plug interval, so the radio is
#: swept on its own much lazier schedule.
BLUETOOTH_INTERVAL = 60.0

#: Except just after start.  A daemon started at logon comes up before the
#: Bluetooth stack has finished starting and before anyone has switched their
#: headset on, so its first sweeps hear nothing; at the lazy rate the headset
#: then took a minute or more to appear, which looked like a daemon that does
#: not work.  For the first few minutes the radio is swept far more often.
BLUETOOTH_STARTUP_INTERVAL = 10.0
BLUETOOTH_STARTUP_WINDOW = 180.0

#: Devices upstream drives that Windows gives no way to reach.  The DeathAdder
#: 3.5G (and its Black edition) predate the 90-byte report: upstream sets them
#: with a USB SET_REPORT of report type 0, wValue 0x0010, which no HID report
#: of theirs declares, and Windows' HID driver sends only declared reports.
#: Replacing that driver would reach them, but then they stop being mice.
#: libusb-win32's filter driver sits on top of it instead: once
#: ``openrazer-win driver install`` has put it on them, they are served by
#: :class:`DeathAdder35GDevice` (issue #29).
WINDOWS_UNREACHABLE = {
    0x0016: 'takes its settings through a USB request Windows lets no program send',
    0x0029: 'takes its settings through a USB request Windows lets no program send',
}


class DeviceManager:
    """Enumerates supported devices and keeps :class:`RazerDevice` objects alive.

    Rescanning is cheap and idempotent: devices that are still present keep
    their existing object (and therefore their open HID handle and cached
    serial), devices that vanished are closed.
    """

    def __init__(self, backend=None, persistence: Optional[Persistence] = None,
                 database: Optional[DeviceDatabase] = None,
                 recipes: Optional[RecipeTable] = None,
                 bluetooth: bool = True,
                 bluetooth_interval: float = BLUETOOTH_INTERVAL,
                 libusb=None):
        self.backend = backend if backend is not None else get_backend()
        #: libusb-win32, for `WINDOWS_UNREACHABLE` devices; looked for each scan if not given.
        self.libusb = libusb
        #: Scanning for advertisements costs a few seconds, so it is opt-out
        #: and only happens when the optional dependency is installed.
        self.bluetooth = bluetooth
        self.bluetooth_interval = bluetooth_interval
        self._bluetooth_swept_at: Optional[float] = None
        self._created_at = time.monotonic()
        #: Serialises sweeps without holding up everything else: a sweep
        #: listens for seconds, and doing that under ``_lock`` froze every
        #: client request for as long as it lasted.
        self._sweep_lock = threading.Lock()
        self.persistence = persistence or Persistence()
        self.database = database or get_database()
        self.recipes = recipes or get_recipes()
        self._lock = threading.RLock()
        self._devices: dict = {}
        self._unsupported: list = []
        #: ``(product_id, name)`` of attached devices in `WINDOWS_UNREACHABLE`.
        self._unreachable: list = []
        #: Product ids already explained in the log, so a rescan says it once.
        self._explained: set = set()
        #: LE address -> the classic address the device advertises with it.
        #: Learned once, kept: not every sweep hears the packet carrying it.
        self._identities: dict = {}

    # -- enumeration -------------------------------------------------------
    def scan(self, force_bluetooth: bool = False, sweep_bluetooth: bool = True) -> list:
        """Rescan the HID bus, and the radio when due.  Returns the device list.

        `force_bluetooth` sweeps the radio regardless of when it was last
        swept -- what someone pressing "rescan" means.  `sweep_bluetooth=False`
        skips the radio this time (the daemon's first scan); Bluetooth devices
        already listed are kept, as when a sweep is not due.
        """
        advertisers = (self._sweep_bluetooth(force_bluetooth)
                       if self.bluetooth and sweep_bluetooth else None)
        with self._lock:
            collections = self.backend.enumerate(vendor_id=VENDOR_ID)
            by_pid: dict = {}
            for info in collections:
                by_pid.setdefault(info.product_id, []).append(info)

            seen = set()
            unsupported = []
            unreachable = []
            for pid, infos in sorted(by_pid.items()):
                meta = self.database.get(VENDOR_ID, pid)
                if meta is None:
                    unsupported.append((pid, infos[0].product))
                    continue
                if meta.is_bluetooth:
                    continue      # reached over Bluetooth, not the HID bus
                if pid in WINDOWS_UNREACHABLE:
                    key = self._key(meta, infos)
                    if key in self._devices:
                        seen.add(key)
                        self._devices[key].hid_collections = infos
                        continue
                    device = self._build_filtered(meta)
                    if device is None:
                        unreachable.append((pid, meta.name))
                        if pid not in self._explained:
                            self._explained.add(pid)
                            logger.warning('%s is attached, but it %s; it works as it is, with '
                                           'the settings it has. `openrazer-win driver install` '
                                           'adds a driver that can reach it', meta.name,
                                           WINDOWS_UNREACHABLE[pid])
                        continue
                    seen.add(key)
                    device.hid_collections = infos
                    self._devices[key] = device
                    logger.info('found %s (%04x:%04x) through libusb-win32', meta.name,
                                meta.vid, meta.pid)
                    continue
                key = self._key(meta, infos)
                seen.add(key)
                device = self._devices.get(key)
                if device is None:
                    device = self._build(meta, infos)
                    if device is None:
                        continue
                    self._devices[key] = device
                    logger.info('found %s (%04x:%04x)', meta.name, meta.vid, meta.pid)
                # The key service reads these instead of asking Windows again.
                device.hid_collections = infos
                if pid == mouse_dock.PRODUCT_ID:
                    self._add_docked_mouse(device, by_pid, seen)

            swept = advertisers is not None
            if swept:
                self._add_bluetooth(advertisers, seen)

            for key in list(self._devices):
                if key in seen:
                    continue
                if key.startswith(BLE_PREFIX) and self._keep_bluetooth(
                        self._devices[key], swept):
                    continue
                logger.info('device removed: %s', self._devices[key].name)
                self._devices.pop(key).close()

            self._unsupported = unsupported
            self._unreachable = unreachable
            return self.devices

    def _add_docked_mouse(self, dock: RazerDevice, by_pid: dict, seen: set) -> None:
        """Only slot one has a known control route (openrazer/openrazer#2817)."""
        try:
            reply = dock.transport.send_payload(mouse_dock.wireless_connections())
        except (HidError, RazerReportError, ValueError):
            # Losing the radio query must not take the accessory off the bus.
            logger.debug('could not read Mouse Dock Pro slots', exc_info=True)
            return
        if reply.status != Status.SUCCESSFUL or reply.transaction_id != 0x3F:
            return
        slots = mouse_dock.paired_slots(reply.payload)
        if not slots:
            return
        available, pid = slots[0]
        if not available or pid is None or pid in by_pid:
            return  # prefer a mouse Windows already exposes on its own
        meta = self.database.get(VENDOR_ID, pid)
        if meta is None or meta.type != 'mouse' or meta.is_bluetooth:
            return
        key = 'dock:' + self._key(meta, dock.hid_collections)
        seen.add(key)
        if key not in self._devices:
            meta = replace(meta, name=meta.name + ' (Docked)')
            transport = DockedMouseTransport(dock.transport)
            mouse = RazerDevice(meta, transport, self.persistence, self.recipes)
            mouse.hid_collections = []  # the dock owns the input collections
            self._devices[key] = mouse
            logger.info('found %s (%04x:%04x)', meta.name, meta.vid, meta.pid)

    @staticmethod
    def _keep_bluetooth(device, swept: bool) -> bool:
        """Whether to hold on to a Bluetooth device the sweep did not hear.

        Two reasons it might not have been heard, neither of them "it is
        gone".  The radio may not have been swept at all this time round.  Or
        -- and this one is not obvious -- the device may be *connected*: a BLE
        peripheral stops advertising while it has a link up, verified on the
        hardware.  Dropping it then was a trap of its own making: whatever held
        the link kept it alive, so the device never advertised again and was
        never rediscovered, while its lighting was still being driven.
        """
        if not swept:
            # An advertisement missed is not a device unplugged.
            return True
        if getattr(device, 'is_connected', None) is not None and device.is_connected():
            logger.debug('%s is silent but connected; keeping it', device.name)
            return True
        return False

    def _bluetooth_due(self, now: float) -> bool:
        if self._bluetooth_swept_at is None:
            return True
        interval = self.bluetooth_interval
        if now - self._created_at < BLUETOOTH_STARTUP_WINDOW:
            interval = min(interval, BLUETOOTH_STARTUP_INTERVAL)
        return now - self._bluetooth_swept_at >= interval

    def _sweep_bluetooth(self, force: bool = False) -> Optional[list]:
        """Listen for Razer devices that are only reachable over Bluetooth LE.

        These never appear on the HID bus -- a Bluetooth-only headset has no
        USB data mode at all -- so they are found by advertisement instead.

        Returns what was heard, or ``None`` when the radio was not swept at
        all; only a real sweep lets the caller conclude that a Bluetooth device
        it did not hear has gone.
        """
        from .. import ble

        if not ble.is_available():
            return None
        with self._sweep_lock:
            now = time.monotonic()
            if not force and not self._bluetooth_due(now):
                return None
            self._bluetooth_swept_at = now
            try:
                return list(ble.scan())
            except Exception:  # noqa: BLE001 - a radio problem must not break scanning
                logger.debug('Bluetooth scan failed', exc_info=True)
                return None

    def _add_bluetooth(self, advertisers: list, seen: set) -> None:
        # Strongest first, so of two addresses for one device the one heard
        # best is the one kept.
        for advertiser in advertisers:
            meta = self._match_advertiser(advertiser)
            if meta is None:
                continue
            address = advertiser.address
            if advertiser.classic_address is not None:
                self._identities[address] = advertiser.classic_address
            twin = self._twin(address)
            if twin is not None:
                # The same headset heard under a second LE address: it was
                # listed twice, with a battery level each.
                seen.add(twin)
                continue
            key = '{0}{1:012x}'.format(BLE_PREFIX, address)
            seen.add(key)
            if key in self._devices:
                continue
            device = self._build_ble(meta, address)
            if device is not None:
                device.classic_address = self._identities.get(address)
                self._devices[key] = device
                logger.info('found %s over Bluetooth (%012X)', meta.name, address)

    def _twin(self, address: int) -> Optional[str]:
        """The key of a device already listed that is `address` under another LE address.

        A dual-mode headset advertises its classic Bluetooth address in its
        manufacturer data, whatever LE address the packet comes from, so two
        LE addresses with one classic address are one device.  Two headsets of
        the same model have different classic addresses and stay two.
        """
        identity = self._identities.get(address)
        if identity is None:
            return None
        for key in self._devices:
            if not key.startswith(BLE_PREFIX):
                continue
            other = int(key[len(BLE_PREFIX):], 16)
            if other != address and self._identities.get(other) == identity:
                return key
        return None

    def _match_advertiser(self, advertiser) -> Optional[DeviceInfo]:
        """Map one advertising device onto a database entry.

        Razer puts the product id in its manufacturer data, so that is the
        first thing to go on.  The local name is a fallback for a device whose
        manufacturer data never arrives during the sweep -- the two travel in
        separate packets.
        """
        product_id = getattr(advertiser, 'product_id', None)
        if product_id is not None:
            meta = self.database.get(VENDOR_ID, product_id)
            if meta is not None and meta.is_bluetooth:
                return meta
        return self._match_advertised_name(advertiser.name)

    def _match_advertised_name(self, name: str) -> Optional[DeviceInfo]:
        """Map an advertised local name onto a database entry.

        The Kraken Kitty V2 BT advertises as "Razer Stereo", which no other
        supported device does.
        """
        if not name:
            return None
        for pid in razer_ble.ADVERTISED_NAMES.get(name, ()):
            meta = self.database.get(VENDOR_ID, pid)
            if meta is not None:
                return meta
        return None

    def _build_ble(self, meta: DeviceInfo, address: int):
        from ..ble import BleTransport
        from .ble_device import BleDevice

        try:
            transport = BleTransport(address)
        except Exception as error:  # noqa: BLE001 - reported, not fatal
            logger.warning('cannot open %s over Bluetooth: %s', meta.name, error)
            return None
        return BleDevice(meta, transport, self.persistence)

    @staticmethod
    def _key(meta: DeviceInfo, infos: list) -> str:
        return '{0:04x}:{1:04x}'.format(meta.vid, meta.pid)

    def _build_filtered(self, meta: DeviceInfo):
        """A device of `WINDOWS_UNREACHABLE`, if libusb-win32's filter driver has it."""
        # An emulated backend says what libusb it has, even none; only real
        # hardware looks for the installed one.
        if self.libusb is not None:
            library = self.libusb
        elif hasattr(self.backend, 'libusb'):
            library = self.backend.libusb
        else:
            library = usbfilter.open_library()
        if library is None:
            return None
        try:
            if not library.present(meta.vid, meta.pid):
                return None
        except Exception:  # noqa: BLE001 - a broken install is the same as none
            logger.debug('libusb-win32 could not list devices', exc_info=True)
            return None
        return DeathAdder35GDevice(meta, library, self.persistence)

    def _build(self, meta: DeviceInfo, infos: list) -> Optional[RazerDevice]:
        # Before the other Krakens: should upstream take openrazer/openrazer#2999,
        # the next sync lists this one among them.
        if meta.pid in kraken_v3.PRODUCT_IDS:
            return self._build_kraken_v3(meta, infos)
        if meta.pid in self.recipes.kraken_pids:
            return self._build_kraken(meta, infos)
        if meta.pid in blackshark.PRODUCT_IDS:
            return self._build_blackshark(meta, infos)
        if meta.pid in blackshark_v2pro.PRODUCT_IDS:
            return self._build_blackshark_v2pro(meta, infos)
        if meta.pid in blackshark_v3.PRODUCT_IDS:
            return self._build_blackshark_v3(meta, infos)
        if meta.pid in blackshark_v3x.PRODUCT_IDS:
            return self._build_blackshark_v3x(meta, infos)
        if meta.pid in barracuda.PRODUCT_IDS:
            return self._build_barracuda(meta, infos)

        params = self.recipes.transport_params(meta.driver, meta.pid)
        control = select_control_interface(infos, params.get('index'))
        if control is None:
            logger.warning(
                '%s is attached but exposes no 90-byte feature report; '
                'another program may hold it exclusively', meta.name)
            return None
        argb = next((i for i in infos if i.feature_length == 321), None)
        transport = Transport(self.backend, control,
                              wait_us=params.get('wait_us', 600), argb_info=argb)
        return RazerDevice(meta, transport, self.persistence, self.recipes)

    def _build_kraken(self, meta: DeviceInfo, infos: list) -> Optional[RazerDevice]:
        """Krakens write output reports instead of the 90-byte control report."""
        control = select_kraken_interface(infos)
        if control is None:
            logger.warning(
                '%s is attached but exposes no 37-byte output report; '
                'another program may hold it exclusively', meta.name)
            return None
        transport = Transport(self.backend, control, kraken_info=control)
        return KrakenDevice(meta, transport, self.persistence, self.recipes)

    def _build_kraken_v3(self, meta: DeviceInfo, infos: list) -> Optional[KrakenV3Device]:
        """A Kraken with a report of its own, next to its volume keys'.

        Interface 3 has no OUT endpoint, so it starts on the control pipe.
        """
        control = next((info for info in infos if is_kraken_v3_interface(info)), None)
        if control is None:
            logger.warning('%s is attached but exposes no collection for its lighting: %s',
                           meta.name, '; '.join(info.describe() for info in infos))
            return None
        return KrakenV3Device(meta, ReportChannel(self.backend, control), self.persistence,
                              self.recipes)

    def _build_blackshark(self, meta: DeviceInfo, infos: list) -> Optional[BlackSharkDevice]:
        """A MediaTek headset, with a report size and a route of its own."""
        control = select_blackshark_interface(infos)
        if control is None:
            logger.warning('%s is attached but exposes no 64-byte vendor report: %s',
                           meta.name, '; '.join(info.describe() for info in infos))
            return None
        return BlackSharkDevice(meta, ReportChannel(self.backend, control), self.persistence)

    def _build_blackshark_v2pro(self, meta: DeviceInfo,
                                infos: list) -> Optional[BlackSharkV2ProDevice]:
        """The BlackShark V2 Pro's receiver: the vendor collection with 64-byte
        reports both ways, written to through its interrupt endpoint."""
        control = next((info for info in infos
                        if info.usage_page == blackshark_v2pro.USAGE_PAGE
                        and info.output_length >= blackshark_v2pro.REPORT_SIZE
                        and info.input_length >= blackshark_v2pro.REPORT_SIZE), None)
        if control is None:
            logger.warning('%s is attached but exposes no 64-byte vendor report: %s',
                           meta.name, '; '.join(info.describe() for info in infos))
            return None
        return BlackSharkV2ProDevice(
            meta, ReportChannel(self.backend, control, interrupt=True), self.persistence)

    def _build_blackshark_v3(self, meta: DeviceInfo,
                             infos: list) -> Optional[BlackSharkV3Device]:
        """The BlackShark V3 family, whose requests go the V2 HyperSpeed's way."""
        control = select_blackshark_interface(infos)
        if control is None:
            logger.warning('%s is attached but exposes no 64-byte vendor report: %s',
                           meta.name, '; '.join(info.describe() for info in infos))
            return None
        return BlackSharkV3Device(meta, ReportChannel(self.backend, control), self.persistence)

    def _build_blackshark_v3x(self, meta: DeviceInfo,
                              infos: list) -> Optional[BlackSharkV3XDevice]:
        """The newer BlackShark, asked through a feature report of its own size."""
        control = select_blackshark_v3x_interface(infos)
        if control is None:
            logger.warning('%s is attached but exposes no 64-byte feature report: %s',
                           meta.name, '; '.join(info.describe() for info in infos))
            return None
        channel = FeatureChannel(self.backend, control, wait=blackshark_v3x.WAIT_SECONDS)
        return BlackSharkV3XDevice(meta, channel, self.persistence)

    def _build_barracuda(self, meta: DeviceInfo, infos: list) -> Optional[BarracudaDevice]:
        """A headset reached through a tunnel in its receiver's reports."""
        control = select_barracuda_interface(infos)
        if control is None:
            logger.warning('%s is attached but exposes no 64-byte input and output '
                           'reports: %s', meta.name,
                           '; '.join(info.describe() for info in infos))
            return None
        return build_barracuda(meta, TunnelChannel(self.backend, control), self.persistence)

    # -- accessors ---------------------------------------------------------
    @property
    def devices(self) -> list:
        with self._lock:
            return list(self._devices.values())

    @property
    def unsupported(self) -> list:
        """``(product_id, product_string)`` for Razer hardware we don't know."""
        with self._lock:
            return list(self._unsupported)

    @property
    def unreachable(self) -> list:
        """``(product_id, name)`` for known devices Windows gives no way to set up."""
        with self._lock:
            return list(self._unreachable)

    def by_serial(self, serial: str) -> Optional[RazerDevice]:
        for device in self.devices:
            if device.serial == serial:
                return device
        return None

    def by_pid(self, pid: int) -> Optional[RazerDevice]:
        for device in self.devices:
            if device.pid == pid:
                return device
        return None

    def find(self, needle: str) -> list:
        """Match a device by serial, hex product id, or name substring."""
        needle = needle.strip().lower()
        matches = []
        for device in self.devices:
            if needle in (device.serial.lower(), '{0:04x}'.format(device.pid)):
                return [device]
            if needle in device.name.lower():
                matches.append(device)
        return matches

    def close(self) -> None:
        with self._lock:
            for device in self._devices.values():
                device.close()
            self._devices.clear()
        self.persistence.save()

    def __enter__(self):
        self.scan()
        return self

    def __exit__(self, *exc):
        self.close()
