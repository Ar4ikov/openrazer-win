"""The BlackShark V3 family: its reports, and the device built on them (issues #39, #68, #72)."""
from __future__ import annotations

import pytest

from openrazer_win.cli import _set_headset, _show_headset
from openrazer_win.core import blackshark_v3 as core
from openrazer_win.core.blackshark_v3 import BlackSharkV3Device
from openrazer_win.core.device import DeviceError
from openrazer_win.core.manager import DeviceManager
from openrazer_win.core.persistence import Persistence
from openrazer_win.core.transport import select_blackshark_interface
from openrazer_win.daemon.server import DaemonService
from openrazer_win.devices.database import get_database
from openrazer_win.devices.recipes import NotSupported
from openrazer_win.hid.base import HidDeviceInfo
from openrazer_win.hid.fake import FakeHidBackend, FakeRazerDevice
from openrazer_win.protocol import blackshark_v3 as protocol
from openrazer_win.protocol.blackshark_v3 import Command

from .conftest import make_device

PRO = protocol.PID_PRO_WIRELESS
PRO_WIRED = protocol.PID_PRO_WIRED
V3 = protocol.PID_V3_WIRELESS
XBOX_PRO = protocol.PID_PRO_XBOX_WIRELESS
XBOX = protocol.PID_V3_XBOX_WIRELESS
HEADSET, RECEIVER = protocol.DOMAIN_HEADSET, protocol.DOMAIN_LOCAL


def frame(text: str, checksum: int) -> bytes:
    """A whole report from its start and its checksum, as the sources list them."""
    report = bytearray(bytes.fromhex(text).ljust(64, b'\x00'))
    report[62] = checksum
    return bytes(report)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(core, '_now', clock)
    return clock


@pytest.fixture
def build(persistence, clock):
    def build(pid):
        device, fake = make_device(pid, persistence)
        return device, fake.headset
    return build


def writes(headset) -> list:
    return [(command, data.hex(' ')) for _target, command, data in headset.requests
            if command & protocol.WRITE]


def asked(headset, command) -> int:
    return sum(1 for _target, sent, _data in headset.requests if sent == command)


# -- reports ------------------------------------------------------------------

@pytest.mark.parametrize('request_, expected, checksum', [
    # HeadsetControl #661, compared there with what Synapse sends.
    ((HEADSET, 0x21), '02 00 60 00 00 00 04 00 00 80 21 00 00', 0xC7),
    ((HEADSET, 0x2A), '02 00 60 00 00 00 04 00 00 80 2a 00 00', 0xCC),
    ((HEADSET, 0x98, (1,)), '02 00 60 00 00 00 05 00 00 80 98 00 01 01', 0x7F),
    ((HEADSET, 0x99, (10,)), '02 00 60 00 00 00 05 00 00 80 99 00 01 0a', 0x75),
    ((HEADSET, 0xAC, (60,)), '02 00 60 00 00 00 05 00 00 80 ac 00 01 3c', 0x76),
    ((HEADSET, 0x60, (4,)), '02 00 60 00 00 00 05 00 00 80 60 00 01 04', 0x82),
    ((HEADSET, 0xE1, (1,)), '02 00 60 00 00 00 05 00 00 80 e1 00 01 01', 0x06),
    ((HEADSET, 0xE0, (4, 4, 1, 1, 10, 0)),
     '02 00 60 00 00 00 0a 00 00 80 e0 00 06 04 04 01 01 0a 00', 0x04),
    ((HEADSET, 0xE1, (2,)), '02 00 60 00 00 00 05 00 00 80 e1 00 01 02', 0x05),
])
def test_requests_are_the_ones_synapse_sends(request_, expected, checksum):
    assert protocol.request(*request_) == frame(expected, checksum)


#: Every request in the capture of issue #39: command, data, and the reply's data.
CAPTURED = [
    (0x55, '', '00'),
    (0xE1, '01', '00'),
    (0x95, '01 02 02 05 05 01 81 02 03 03 03', '00'),
    (0xE0, '01 01 01 01 01 00', '00'),
    (0xE1, '02', '00'),
    (0xEB, '01 00 00 01 01 00 00 00 00 00 00', '00'),
    (0xAC, '1e', '00'),
]


