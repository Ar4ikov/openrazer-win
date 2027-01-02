"""The Kraken V3, 1532:0549 (issue #77).

The bytes are openrazer/openrazer#2999's, which its author tried on the headset;
openrazer/openrazer#2981 and OpenRGB have the same but for byte 3.
"""
from __future__ import annotations

import json
import logging
import time

import pytest

from openrazer_win.chroma.bridge import ChromaBridge
from openrazer_win.core.device import DeviceError
from openrazer_win.core.kraken_v3 import EFFECTS, KrakenV3Device
from openrazer_win.core.manager import DeviceManager
from openrazer_win.core.persistence import Persistence
from openrazer_win.core.transport import is_kraken_v3_interface
from openrazer_win.daemon.demo import build_demo_backend
from openrazer_win.daemon.server import DaemonService
from openrazer_win.devices import get_database, get_recipes
from openrazer_win.devices.recipes import NotSupported
from openrazer_win.hid.base import HidDeviceInfo, HidError
from openrazer_win.hid.fake import FakeHidBackend, FakeRazerDevice
from openrazer_win.protocol import kraken_v3 as protocol

from .conftest import make_device

PID = 0x0549
SERIAL = 'RZ15320549'

RED = (255, 0, 0)
BLUE = (0, 0, 255)


def sent(headset) -> list:
    """The lighting reports, without the zeroes on the end."""
    return [report.rstrip(b'\x00').hex(' ') for report in headset.reports]


@pytest.fixture
def rig(persistence):
    device, fake = make_device(PID, persistence)
    yield device, fake.headset
    device.close()


# -- protocol ---------------------------------------------------------------

@pytest.mark.parametrize('report, expected', [
    (protocol.none(), '40 01 01 0f 00 00 00 00 00 00 00 00 00'),
    (protocol.static((1, 2, 3)), '40 01 01 0f 01 01 01 02 03 00 00 00 00'),
    (protocol.breathing(), '40 01 01 0f 02 00 00 00 00 00 00 00 00'),
    (protocol.breathing([(1, 2, 3)]), '40 01 01 0f 02 01 01 02 03 00 00 00 00'),
    (protocol.breathing([(1, 2, 3), (4, 5, 6)]), '40 01 01 0f 02 02 01 02 03 04 05 06 00'),
    (protocol.spectrum(), '40 01 01 0f 03 00 00 00 00 00 00 00 00'),
    (protocol.direct_mode(), '40 01 00 0f 08 00 00 00 00 00 00 00 00'),
    (protocol.direct_colour((1, 2, 3)), '40 03 00 01 02 03 00 00 00 00 00 00 00'),
    (protocol.brightness(200), '40 02 00 0f c8 00 00 00 00 00 00 00 00'),
])
def test_the_reports_are_the_ones_the_source_sends(report, expected):
    assert report.hex(' ') == expected


def test_what_the_report_cannot_hold_is_refused():
    with pytest.raises(ValueError):
        protocol.breathing([RED, BLUE, RED])
    with pytest.raises(ValueError):
        protocol.brightness(256)


def test_the_firmware_request_and_its_answer():
    assert protocol.read_firmware().hex(' ') == '04 20 02 00 30'
    # As the headset sends it, and as Windows pads it.
    for length in (23, 62):
        assert protocol.is_reply(b'\x05\x20\x10'.ljust(length, b'\x00'))
    assert not protocol.is_reply(b'\x01\x20\x10'.ljust(62, b'\x00'))
    assert protocol.firmware(b'\x05\x20\x10') == 'v20.10'
    assert protocol.firmware(bytes(62)) is None


# -- finding it ---------------------------------------------------------------

def collection(number, usage_page, usage, length):
    """One of the two in issue #77's doctor output."""
    return HidDeviceInfo(
        path='\\\\?\\hid#vid_1532&pid_0549&mi_03&col{0:02d}#x'.format(number),
        vendor_id=0x1532, product_id=PID, interface=3, collection=number,
        usage_page=usage_page, usage=usage, input_length=length, output_length=length)


