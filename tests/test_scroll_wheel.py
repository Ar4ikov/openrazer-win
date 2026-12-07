"""A Basilisk V4 Pro's wheel beyond its switches (issue #41).

The bytes are those of Synapse in a capture of its traffic to a Basilisk V4 Pro
(basilisk-v4-pro-macos): ``02:22`` and ``02:23`` set how strong acceleration
and Smart-Reel are, ``15:0b`` the modes the mode button goes through, each as
``[store, value]`` with the active profile as the store.
"""
from __future__ import annotations

import pytest

from openrazer_win.core.device import NotSupported
from openrazer_win.daemon.server import DEVICE_METHODS, DaemonService
from openrazer_win.hid.fake import FakeHidBackend, FakeRazerDevice
from openrazer_win.protocol import scroll

from .conftest import MOUSE_PID, make_device

WIRED, RECEIVER = 0x00E2, 0x00E3
WHEEL = {(0x02, 0x22), (0x02, 0x23), (0x15, 0x0B)}


@pytest.fixture(params=(WIRED, RECEIVER), ids=['wired', 'receiver'])
def mouse(request, persistence):
    device, fake = make_device(request.param, persistence)
    fake.state.onboard['active'] = 3
    _ = device.serial
    fake.state.sent.clear()
    yield device, fake
    device.close()


def sent(fake, reads=False):
    """The wheel's requests as (class, command, size, arguments)."""
    return [(r.command_class, r.command_id, r.data_size, bytes(r.arguments[:r.data_size]))
            for r in fake.sent_reports
            if (r.command_class, r.command_id & 0x7F) in WHEEL and (reads or not r.command_id & 0x80)]


def test_levels_are_what_synapse_sends(mouse):
    device, fake = mouse
    device.set_scroll_acceleration_level(4)
    device.set_scroll_smart_reel_level(0)
    assert sent(fake) == [(0x02, 0x22, 2, bytes.fromhex('0304')),
                          (0x02, 0x23, 2, bytes.fromhex('0300'))]
    assert device.get_scroll_wheel()['acceleration_level'] == 4
    assert device.get_scroll_wheel()['smart_reel_level'] == 0


def test_the_mode_button_modes_are_a_mask(mouse):
    device, fake = mouse
    device.set_scroll_cycled_modes([0, 2])
    assert sent(fake) == [(0x15, 0x0B, 2, bytes.fromhex('0305'))]
    assert device.get_scroll_wheel()['cycled_modes'] == [0, 2]


def test_a_mouse_never_told_goes_through_every_mode(mouse):
    device, _fake = mouse
    assert device.get_scroll_wheel() == {'acceleration_level': 0, 'smart_reel_level': 0,
                                         'cycled_modes': [0, 1, 2]}


def test_a_mode_taken_out_is_left_for_the_first_one_kept(mouse):
    device, fake = mouse
    device.set_scroll_mode(1)
    device.set_scroll_cycled_modes([2, 0])
    assert device.get_scroll_mode() == 0
    # A mode still in the set is kept.
    device.set_scroll_mode(2)
    fake.state.sent.clear()
    device.set_scroll_cycled_modes([1, 2])
    assert [r.command_id for r in fake.sent_reports if r.command_class == 0x02] == [0xB0]
    assert device.get_scroll_mode() == 2


def test_modes_the_mouse_will_not_read_back_are_the_ones_chosen_here(mouse):
    device, fake = mouse
    fake.state.wheel_modes_unread = True
    device.set_scroll_cycled_modes([0, 2])
    assert device.get_scroll_wheel()['cycled_modes'] == [0, 2]


def test_the_modes_are_told_again_when_the_mouse_comes_back(persistence):
    again, fake = make_device(WIRED, persistence)
    # Chosen here before it was unplugged; plugged in again, it reads 0 for
    # its modes, as one was seen to (issue #41).
    persistence.set_device_value(again.serial, 'scroll_cycled_modes', [0, 2])
    fake.state.wheel_modes_unread = True
    fake.state.sent.clear()
    again.restore_scroll_wheel()
    assert sent(fake) == [(0x15, 0x0B, 2, bytes((1, 0x05)))]
    assert again.get_scroll_wheel()['cycled_modes'] == [0, 2]
    # One that reads them is not told what it has.
    fake.state.wheel_modes_unread = False
    fake.state.sent.clear()
    again.restore_scroll_wheel()
    assert sent(fake) == []
    again.close()


def test_nothing_chosen_here_is_nothing_to_restore(mouse):
    device, fake = mouse
    device.restore_scroll_wheel()
    assert sent(fake, reads=True) == []


def test_a_mouse_that_cannot_say_its_profile_uses_the_first(mouse):
    device, fake = mouse
    fake.state.onboard['active'] = None
    device.set_scroll_acceleration_level(2)
    assert sent(fake) == [(0x02, 0x22, 2, bytes.fromhex('0102'))]


@pytest.mark.parametrize('call', [
    lambda d: d.set_scroll_acceleration_level(5), lambda d: d.set_scroll_acceleration_level(-1),
    lambda d: d.set_scroll_smart_reel_level(True), lambda d: d.set_scroll_smart_reel_level('2'),
    lambda d: d.set_scroll_cycled_modes([]), lambda d: d.set_scroll_cycled_modes([3]),
    lambda d: d.set_scroll_cycled_modes([False])])
def test_what_synapse_does_not_offer_is_not_sent(mouse, call):
    device, fake = mouse
    with pytest.raises(ValueError):
        call(device)
    assert sent(fake, reads=True) == []


def test_capabilities_give_the_levels(mouse):
    device, _fake = mouse
    assert device.capabilities()['scroll_wheel'] == {'levels': [0, 4]}


def test_other_mice_have_no_wheel_settings(persistence):
    device, fake = make_device(MOUSE_PID, persistence)
    assert device.capabilities()['scroll_wheel'] is None
    with pytest.raises(NotSupported):
        device.get_scroll_wheel()
    with pytest.raises(NotSupported):
        device.set_scroll_acceleration_level(2)
    assert sent(fake, reads=True) == []
    device.close()


def test_modes_read_from_a_mask():
    assert scroll.modes(0x07) == [0, 1, 2]
    assert scroll.modes(0x02) == [1]
    assert scroll.modes(0x00) == [0, 1, 2]
    assert scroll.mask([1, 0]) == 0x03


def test_the_daemon_takes_the_wheel_settings(persistence):
    fake = FakeRazerDevice(WIRED, 'Razer Basilisk V4 Pro')
    service = DaemonService(backend=FakeHidBackend([fake]), persistence=persistence,
                            enable_effects=False)
    service.start()
    try:
        serial = service.rpc_list_devices()[0]['serial']
        for method, args in (('set_scroll_acceleration_level', [3]),
                             ('set_scroll_smart_reel_level', [1]),
                             ('set_scroll_cycled_modes', [[0, 1]])):
            assert method in DEVICE_METHODS
            service.rpc_call(serial, method, args)
        assert 'get_scroll_wheel' in DEVICE_METHODS
        assert service.rpc_call(serial, 'get_scroll_wheel', []) == {
            'acceleration_level': 3, 'smart_reel_level': 1, 'cycled_modes': [0, 1]}
    finally:
        service.stop()