def reply(command, data, target=HEADSET, kind=1, status=2) -> bytes:
    data = bytes.fromhex(data)
    report = bytearray(64)
    report[:13] = bytes((2, status, 0x60, 0, 0, 0, 4 + len(data), 0, 0, target, command, kind,
                         len(data)))
    report[13:13 + len(data)] = data
    for byte in report[:62]:
        report[62] ^= byte
    return bytes(report)


@pytest.mark.parametrize('command, data, answer', CAPTURED)
def test_the_capture_of_issue_39_is_understood(command, data, answer):
    data = bytes.fromhex(data)
    sent = protocol.request(HEADSET, command, data)
    assert sent[:13 + len(data)] == bytes(
        (2, 0, 0x60, 0, 0, 0, 4 + len(data), 0, 0, 0x80, command, 0, len(data))) + data
    came = reply(command, answer)
    assert protocol.answers(came, HEADSET, command, data)
    assert protocol.result(came, command) == bytes.fromhex(answer)


def test_the_capture_s_game_curve_reads_in_decibels():
    curve = bytes.fromhex('02 02 05 05 01 81 02 03 03 03')
    assert protocol.decode_bands(curve) == [2, 2, 5, 5, 1, -1, 2, 3, 3, 3]
    assert protocol.encode_bands([2, 2, 5, 5, 1, -1, 2, 3, 3, 3]) == curve


def test_replies_and_reports_from_the_headset_are_told_apart():
    acknowledged = frame('02 02 60 00 00 00 05 00 00 80 98 01 01 00', 0x7D)
    assert protocol.answers(acknowledged, HEADSET, 0x98, (1,))
    assert not protocol.answers(acknowledged, HEADSET, 0x99, (1,))
    assert not protocol.answers(acknowledged, RECEIVER, 0x98, (1,))
    assert protocol.push(acknowledged) is None
    level = frame('02 02 60 00 00 00 05 00 00 80 99 01 01 00', 0x7C)
    assert protocol.answers(level, HEADSET, 0x99, (10,))
    battery = frame('02 02 60 00 00 00 05 00 00 00 21 02 01 4e', 0x09)
    assert protocol.push(battery) == (0x21, b'\x4e')
    # Nor if the headset signed it as it does its replies.
    for target in (HEADSET, RECEIVER):
        assert not protocol.answers(reply(0x21, '4e', target=target, kind=2), target, 0x21)
    # The mute button, as the capture has it.
    assert protocol.push(reply(0x55, '01', target=0, kind=2)) == (0x55, b'\x01')


def test_a_reply_about_another_slot_is_not_the_answer():
    other = reply(0x60, '03 03 01 01 0a 00')
    assert not protocol.answers(other, HEADSET, 0x60, (4,))
    assert protocol.answers(other, HEADSET, 0x60, (3,))
    # With the headset off there is no slot in it to go by.
    assert protocol.answers(reply(0x60, 'ff'), HEADSET, 0x60, (4,))


def test_one_odd_byte_is_not_a_headset_that_is_off():
    for off in ('ff', 'ff ff ff ff ff ff', '05 ff ff ff ff ff'):
        assert protocol.is_off(bytes.fromhex(off))
    for there in ('', '4f', '05 05 01 01 ff 00', '01 04 04 00 ff ff'):
        assert not protocol.is_off(bytes.fromhex(there))


def test_a_damaged_report_is_nothing():
    report = bytearray(reply(0x21, '4f'))
    report[13] ^= 1
    assert not protocol.answers(bytes(report), HEADSET, 0x21)
    assert protocol.push(bytes(report[:20])) is None


# -- finding one ---------------------------------------------------------------

def test_the_collection_with_whole_reports_is_the_one_to_use():
    def collection(page, size):
        return HidDeviceInfo(path='x{0:x}'.format(page), vendor_id=0x1532, product_id=PRO,
                             interface=5, usage_page=page, usage=1, input_length=size,
                             output_length=size)
    right = collection(0xFF14, 64)
    assert select_blackshark_interface([collection(0xFF13, 62), right]) is right


@pytest.mark.parametrize('pid', sorted(protocol.PRODUCT_IDS))
def test_every_model_is_found_and_goes_by_a_fixed_name(pid, tmp_path, clock):
    meta = get_database().get(0x1532, pid)
    fake = FakeRazerDevice(pid, meta.name, headset=True)
    fake.headset.switched_on = False
    manager = DeviceManager(backend=FakeHidBackend([fake]), bluetooth=False,
                            persistence=Persistence(str(tmp_path / 'p.json')))
    device = manager.scan()[0]
    assert isinstance(device, BlackSharkV3Device)
    assert device.serial == 'RZ1532{0:04X}'.format(pid)
    assert device.capabilities()['transport']['interface'] == 5
    assert writes(fake.headset) == []           # nothing is set by being found
    manager.close()