def test_it_is_written_to_through_its_volume_keys_collection():
    keys = collection(1, 0x000C, 0x0001, 62)
    telephone = collection(2, 0x000B, 0x0005, 0)
    assert [is_kraken_v3_interface(info) for info in (telephone, keys)] == [False, True]


def test_the_manager_builds_it(persistence):
    manager = DeviceManager(backend=build_demo_backend((PID,)), persistence=persistence,
                            bluetooth=False)
    device, = manager.scan()
    assert isinstance(device, KrakenV3Device)
    assert device.name == 'Razer Kraken V3' and device.serial == SERIAL
    manager.close()


def test_a_sync_that_lists_it_with_the_other_krakens_changes_nothing(persistence, monkeypatch):
    """openrazer/openrazer#2999 puts it in the driver ``kraken_pids`` is made from."""
    recipes = get_recipes()
    monkeypatch.setattr(recipes, 'kraken_pids', recipes.kraken_pids | {PID})
    fake = FakeRazerDevice(PID, 'Razer Kraken V3', headset=True)
    manager = DeviceManager(backend=FakeHidBackend([fake]), persistence=persistence,
                            recipes=recipes, bluetooth=False)
    assert isinstance(manager.scan()[0], KrakenV3Device)
    manager.close()


def test_without_its_collection_it_is_left_out(persistence, caplog):
    fake = FakeRazerDevice(PID, 'Razer Kraken V3')
    manager = DeviceManager(backend=FakeHidBackend([fake]), persistence=persistence,
                            bluetooth=False)
    with caplog.at_level(logging.WARNING):
        assert manager.scan() == []
    assert 'no collection for its lighting' in caplog.text
    manager.close()


def test_doctor_marks_the_collection_it_uses(capsys, monkeypatch):
    from openrazer_win import hid
    from openrazer_win.cli import main
    infos = [collection(1, 0x000C, 0x0001, 62), collection(2, 0x000B, 0x0005, 0)]
    backend = FakeHidBackend()
    backend.enumerate = lambda **_: infos
    monkeypatch.setattr(hid, 'get_backend', lambda: backend)
    monkeypatch.setattr('openrazer_win.cli._report_devices_beyond_hid', lambda *a: None)
    monkeypatch.setattr('openrazer_win.cli._report_bluetooth_support', lambda: None)
    main(['doctor'])
    output = capsys.readouterr().out
    assert 'input=62 output=62 <- control interface' in output
    assert output.count('<- control interface') == 1
    assert 'NOT IN DATABASE' not in output and 'Synapse' not in output


# -- what it says it can do -----------------------------------------------------

def test_capabilities_have_the_shape_of_the_other_krakens(rig, persistence):
    from .test_kraken import KITTY_V2, build
    device, _ = rig
    caps = device.capabilities()
    other, _ = build(KITTY_V2, persistence)
    assert set(caps) == set(other.capabilities())
    other.close()
    assert caps['zones'] == {'backlight': {'effects': list(EFFECTS), 'brightness': True}}
    assert caps['readback'] is False and caps['custom_frame'] is False
    assert caps['transport']['interface'] == 3
    json.dumps(caps)


def test_what_it_has_not_got_is_refused(rig):
    device, headset = rig
    for call in (device.get_dpi, device.get_battery_level, device.get_poll_rate):
        with pytest.raises(NotSupported):
            call()
    with pytest.raises(NotSupported):
        device.set_static(*RED, zone='logo')
    with pytest.raises(NotSupported):
        device.set_brightness(50, 'logo')
    assert headset.reports == []


def test_the_record_has_no_picture():
    meta = get_database().get(0x1532, PID)
    assert meta.type == 'headset' and meta.image is None and meta.zones() == ['backlight']


# -- lighting -------------------------------------------------------------------

