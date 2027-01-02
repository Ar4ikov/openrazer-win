"""The Barracuda X on its 1532:0550 receiver: the other framing, and the rounds (issue #78).

The long hex strings marked as captured are from other people's receivers, as
named; everything else is what the emulator was told of them.
"""
from __future__ import annotations

import ctypes
import dataclasses
import sys
import threading

import pytest

from openrazer_win.cli import main
from openrazer_win.core.barracuda import (
    BarracudaCheckedDevice,
    BarracudaDevice,
    HeadsetOff,
    ReceiverSilent,
)
from openrazer_win.core.barracuda import build as build_device
from openrazer_win.core.device import DeviceError
from openrazer_win.core.manager import DeviceManager
from openrazer_win.core.persistence import Persistence
from openrazer_win.core.transport import TunnelChannel, select_barracuda_interface
from openrazer_win.daemon.demo import build_demo_backend
from openrazer_win.daemon.server import DEVICE_METHODS, DaemonServer, DaemonService
from openrazer_win.devices.database import get_database
from openrazer_win.hid import win32
from openrazer_win.hid.base import HidDeviceInfo, HidError
from openrazer_win.hid.fake import FakeHidBackend, FakeRazerDevice
from openrazer_win.protocol import barracuda as protocol
from openrazer_win.protocol.barracuda import CHECKED, Family, Link, Register

PID = protocol.PID_WIRELESS_CHECKED
SERIAL = 'BARX0550'

REMOTE = (Family.LINK, bytes((Link.SET_ROUTE, 1)))
LOCAL = (Family.LINK, bytes((Link.SET_ROUTE, 0)))


def ask(register):
    return (Family.CUSTOMER, bytes((register, 0, 0)))


POWER = [REMOTE, ask(Register.LINK), ask(Register.BATTERY), ask(Register.CHARGING)]
SETTINGS = [ask(register) for register in (Register.EQ_PRESET, Register.EQ_BANDS,
                                           Register.DO_NOT_DISTURB, Register.IDLE_MINUTES)]


def build(tmp_path, pid=PID):
    meta = get_database().get(0x1532, pid)
    fake = FakeRazerDevice(pid, meta.name, headset=True)
    channel = TunnelChannel(FakeHidBackend([fake]), fake.headset_info, timeout=0.05)
    channel.BUSY_WAIT = 0
    return build_device(meta, channel, Persistence(str(tmp_path / 'p.json'))), fake


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def headset(tmp_path):
    device, fake = build(tmp_path)
    device._clock = Clock()
    return device, fake


def rounds(fake):
    return sum(1 for request in fake.headset.requests if request == REMOTE)


def frame(family, data, counter=0xC5):
    return bytes((0x50, 0x49, family, counter, 0, 0, 0, 0, len(data), 0)) + bytes(data)


# -- reports ------------------------------------------------------------------

@pytest.mark.parametrize('family, sequence, payload, expected', [
    # The first four as logged from a 054E receiver, which frames the same way:
    # issue #54 of fuyue521/Wireless-Device-Battery-Monitor-CN.
    (Family.LINK, 1, (0xE1, 1), '02 80 07 33 3e 50 41 0e 01 02 e1 01'),
    (Family.CUSTOMER, 2, protocol.get(0x21), '02 80 08 f7 6c 50 41 08 02 03 21 00 00'),
    (Family.CUSTOMER, 3, protocol.get(0x2A), '02 80 08 04 3a 50 41 08 03 03 2a 00 00'),
    (Family.LINK, 4, (0xE1, 0), '02 80 07 35 e7 50 41 0e 04 02 e1 00'),
    # Worked out from the formula, and not seen anywhere.
    (Family.CUSTOMER, 0x63, protocol.put(0x13, (7,)),
     '02 80 09 c8 8a 50 41 08 63 04 93 00 01 07'),
])
def test_a_request_carries_the_checksum_it_was_logged_with(family, sequence, payload, expected):
    sent = protocol.request(family, sequence, payload, CHECKED)
    wanted = bytes.fromhex(expected)
    assert sent == wanted.ljust(64, b'\x00')
    assert CHECKED.used(sent) == wanted


