"""A daemon started at logon, before its devices are ready.

At logon the daemon comes up before the Bluetooth stack has settled and
before anyone has switched their headset on.  Everything here is about not
giving up on what it finds then: a device that will not take its settings yet
is tried again, an unexpected error does not end the start-up, the radio is
listened to more eagerly for the first minutes, and a second daemon cannot
start beside the first.
"""
from __future__ import annotations

import sys
import time

import pytest

from openrazer_win.core.manager import DeviceManager
from openrazer_win.daemon import server as server_module
from openrazer_win.daemon.server import DaemonService
from openrazer_win.hid.fake import FakeHidBackend, FakeRazerDevice

from .conftest import ADVERT, MOUSE_PID


class Flaky:
    """Stands in for a device that refuses to be set up a few times."""

    def __init__(self, failures: int, error: Exception):
        self.name = 'Flaky'
        self.serial = 'FLAKY'
        self.failures = failures
        self.error = error
        self.restored = 0

    def enter_driver_mode(self, keys_handled=False):
        pass

    def restore(self):
        if self.failures:
            self.failures -= 1
            raise self.error
        self.restored += 1

    def close(self):
        pass


@pytest.fixture
def service(persistence, monkeypatch):
    service = DaemonService(backend=FakeHidBackend(), persistence=persistence,
                            enable_effects=False)
    monkeypatch.setattr(server_module, 'RETRY_DELAYS', (0.0,))
    yield service
    service.stop()


def adopt(service, device, monkeypatch):
    """Make the manager report `device` as found."""
    monkeypatch.setattr(service.manager, 'scan', lambda *a, **k: [device])
    monkeypatch.setattr(type(service.manager), 'devices',
                        property(lambda self: [device]))


def test_a_device_that_is_not_ready_is_tried_again(service, monkeypatch):
    from openrazer_win.core.device import DeviceError

    device = Flaky(2, DeviceError('link not up yet'))
    adopt(service, device, monkeypatch)
    service.start()
    assert device.restored == 0
    assert service.rpc_version()['pending'] == ['Flaky']
    service.poll_hotplug()
    service.poll_hotplug()
    assert device.restored == 1
    assert service.rpc_version()['pending'] == []


def test_an_unexpected_error_does_not_end_start_up(service, monkeypatch):
    # What a hung Bluetooth call raises: not a DeviceError at all.
    device = Flaky(1, TimeoutError())
    adopt(service, device, monkeypatch)
    service.start()
    assert service.state == 'ready'
    service.poll_hotplug()
    assert device.restored == 1


def test_the_daemon_says_when_it_is_still_starting(service):
    assert service.rpc_version()['state'] == 'starting'
    service.start()
    assert service.rpc_version()['state'] == 'ready'


def test_a_rescan_sweeps_the_radio_even_when_it_is_not_due(persistence, fake_radio,
                                                           monkeypatch):
    import openrazer_win.ble as ble

    sweeps = []
    monkeypatch.setattr(ble, 'scan', lambda *a, **k: sweeps.append(1) or [ADVERT])
    service = DaemonService(backend=FakeHidBackend(), persistence=persistence,
                            enable_effects=False)
    service.manager.bluetooth_interval = 3600
    try:
        service.start()
        # Start-up looks at USB only; the radio is first swept by a poll.
        assert sweeps == []
        service.poll_hotplug()
        assert len(sweeps) == 1
        service.rpc_rescan()
        assert len(sweeps) == 2
    finally:
        service.stop()


def test_the_radio_is_swept_eagerly_just_after_start(persistence, fake_radio, monkeypatch):
    from openrazer_win.core import manager as manager_module

    manager = DeviceManager(backend=FakeHidBackend(), persistence=persistence,
                            bluetooth_interval=3600)
    now = time.monotonic()
    manager._bluetooth_swept_at = now - manager_module.BLUETOOTH_STARTUP_INTERVAL - 1
    assert manager._bluetooth_due(now)
    # Once the start-up window is over, the normal interval applies again.
    manager._created_at = now - manager_module.BLUETOOTH_STARTUP_WINDOW - 1
    assert not manager._bluetooth_due(now)
    manager.close()