def test_models_whose_target_is_not_known_are_left_alone():
    for pid in (0x0579, 0x0A51, 0x101B, 0x101C, 0x101E, 0x101F):
        assert pid not in protocol.PRODUCT_IDS
        assert get_database().get(0x1532, pid) is None


def test_what_each_model_offers(build):
    pro = build(PRO)[0].capabilities()
    assert pro['idle_time_choices'] == [0, 900, 1800, 2700, 3600]
    assert pro['audio']['equalizer_presets'] == ['default', 'game', 'movie', 'music',
                                                 'esports', 'custom']
    assert pro['audio']['dongle_led_modes'] == ['link', 'battery', 'warning']
    assert pro['audio']['equalizer_range'] == [-6, 6]
    assert pro['audio']['sidetone_max'] == 15
    assert build(XBOX_PRO)[0].capabilities()['audio'] == pro['audio']
    assert build(PRO_WIRED)[0].capabilities()['audio']['dongle_led_modes'] == []
    plain = build(V3)[0].capabilities()
    assert plain['idle_time_choices'] == [900, 1800, 2700, 3600]
    assert 'custom' not in plain['audio']['equalizer_presets']
    assert plain['audio']['equalizer_frequencies'] == []
    assert plain['audio']['dongle_led_modes'] == []
    unproven = build(XBOX)[0].capabilities()
    assert unproven['battery'] and not unproven['idle_time']
    assert unproven['audio']['equalizer_presets'] == []
    assert unproven['audio']['sidetone_max'] == 0


# -- reading it ----------------------------------------------------------------

def test_the_sound_page_of_a_v3_pro(build):
    device, headset = build(PRO)
    headset.curves[5] = protocol.encode_bands([1, 2, 3, 4, 5, 6, -6, -5, 0, 0])
    assert device.get_audio() == {
        'connected': True, 'microphone_muted': False, 'sidetone': True, 'sidetone_level': 5,
        # The custom preset's own curve, though another is playing: Studio has
        # it on the sliders as soon as that preset is chosen.
        'equalizer': True, 'equalizer_preset': 'default',
        'equalizer_bands': [1, 2, 3, 4, 5, 6, -6, -5, 0, 0], 'dongle_led': 'link',
    }
    assert writes(headset) == []
    assert device.firmware_version == 'v1.3.3.0'


def test_the_sound_page_of_a_plain_v3_has_no_bands(build):
    device, _ = build(V3)
    assert device.get_audio() == {
        'connected': True, 'microphone_muted': False, 'sidetone': True, 'sidetone_level': 5,
        'equalizer': True, 'equalizer_preset': 'default'}


def test_on_the_cable_everything_is_asked_of_the_headset(build):
    device, headset = build(PRO_WIRED)
    assert device.get_audio()['connected']
    assert device.get_battery_level() == 79 and device.is_charging() is True
    assert device.firmware_version == 'v1.4.4.0'
    assert {target for target, _command, _data in headset.requests} == {HEADSET}


def test_a_slot_with_no_name_here_is_not_called_off(build):
    device, headset = build(PRO)
    headset.slots[0][2], headset.slots[7][2] = 0, 1
    assert device.get_audio()['equalizer_preset'] == 'other'


def test_something_said_before_the_answer_is_not_taken_for_it(build):
    device, headset = build(PRO)
    assert device.is_headset_connected()
    headset.interjections = [(Command.BATTERY, b'\x0c'), (Command.MIC_MUTED, b'\x01')]
    assert device.get_battery_level() == 79


def test_old_answers_still_waiting_are_not_taken_for_new_ones(build, clock):
    device, headset = build(PRO)
    device.is_headset_connected()
    headset._emit(headset.report(HEADSET, Command.BATTERY, 1, b'\x0b'))
    assert device.get_battery_level() == 79