def test_effects_reach_the_headset_padded_to_what_windows_wants(rig):
    """The emulated headset takes 62 bytes and nothing shorter."""
    device, headset = rig
    device.set_static(*RED)
    device.set_none()
    device.set_spectrum()
    device.set_breath_random()
    device.set_breath_single(1, 2, 3)
    device.set_breath_dual(1, 2, 3, 4, 5, 6)
    assert sent(headset) == [
        '40 01 01 0f 01 01 ff',
        '40 01 01 0f',
        '40 01 01 0f 03',
        '40 01 01 0f 02',
        '40 01 01 0f 02 01 01 02 03',
        '40 01 01 0f 02 02 01 02 03 04 05 06']
    assert set(headset.pipes) == {'control'}


def test_direct_mode_is_entered_once_and_left_by_any_effect(rig):
    device, headset = rig
    device.set_custom(red=1, green=2, blue=3)
    device.set_custom(red=4, green=5, blue=6)
    assert sent(headset) == ['40 01 00 0f 08', '40 03 00 01 02 03', '40 03 00 04 05 06']
    # The brightness is no effect.
    device.set_brightness(100)
    device.set_custom(red=7, green=8, blue=9)
    assert sent(headset)[3:] == ['40 02 00 0f ff', '40 03 00 07 08 09']
    device.set_spectrum()
    headset.reports.clear()
    device.set_custom(red=1, green=1, blue=1)
    assert sent(headset) == ['40 01 00 0f 08', '40 03 00 01 01 01']


def test_brightness_is_remembered_as_it_cannot_be_read(rig):
    device, headset = rig
    assert device.get_brightness() == 100.0     # not the store's default of 75
    device.set_brightness(50)
    assert headset.brightness == 128 and device.get_brightness() == 50.0
    device.set_brightness(900)
    assert headset.brightness == 255 and device.get_brightness() == 100.0


# -- which pipe --------------------------------------------------------------------

def test_a_refused_control_pipe_is_given_up_for_the_other(rig, caplog):
    device, headset = rig
    headset.refuse_control = True
    with caplog.at_level(logging.INFO):
        device.set_static(*RED)
        device.set_static(*BLUE)
    assert headset.pipes == ['interrupt', 'interrupt']
    assert 'did not take a report on the control pipe' in caplog.text
    assert caplog.text.count('takes its lighting on the interrupt pipe (WriteFile)') == 1
    # It stays there, whatever the first would say now.
    headset.refuse_control = False
    device.set_none()
    assert headset.pipes[-1] == 'interrupt'


def test_the_log_says_when_the_first_pipe_works(rig, caplog):
    device, _ = rig
    with caplog.at_level(logging.INFO):
        device.set_static(*RED)
        device.set_none()
    assert caplog.text.count('takes its lighting on the control pipe') == 1


def test_with_neither_pipe_nothing_is_settled_or_remembered(rig):
    device, headset = rig
    headset.refuse_control = headset.refuse_interrupt = True
    with pytest.raises(DeviceError, match='HidD_SetOutputReport.*WriteFile'):
        device.set_static(*RED)
    assert device.persistence.saved_zone(SERIAL, 'backlight') is None
    headset.refuse_control = False
    device.set_static(*RED)
    assert headset.pipes == ['control']


def break_handles(device):
    """What sleep does to an open handle: it fails until it is opened afresh."""
    def dead(*_):
        raise HidError('HidD_SetOutputReport failed: WinError 1167')
    device.transport._writer.send_output_report = dead


def test_a_dead_handle_does_not_change_the_pipe(rig):
    device, headset = rig
    device.set_custom(red=1, green=2, blue=3)
    headset.power_cycle()
    break_handles(device)
    headset.reports.clear()
    device.set_custom(red=4, green=5, blue=6)
    # Direct mode again as well: it may be gone with the handle.
    assert sent(headset) == ['40 01 00 0f 08', '40 03 00 04 05 06']
    assert set(headset.pipes) == {'control'}


# -- firmware ----------------------------------------------------------------------

def test_the_firmware_version_is_read(rig):
    device, headset = rig
    assert device.firmware_version == 'v20.10'
    headset.answers_reads = False
    assert device.firmware_version == 'v20.10'