def test_scanning_the_radio_does_not_hold_up_requests(persistence, fake_radio, monkeypatch):
    """A sweep listens for seconds; it must not do so holding the device lock."""
    import openrazer_win.ble as ble

    manager = DeviceManager(backend=FakeHidBackend(), persistence=persistence)
    held = []
    monkeypatch.setattr(ble, 'scan', lambda *a, **k: held.append(
        manager._lock.acquire(blocking=False)) or [ADVERT])
    manager.scan(force_bluetooth=True)
    assert held == [True]
    manager._lock.release()
    manager.close()


def mouse_backend():
    return FakeHidBackend([FakeRazerDevice(MOUSE_PID, 'Razer Viper', interface=0)])


class Stop:
    """Stands in for the device loop's stop event: records each wait, stops at the second."""

    def __init__(self, service):
        self.service = service
        self.seen = []

    def wait(self, timeout):
        self.seen.append((timeout, self.service.state, self.service.first_sweep_pending,
                          len(self.service.manager.devices)))
        return len(self.seen) > 1


def test_usb_devices_are_ready_before_the_radio_is_swept_at_once(persistence, fake_radio):
    service = DaemonService(backend=mouse_backend(), persistence=persistence,
                            enable_effects=False)
    stop = Stop(service)
    try:
        server_module.device_loop(service, stop)
        # Ready with the mouse alone, then the first poll -- at once -- finds the headset.
        assert stop.seen == [(0, 'ready', True, 1),
                             (server_module.HOTPLUG_INTERVAL, 'ready', False, 2)]
        assert MOUSE_PID in [device.pid for device in service.manager.devices]
    finally:
        service.stop()


def test_the_pending_flag_is_cleared_even_when_the_first_sweep_fails(persistence):
    service = DaemonService(backend=mouse_backend(), persistence=persistence,
                            enable_effects=False)

    def broken(*args, **kwargs):
        raise OSError('radio went away')

    service.poll_hotplug = broken
    try:
        server_module.device_loop(service, Stop(service))
        assert service.rpc_version()['first_sweep_pending'] is False
    finally:
        service.stop()


def test_a_usb_only_scan_keeps_bluetooth_devices_and_leaves_the_sweep_due(
        persistence, fake_radio):
    manager = DeviceManager(backend=mouse_backend(), persistence=persistence,
                            bluetooth_interval=3600)
    assert len(manager.scan(sweep_bluetooth=False)) == 1
    assert len(manager.scan()) == 2
    # Not swept, so not heard: that is not the headset going away.
    assert len(manager.scan(sweep_bluetooth=False)) == 2
    manager.close()


@pytest.mark.skipif(sys.platform != 'win32', reason='named mutexes are a Windows thing')
def test_only_one_daemon_per_session():
    from openrazer_win.daemon.instance import SingleInstance

    name = 'Local\\openrazer-win-test-{0}'.format(time.monotonic_ns())
    first = SingleInstance(name)
    second = SingleInstance(name)
    try:
        assert first.acquire()
        assert not second.acquire()
        first.release()
        assert second.acquire()
    finally:
        first.release()
        second.release()


def test_a_known_device_gets_the_collections_of_the_latest_scan(persistence):
    import dataclasses

    fake = FakeRazerDevice(MOUSE_PID, 'Razer Viper', interface=0)
    backend = FakeHidBackend([fake])
    manager = DeviceManager(backend=backend, persistence=persistence)
    try:
        manager.scan(sweep_bluetooth=False)
        device = manager.devices[0]
        first = list(device.hid_collections)
        fake.info = dataclasses.replace(fake.info, path=fake.info.path + '-moved')
        manager.scan(sweep_bluetooth=False)
        assert manager.devices[0] is device
        assert [c.path for c in device.hid_collections] == [fake.info.path]
        assert device.hid_collections != first
    finally:
        manager.close()