def test_what_the_headset_reports_is_used(build, clock):
    device, headset = build(V3)
    assert device.get_battery_level() == 79
    assert device.get_audio()['microphone_muted'] is False
    headset.press_mute(True)
    headset.push(Command.BATTERY, b'\x4e')
    headset.slots[0][2], headset.slots[2][2] = 0, 1
    headset.push(Command.EQ_SLOT, b'\x02\x02\x01\x01\x0a\x00')
    clock.now += core.QUIET_PACE.live
    audio = device.get_audio()
    assert audio['microphone_muted'] is True and audio['equalizer_preset'] == 'movie'
    assert device.get_battery_level() == 78
    assert asked(headset, Command.BATTERY) == 1


# -- not asking too often ------------------------------------------------------

@pytest.mark.parametrize('pid, kept', [(V3, 300), (XBOX, 300), (PRO, 60), (XBOX_PRO, 60)])
def test_the_battery_is_asked_for_seldom(build, clock, pid, kept):
    device, headset = build(pid)
    for _ in range(kept - 1):
        device.get_battery_level()
        device.is_charging()
        device.get_audio()
        clock.now += 1
    assert asked(headset, Command.BATTERY) == asked(headset, Command.CHARGING) == 1
    clock.now += 1
    device.get_battery_level()
    assert asked(headset, Command.BATTERY) == 2


def test_a_battery_that_cannot_be_read_is_not_asked_for_again_at_once(build, clock):
    device, headset = build(V3)
    for broken in (protocol.Status.UNSUPPORTED, protocol.Status.BUSY):
        headset.refused[Command.BATTERY] = broken
        before = asked(headset, Command.BATTERY)
        for _ in range(50):
            with pytest.raises((DeviceError, NotSupported)):
                device.get_battery_level()
            clock.now += 1
        assert asked(headset, Command.BATTERY) == before + 1
        clock.now += core.QUIET_PACE.retry
    del headset.refused[Command.BATTERY]
    assert device.get_battery_level() == 79


def test_the_battery_is_never_how_the_headset_is_looked_for(build, clock):
    for link_register in (True, False):
        device, headset = build(PRO)
        headset.link_register = link_register
        assert device.is_headset_connected()
        headset.switched_on = False
        clock.now += core.PRO_PACE.live
        assert not device.is_headset_connected()
        assert device.get_audio() == {'connected': False}
        assert asked(headset, Command.BATTERY) == 0


def test_a_silent_firmware_question_is_not_repeated_at_every_listing(build, clock):
    device, headset = build(PRO)
    headset.silent = True
    for _ in range(10):
        with pytest.raises(DeviceError):
            _ = device.firmware_version
    assert asked(headset, Command.FIRMWARE) == 1


def test_settings_are_remembered_and_the_mute_button_is_not(build, clock):
    device, headset = build(PRO)
    device.get_audio()
    clock.now += 3
    device.get_audio()
    assert asked(headset, Command.SIDETONE_LEVEL) == 1
    assert asked(headset, Command.MIC_MUTED) == 2


def test_the_charging_state_waits_for_a_receiver_just_plugged_in(build, clock, monkeypatch):
    monkeypatch.setattr(core, 'ARRIVAL_SECONDS', 3.0)
    slept = []
    monkeypatch.setattr(core.time, 'sleep', slept.append)
    device, _ = build(PRO)
    clock.now += 1
    device.is_charging()
    assert slept == [2.0]


# -- off, and on again ---------------------------------------------------------

@pytest.mark.parametrize('pid', sorted(protocol.PRODUCT_IDS))
def test_a_headset_that_is_off_says_so(build, clock, pid):
    device, headset = build(pid)
    assert device.get_battery_level() == 79
    headset.switched_on = False
    clock.now += 20
    assert device.get_audio() == {'connected': False}
    # Not the level it had.
    with pytest.raises(DeviceError, match='switched off'):
        device.get_battery_level()
    with pytest.raises(DeviceError, match='switched off'):
        device.is_charging()


def test_a_headset_switched_back_on_is_asked_afresh(build, clock):
    device, headset = build(V3)
    device.get_audio()
    assert device.get_battery_level() == 79
    headset.switched_on = False
    clock.now += 10
    assert not device.is_headset_connected()
    headset.switched_on = True
    headset.registers[Command.BATTERY] = b'\x20'
    headset.registers[Command.SIDETONE_LEVEL] = b'\x02'
    clock.now += 10
    assert device.get_battery_level() == 32
    assert device.get_audio()['sidetone_level'] == 2