def test_a_request_has_two_bytes_less_to_itself():
    assert (protocol.PLAIN.max_frame, CHECKED.max_frame) == (61, 59)
    assert len(protocol.request(Family.CUSTOMER, 0x60, bytes(54), CHECKED)) == 64
    with pytest.raises(ValueError, match='too long'):
        protocol.request(Family.CUSTOMER, 0x60, bytes(55), CHECKED)


def test_an_acknowledgment_and_a_reply_in_one_report():
    """Captured by nightdevx; the two bytes in front are put back from the format."""
    frames = protocol.Reassembler(CHECKED).feed(bytes.fromhex(
        '02 1b 50 49 01 c0 59 31 29 01 03 00 0e 84 00 50 49 08 fa b8 ce 17 01 04 00 21 01 01 26'))
    assert len(frames) == 2
    assert protocol.ack(frames[0], Family.LINK, 4) == b''
    assert protocol.register_reply(frames[1], Register.BATTERY) == bytes((38,))


def test_the_cable_going_in_is_two_pieces_of_news():
    """Captured by nightdevx."""
    frames = protocol.Reassembler(CHECKED).feed(bytes.fromhex(
        '02 1c 50 49 08 fc 04 2d 67 00 04 00 21 02 01 35'
        ' 50 49 08 fd 04 2d 67 00 04 00 2a 02 01 01'))
    assert [protocol.notification(one) for one in frames] == [(0x21, 53), (0x2A, 1)]


@pytest.mark.parametrize('captured, register, value', [
    ('02 0E 50 49 08 F0 4A 2B 60 00 04 00 20 01 01 01', Register.LINK, 1),
    ('02 0E 50 49 08 F1 5B 2B 60 00 04 00 21 01 01 32', Register.BATTERY, 50),
    ('02 0E 50 49 08 F2 6D 2B 60 00 04 00 2A 01 01 00', Register.CHARGING, 0),
])
def test_replies_as_captured(captured, register, value):
    """From the diagnostics in LiuYaGuang702/Razer-Barracuda-X-Meter."""
    frames = protocol.Reassembler(CHECKED).feed(bytes.fromhex(captured))
    assert protocol.register_reply(frames[0], register) == bytes((value,))


def test_what_is_left_over_behind_the_count_is_not_read():
    """Captured, battery-hub issue #120: the link going, and an older report's end."""
    frames = protocol.Reassembler(CHECKED).feed(bytes.fromhex(
        '02 0e 50 49 08 d5 92 0b 41 02 04 00 20 02 00 20 10 04 90 1c 00'))
    # The count takes in one byte of what looks like the rest.
    assert len(frames) == 1 and frames[0][10:13] == bytes((0x20, 0x02, 0x00))


@pytest.mark.parametrize('bad', ['02', '02 3f' + ' 00' * 62, '02 0e 50 49'])
def test_a_report_that_cannot_be_right_drops_what_was_half_read(bad):
    whole = frame(Family.CUSTOMER, (0x21, 1, 1, 50))
    stream = protocol.Reassembler(CHECKED)
    assert stream.feed(bytes((2, 5)) + whole[:5]) == []
    assert stream.feed(bytes.fromhex(bad)) == []
    assert stream.feed(bytes((2, len(whole))) + whole) == [whole]


def test_another_report_in_between_is_let_by():
    whole = frame(Family.CUSTOMER, (0x21, 1, 1, 50))
    stream = protocol.Reassembler(CHECKED)
    assert stream.feed(bytes((2, 5)) + whole[:5]) == []
    assert stream.feed(bytes((1, 2, 0))) == []
    assert stream.feed(bytes((2, len(whole) - 5)) + whole[5:]) == [whole]


