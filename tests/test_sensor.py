"""Sensor rotation and lift-off distances (issue #31).

The bytes are the ones in the reporter's capture of Synapse setting up a
Basilisk V4 Pro: rotation 0 -> -24 -> 0, then an asymmetric cut-off.
"""
from __future__ import annotations

import pytest

from openrazer_win.core.device import DeviceError, NotSupported
from openrazer_win.daemon.server import DEVICE_METHODS, DaemonService
from openrazer_win.hid.fake import FakeHidBackend, FakeRazerDevice
from openrazer_win.protocol import sensor

from .conftest import MOUSE_PID, make_device

WIRED, RECEIVER = 0x00E2, 0x00E3


@pytest.fixture(params=(WIRED, RECEIVER), ids=['wired', 'receiver'])
def mouse(request, persistence):
    device, fake = make_device(request.param, persistence)
    yield device, fake
    device.close()


def sent(fake, writes_only=True):
    """Class 0x0B requests as (command, size, arguments)."""
    return [(r.command_id, r.data_size, bytes(r.arguments[:r.data_size]))
            for r in fake.sent_reports
            if r.command_class == 0x0B and not (writes_only and r.command_id & 0x80)]


def test_rotation_is_what_synapse_sends(mouse):
    device, fake = mouse
    device.set_sensor_rotation(-24)
    device.set_sensor_rotation(0)
    assert sent(fake) == [(0x14, 3, bytes.fromhex('0101e8')), (0x14, 3, bytes.fromhex('010100'))]
    device.set_sensor_rotation(44)
    assert device.get_sensor()['rotation'] == 44
    device.set_sensor_rotation(-44)
    assert device.get_sensor()['rotation'] == -44


def test_an_asymmetric_cutoff_is_what_synapse_sends(mouse):
    device, fake = mouse
    device.set_asymmetric_cutoff(24, 3)
    assert sent(fake) == [(0x03, 3, bytes.fromhex('000401')),
                          (0x0B, 4, bytes.fromhex('00040400')),
                          (0x05, 10, bytes.fromhex('00041702000000000000'))]
    assert device.get_sensor() == {'rotation': 0, 'asymmetric': True, 'lift_off': 24,
                                   'landing': 3, 'distance': None}


def test_one_distance_for_both_turns_it_off_again(mouse):
    device, fake = mouse
    device.set_asymmetric_cutoff(13, 12)
    device.set_lift_off_distance(2)
    assert device.get_sensor() == {'rotation': 0, 'asymmetric': False, 'lift_off': None,
                                   'landing': None, 'distance': 2}
    assert fake.state.sensor_lift == (0x01, 0x01)


@pytest.mark.parametrize('call', [
    lambda d: d.set_sensor_rotation(45), lambda d: d.set_sensor_rotation(-45),
    lambda d: d.set_lift_off_distance(0), lambda d: d.set_lift_off_distance(4),
    lambda d: d.set_asymmetric_cutoff(27, 3), lambda d: d.set_asymmetric_cutoff(1, 1),
    lambda d: d.set_asymmetric_cutoff(5, 0), lambda d: d.set_asymmetric_cutoff(5, 5),
    lambda d: d.set_asymmetric_cutoff(5, 6)])
def test_what_synapse_does_not_offer_is_not_sent(mouse, call):
    device, fake = mouse
    with pytest.raises(ValueError):
        call(device)
    assert sent(fake, writes_only=False) == []


def test_a_mouse_that_drops_the_distance_says_so(mouse):
    device, fake = mouse
    device.set_asymmetric_cutoff(13, 12)
    fake.state.ignore_lift = True
    with pytest.raises(DeviceError):
        device.set_lift_off_distance(1)


def test_distances_that_do_not_read_back_are_taken_as_written(mouse, monkeypatch):
    device, fake = mouse
    monkeypatch.setattr(sensor, 'read_cutoff', lambda args: None)
    device.set_asymmetric_cutoff(20, 10)
    found = device.get_sensor()
    assert (found['lift_off'], found['landing']) == (20, 10)


def test_other_mice_have_no_sensor_settings(persistence):
    device, fake = make_device(MOUSE_PID, persistence)
    assert device.capabilities()['sensor'] is None
    with pytest.raises(NotSupported):
        device.get_sensor()
    with pytest.raises(NotSupported):
        device.set_sensor_rotation(3)
    assert sent(fake, writes_only=False) == []
    device.close()


def test_capabilities_give_the_ranges(mouse):
    device, _fake = mouse
    assert device.capabilities()['sensor'] == {
        'rotation': [-44, 44], 'distance': [1, 3], 'lift_off': [2, 26], 'landing': [1, 25]}


def test_the_daemon_gives_the_sensor_back(persistence):
    fake = FakeRazerDevice(WIRED, 'Razer Basilisk V4 Pro')
    service = DaemonService(backend=FakeHidBackend([fake]), persistence=persistence,
                            enable_effects=False)
    service.start()
    try:
        serial = service.rpc_list_devices()[0]['serial']
        for method, args in (('set_sensor_rotation', [10]), ('set_asymmetric_cutoff', [20, 10])):
            assert method in DEVICE_METHODS
            service.rpc_call(serial, method, args)
        # Set in Synapse on another PC since, say.
        fake.state.sensor_rotation, fake.state.sensor_levels = (1, 0), (5, 4)
        fake.state.sent.clear()
        device = service.manager.devices[0]
        device.restore_sensor()
        assert device.get_sensor()['rotation'] == 10
        assert device.get_sensor()['lift_off'] == 20
        # What it already has is not written again.
        fake.state.sent.clear()
        device.restore_sensor()
        assert sent(fake) == []
    finally:
        service.stop()
