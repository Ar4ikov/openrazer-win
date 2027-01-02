"""DPI changes a mouse reports by itself, for Studio's on-screen hints (issue #60)."""
from __future__ import annotations

import json
import socket
import struct
import sys
import threading
import time

import pytest

from openrazer_win.client.rpc import RpcClient
from openrazer_win.core.persistence import Persistence
from openrazer_win.daemon.protocol import INVALID_PARAMS, RpcError
from openrazer_win.daemon.server import DaemonServer, DaemonService
from openrazer_win.hid.fake import FakeHidBackend, FakeRazerDevice
from openrazer_win.keys.osd import HOST_ECHO, MAX_WAIT, RING, OsdWatch, parse_dpi

BASILISK_V3 = 0x0099
BLACKWIDOW_CHROMA = 0x0203


def wait_for(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def mouse():
    # The event collection is the one a keyboard's macro keys use: (0x0001, 0x0000).
    return FakeRazerDevice(BASILISK_V3, 'Razer Basilisk V3', interface=1, keys=True)


@pytest.fixture
def rig(tmp_path):
    fake = mouse()
    keyboard = FakeRazerDevice(BLACKWIDOW_CHROMA, 'Razer BlackWidow Chroma', interface=2,
                               keys=True)
    service = DaemonService(backend=FakeHidBackend([fake, keyboard]),
                            persistence=Persistence(str(tmp_path / 'p.json')),
                            enable_effects=False)
    service.start()
    # Setting the mouse up gave it its DPI back: what came after that is its echo.
    time.sleep(HOST_ECHO + 0.05)
    yield service, fake, keyboard
    service.stop()


def events_after(service, since, count):
    got = {}

    def enough():
        got.update(service.rpc_osd_events(since))
        return len(got['events']) >= count

    assert wait_for(enough), got
    return got


def test_a_dpi_report_is_read_from_its_bytes():
    assert parse_dpi(bytes.fromhex('0502064006400000')) == (1600, 1600)
    assert parse_dpi(bytes.fromhex('050209c401900000')) == (2500, 400)
    assert parse_dpi(bytes.fromhex('0501000000000000')) is None     # not a DPI change
    assert parse_dpi(bytes.fromhex('0420000000000000')) is None     # driver-mode key report
    assert parse_dpi(bytes.fromhex('0502')) is None
    assert parse_dpi(bytes(16)) is None


def test_nothing_is_read_until_a_client_asks(rig):
    service, fake, _ = rig
    assert service.osd.watching == []
    fake.report_dpi(1600)
    time.sleep(0.2)
    assert fake.input_reports.qsize() == 1, 'nobody took it'
    # The first answer only gives the place to start from.
    assert service.rpc_osd_events()['events'] == []
    assert service.osd.watching == [service.manager.devices[0].serial]


def test_a_dpi_button_press_comes_back_with_its_dpi(rig):
    service, fake, _ = rig
    serial = next(d.serial for d in service.manager.devices if d.type == 'mouse')
    start = service.rpc_osd_events()
    fake.report_dpi(1600)
    got = events_after(service, start['seq'], 1)
    event = got['events'][0]
    assert event['serial'] == serial
    assert (event['kind'], event['x'], event['y']) == ('dpi', 1600, 1600)
    assert event['host'] is False
    assert event['seq'] == got['seq'] == start['seq'] + 1
    assert abs(event['time'] - time.time()) < 5

    fake.report_dpi(3200, 800)
    got = events_after(service, event['seq'], 1)
    assert [(e['seq'], e['x'], e['y']) for e in got['events']] == [(event['seq'] + 1, 3200, 800)]
    # Both, from the first place; none after the last.
    assert len(service.rpc_osd_events(start['seq'])['events']) == 2
    assert service.rpc_osd_events(got['seq'])['events'] == []


def test_only_the_last_events_are_kept(rig):
    service, fake, _ = rig
    start = service.rpc_osd_events()
    for i in range(40):
        fake.report_dpi(400 + 100 * i)
    got = events_after(service, start['seq'], RING)
    assert wait_for(lambda: service.rpc_osd_events(0)['seq'] == 40)
    events = service.rpc_osd_events(0)['events']
    assert len(events) == RING
    assert [e['seq'] for e in events] == list(range(41 - RING, 41))
    assert events[-1]['x'] == 400 + 100 * 39
    assert got['seq'] >= RING


def test_a_since_that_is_not_a_seq_is_refused(rig):
    service, _, _ = rig
    for since in (-1, 'x', 1.5):
        with pytest.raises(RpcError) as error:
            service.rpc_osd_events(since)
        assert error.value.code == INVALID_PARAMS


def test_a_keyboard_is_never_read(rig):
    service, _, keyboard = rig
    service.rpc_osd_events()
    keyboard.report_dpi(1600)
    time.sleep(0.3)
    assert keyboard.input_reports.qsize() == 1
    assert service.rpc_osd_events(0)['events'] == []


def test_the_dpi_the_host_writes_is_marked_as_its_own(rig):
    service, fake, _ = rig
    fake.state.echo_dpi = True
    serial = next(d.serial for d in service.manager.devices if d.type == 'mouse')
    start = service.rpc_osd_events()
    service.rpc_call(serial, 'set_dpi', [2400, 2400])
    got = events_after(service, start['seq'], 1)
    assert [(e['x'], e['host']) for e in got['events']] == [(2400, True)]


def test_a_profile_or_a_set_up_that_gives_a_dpi_back_is_marked_too(rig):
    service, fake, _ = rig
    fake.state.echo_dpi = True
    device = next(d for d in service.manager.devices if d.type == 'mouse')
    service.rpc_call(device.serial, 'set_dpi', [1200, 1200])
    service.rpc_profile_create(device.serial, 'Work')
    start = service.rpc_osd_events()
    service.rpc_call(device.serial, 'set_dpi', [3000, 3000])
    service.rpc_profile_load(device.serial, 'Work')
    service._initialise(device)        # as after the PC slept
    got = events_after(service, start['seq'], 2)
    assert got['events'] and all(e['host'] for e in got['events'])


def test_a_wake_that_repeats_the_dpi_is_marked_same(rig):
    service, fake, _ = rig
    start = service.rpc_osd_events()
    fake.report_dpi(1600)              # the DPI button
    fake.report_dpi(1600)              # the mouse wakes from its own sleep
    got = events_after(service, start['seq'], 2)
    assert [(e['x'], e['host'], e['same']) for e in got['events']] == [
        (1600, False, False), (1600, False, True)]


def test_the_dpi_a_client_read_is_known_before_any_report(rig):
    service, fake, _ = rig
    serial = next(d.serial for d in service.manager.devices if d.type == 'mouse')
    start = service.rpc_osd_events()
    x, y = service.rpc_call(serial, 'get_dpi')    # as Studio's worker does
    fake.report_dpi(x, y)              # a wake before any button press
    got = events_after(service, start['seq'], 1)
    assert [(e['host'], e['same']) for e in got['events']] == [(False, True)]
    # A different DPI is a change again.
    fake.report_dpi(x * 2, y * 2)
    got = events_after(service, got['seq'], 1)
    assert [(e['x'], e['same']) for e in got['events']] == [(x * 2, False)]


def test_a_clutch_let_go_is_a_change_though_a_client_read_the_dpi_meanwhile(rig):
    # Studio reads the DPI while the clutch is held and gets the stage's, 800:
    # the report of letting go must not be taken for a repeat of that (#60).
    service, fake, _ = rig
    serial = next(d.serial for d in service.manager.devices if d.type == 'mouse')
    service.rpc_call(serial, 'set_dpi', [800, 800])
    time.sleep(HOST_ECHO + 0.05)
    start = service.rpc_osd_events()
    fake.report_dpi(400)
    held = events_after(service, start['seq'], 1)
    fake.state.dpi = (800, 800)
    assert tuple(service.rpc_call(serial, 'get_dpi')) == (800, 800)
    fake.report_dpi(800)
    let_go = events_after(service, held['seq'], 1)
    assert [(e['x'], e['host'], e['same']) for e in held['events'] + let_go['events']] == [
        (400, False, False), (800, False, False)]
    # Studio then sets a DPI, and reading it back counts again.
    service.rpc_call(serial, 'set_dpi', [1600, 1600])
    service.rpc_call(serial, 'get_dpi')
    time.sleep(HOST_ECHO + 0.05)
    fake.report_dpi(1600)
    got = events_after(service, let_go['seq'], 1)
    assert [(e['x'], e['same']) for e in got['events']] == [(1600, True)]


def test_a_question_waits_for_its_answer(rig):
    service, fake, _ = rig
    start = service.rpc_osd_events()
    began = time.monotonic()
    threading.Timer(0.3, fake.report_dpi, [1600]).start()
    got = service.rpc_osd_events(start['seq'], MAX_WAIT)
    took = time.monotonic() - began
    assert [e['x'] for e in got['events']] == [1600]
    assert 0.25 < took < 2.0, took
    # What is there already is not waited for; nothing new takes its time.
    began = time.monotonic()
    assert service.rpc_osd_events(start['seq'], MAX_WAIT) == got
    assert time.monotonic() - began < 0.5
    assert service.rpc_osd_events(got['seq'], 0.2)['events'] == []


def test_a_waiting_question_does_not_hold_up_the_daemon(rig):
    service, _, _ = rig
    serial = next(d.serial for d in service.manager.devices if d.type == 'mouse')
    start = service.rpc_osd_events()
    answers = []
    thread = threading.Thread(target=lambda: answers.append(
        service.rpc_osd_events(start['seq'], MAX_WAIT)))
    thread.start()
    time.sleep(0.1)
    began = time.monotonic()
    service.rpc_call(serial, 'get_dpi')
    service.osd.sync()
    service.osd.stop()          # and stopping the daemon ends the wait
    thread.join(timeout=2)
    assert time.monotonic() - began < 1.5
    assert answers == [{'seq': start['seq'], 'events': []}]


def test_a_wait_out_of_range_is_refused(rig):
    service, _, _ = rig
    for wait in (-1, MAX_WAIT + 1, 'x', True, float('nan')):
        with pytest.raises(RpcError) as error:
            service.rpc_osd_events(0, wait)
        assert error.value.code == INVALID_PARAMS


def test_the_mice_are_let_go_once_nobody_asks(tmp_path):
    fake = mouse()
    service = DaemonService(backend=FakeHidBackend([fake]),
                            persistence=Persistence(str(tmp_path / 'p.json')),
                            enable_effects=False)
    service.start()
    now = [100.0]
    watch = OsdWatch(service.manager.backend, lambda: service.manager.devices,
                     clock=lambda: now[0], idle=10.0)
    try:
        watch.events()
        assert len(watch.watching) == 1
        now[0] += 9.0
        watch.sync()
        assert len(watch.watching) == 1
        now[0] += 2.0
        watch.sync()          # the hot-plug poll
        assert watch.watching == []
        # The reader thread ends and gives the report back to whoever reads next.
        assert wait_for(lambda: not any(t.name.startswith('osd-') and t.is_alive()
                                        for t in threading.enumerate()))
        fake.report_dpi(800)
        time.sleep(0.2)
        assert fake.input_reports.qsize() == 1
        watch.events()
        assert len(watch.watching) == 1
    finally:
        watch.stop()
        service.stop()


def test_a_mouse_unplugged_is_let_go(rig):
    service, fake, _ = rig
    service.rpc_osd_events()
    assert len(service.osd.watching) == 1
    service.manager.backend.remove(fake)
    service.poll_hotplug()
    assert service.osd.watching == []


def test_a_client_that_leaves_while_it_waits_is_no_error(tmp_path, monkeypatch):
    service = DaemonService(backend=FakeHidBackend([mouse()]),
                            persistence=Persistence(str(tmp_path / 'p.json')),
                            enable_effects=False)
    service.start()
    server = DaemonServer(service, port=0)
    errors, done = [], threading.Event()
    monkeypatch.setattr(server, 'handle_error', lambda *_args: errors.append(sys.exc_info()[1]))
    closed = server.shutdown_request
    monkeypatch.setattr(server, 'shutdown_request', lambda request: (closed(request), done.set()))
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05},
                              daemon=True)
    thread.start()
    try:
        with socket.create_connection((server.endpoint.host, server.endpoint.port)) as gone:
            # Reset rather than closed, as when a process ends with an answer unread.
            # Windows has two shorts in this structure, everyone else two ints.
            linger = struct.pack('hh' if sys.platform == 'win32' else 'ii', 1, 0)
            gone.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
            gone.sendall(json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'osd.events',
                                     'params': {'since': 0, 'wait': 0.3},
                                     'token': server.endpoint.token}).encode() + b'\n')
            time.sleep(0.1)
        assert done.wait(3)
        assert errors == []
    finally:
        server.shutdown()
        server.server_close()
        service.stop()
        thread.join(timeout=2)


def test_osd_events_over_the_daemon_api(tmp_path):
    fake = mouse()
    service = DaemonService(backend=FakeHidBackend([fake]),
                            persistence=Persistence(str(tmp_path / 'p.json')),
                            enable_effects=False)
    service.start()
    server = DaemonServer(service, port=0)
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05},
                              daemon=True)
    thread.start()
    client = RpcClient(server.endpoint, timeout=5)
    try:
        start = client.call('osd.events')
        assert start == {'seq': 0, 'events': []}
        fake.report_dpi(1200)
        got = {}

        def arrived():
            got.update(client.call('osd.events', since=start['seq']))
            return bool(got['events'])

        assert wait_for(arrived)
        assert (got['events'][0]['x'], got['events'][0]['y']) == (1200, 1200)
    finally:
        client.close()
        server.shutdown()
        server.server_close()
        service.stop()
        thread.join(timeout=2)