def test_a_report_of_coming_on_is_enough(build, clock):
    device, headset = build(V3)
    assert device.get_battery_level() == 79
    headset.registers[Command.BATTERY] = b'\x20'
    headset.push(Command.LINK, b'\x01')         # off and on between two looks
    clock.now += 10
    assert device.get_battery_level() == 32


def test_a_link_register_that_says_no_is_checked_with_the_headset(build):
    """One source has that register; believed when it is wrong it would hide
    a headset that works."""
    device, headset = build(PRO)
    run = headset._run
    headset._run = lambda target, command, body: (
        (2, b'\x00\x00') if (target, command) == (RECEIVER, Command.LINK)
        else run(target, command, body))
    assert device.get_audio()['connected']


def test_a_receiver_that_says_nothing_is_a_fault_and_not_a_headset_off(build):
    device, headset = build(PRO)
    headset.silent = True
    assert not device.is_headset_connected()
    with pytest.raises(DeviceError, match='did not answer'):
        device.get_audio()
    with pytest.raises(DeviceError, match='did not answer'):
        device.set_sidetone_level(3)


@pytest.mark.parametrize('register, missing', [
    (Command.EQ_BANDS, {'equalizer_bands'}), (Command.DONGLE_LED, {'dongle_led'}),
    (Command.EQ_SLOT, {'equalizer', 'equalizer_preset'}),
    (Command.SIDETONE_LEVEL, {'sidetone', 'sidetone_level'})])
def test_silence_about_one_setting_leaves_the_others(build, register, missing):
    device, headset = build(XBOX_PRO)
    everything = set(device.get_audio())
    device, headset = build(XBOX_PRO)
    headset.mute_about = {register}
    assert set(device.get_audio()) == everything - missing


def test_silence_about_every_setting_is_a_fault(build):
    device, headset = build(PRO)
    headset.mute_about = {Command.MIC_MUTED, Command.SIDETONE_LEVEL, Command.EQ_SLOT,
                          Command.EQ_BANDS, Command.DONGLE_LED}
    with pytest.raises(DeviceError, match='did not answer'):
        device.get_audio()


def test_nothing_is_sent_to_a_headset_that_is_off(build):
    device, headset = build(PRO)
    assert device.get_audio()['connected']
    headset.switched_on = False                 # and the last look is still fresh
    for change in (lambda: device.set_sidetone_level(3), lambda: device.set_idle_time(900),
                   lambda: device.set_equalizer_preset('game'),
                   lambda: device.set_equalizer_bands([0] * 10),
                   lambda: device.set_dongle_led('battery')):
        with pytest.raises(DeviceError, match='switched off'):
            change()
    assert writes(headset) == [] and headset.lost == []


def test_a_setting_waits_for_a_headset_that_just_came_on(build, clock, monkeypatch):
    monkeypatch.setattr(core, 'LINK_UP_SECONDS', 6.0)
    slept = []
    monkeypatch.setattr(core.time, 'sleep', slept.append)
    device, headset = build(XBOX_PRO)
    headset.switched_on = False
    assert not device.is_headset_connected()
    headset.switched_on = True
    clock.now += 2
    assert device.is_headset_connected()
    clock.now += 1
    device.set_sidetone_level(3)
    assert slept == [5.0]


def test_a_setting_that_is_not_kept_is_not_called_done(build):
    device, headset = build(XBOX_PRO)
    headset.forgetful = True
    for change in (lambda: device.set_sidetone_level(3), lambda: device.set_idle_time(900),
                   lambda: device.set_equalizer_preset('game'),
                   lambda: device.set_equalizer_bands([1] * 10)):
        with pytest.raises(DeviceError, match='did not keep'):
            change()
    headset.forgetful = False
    assert device.get_audio()['sidetone_level'] == 5


# -- changing it ---------------------------------------------------------------

def test_sidetone_is_armed_before_its_level(build):
    device, headset = build(PRO)
    device.set_sidetone_level(10)
    assert writes(headset) == [(0x98, '01'), (0x99, '0a')]
    assert device.get_audio()['sidetone_level'] == 10


def test_sidetone_off_is_level_nought_and_on_is_the_level_it_had(build):
    device, headset = build(PRO)
    device.set_sidetone(False)
    assert writes(headset) == [(0x98, '01'), (0x99, '00')]
    assert device.get_audio()['sidetone'] is False
    device.set_sidetone(True)
    assert headset.registers[Command.SIDETONE_LEVEL] == b'\x05'
    with pytest.raises(DeviceError):
        device.set_sidetone_level(16)