# -- the other receiver stays as it was ---------------------------------------

def test_the_0552_receiver_is_sent_what_it_always_was(tmp_path, monkeypatch):
    """Recorded from the version before this one, report by report."""
    device, fake = build(tmp_path, protocol.PID_WIRELESS)
    assert type(device) is BarracudaDevice and device.channel.listener is None
    written = []
    write = fake.headset.write
    monkeypatch.setattr(fake.headset, 'write',
                        lambda data: written.append(bytes(data)) or write(data))
    device.get_battery_level()
    device.set_equalizer_bands([-5, -3, 0, 1, 2, 3, 4, 5, 0, 0])
    assert written == [bytes.fromhex(line).ljust(64, b'\x00') for line in RECORDED]
    assert 'cached_readings' not in device.capabilities()
    # Nor is it asked whether it took them.
    with pytest.raises(HidError):
        fake.headset.get_input(64, 1)


RECORDED = (
    '01 80 06 50 41 0e 60 01 e3',
    '01 80 06 50 41 0e 61 01 e6',
    '01 80 06 50 41 0e 62 01 e0',
    '01 80 07 50 41 0e 63 02 e1 01',
    '01 80 06 50 41 0e 64 01 e0',
    '01 80 08 50 41 08 65 03 21 00 00',
    '01 80 07 50 41 0e 66 02 e1 00',
    '01 80 06 50 41 0e 67 01 e0',
    '01 80 06 50 41 0e 68 01 e3',
    '01 80 06 50 41 0e 69 01 e6',
    '01 80 06 50 41 0e 6a 01 e0',
    '01 80 07 50 41 0e 6b 02 e1 01',
    '01 80 06 50 41 0e 6c 01 e0',
    '01 80 13 50 41 06 6d 0d 00 25 34 12 5a 5a 01 00 00 00 f0 00 00 00',
    '01 80 12 50 41 08 6e 0d 95 00 0a 00 02 05 06 07 08 09 0a 05 05',
    '01 80 08 50 41 08 6f 03 15 00 00',
    '01 80 09 50 41 08 70 04 93 00 01 ff',
    '01 80 08 50 41 08 71 03 13 00 00',
    '01 80 07 50 41 0e 72 02 e1 00',
    '01 80 06 50 41 0e 73 01 e0',
)


# -- finding it ---------------------------------------------------------------

def collection(number, usage_page, size):
    return HidDeviceInfo(
        path='\\\\?\\hid#vid_1532&pid_0550&mi_03&col{0:02d}#x'.format(number),
        vendor_id=0x1532, product_id=PID, interface=3, collection=number,
        usage_page=usage_page, usage=1, input_length=size,
        output_length=size if size == 64 else 0)


def test_it_is_told_apart_by_name():
    names = {get_database().get(0x1532, pid).name for pid in protocol.PRODUCT_IDS}
    assert names == {'Razer Barracuda X (Wireless)', 'Razer Barracuda X (Wireless, 0550)'}


def test_the_second_collection_is_the_one():
    """As `doctor` printed them in issue #78."""
    chosen = select_barracuda_interface([collection(1, 0x000C, 3), collection(2, 0xFF00, 64)])
    assert chosen.collection == 2
    assert select_barracuda_interface([collection(1, 0x000C, 3)]) is None


def test_the_manager_builds_it(tmp_path):
    fake = FakeRazerDevice(PID, 'Razer Barracuda X 2.4', headset=True)
    with DeviceManager(backend=FakeHidBackend([fake]), bluetooth=False,
                       persistence=Persistence(str(tmp_path / 'p.json'))) as manager:
        device = manager.devices[0]
        assert isinstance(device, BarracudaCheckedDevice)
        assert device.serial == SERIAL
        assert fake.headset.written == []       # nothing is asked when it is found
        assert device.get_battery_level() == 85


# -- a round ------------------------------------------------------------------

