"""A control handle that dies, and sleep.

Issue #60: after sleep or hibernation Windows may hand a device out again at
the same path, and a handle opened before stays dead.
"""
from __future__ import annotations

import pytest

from openrazer_win.core import transport as transport_module
from openrazer_win.core.device import DeviceError
from openrazer_win.core.transport import Transport
from openrazer_win.daemon import server as server_module
from openrazer_win.daemon.server import DaemonService
from openrazer_win.hid.base import HidError
from openrazer_win.hid.fake import FakeHidBackend, FakeHidHandle, FakeRazerDevice
from openrazer_win.protocol.report import RazerReport, get_razer_report

from .conftest import MOUSE_PID


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(transport_module, 'RETRY_DELAY', 0.0)


class CountingBackend(FakeHidBackend):
    """Hands out handles that work, after `dead` that fail every transfer."""

    def __init__(self, devices, dead: int = 0):
        super().__init__(devices)
        self.opened = 0
        self.dead = dead

    def open(self, info):
        handle = super().open(info)
        self.opened += 1
        if self.opened <= self.dead:
            handle.close()      # every transfer on it now raises HidError
        return handle


def serial_request() -> RazerReport:
    return get_razer_report(0x00, 0x82, 0x16)


def test_a_dead_handle_is_dropped_and_opened_again():
    fake = FakeRazerDevice(MOUSE_PID, 'Mouse')
    backend = CountingBackend([fake], dead=1)
    transport = Transport(backend, fake.info, wait_us=0)
    response = transport.send_payload(serial_request())
    assert response is not None and response.command_id == 0x82
    assert backend.opened == 2


def test_a_device_that_stays_gone_still_fails():
    fake = FakeRazerDevice(MOUSE_PID, 'Mouse')
    backend = CountingBackend([fake], dead=100)
    transport = Transport(backend, fake.info, wait_us=0)
    with pytest.raises(Exception) as caught:
        transport.send_payload(serial_request())
    assert 'no usable response' in str(caught.value)


def test_reset_opens_a_fresh_handle_on_the_next_transfer():
    fake = FakeRazerDevice(MOUSE_PID, 'Mouse')
    backend = CountingBackend([fake])
    transport = Transport(backend, fake.info, wait_us=0)
    transport.send_payload(serial_request())
    transport.reset()
    transport.send_payload(serial_request())
    assert backend.opened == 2


# -- sleep ------------------------------------------------------------------


class Sleeper:
    """Stands in for a device set up once at start, and again after sleep."""

    def __init__(self):
        self.name = 'Sleeper'
        self.serial = 'SLEEPER'
        self.restored = 0
        self.transport = self
        self.resets = 0

    def reset(self):
        self.resets += 1

    def enter_driver_mode(self, keys_handled=False):
        pass

    def restore(self):
        self.restored += 1

    def close(self):
        pass


def test_after_sleep_each_device_is_set_up_again(persistence, monkeypatch):
    service = DaemonService(backend=FakeHidBackend(), persistence=persistence,
                            enable_effects=False)
    device = Sleeper()
    monkeypatch.setattr(service.manager, 'scan', lambda *a, **k: [device])
    monkeypatch.setattr(type(service.manager), 'devices', property(lambda self: [device]))
    try:
        service.start()
        assert device.restored == 1
        service.resumed([device], 3600.0)
        assert device.restored == 2
        assert device.resets == 1
    finally:
        service.stop()


def test_the_device_loop_notices_a_jump_in_the_clock(persistence, monkeypatch):
    service = DaemonService(backend=FakeHidBackend(), persistence=persistence,
                            enable_effects=False)
    device = Sleeper()
    monkeypatch.setattr(service.manager, 'scan', lambda *a, **k: [device])
    monkeypatch.setattr(type(service.manager), 'devices', property(lambda self: [device]))
    resumed = []
    monkeypatch.setattr(service, 'resumed', lambda devices, gap: resumed.append((devices, gap)))

    # The clock: start, first scan at once, a normal scan, then one an hour late.
    clock = iter([1000.0, 1000.0, 1003.0, 4603.0])
    monkeypatch.setattr(server_module, '_wall_clock', lambda: next(clock))

    class Stop:
        def __init__(self):
            self.calls = 0

        def wait(self, interval):
            self.calls += 1
            return self.calls > 3

    try:
        server_module.device_loop(service, Stop())
    finally:
        service.stop()
    assert len(resumed) == 1
    assert resumed[0][0] == [device]
    assert resumed[0][1] == pytest.approx(3600.0)


def test_a_device_error_after_sleep_is_retried_like_any_other(persistence, monkeypatch):
    service = DaemonService(backend=FakeHidBackend(), persistence=persistence,
                            enable_effects=False)
    monkeypatch.setattr(server_module, 'RETRY_DELAYS', (0.0,))
    device = Sleeper()
    monkeypatch.setattr(service.manager, 'scan', lambda *a, **k: [device])
    monkeypatch.setattr(type(service.manager), 'devices', property(lambda self: [device]))
    try:
        service.start()
        failing = {'left': 1}

        def restore():
            if failing['left']:
                failing['left'] -= 1
                raise DeviceError('not back from sleep yet')
            device.restored += 1

        device.restore = restore
        service.resumed([device], 600.0)
        assert service.rpc_version()['pending'] == ['Sleeper']
        service.poll_hotplug()
        assert service.rpc_version()['pending'] == []
        assert device.restored == 2
    finally:
        service.stop()


def test_handles_raise_once_closed():
    # What the tests above rely on: a closed fake handle fails like a dead one.
    fake = FakeRazerDevice(MOUSE_PID, 'Mouse')
    handle = FakeHidHandle(fake)
    handle.close()
    with pytest.raises(HidError):
        handle.get_feature_report(91)