def test_a_mouse_asleep_at_start_is_set_up_as_itself_once_it_answers(persistence, monkeypatch):
    """It went by a stand-in for as long as the daemon ran, and what was saved
    for it -- filed under its serial -- was never given back (PR #35)."""
    from openrazer_win.protocol.report import Status

    fake = FakeRazerDevice(0x007B, 'Razer Viper Ultimate (Wireless)', serial='PM1234567890')
    persistence.set('PM1234567890', 'logo', 'effect', 'static')
    persistence.set('PM1234567890', 'logo', 'colors', [1, 2, 3] + [0] * 6)
    service = DaemonService(backend=FakeHidBackend([fake]), persistence=persistence)
    monkeypatch.setattr(server_module, 'SERIAL_RETRY', 0.0)
    fake.force_status = Status.TIMEOUT
    try:
        service.start()
        device = service.manager.devices[0]
        assert device.serial == 'RZ1532007B'
        service.poll_hotplug()
        assert device.serial == 'RZ1532007B', 'still asleep'
        fake.force_status = None
        fake.state.sent.clear()
        service.poll_hotplug()
        assert service.rpc_list_devices()[0]['serial'] == 'PM1234567890'
        effects = [bytes(r.arguments[:9]) for r in fake.sent_reports
                   if (r.command_class, r.command_id) == (0x0F, 0x02)]
        assert any(bytes((1, 2, 3)) in args for args in effects), 'its own lighting is back'
        # Known now: not asked for again.
        fake.state.sent.clear()
        service.poll_hotplug()
        assert not [r for r in fake.sent_reports if (r.command_class, r.command_id) == (0x00, 0x82)]
    finally:
        service.stop()


def test_a_stand_in_is_not_asked_about_at_every_poll(persistence):
    from openrazer_win.protocol.report import Status

    fake = FakeRazerDevice(MOUSE_PID, 'Razer Viper')
    service = DaemonService(backend=FakeHidBackend([fake]), persistence=persistence,
                            enable_effects=False)
    fake.force_status = Status.TIMEOUT
    try:
        service.start()
        service.poll_hotplug()
        fake.state.sent.clear()
        for _ in range(5):
            service.poll_hotplug()
        assert not [r for r in fake.sent_reports if (r.command_class, r.command_id) == (0x00, 0x82)]
    finally:
        service.stop()


def _battery_reads(fake):
    return [r for r in fake.sent_reports if (r.command_class, r.command_id) == (0x07, 0x80)]


def test_a_mouse_on_its_cable_and_its_receiver_goes_by_its_serial_once(persistence, monkeypatch):
    """Both links answer for one serial, and calls for the cable went to the
    receiver, which no longer reaches the mouse (issue #38)."""
    from openrazer_win.protocol.report import Status

    receiver = FakeRazerDevice(0x00E3, 'Razer Basilisk V4 Pro (Wireless)', serial='IO2641H39001044')
    backend = FakeHidBackend([receiver])
    service = DaemonService(backend=backend, persistence=persistence, enable_effects=False)
    monkeypatch.setattr(server_module, 'SERIAL_RETRY', 0.0)
    try:
        service.start()
        # Plugged into its cable: it talks there, and no longer through the receiver.
        cable = backend.add(FakeRazerDevice(0x00E2, 'Razer Basilisk V4 Pro (Wired)',
                                            serial='IO2641H39001044'))
        receiver.force_status = Status.TIMEOUT
        service.poll_hotplug()
        listed = {row['pid']: row['serial'] for row in service.rpc_list_devices()}
        assert listed == {0x00E2: 'IO2641H39001044', 0x00E3: 'RZ153200E3'}
        receiver.state.sent.clear()
        service.rpc_call('IO2641H39001044', 'get_battery_level', [])
        assert _battery_reads(cable) and not _battery_reads(receiver)
        # Still on the cable: the receiver is not given the serial back.
        service.poll_hotplug()
        assert service.manager.by_pid(0x00E3).serial == 'RZ153200E3'
        # Off the cable, and the receiver reaches it again.
        backend.remove(cable)
        receiver.force_status = None
        service.poll_hotplug()
        assert [row['serial'] for row in service.rpc_list_devices()] == ['IO2641H39001044']
    finally:
        service.stop()