def test_sidetone_never_heard_comes_on_at_the_middle(build):
    device, headset = build(PRO)
    headset.registers[Command.SIDETONE_LEVEL] = b'\x00'
    device.set_sidetone(True)
    assert headset.registers[Command.SIDETONE_LEVEL] == bytes((protocol.SIDETONE_DEFAULT,))


def test_sidetone_nought_on_the_command_line_stays_off(build):
    device, headset = build(PRO)
    assert device.get_audio()['sidetone_level'] == 5
    _set_headset(device, 'sidetone', '0')
    assert headset.registers[Command.SIDETONE_LEVEL] == b'\x00'
    _set_headset(device, 'sidetone', '7')
    assert headset.registers[Command.SIDETONE_LEVEL] == b'\x07'


def test_the_sleep_timer_takes_synapse_s_times(build):
    device, headset = build(PRO)
    assert device.get_idle_time() == 1800
    device.set_idle_time(40 * 60)
    assert writes(headset) == [(0xAC, '2d')]
    assert device.get_idle_time() == 2700
    device.set_idle_time(5 * 60)                # nearer to never than to fifteen
    assert device.get_idle_time() == 900
    device.set_idle_time(0)
    assert device.get_idle_time() == 0


def test_the_plain_v3_has_no_never(build):
    device, headset = build(V3)
    with pytest.raises(DeviceError, match='15, 30, 45, 60'):
        device.set_idle_time(0)
    device.set_idle_time(60)
    assert writes(headset) == [(0xAC, '0f')]


def test_a_preset_is_chosen_by_its_slot_alone(build):
    device, headset = build(PRO)
    edited = protocol.encode_bands([6] * 10)
    headset.curves[4] = edited
    device.set_equalizer_preset('esports')
    assert writes(headset) == [(0xE1, '01'), (0xE0, '04 04 01 01 0a 00'), (0xE1, '02')]
    assert headset.curves[4] == edited
    assert device.get_audio()['equalizer_preset'] == 'esports'
    assert headset.requests.index((HEADSET, 0x60, b'\x04')) < headset.requests.index(
        (HEADSET, 0xE1, b'\x01'))


def test_choosing_custom_leaves_the_curve_kept_there(build):
    device, headset = build(PRO)
    headset.curves[5] = protocol.encode_bands([3] * 10)
    device.set_equalizer_preset('custom')
    assert asked(headset, 0x95) == 0
    audio = device.get_audio()
    assert (audio['equalizer_preset'], audio['equalizer_bands']) == ('custom', [3] * 10)


def test_a_curve_of_your_own_goes_in_the_first_user_slot(build):
    device, headset = build(PRO)
    factory = {slot: headset.curves[slot] for slot in range(5)}
    gains = [-6, -1, 0, 1, 2, 3, 4, 5, 6, 0]
    device.set_equalizer_bands(gains)
    assert writes(headset) == [
        (0xE1, '01'), (0x95, '05 86 81 00 01 02 03 04 05 06 00'), (0xE0, '05 05 00 01 0a 00'),
        (0xE1, '02'), (0xEB, '05 00 00 01 01 00 00 00 00 00 00')]
    audio = device.get_audio()
    assert (audio['equalizer_preset'], audio['equalizer_bands']) == ('custom', gains)
    assert {slot: headset.curves[slot] for slot in range(5)} == factory
    for wrong in ([0] * 9, [7] + [0] * 9):
        with pytest.raises(DeviceError):
            device.set_equalizer_bands(wrong)


def test_an_edit_that_fails_half_way_is_ended(build):
    device, headset = build(PRO)
    write = headset._write
    headset._write = lambda register, body: (
        register != Command.EQ_SLOT and write(register, body))
    with pytest.raises(DeviceError, match='refused'):
        device.set_equalizer_preset('game')
    assert writes(headset)[-1] == (0xE1, '02')
    assert headset.editing is False