def test_everything_is_read_in_one_round(headset):
    device, fake = headset
    assert device.get_battery_level() == 85
    assert fake.headset.requests == POWER + SETTINGS + [LOCAL]
    assert device.is_charging() is False
    assert device.is_headset_connected() is True
    assert device.get_idle_time() == 900
    assert device.get_equalizer_preset() == 'flat'
    assert device.get_equalizer_bands() == [0] * 10
    assert device.get_audio() == {
        'connected': True, 'equalizer': True, 'equalizer_preset': 'flat',
        'equalizer_bands': [0] * 10, 'do_not_disturb': False}
    assert len(fake.headset.requests) == 9
    assert fake.headset.route == protocol.ROUTE_LOCAL


def test_an_hour_of_studio_is_sixty_rounds(headset):
    device, fake = headset
    start = device._clock.now
    for second in range(3600):
        device._clock.now = start + second
        if second % 3 == 0:
            assert device.get_audio()['connected'] is True
            assert device.is_headset_connected() is True
        if second % 30 == 0:
            assert device.get_battery_level() == 85
            assert device.is_charging() is False
    assert rounds(fake) == 60
    assert len(fake.headset.written) == 60 * 9


def test_the_settings_are_left_out_while_nobody_looks_at_them(headset):
    device, fake = headset
    device.get_battery_level()
    for _ in range(2):
        device._clock.now += 60
        fake.headset.requests.clear()
        device.get_battery_level()
        assert fake.headset.requests == POWER + [LOCAL]
    device.get_audio()
    device._clock.now += 60
    fake.headset.requests.clear()
    device.get_battery_level()
    assert fake.headset.requests == POWER + SETTINGS + [LOCAL]