def test_low_profile_recovers_after_sleep_and_a_cable_switch(persistence, monkeypatch):
    """An idle receiver may time out at boot or when the keyboard is on USB (#69)."""
    from openrazer_win.protocol.report import Status

    serial = 'BWV4LP'
    receiver = FakeRazerDevice(0x02C9, interface=2, serial=serial)
    mouse = FakeRazerDevice(0x00B9, interface=0)
    backend = FakeHidBackend([receiver, mouse])
    service = DaemonService(backend=backend, persistence=persistence, enable_effects=False,
                            chroma_port=0, openrgb_port=0)
    monkeypatch.setattr(server_module, 'SERIAL_RETRY', 0.0)
    monkeypatch.setattr('openrazer_win.core.transport.RETRY_DELAY', 0)
    receiver.force_status = Status.TIMEOUT
    persistence.set(serial, 'backlight', 'brightness', 40)
    try:
        service.start()
        assert service.manager.by_pid(0x02C9).serial == 'RZ153202C9'
        assert not receiver.state.brightness
        assert service.manager.by_pid(0x00B9).still_answers()

        receiver.force_status = None
        service.poll_hotplug()
        assert service.manager.by_serial(serial).pid == 0x02C9
        assert receiver.state.brightness[5] == 102

        receiver.force_status = Status.TIMEOUT
        cable = backend.add(FakeRazerDevice(0x02CC, interface=3, serial=serial))
        service.poll_hotplug()
        assert service.manager.by_serial(serial).pid == 0x02CC
        receiver.state.sent.clear()
        service.rpc_call(serial, 'set_brightness', [60])
        assert cable.state.brightness[5] == 153
        assert not receiver.sent_reports

        backend.remove(cable)
        receiver.force_status = None
        service.poll_hotplug()
        assert service.manager.by_serial(serial).pid == 0x02C9
        assert receiver.state.brightness[5] == 153
    finally:
        service.stop()


def test_of_two_links_that_both_answer_the_first_keeps_the_serial(persistence, monkeypatch):
    receiver = FakeRazerDevice(0x00E3, 'Razer Basilisk V4 Pro (Wireless)', serial='IO2641H39001044')
    backend = FakeHidBackend([receiver])
    service = DaemonService(backend=backend, persistence=persistence, enable_effects=False)
    monkeypatch.setattr(server_module, 'SERIAL_RETRY', 0.0)
    try:
        service.start()
        backend.add(FakeRazerDevice(0x00E2, 'Razer Basilisk V4 Pro (Wired)', serial='IO2641H39001044'))
        for _ in range(2):
            service.poll_hotplug()
            listed = {row['pid']: row['serial'] for row in service.rpc_list_devices()}
            assert listed == {0x00E3: 'IO2641H39001044', 0x00E2: 'RZ153200E2'}
    finally:
        service.stop()


def test_a_device_that_will_not_set_up_stops_filling_the_log(persistence, monkeypatch, caplog):
    """A keyboard on its cable is not reached through its receiver, and the
    daemon said so once a minute for as long as it ran (issue #38's log)."""
    from openrazer_win.protocol.report import Status

    fake = FakeRazerDevice(0x025C, 'Razer BlackWidow V3 Pro 2.4 Ghz Wireless')
    service = DaemonService(backend=FakeHidBackend([fake]), persistence=persistence,
                            enable_effects=False)
    monkeypatch.setattr(server_module, 'RETRY_DELAYS', (0.0,))
    fake.force_status = Status.TIMEOUT
    try:
        with caplog.at_level('INFO', logger='openrazer_win.daemon.server'):
            service.start()
            for _ in range(10):
                service.poll_hotplug()
        assert len([r for r in caplog.records if 'could not set up' in r.getMessage()]) == 1
    finally:
        service.stop()