def test_the_plain_v3_takes_presets_and_no_curve(build):
    device, headset = build(V3)
    device.set_equalizer_preset('music')
    assert device.get_audio()['equalizer_preset'] == 'music'
    headset.requests.clear()
    with pytest.raises(NotSupported):
        device.set_equalizer_bands([0] * 10)
    with pytest.raises(DeviceError):
        device.set_equalizer_preset('custom')
    with pytest.raises(NotSupported):
        device.set_dongle_led('battery')
    assert writes(headset) == []


def test_the_receiver_s_light_is_asked_of_the_headset(build):
    device, headset = build(PRO)
    device.set_dongle_led('warning')
    assert headset.requests[-1] == (HEADSET, 0xE6, b'\x02')
    assert device.get_audio()['dongle_led'] == 'warning'
    with pytest.raises(DeviceError):
        device.set_dongle_led('off')
    with pytest.raises(NotSupported):
        build(PRO_WIRED)[0].set_dongle_led('link')


@pytest.mark.parametrize('pid', sorted(protocol.PRODUCT_IDS))
def test_stereo_and_spatial_sound_are_never_touched(build, pid):
    """Register 0x1E switched the V2's equalizer and is something else here."""
    device, headset = build(pid)
    for change in (lambda: device.set_equalizer(True), lambda: device.set_equalizer(False),
                   lambda: device.set_equalizer_preset('game'),
                   lambda: device.set_equalizer_bands([1] * 10),
                   lambda: device.set_sidetone(True), lambda: device.set_idle_time(900),
                   lambda: device.set_dongle_led('link'),
                   lambda: device.set_do_not_disturb(True), device.restore, device.get_audio):
        try:
            change()
        except NotSupported:
            pass
    assert not {command for _target, command, _data in headset.requests} & {0x1E, 0x9E, 0xA7}


# -- the one nobody has confirmed ----------------------------------------------

def test_the_v3_for_xbox_is_only_read(build):
    device, headset = build(XBOX)
    assert device.get_battery_level() == 79 and device.is_charging() is False
    assert device.get_audio() == {'connected': True, 'microphone_muted': False}
    for change in (lambda: device.set_sidetone(True), lambda: device.set_sidetone_level(3),
                   lambda: device.set_idle_time(900), lambda: device.set_equalizer(True),
                   lambda: device.set_equalizer_preset('game'),
                   lambda: device.set_equalizer_bands([0] * 10),
                   lambda: device.set_dongle_led('link'),
                   lambda: device._write(Command.SIDETONE, (1,))):
        with pytest.raises(NotSupported, match='issue #68'):
            change()
    assert writes(headset) == []


def test_the_v3_for_xbox_shows_its_battery_without_a_mute_button(build):
    device, headset = build(XBOX)
    headset.refused[Command.MIC_MUTED] = protocol.Status.UNSUPPORTED
    assert device.get_audio() == {'connected': True}
    assert device.get_battery_level() == 79


# -- above it ------------------------------------------------------------------

class Shown:
    """What the command line sees of a device."""

    def __init__(self, device):
        self._device = device
        self.name = device.name
        self.capabilities = device.capabilities()
        self.audio = device.get_audio()
        self.battery_level = device.get_battery_level()
        self.is_charging = device.is_charging()

    @property
    def idle_time(self):
        return self._device.get_idle_time()


@pytest.mark.parametrize('pid', sorted(protocol.PRODUCT_IDS))
def test_the_command_line_shows_every_model(build, capsys, pid):
    _show_headset(Shown(build(pid)[0]))
    shown = capsys.readouterr().out
    assert 'battery     79%' in shown
    assert ('equalizer' in shown) == (pid != XBOX)
    assert ('custom EQ' in shown) == (pid in protocol.PRO_PRODUCT_IDS)
    assert ('turns off' in shown) == (pid != XBOX)


def test_through_the_daemon(tmp_path):
    fake = FakeRazerDevice(PRO, 'Razer BlackShark V3 Pro 2.4', headset=True)
    service = DaemonService(backend=FakeHidBackend([fake]), enable_effects=False,
                            persistence=Persistence(str(tmp_path / 'p.json')))
    service.manager.scan()
    serial = 'RZ15320577'
    service.rpc_call(serial, 'set_equalizer_preset', ['movie'])
    assert service.rpc_call(serial, 'get_audio')['equalizer_preset'] == 'movie'
    trace = service.rpc_call(serial, 'get_trace')
    assert any('> 02 00 60 00 00 00 05 00 00 80 e1 00 01 01' in line for line in trace)
    service.manager.close()