def test_an_hour_with_the_headset_off_is_a_handful_of_rounds(headset):
    device, fake = headset
    fake.headset.switched_on = False
    start = device._clock.now
    opened = []
    for second in range(0, 7200, 3):
        device._clock.now = start + second
        before = rounds(fake)
        assert device.get_audio() == {'connected': False}
        with pytest.raises(HeadsetOff, match='switched off'):
            device.get_battery_level()
        if rounds(fake) != before:
            opened.append(second // 60)
    # Two minutes, four, eight, sixteen, and then thirty.
    assert opened == [0, 2, 6, 14, 30, 60, 90]


def test_a_person_asking_is_not_put_off(headset):
    device, fake = headset
    device.get_battery_level()
    fake.headset.registers[Register.BATTERY] = b'\x20'
    assert device.get_battery_level() == 85
    device.refresh_readings()
    assert device.get_battery_level() == 32
    assert rounds(fake) == 2


def test_trying_again_by_hand_does_not_put_off_the_next_round(headset):
    device, fake = headset
    fake.headset.switched_on = False
    for _ in range(6):
        device.refresh_readings()
    assert device._failures == 1
    fake.headset.registers[Register.BATTERY] = b'\x20'
    fake.headset._switched_on = True        # and the receiver did not say so
    device._clock.now += 120
    assert device.get_battery_level() == 32


# -- setting things -----------------------------------------------------------

def test_what_is_set_goes_out_at_once_and_is_what_is_shown(headset):
    device, fake = headset
    device.get_audio()
    fake.headset.requests.clear()
    device.set_equalizer_preset('game')
    assert fake.headset.requests == [
        REMOTE, ask(Register.LINK), (Family.CUSTOMER, bytes.fromhex('93 00 01 07')),
        ask(Register.EQ_PRESET), LOCAL]
    device.set_do_not_disturb(True)
    device.set_idle_time(1800)
    curve = [-3, 0, 0, 0, 0, 0, 0, 2, 3, 3]
    device.set_equalizer_bands(curve)
    assert rounds(fake) == 4
    audio = device.get_audio()
    assert (audio['equalizer_preset'], audio['equalizer_bands'], audio['do_not_disturb'],
            device.get_idle_time()) == ('custom', curve, True, 1800)
    assert rounds(fake) == 4
    assert fake.headset.registers[Register.IDLE_MINUTES] == bytes((30,))


def test_a_write_it_did_not_keep_is_an_error_and_not_shown(headset):
    device, fake = headset
    fake.headset.forgetful = {Register.EQ_PRESET}
    with pytest.raises(DeviceError, match='did not keep the preset'):
        device.set_equalizer_preset('movie')
    assert device.get_audio()['equalizer_preset'] == 'flat'
    assert fake.headset.requests[-1] == LOCAL


def test_nothing_is_set_on_a_headset_that_is_off(headset):
    device, fake = headset
    fake.headset.switched_on = False
    with pytest.raises(HeadsetOff):
        device.set_do_not_disturb(True)
    assert fake.headset.requests == [REMOTE, ask(Register.LINK), LOCAL]


def test_a_setting_that_goes_in_shows_the_headset_is_back(headset):
    device, fake = headset
    fake.headset.switched_on = False
    assert device.get_audio() == {'connected': False}
    fake.headset._switched_on = True
    assert device.get_audio() == {'connected': False}
    device.set_equalizer_preset('music')
    opened = rounds(fake)
    assert device.get_audio()['equalizer_preset'] == 'music'
    assert device.get_battery_level() == 85
    assert rounds(fake) == opened


# -- what is not known of it, either way ----------------------------------------

def test_off_is_off_whether_or_not_the_receiver_acknowledges(headset):
    device, fake = headset
    fake.headset.switched_on = False
    fake.headset.acks_when_off = False
    with pytest.raises(HeadsetOff):
        device.get_battery_level()
    # The first may have been done, heard or not, so it is undone.
    assert fake.headset.requests == [REMOTE, LOCAL]


def test_a_lost_acknowledgment_still_sends_it_back(headset):
    device, fake = headset
    emulated = fake.headset
    answer = emulated._link
    emulated._link = lambda sequence, payload: answer(sequence, payload) and []
    with pytest.raises(HeadsetOff):
        device.get_battery_level()
    assert emulated.requests == [REMOTE, LOCAL]
    assert emulated.route == protocol.ROUTE_LOCAL


def test_a_refused_route_is_the_headset_off(headset):
    device, fake = headset
    fake.headset.force_status = 2
    assert device.get_audio() == {'connected': False}


def test_no_word_on_the_link_is_not_held_against_it(headset):
    device, fake = headset
    fake.headset.silent = {(Family.CUSTOMER, Register.LINK)}
    assert device.get_battery_level() == 85


def test_no_battery_level_is_an_error_and_the_route_goes_back(headset):
    device, fake = headset
    fake.headset.silent = {(Family.CUSTOMER, Register.BATTERY)}
    with pytest.raises(DeviceError, match='register 0x21') as raised:
        device.get_battery_level()
    assert not isinstance(raised.value, (HeadsetOff, ReceiverSilent))
    assert fake.headset.requests == [REMOTE, ask(Register.LINK), ask(Register.BATTERY), LOCAL]
    assert device.is_headset_connected() is False


def test_a_setting_that_is_not_answered_leaves_the_battery(headset):
    device, fake = headset
    fake.headset.silent = {(Family.CUSTOMER, Register.EQ_BANDS)}
    assert device.get_battery_level() == 85
    assert device.get_equalizer_preset() == 'flat'
    with pytest.raises(DeviceError, match='register 0x15'):
        device.get_audio()
    assert rounds(fake) == 1


def test_the_route_goes_back_whatever_goes_wrong(headset):
    device, fake = headset

    def work():
        raise RuntimeError('anything at all')

    with pytest.raises(RuntimeError):
        device._with_headset(work)
    assert fake.headset.requests[-1] == LOCAL and device._live is False


# -- whether it was taken -----------------------------------------------------

def test_a_busy_receiver_is_written_the_same_again(headset):
    device, fake = headset
    fake.headset.statuses = [CHECKED.BUSY, CHECKED.BUSY]
    assert device.get_battery_level() == 85
    assert len(set(fake.headset.written[:3])) == 1
    assert len(fake.headset.requests) == 9
    assert sum(line.endswith('-- busy') for line in device.get_trace()) == 2


@pytest.mark.parametrize('statuses, writes', [
    ([CHECKED.BUSY] * 5, 5),
    ([0x45], 1),        # anything but yes and busy is no
    ([None], 1),        # and so is not saying
])
def test_a_receiver_that_does_not_take_it_is_at_fault(headset, statuses, writes):
    device, fake = headset
    fake.headset.statuses = list(statuses)
    with pytest.raises(ReceiverSilent, match='unplug it'):
        device.get_battery_level()
    # Written and refused is written: it is told to stop all the same.
    assert len(fake.headset.written) == writes + 1
    assert fake.headset.requests[-1] == LOCAL
    assert device.get_audio() == {'connected': False, 'receiver_silent': True}
    assert len(fake.headset.written) == writes + 1


def test_the_trace_has_all_of_a_request(headset):
    device, _fake = headset
    device.get_battery_level()
    assert device.get_trace()[0].split(' > ')[1].split()[5:] == '50 41 0e 60 02 e1 01'.split()


# -- what comes in ------------------------------------------------------------

def test_answers_in_one_report_or_cut_in_two(headset):
    device, fake = headset
    fake.headset.joined = True
    assert device.get_battery_level() == 85
    fake.headset.joined, fake.headset.split = False, True
    fake.headset.inside_reply = [fake.headset.media_press]
    device.set_equalizer_bands([2] * 10)
    assert device.get_equalizer_bands() == [2] * 10


def test_what_the_headset_says_unasked_is_shown_without_a_round(headset):
    device, fake = headset
    device.get_battery_level()
    fake.headset.change(Register.CHARGING, 1)
    fake.headset.change(Register.BATTERY, 90)
    assert (device.is_charging(), device.get_battery_level()) == (True, 90)
    fake.headset.switched_on = False
    assert device.get_audio() == {'connected': False}
    assert device.is_headset_connected() is False
    fake.headset.switched_on = True
    assert device.get_audio()['connected'] is True
    assert rounds(fake) == 1


def test_a_headset_that_says_it_is_back_is_asked_within_the_minute(headset):
    device, fake = headset
    fake.headset.switched_on = False
    device.get_audio()
    device._clock.now += 120
    assert device.get_audio() == {'connected': False}
    fake.headset.switched_on = True
    device._clock.now += 59
    assert device.get_audio() == {'connected': False}
    device._clock.now += 1
    assert device.get_audio()['connected'] is True
    assert rounds(fake) == 3


def test_an_unplugged_receiver_is_an_error_and_can_be_tried_again(headset):
    device, fake = headset
    fake.input_reports.put(None)
    with pytest.raises(DeviceError):
        device.refresh_readings()
        device.get_battery_level()
    assert device.channel._reader is None
    device.refresh_readings()
    assert device.get_battery_level() == 85


def test_a_handle_that_will_not_open_sends_nothing(tmp_path):
    meta = get_database().get(0x1532, PID)
    fake = FakeRazerDevice(PID, meta.name, headset=True)
    device = build_device(meta, TunnelChannel(FakeHidBackend(), fake.headset_info, timeout=0.05),
                          Persistence(str(tmp_path / 'p.json')))
    with pytest.raises(DeviceError):
        device.get_battery_level()
    assert device.channel.begun == 0


def test_one_at_a_time_from_start_to_finish(headset):
    device, fake = headset
    failures = []

    def use(preset):
        try:
            for _ in range(5):
                device.set_equalizer_preset(preset)
                assert device.get_battery_level() == 85
        except Exception as error:  # noqa: BLE001 - collected for the assertion
            failures.append(error)

    threads = [threading.Thread(target=use, args=(name,)) for name in ('game', 'music')]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert failures == []
    routes = [request for request in fake.headset.requests if request in (REMOTE, LOCAL)]
    assert routes == [REMOTE, LOCAL] * (len(routes) // 2)


# -- Windows ------------------------------------------------------------------

@pytest.mark.skipif(sys.platform != 'win32', reason='reads the Win32 last error')
def test_asking_goes_through_getinputreport_and_says_when_it_fails(monkeypatch):
    calls = []

    class Hid:
        answer = 1

        def HidD_GetInputReport(self, handle, buffer, length):
            calls.append((handle, bytes(buffer.raw), length))
            ctypes.memmove(buffer, b'\x02\x4f', 2)
            return Hid.answer

    monkeypatch.setattr(win32, '_hid', Hid())
    handle = win32.Win32HidHandle(collection(2, 0xFF00, 64), 1234)
    assert handle.get_input_report(64, 2) == b'\x02\x4f'.ljust(64, b'\x00')
    assert calls == [(1234, b'\x02'.ljust(64, b'\x00'), 64)]
    Hid.answer = 0
    with pytest.raises(HidError, match='HidD_GetInputReport failed'):
        handle.get_input_report(64, 2)
    handle._handle = None           # nothing of ours to close


def test_only_this_receiver_has_an_input_report_to_ask_for():
    keyboard = FakeRazerDevice(0x0203)
    with pytest.raises(HidError):
        FakeHidBackend([keyboard]).open(keyboard.info).get_input_report(64, 2)


def test_the_padding_windows_declares_is_kept_out_of_the_checksum(tmp_path):
    device, fake = build(tmp_path)
    sent = []
    channel = device.channel
    channel.info = dataclasses.replace(channel.info, output_length=65)
    write = fake.headset.write
    fake.headset.write = lambda data: sent.append(len(data)) or write(data[:64])
    assert device.get_battery_level() == 85
    assert set(sent) == {65}


# -- through the daemon -------------------------------------------------------

@pytest.fixture
def daemon(tmp_path, monkeypatch):
    service = DaemonService(backend=build_demo_backend((PID,)), enable_effects=True,
                            persistence=Persistence(str(tmp_path / 'p.json')), chroma_port=0)
    service.manager.bluetooth = False
    service.start()
    server = DaemonServer(service, port=0)
    path = str(tmp_path / 'daemon.json')
    server.endpoint.write(path)
    monkeypatch.setattr('openrazer_win.daemon.protocol.endpoint_path', lambda: path)
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={'poll_interval': 0.05}, daemon=True)
    thread.start()
    try:
        yield service
    finally:
        server.shutdown()
        server.server_close()
        service.stop()
        thread.join(timeout=2)


def test_the_command_line_asks_the_headset_and_not_the_cache(daemon, capsys):
    assert 'refresh_readings' in DEVICE_METHODS
    emulated = daemon.manager.backend.devices[0].headset
    assert daemon.rpc_call(SERIAL, 'get_battery_level') == 85
    emulated.registers[Register.BATTERY] = b'\x0c'
    assert daemon.rpc_call(SERIAL, 'get_battery_level') == 85
    assert main(['battery']) == 0
    assert '12%' in capsys.readouterr().out
    emulated.registers[Register.BATTERY] = b'\x0b'
    assert main(['headset']) == 0
    assert '11%' in capsys.readouterr().out
    assert main(['headset', 'eq', '--', '-3,0,0,0,0,0,0,2,3,3']) == 0
    assert main(['headset', 'dnd', 'on']) == 0
    assert main(['headset', 'sleep', '30']) == 0
    assert emulated.registers[Register.DO_NOT_DISTURB] == b'\x01'
    assert main(['headset', 'trace']) == 0
    assert 'taken' in capsys.readouterr().out
    emulated.switched_on = False
    assert main(['headset']) == 0
    assert 'switched off' in capsys.readouterr().out