def test_a_headset_that_does_not_say_its_firmware_is_asked_once(rig, monkeypatch):
    from openrazer_win.core import kraken_v3 as core
    monkeypatch.setattr(core, 'FIRMWARE_TIMEOUT', 0.05)
    device, headset = rig
    headset.answers_reads = False
    with pytest.raises(DeviceError):
        _ = device.firmware_version
    monkeypatch.setattr(core, 'FIRMWARE_TIMEOUT', 30)
    start = time.monotonic()
    with pytest.raises(DeviceError):
        _ = device.firmware_version
    assert time.monotonic() - start < 5
    device.set_static(*RED)
    assert headset.effect == 1


def test_the_firmware_request_has_no_say_in_the_pipe(rig):
    device, headset = rig
    headset.refuse_control = True
    with pytest.raises(DeviceError):
        _ = device.firmware_version
    headset.refuse_control = False
    device.set_static(*RED)
    assert headset.pipes == ['control']
    assert device.firmware_version == 'v20.10'


# -- putting the lights back ---------------------------------------------------------

def test_one_that_was_never_set_is_left_alone(rig):
    device, headset = rig
    device.restore()
    assert headset.reports == []


@pytest.mark.parametrize('effect, args', [
    ('none', ()), ('spectrum', ()), ('breath_random', ()), ('static', (1, 2, 3)),
    ('breath_single', (1, 2, 3)), ('breath_dual', (1, 2, 3, 4, 5, 6)),
    ('custom', ('backlight', 1, 2, 3)),
])
def test_everything_comes_back_after_a_power_cut(rig, effect, args):
    device, headset = rig
    getattr(device, 'set_' + effect)(*args)
    device.set_brightness(20)
    before = (headset.effect, headset.colours, headset.brightness)
    headset.power_cycle()
    device.restore()
    assert (headset.effect, headset.colours, headset.brightness) == before


def test_a_headset_out_of_reach_makes_restore_fail(rig):
    """So that the daemon tries again."""
    device, headset = rig
    device.set_static(*RED)
    headset.refuse_control = True
    with pytest.raises(DeviceError):
        device.restore()


@pytest.fixture
def service(tmp_path):
    made = DaemonService(backend=build_demo_backend((PID,)),
                         persistence=Persistence(str(tmp_path / 'p.json')),
                         enable_effects=True, chroma_port=0, openrgb_port=0)
    made.start()
    yield made
    made.stop()


def test_the_daemon_serves_it_and_sets_it_up_again_after_sleep(service):
    headset = service.manager.backend.devices[0].headset
    row, = service.rpc_list_devices()
    assert row['serial'] == SERIAL and row['firmware'] == 'v20.10'
    service.rpc_call(SERIAL, 'set_static', [1, 2, 3])
    service.rpc_call(SERIAL, 'set_brightness', [50])
    assert service.rpc_call(SERIAL, 'get_brightness') == 50.0

    headset.power_cycle()
    device, = service.manager.devices
    break_handles(device)
    headset.reports.clear()
    service.resumed([device], 600)
    assert sent(headset) == ['40 02 00 0f 80', '40 01 01 0f 01 01 01 02 03']


def test_a_silent_headset_is_still_listed(service, monkeypatch):
    from openrazer_win.core import kraken_v3 as core
    monkeypatch.setattr(core, 'FIRMWARE_TIMEOUT', 0.05)
    service.manager.backend.devices[0].headset.answers_reads = False
    row, = service.rpc_list_devices()
    assert row['name'] == 'Razer Kraken V3' and row['firmware'] is None


def test_a_game_lights_it_and_gives_it_back(rig, persistence):
    device, headset = rig
    device.set_static(*RED)
    bridge = ChromaBridge(lambda: [device], persistence=persistence)
    session = bridge.open({'title': 'A game'})
    bridge.show(session, 'headset', {'effect': 'CHROMA_STATIC', 'param': {'color': 0xFF0000}})
    bridge.render()
    assert headset.colours == [BLUE]
    bridge.close(session)
    bridge.render()
    assert headset.colours == [RED]
