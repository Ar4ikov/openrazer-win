"""The HyperSpeed receiver's three indicator LEDs and its link quality.

07/95 and 07/15 are upstream's (razerchromacommon.c, used by the DeathAdder
V4 Pro); rztray checked the same commands, with transaction id 0x1F, on a
Viper V4 Pro's dongle, and 07/96 for its link quality.  On the reporter's own
dongle 07/95 read back 02 01 03 and 07/96 gave 4 (green).
"""
from __future__ import annotations

import pytest

from openrazer_win.core.device import DeviceError, NotSupported
from openrazer_win.daemon.server import DEVICE_METHODS, DaemonService
from openrazer_win.hid.fake import FakeHidBackend, FakeRazerDevice
from openrazer_win.protocol import chroma

from .conftest import make_device

VIPER_RECEIVER, VIPER_WIRED = 0x00E6, 0x00E5
DEATHADDER_RECEIVER = 0x00BF


def dongle_reports(fake):
    """Class 0x07 receiver commands as (command, size, arguments)."""
    return [(r.command_id, r.data_size, bytes(r.arguments[:r.data_size]))
            for r in fake.sent_reports if r.command_class == 0x07]


@pytest.fixture
def viper(persistence):
    device, fake = make_device(VIPER_RECEIVER, persistence)
    yield device, fake
    device.close()


def test_the_builders_send_upstream_bytes():
    report = chroma.get_builder(
        'razer_chroma_misc_get_hyperpolling_wireless_dongle_multi_indicator_led_modes')()
    assert (report.command_class, report.command_id, report.data_size) == (0x07, 0x95, 3)
    report = chroma.get_builder(
        'razer_chroma_misc_set_hyperpolling_wireless_dongle_multi_indicator_led_modes')(1, 2, 4)
    assert (report.command_class, report.command_id, report.data_size) == (0x07, 0x15, 3)
    assert bytes(report.arguments[:3]) == bytes((1, 2, 4))


def test_capabilities_describe_the_receiver(viper):
    device, _ = viper
    caps = device.capabilities()
    assert caps['dongle_leds'] == {
        'count': 3, 'modes': ['off', 'battery', 'link', 'polling', 'dpi']}
    assert caps['link_quality'] == [1, 4]


def test_reading_the_three_leds(viper):
    device, fake = viper
    fake.state.sent.clear()
    assert device.get_hyperpolling_wireless_dongle_multi_indicator_led_modes() == [2, 1, 3]
    assert dongle_reports(fake) == [(0x95, 3, b'\x00\x00\x00')]
    assert all(r.transaction_id == 0x1F for r in fake.state.sent
               if r.command_class == 0x07 and r.command_id == 0x95)


def test_setting_the_three_leds(viper):
    device, fake = viper
    fake.state.sent.clear()
    device.set_hyperpolling_wireless_dongle_multi_indicator_led_modes(0, 3, 4)
    assert fake.state.dongle_leds == [0, 3, 4]
    reports = [(r.command_id, r.data_size, bytes(r.arguments[:r.data_size]))
               for r in fake.state.sent if r.command_class == 0x07 and r.command_id in (0x15, 0x95)]
    assert reports == [(0x15, 3, b'\x00\x03\x04'), (0x95, 3, b'\x00\x00\x00')]
    assert device.get_hyperpolling_wireless_dongle_multi_indicator_led_modes() == [0, 3, 4]


@pytest.mark.parametrize('modes', [(-1, 0, 0), (5, 0, 0), (0, '2', 0), (0, 0, True),
                                   (0, 0, 2.0), (0, 0)])
def test_led_modes_checked_before_sending(viper, modes):
    device, fake = viper
    fake.state.sent.clear()
    with pytest.raises((ValueError, TypeError)):
        device.set_hyperpolling_wireless_dongle_multi_indicator_led_modes(*modes)
    assert not [r for r in fake.state.sent if r.command_class == 0x07]


def test_led_modes_that_do_not_read_back_are_an_error(viper):
    device, fake = viper
    fake.state.ignore_dongle_leds = True
    with pytest.raises(DeviceError):
        device.set_hyperpolling_wireless_dongle_multi_indicator_led_modes(1, 1, 1)


def test_reading_the_link_quality(viper):
    device, fake = viper
    fake.state.sent.clear()
    fake.state.dongle_link_quality = 3
    assert device.get_dongle_link_quality() == 3
    assert dongle_reports(fake) == [(0x96, 1, b'\x00')]
    assert all(r.transaction_id == 0x1F for r in fake.state.sent
               if r.command_class == 0x07 and r.command_id == 0x96)


def test_the_cable_has_no_receiver(persistence):
    device, fake = make_device(VIPER_WIRED, persistence)
    try:
        caps = device.capabilities()
        assert caps['dongle_leds'] is None and caps['link_quality'] is None
        fake.state.sent.clear()
        with pytest.raises(NotSupported):
            device.get_hyperpolling_wireless_dongle_multi_indicator_led_modes()
        with pytest.raises(NotSupported):
            device.set_hyperpolling_wireless_dongle_multi_indicator_led_modes(1, 1, 1)
        with pytest.raises(NotSupported):
            device.get_dongle_link_quality()
        assert not [r for r in fake.state.sent if r.command_class == 0x07]
    finally:
        device.close()


def test_the_deathadder_v4_pro_has_the_leds_but_is_not_read_for_link_quality(persistence):
    device, fake = make_device(DEATHADDER_RECEIVER, persistence)
    try:
        caps = device.capabilities()
        assert caps['dongle_leds'] == {
            'count': 3, 'modes': ['off', 'battery', 'link', 'polling', 'dpi']}
        assert caps['link_quality'] is None
        assert device.get_hyperpolling_wireless_dongle_multi_indicator_led_modes() == [2, 1, 3]
        with pytest.raises(NotSupported):
            device.get_dongle_link_quality()
    finally:
        device.close()


def test_other_mice_have_no_receiver_settings(persistence):
    device, fake = make_device(0x0078, persistence)
    try:
        caps = device.capabilities()
        assert caps['dongle_leds'] is None and caps['link_quality'] is None
        with pytest.raises(NotSupported):
            device.get_hyperpolling_wireless_dongle_multi_indicator_led_modes()
        assert not [r for r in fake.state.sent if r.command_class == 0x07]
    finally:
        device.close()


def test_the_daemon_exposes_them(persistence):
    fake = FakeRazerDevice(VIPER_RECEIVER, 'Razer Viper V4 Pro (Wireless)')
    service = DaemonService(backend=FakeHidBackend([fake]), persistence=persistence,
                            enable_effects=False)
    service.start()
    try:
        serial = service.rpc_list_devices()[0]['serial']
        for method in ('get_hyperpolling_wireless_dongle_multi_indicator_led_modes',
                       'set_hyperpolling_wireless_dongle_multi_indicator_led_modes',
                       'get_dongle_link_quality'):
            assert method in DEVICE_METHODS
        assert service.rpc_call(
            serial, 'get_hyperpolling_wireless_dongle_multi_indicator_led_modes', []) == [2, 1, 3]
        service.rpc_call(serial, 'set_hyperpolling_wireless_dongle_multi_indicator_led_modes',
                         [4, 0, 2])
        assert fake.state.dongle_leds == [4, 0, 2]
        assert service.rpc_call(serial, 'get_dongle_link_quality', []) == 4
    finally:
        service.stop()
