"""Onboard button remapping and profile reading."""
from __future__ import annotations

import pytest

from openrazer_win.protocol.buttons import (
    Binding, binding_from_dict, binding_to_dict, button_name, describe, parse_action,
    parse_button,
)


def b(fn, *data, raw_size=-1):
    return Binding(fn, bytes(data).ljust(5, b'\0'), raw_size)


# -- actions ----------------------------------------------------------------

def test_parse_action():
    assert parse_action('middle') == b(1, 3)
    assert parse_action('key:ctrl+shift+esc') == b(2, 0x03, 0x29)
    assert parse_action('media:volup') == b(10, 0x00, 0xE9)
    assert parse_action('dpi:cycle') == b(6, 6)
    assert parse_action('off') == b(0)
    assert parse_action('double').fn == 11


@pytest.mark.parametrize('bad', ['key:ctrl+nosuchkey', 'banana', 'media:nope', 'key:',
                                 'dpi:clutch:50', 'dpi:clutch:x'])
def test_parse_action_rejects_garbage(bad):
    with pytest.raises(ValueError):
        parse_action(bad)


def test_describe():
    assert describe(b(1, 5)) == 'forward'
    assert describe(b(2, 0x01, 0x06)) == 'key:ctrl+c'
    assert describe(b(0x22, 1, 2, 3, 4, 5, raw_size=3)) == 'fn=0x22 data=01 02 03'


@pytest.mark.parametrize('text', ['left', 'key:ctrl+shift+esc', 'media:volup', 'dpi:cycle',
                                  'off', 'double', 'key:f13', 'dpi:clutch:400', 'key:lctrl'])
def test_describe_round_trips_parse(text):
    assert describe(parse_action(text)) == text


def test_buttons():
    assert parse_button('back') == 4
    assert parse_button('0x34') == 0x34
    assert button_name(0x77) == 'btn0x77'
    with pytest.raises(ValueError):
        parse_button('nope')


def test_bindings_seen_on_a_real_basilisk_v3():
    clutch = Binding.from_raw(6, 5, bytes([5, 0x01, 0x90, 0x01, 0x90]))
    assert describe(clutch) == 'dpi:clutch:400'
    assert parse_action('dpi:clutch:400') == clutch
    assert parse_action('dpi:clutch:400').size == 5
    assert describe(Binding.from_raw(2, 2, bytes([0, 0xE0, 0, 0, 0]))) == 'key:lctrl'
    assert parse_action('key:lctrl') == b(2, 0, 0xE0)


def test_the_rest_of_what_synapse_stores():
    """Function ids razerctl (from Synapse's own code) and OpenSnek decoded."""
    assert describe(Binding.from_raw(0x03, 3, bytes([0x16, 0x15, 0x01]))) == 'macro:1615:once'
    assert describe(Binding.from_raw(0x03, 3, bytes([0x16, 0x15, 0x04]))) == 'macro:1615:4x'
    assert describe(Binding.from_raw(0x04, 2, bytes([0x0F, 0x7B]))) == 'macro:0f7b:held'
    assert describe(Binding.from_raw(0x05, 2, bytes([0x0F, 0x7B]))) == 'macro:0f7b:toggle'
    assert describe(Binding.from_raw(0x0E, 3, bytes([0x68, 0x00, 0x14]))) == 'turbo:tiltleft:20'
    assert describe(Binding.from_raw(0x0D, 4, bytes([0x01, 0x06, 0x00, 0x8E]))) == 'turbo:key:ctrl+c:142'
    assert describe(Binding.from_raw(0x07, 1, bytes([0x04]))) == 'profile:next'
    assert describe(Binding.from_raw(0x12, 1, bytes([0x01]))) == 'wheelmode'


@pytest.mark.parametrize('text', ['profile:next', 'wheelmode', 'turbo:tiltleft:20', 'turbo:left:142'])
def test_settable_ones_round_trip(text):
    assert describe(parse_action(text)) == text


def test_the_wheel_tilt_default_is_what_the_mouse_stores():
    assert parse_action('turbo:tiltleft:20') == Binding.from_raw(0x0E, 3, bytes([0x68, 0x00, 0x14]))


@pytest.mark.parametrize('bad', ['macro:1615:once', 'turbo:left:0', 'turbo:left:x', 'turbo:nope:20',
                                 'profile:previous'])
def test_ones_that_cannot_be_written(bad):
    with pytest.raises(ValueError):
        parse_action(bad)


def test_basilisk_buttons_have_names():
    assert [button_name(i) for i in (0x0F, 0x34, 0x35, 0x0E, 0x6A)] == [
        'clutch', 'tiltleft', 'tiltright', 'profile', 'wheelmode']
    assert parse_button('clutch') == 0x0F


def test_right_modifiers():
    assert describe(b(2, 0x10, 0x06)) == 'key:rctrl+c'
    assert parse_action('key:rshift+ralt+f13') == b(2, 0x60, 0x68)


# -- plain-data form, as it travels over RPC --------------------------------

def test_dict_form():
    assert binding_to_dict(parse_action('key:ctrl+c')) == {
        'action': 'key:ctrl+c', 'fn': 2, 'size': 2, 'data': [1, 6, 0, 0, 0]}
    for binding in (parse_action('dpi:clutch:400'), Binding.from_raw(0x22, 3, bytes([1, 2, 3]))):
        back = binding_from_dict(binding_to_dict(binding))
        assert back == binding and back.size == binding.size


def test_dict_form_rejects_bad_bytes():
    with pytest.raises(ValueError):
        binding_from_dict({'fn': 1, 'size': 1, 'data': [999]})


# -- the device, over the emulator -------------------------------------------

from openrazer_win.core.device import DeviceError  # noqa: E402
from openrazer_win.devices.recipes import NotSupported  # noqa: E402

from .conftest import make_device  # noqa: E402

ONBOARD_CLASSES = (0x02, 0x05)


@pytest.fixture
def basilisk(persistence):
    device, fake = make_device(0x0099, persistence)
    yield device, fake
    device.transport.close()


def onboard_reports(fake, command_id=None):
    return [r for r in fake.sent_reports if r.command_class in ONBOARD_CLASSES
            and (command_id is None or r.command_id == command_id)]


def test_profiles_are_read_from_the_mouse(basilisk):
    device, _ = basilisk
    assert device.get_onboard_profiles() == {
        'active': 1, 'max': 5,
        'profiles': [{'id': 1, 'name': None}, {'id': 2, 'name': '1'}, {'id': 3, 'name': '2'},
                     {'id': 4, 'name': 'TEJAS-LOQ-Default'}]}


def test_buttons_come_in_the_mouse_order(basilisk):
    device, _ = basilisk
    buttons = device.get_buttons()
    assert [x['name'] for x in buttons][:5] == ['left', 'right', 'middle', 'forward', 'back']
    assert buttons[5] == {'id': 0x34, 'name': 'tiltleft'}
    assert len(buttons) == 13


def test_bindings_are_decoded(basilisk):
    device, _ = basilisk
    assert device.get_button_binding(1, 0x0F, 'hypershift')['action'] == 'dpi:clutch:400'
    assert device.get_button_binding(1, 0x0F)['action'] == 'key:lctrl'
    assert device.get_button_binding(1, 0x0E) == {
        'action': 'profile:next', 'fn': 7, 'size': 1, 'data': [4, 0, 0, 0, 0]}
    assert device.get_button_binding(1, 3, 'hypershift')['action'] == 'macro:1615:once'
    unknown = Binding.from_raw(0x22, 2, bytes([1, 2]))
    assert describe(unknown) == 'fn=0x22 data=01 02'


def test_onboard_reports_use_the_device_transaction_id(basilisk):
    device, fake = basilisk
    device.get_onboard_profiles()
    device.get_button_binding(1, 1)
    assert onboard_reports(fake)
    assert all(r.transaction_id == 0x1F for r in onboard_reports(fake))


def test_a_busy_read_is_an_error_not_a_binding(basilisk):
    device, fake = basilisk
    fake.state.busy_reads = 10000  # for longer than it is asked again
    with pytest.raises(DeviceError):
        device.get_button_binding(1, 1)


def test_firmware_without_an_active_profile_read(basilisk):
    device, fake = basilisk
    fake.state.onboard['active'] = None
    assert device.get_onboard_profiles()['active'] is None


def test_the_active_profile_alone_is_one_read(basilisk):
    device, fake = basilisk
    before = len(onboard_reports(fake))
    assert device.get_active_onboard_profile() == 1
    fake.state.onboard['active'] = 3  # the profile button on the mouse was pressed
    assert device.get_active_onboard_profile() == 3
    assert len(onboard_reports(fake)) - before == 2
    fake.state.onboard['active'] = None
    assert device.get_active_onboard_profile() is None


def test_the_app_can_switch_the_mouse_profile(basilisk):
    device, fake = basilisk
    device.set_active_onboard_profile(3)
    assert fake.state.onboard['active'] == 3
    assert device.get_active_onboard_profile() == 3
    # Profile 0 is the live copy: it now holds profile 3's bindings.
    device.set_button_binding(3, 4, 'middle')
    assert device.get_button_binding(0, 4)['action'] == 'middle'


@pytest.mark.parametrize('bad', [0, 5, 9, '2', True])
def test_only_a_profile_the_mouse_has_can_be_switched_to(basilisk, bad):
    device, fake = basilisk
    before = len(onboard_reports(fake, 0x04))
    with pytest.raises(ValueError):
        device.set_active_onboard_profile(bad)
    assert len(onboard_reports(fake, 0x04)) == before


def test_a_switch_the_mouse_ignores_is_an_error(basilisk):
    device, fake = basilisk
    fake.state.ignore_profile_switch = True
    with pytest.raises(DeviceError, match='still on profile 1'):
        device.set_active_onboard_profile(2)


def test_layer_is_checked(basilisk):
    device, fake = basilisk
    with pytest.raises(ValueError):
        device.get_button_binding(1, 1, 'upside-down')
    assert not onboard_reports(fake)


def test_other_mice_are_not_offered_it(persistence, basilisk):
    other, fake = make_device(0x0078, persistence)
    try:
        with pytest.raises(NotSupported):
            other.get_buttons()
        assert not onboard_reports(fake)
        assert other.capabilities()['onboard_buttons'] is False
    finally:
        other.transport.close()
    assert basilisk[0].capabilities()['onboard_buttons'] is True


# -- writing ---------------------------------------------------------------

def test_a_button_is_rebound(basilisk):
    device, _ = basilisk
    old = device.set_button_binding(1, 5, 'middle')
    assert old['action'] == 'forward'
    assert device.get_button_binding(1, 5)['action'] == 'middle'
    assert device.get_button_binding(0, 5)['action'] == 'middle'  # the live copy follows


def test_a_bad_action_sends_nothing(basilisk):
    device, fake = basilisk
    with pytest.raises(ValueError):
        device.set_button_binding(1, 5, 'banana')
    with pytest.raises(ValueError):
        device.set_button_binding(1, 5, 'middle', layer=2)
    assert not onboard_reports(fake)


def test_a_write_the_mouse_gets_wrong_is_rolled_back(basilisk):
    device, fake = basilisk
    fake.state.corrupt_writes = 1
    with pytest.raises(DeviceError, match='old binding restored'):
        device.set_button_binding(1, 5, 'middle')
    assert device.get_button_binding(1, 5)['action'] == 'forward'


def test_a_rollback_that_fails_says_so(basilisk):
    device, fake = basilisk
    fake.state.corrupt_writes = 2
    with pytest.raises(DeviceError, match='restore FAILED'):
        device.set_button_binding(1, 5, 'middle')


def test_a_busy_read_before_a_write_writes_nothing(basilisk):
    device, fake = basilisk
    fake.state.busy_reads = 10000  # for longer than it is asked again
    with pytest.raises(DeviceError):
        device.set_button_binding(1, 5, 'middle')
    assert not onboard_reports(fake, 0x0C)


def test_backup_and_restore(basilisk):
    device, fake = basilisk
    doc = device.backup_button_bindings(1)
    assert doc['profile'] == 1 and len(doc['bindings']) == 13 * 2
    device.set_button_binding(1, 5, 'middle')
    device.set_button_binding(1, 0x0E, 'off')
    assert device.restore_button_bindings(doc) == 2
    assert device.get_button_binding(1, 5)['action'] == 'forward'
    assert fake.state.onboard['bindings'][(1, 0x0E, 0)] == (0x07, 1, bytes([4, 0, 0, 0, 0]))
    assert device.restore_button_bindings(doc) == 0


@pytest.mark.parametrize('rows', [
    [{'button': 4, 'layer': 0, 'fn': 1, 'size': 1, 'data': [4, 0, 0, 0, 0]}, 'junk'],
    [{'button': 'x', 'layer': 0, 'fn': 1, 'size': 1, 'data': [4]}],
    [{'button': 4, 'layer': 0, 'fn': 1, 'size': 1, 'data': [999]}],
    [{'button': 1, 'layer': 2, 'fn': 1, 'size': 1, 'data': [1]}],
    [{'button': 1, 'layer': 0}],
    [{'button': 4, 'layer': 0, 'fn': 1, 'size': 1, 'data': [4]},
     {'button': 5, 'layer': 1.0, 'fn': 1, 'size': 1, 'data': [5]}],
    [{'button': 4, 'layer': 0, 'fn': 0x100, 'size': 1, 'data': [4]}],
    [{'button': 4, 'layer': 0, 'fn': 1, 'size': -1, 'data': [4]}],
    [{'button': 4, 'layer': 0, 'fn': 1, 'size': 1, 'data': {1: 2}}],
])
def test_a_bad_backup_restores_nothing(basilisk, rows):
    device, fake = basilisk
    with pytest.raises((ValueError, TypeError)):
        device.restore_button_bindings({'profile': 1, 'bindings': rows})
    assert not onboard_reports(fake)


def test_a_backup_missing_its_rows_is_a_value_error(basilisk):
    device, fake = basilisk
    with pytest.raises(ValueError, match='bindings'):
        device.restore_button_bindings({'profile': 1})
    assert not onboard_reports(fake)


def test_device_error_carries_the_status():
    assert DeviceError('busy', status=0x01).status == 0x01
    assert DeviceError('plain').status is None


def test_a_razerbind_backup_restores_here(basilisk):
    """razerbind writes the same file; layer as 0/1, data as five ints."""
    device, _ = basilisk
    doc = {'profile': 1, 'bindings': [
        {'button': 5, 'layer': 0, 'fn': 1, 'size': 1, 'data': [3, 0, 0, 0, 0]}]}
    assert device.restore_button_bindings(doc) == 1
    assert device.get_button_binding(1, 5)['action'] == 'middle'


# -- over the daemon ----------------------------------------------------------

@pytest.fixture
def client(tmp_path):
    import threading

    from openrazer_win.client.rpc import RpcClient
    from openrazer_win.core.persistence import Persistence
    from openrazer_win.daemon.demo import build_demo_backend
    from openrazer_win.daemon.server import DaemonServer, DaemonService

    service = DaemonService(backend=build_demo_backend((0x0099, 0x0078)),
                            persistence=Persistence(str(tmp_path / 'p.json')),
                            enable_effects=False)
    service.start()
    server = DaemonServer(service, port=0)
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05},
                              daemon=True)
    thread.start()
    connection = RpcClient(server.endpoint, timeout=5)
    try:
        yield connection
    finally:
        connection.close()
        server.shutdown()
        server.server_close()
        service.stop()
        thread.join(timeout=2)


def _serial(client, pid):
    return next(d['serial'] for d in client.call('devices.list') if d['pid'] == pid)


def test_bindings_over_rpc(client):
    serial = _serial(client, 0x0099)
    reply = client.call('device.call', serial=serial, method='get_button_binding',
                        args=[1, 15], kwargs={'layer': 'hypershift'})
    assert reply['action'] == 'dpi:clutch:400'
    old = client.call('device.call', serial=serial, method='set_button_binding',
                      args=[1, 5, 'middle'], kwargs={})
    assert old['action'] == 'forward'
    doc = client.call('device.call', serial=serial, method='backup_button_bindings',
                      args=[1], kwargs={})
    assert client.call('device.call', serial=serial, method='restore_button_bindings',
                       args=[doc], kwargs={}) == 0


def test_a_bad_backup_is_invalid_params_over_rpc(client):
    from openrazer_win.daemon.protocol import INVALID_PARAMS, RpcError

    with pytest.raises(RpcError) as raised:
        client.call('device.call', serial=_serial(client, 0x0099),
                    method='restore_button_bindings', args=[{'profile': 1}], kwargs={})
    assert raised.value.code == INVALID_PARAMS


def test_other_mice_say_not_supported_over_rpc(client):
    from openrazer_win.daemon.protocol import NOT_SUPPORTED, RpcError

    with pytest.raises(RpcError) as raised:
        client.call('device.call', serial=_serial(client, 0x0078), method='set_button_binding',
                    args=[1, 5, 'middle'], kwargs={})
    assert raised.value.code == NOT_SUPPORTED


# -- reading any mouse's memory (issue #24) -----------------------------------

def test_any_mouse_can_be_read_and_nothing_is_written(persistence):
    viper, fake = make_device(0x0078, persistence)          # Viper, not yet checked
    try:
        found = viper.probe_onboard_buttons()
        assert found['verified'] is False and found['errors'] == []
        assert found['active'] == 1 and found['profiles'] == [1, 2, 3, 4]
        rows = {(r['name'], r['layer']): r['action'] for r in found['bindings']}
        assert rows[('forward', 'normal')] == 'forward' and len(rows) == 13 * 2
        assert all(r.command_id & 0x80 for r in onboard_reports(fake))
        # Writing is still for mice it has been checked on.
        with pytest.raises(NotSupported):
            viper.set_button_binding(1, 5, 'middle')
    finally:
        viper.transport.close()


def test_a_mouse_without_the_memory_says_so_and_stops(persistence, monkeypatch):
    viper, fake = make_device(0x0078, persistence)
    try:
        monkeypatch.setattr(fake, '_respond_onboard', _refuse)
        found = viper.probe_onboard_buttons()
        assert found['bindings'] == [] and len(found['errors']) == 3
        assert len(onboard_reports(fake)) == 3
    finally:
        viper.transport.close()


def _refuse(request, response):
    from openrazer_win.protocol.report import Status
    response.status = Status.NOT_SUPPORTED
    return response


def test_a_keyboard_is_not_probed(persistence):
    keyboard, fake = make_device(0x0203, persistence)
    try:
        with pytest.raises(NotSupported):
            keyboard.probe_onboard_buttons()
        assert not onboard_reports(fake)
    finally:
        keyboard.transport.close()


def test_the_cli_prints_what_the_mouse_holds(client, capsys):
    from openrazer_win.cli import _show_buttons
    found = client.call('device.call', serial=_serial(client, 0x0078),
                        method='probe_onboard_buttons', args=[], kwargs={})
    _show_buttons('Mouse', found)
    out = capsys.readouterr().out
    assert 'read only' in out and 'forward' in out


# -- a mouse with no profile list: the Viper Ultimate (issue #24) --------------

@pytest.mark.parametrize('pid', [0x007A, 0x007B])
def test_the_viper_ultimate_edits_profile_zero(persistence, pid):
    viper, fake = make_device(pid, persistence)
    try:
        assert viper.capabilities()['onboard_buttons'] is True
        assert viper.get_onboard_profiles() == {
            'active': 0, 'max': 0, 'profiles': [{'id': 0, 'name': None}]}
        assert viper.get_active_onboard_profile() == 0
        names = [b['name'] for b in viper.get_buttons()]
        assert 'rightback' in names and 'rightforward' in names
        # The right-hand pair is rebound apart from the left-hand one.
        assert viper.set_button_binding(0, 0x06, 'key:f13') == {
            'action': 'back', 'fn': 1, 'size': 1, 'data': [4, 0, 0, 0, 0]}
        assert viper.get_button_binding(0, 0x06)['action'] == 'key:f13'
        assert viper.get_button_binding(0, 0x04)['action'] == 'back'
    finally:
        viper.transport.close()


def test_the_probe_reads_profile_zero_on_a_mouse_with_no_list(persistence):
    viper, fake = make_device(0x007B, persistence)
    try:
        found = viper.probe_onboard_buttons()
        assert found['verified'] is True and found['profiles'] == []
        rows = {(r['name'], r['layer']): r['action'] for r in found['bindings']}
        assert rows[('rightforward', 'normal')] == 'forward'
    finally:
        viper.transport.close()


# -- a mouse with one profile that will not say which is active: the Viper V4 Pro --

@pytest.mark.parametrize('pid', [0x00E5, 0x00E6])
def test_the_viper_v4_pro_edits_its_one_profile(persistence, pid):
    viper, fake = make_device(pid, persistence)
    try:
        assert viper.capabilities()['onboard_buttons'] is True
        assert viper.get_onboard_profiles() == {
            'active': 1, 'max': 1, 'profiles': [{'id': 1, 'name': None}]}
        assert viper.get_active_onboard_profile() == 1
        assert [b['name'] for b in viper.get_buttons()] == [
            'left', 'right', 'middle', 'back', 'forward', 'dpi', 'wheelup', 'wheeldown']
        assert viper.get_button_binding(1, 0x60)['action'] == 'dpi:cycle'
        fake.state.sent.clear()
        assert viper.set_button_binding(1, 4, 'key:f13') == {
            'action': 'back', 'fn': 1, 'size': 1, 'data': [4, 0, 0, 0, 0]}
        writes = onboard_reports(fake, 0x0C)
        assert len(writes) == 1
        assert bytes(writes[0].arguments[:7]) == bytes((1, 4, 0, 2, 2, 0, 0x68))
        assert viper.get_button_binding(1, 4)['action'] == 'key:f13'
        assert viper.get_button_binding(1, 5)['action'] == 'forward'
        assert all(r.transaction_id == 0x1F for r in onboard_reports(fake))
    finally:
        viper.transport.close()


def test_the_viper_v4_pro_probe_reads_without_errors(persistence):
    viper, fake = make_device(0x00E6, persistence)
    try:
        found = viper.probe_onboard_buttons()
        assert found['verified'] is True
        assert found['profiles'] == [1] and found['active'] == 1
        assert found['errors'] == []
        rows = {(r['name'], r['layer']): r['action'] for r in found['bindings']}
        assert rows[('dpi', 'normal')] == 'dpi:cycle'
        assert rows[('forward', 'hypershift')] == 'forward'
        assert len(found['bindings']) == 16
    finally:
        viper.transport.close()


def test_the_viper_v4_pro_backup_and_restore(persistence):
    viper, fake = make_device(0x00E6, persistence)
    try:
        doc = viper.backup_button_bindings(1)
        assert doc['profile'] == 1 and len(doc['bindings']) == 8 * 2
        viper.set_button_binding(1, 4, 'middle')
        assert viper.restore_button_bindings(doc) == 1
        assert viper.get_button_binding(1, 4)['action'] == 'back'
    finally:
        viper.transport.close()


# -- length bytes that say less than the binding uses (discussion #75) ---------

TILT = Binding.from_raw(0x0E, 1, bytes([0x68, 0x00, 0x14, 0, 0]))
SHORT_CLUTCH = Binding.from_raw(0x06, 1, bytes([0x05, 0x01, 0x90, 0x01, 0x90]))


def test_data_past_a_short_length_byte_is_kept():
    for binding, text in ((TILT, 'turbo:tiltleft:20'), (SHORT_CLUTCH, 'dpi:clutch:400')):
        assert describe(binding) == text
        back = binding_from_dict(binding_to_dict(binding))
        assert back == binding and back.size == 1


def test_only_the_bytes_a_function_uses_are_compared():
    assert TILT.same_as(parse_action('turbo:tiltleft:20'))            # length 1 and 3
    assert not TILT.same_as(parse_action('turbo:tiltleft:21'))
    assert parse_action('off').same_as(Binding.from_raw(0, 1, bytes(5)))
    left_over = Binding.from_raw(1, 1, bytes([3, 0, 0x14, 0, 0]))
    assert parse_action('middle').same_as(left_over)
    assert not parse_action('dpi:clutch:400').same_as(parse_action('dpi:clutch:800'))
    # A function not decoded here is compared as far as its length byte says.
    assert not Binding.from_raw(0x22, 2, bytes([1, 2])).same_as(
        Binding.from_raw(0x22, 2, bytes([1, 3])))


def test_a_backup_that_lost_the_repeat_rate_gets_the_factory_one():
    """What the version before wrote for a V4 Pro's tilt, and for a short clutch."""
    tilt = binding_from_dict({'fn': 0x0E, 'size': 1, 'data': [0x69, 0, 0, 0, 0]})
    assert (tilt.data, tilt.size) == (bytes([0x69, 0x00, 0x14, 0, 0]), 1)
    assert describe(binding_from_dict({'fn': 6, 'size': 1, 'data': [5]})) == 'dpi:clutch:400'
    # One that says it is whole is left alone.
    assert binding_from_dict({'fn': 0x0E, 'size': 3, 'data': [0x69, 0, 0]}).data[2] == 0


# -- every button of the Basilisk V4 Pro (discussion #75) -----------------------

@pytest.fixture(params=[0x00E2, 0x00E3])
def v4_pro(request, persistence):
    device, fake = make_device(request.param, persistence)
    yield device, fake
    device.transport.close()


def stored(fake, button, layer=0, profile=1):
    return fake.state.onboard['bindings'][(profile, button, layer)]


def test_the_basilisk_v4_pro_lists_its_buttons(v4_pro):
    device, fake = v4_pro
    caps = device.capabilities()
    assert caps['onboard_buttons'] is True and caps['onboard_single_tilt'] is False
    assert device.get_onboard_profiles() == {
        'active': 1, 'max': 5, 'profiles': [{'id': 1, 'name': None}]}
    does = {b['name']: device.get_button_binding(1, b['id'])['action']
            for b in device.get_buttons()}
    assert does == {
        'left': 'left', 'right': 'right', 'middle': 'middle', 'back': 'back',
        'forward': 'forward', 'wheelup': 'wheelup', 'wheeldown': 'wheeldown',
        'tiltleft': 'turbo:tiltleft:20', 'tiltright': 'turbo:tiltright:20',
        'dpi': 'dpi:cycle', 'wheelmode': 'wheelmode', 'profile': 'profile:next',
        'trigger': 'hypershift', 'sidefront': 'off'}
    assert all(r.transaction_id == 0x1F for r in onboard_reports(fake))


def test_the_basilisk_v3_still_scrolls_sideways_once(basilisk):
    device, fake = basilisk
    assert device.capabilities()['onboard_single_tilt'] is True
    device.set_button_binding(1, 4, 'turbo:tiltleft:20')
    assert stored(fake, 4) == (0x0E, 3, bytes([0x68, 0x00, 0x14, 0, 0]))  # as it stores it


def test_every_v4_pro_button_goes_back_byte_for_byte(v4_pro):
    device, fake = v4_pro
    for layer in (0, 1):
        fake.state.onboard['bindings'][(1, 5, layer)] = (6, 1, SHORT_CLUTCH.data)
    before = dict(fake.state.onboard['bindings'])
    doc = device.backup_button_bindings(1)
    assert [(r['button'], r['layer']) for r in doc['bindings']] == [
        (b['id'], layer) for b in device.get_buttons() for layer in (0, 1)]
    for entry in device.get_buttons():
        for layer in ('normal', 'hypershift'):
            device.set_button_binding(1, entry['id'], 'key:f13', layer)
    assert stored(fake, 0x39) == stored(fake, 0x80, 1) == (2, 2, bytes([0, 0x68, 0, 0, 0]))
    assert device.restore_button_bindings(doc) == 28
    assert {k: v for k, v in fake.state.onboard['bindings'].items() if k[0]} == {
        k: v for k, v in before.items() if k[0]}


def test_the_v4_pro_tilt_is_written_as_the_factory_has_it(v4_pro):
    device, fake = v4_pro
    device.set_button_binding(1, 0x80, 'turbo:tiltright:20')
    assert bytes(onboard_reports(fake, 0x0C)[-1].arguments[:10]) == bytes(
        [1, 0x80, 0, 0x0E, 1, 0x69, 0x00, 0x14, 0, 0])


def test_a_v4_pro_rollback_is_byte_for_byte(v4_pro):
    device, fake = v4_pro
    fake.state.corrupt_writes = 1
    with pytest.raises(DeviceError, match='old binding restored'):
        device.set_button_binding(1, 0x34, 'middle')
    assert stored(fake, 0x34) == (0x0E, 1, TILT.data)


# -- late and missing replies ---------------------------------------------------

def test_a_reply_about_another_button_is_not_taken(v4_pro):
    device, fake = v4_pro
    device.get_button_binding(1, 4)
    fake.state.stale_reads = 1
    assert device.get_button_binding(1, 0x34)['action'] == 'turbo:tiltleft:20'
    fake.state.stale_reads = 1
    assert device.set_button_binding(1, 0x39, 'middle')['action'] == 'hypershift'


def test_a_reply_about_another_profile_is_not_taken(basilisk):
    device, fake = basilisk
    device.set_button_binding(2, 4, 'middle')
    device.get_button_binding(1, 4)
    fake.state.stale_reads = 1
    assert device.get_button_binding(2, 4)['action'] == 'middle'


def test_only_ever_another_buttons_reply_is_an_error_and_writes_nothing(v4_pro):
    device, fake = v4_pro
    device.get_button_binding(1, 4)
    fake._respond_onboard = _always(fake, lambda args: args.__setitem__(1, 4))
    with pytest.raises(DeviceError, match='something else'):
        device.set_button_binding(1, 5, 'middle')
    assert not onboard_reports(fake, 0x0C)


def test_the_third_byte_of_a_reply_is_ignored(v4_pro):
    device, fake = v4_pro
    fake._respond_onboard = _always(fake, lambda args: args.__setitem__(2, 1))
    assert device.get_button_binding(1, 5)['action'] == 'forward'


def _always(fake, change):
    respond = fake._respond_onboard

    def changed(request, response):
        reply = respond(request, response)
        if (request.command_class, request.command_id) == (0x02, 0x8C):
            args = bytearray(reply.arguments)
            change(args)
            reply.set_arguments(0, bytes(args))
        return reply
    return changed


def test_a_stale_reply_to_the_read_before_a_write_is_asked_again(v4_pro, monkeypatch):
    device, fake = v4_pro
    write = device._write_binding

    def late(*args):
        fake.state.stale_reads = 1
        write(*args)
    monkeypatch.setattr(device, '_write_binding', late)
    device.set_button_binding(1, 5, 'middle')
    assert len(onboard_reports(fake, 0x0C)) == 1
    assert stored(fake, 5) == (1, 1, bytes([3, 0, 0, 0, 0]))


def test_a_busy_mouse_is_asked_again(v4_pro):
    device, fake = v4_pro
    for read in (lambda: device.get_button_binding(1, 0x39), device.get_buttons,
                 device.get_onboard_profiles):
        fake.state.busy_reads = 2
        assert read()
        assert fake.state.busy_reads == 0
    assert device.get_onboard_profiles()['active'] == 1


def test_a_refused_read_is_not_asked_again(v4_pro):
    device, fake = v4_pro
    fake._respond_onboard = _refuse
    with pytest.raises(DeviceError) as raised:
        device.get_button_binding(1, 5)
    assert raised.value.status == 0x05
    assert len(onboard_reports(fake)) == 1


def test_a_write_whose_answer_is_lost_still_counts(v4_pro):
    from openrazer_win.core import transport
    device, fake = v4_pro
    fake.state.lost_write_answers = transport.MAX_ATTEMPTS
    assert device.set_button_binding(1, 5, 'middle')['action'] == 'forward'
    assert stored(fake, 5)[2][0] == 3


def _deaf_after_write(device, fake, monkeypatch, writes):
    """Reads stay busy after a write, until there have been `writes` of them."""
    write = device._write_binding

    def then_busy(*args):
        write(*args)
        done = len(onboard_reports(fake, 0x0C))
        fake.state.busy_reads = 0 if done >= writes else 10000
    monkeypatch.setattr(device, '_write_binding', then_busy)


def test_a_write_that_cannot_be_checked_is_put_back(v4_pro, monkeypatch):
    device, fake = v4_pro
    _deaf_after_write(device, fake, monkeypatch, writes=2)
    with pytest.raises(DeviceError, match='could not check middle on tiltleft.*restored'):
        device.set_button_binding(1, 0x34, 'middle')
    assert stored(fake, 0x34) == (0x0E, 1, TILT.data)


def test_a_mouse_that_stops_answering_leaves_the_state_unknown(v4_pro, monkeypatch):
    device, fake = v4_pro
    _deaf_after_write(device, fake, monkeypatch, writes=99)
    with pytest.raises(DeviceError, match='UNKNOWN .it was hypershift'):
        device.set_button_binding(1, 0x39, 'middle')
    assert stored(fake, 0x39) == (0x0C, 1, bytes([0x39, 0, 0, 0, 0]))


@pytest.mark.parametrize('count', [0, 80, 0xFF])
def test_a_button_list_that_makes_no_sense_is_an_error(v4_pro, count):
    device, fake = v4_pro
    respond = fake._respond_onboard

    def odd(request, response):
        reply = respond(request, response)
        if (request.command_class, request.command_id) == (0x02, 0x84):
            reply.set_argument(0, count)
        return reply
    fake._respond_onboard = odd
    with pytest.raises(DeviceError, match='could not read the button list'):
        device.get_buttons()
    with pytest.raises(DeviceError, match='could not read the button list'):
        device.backup_button_bindings(1)
    found = device.probe_onboard_buttons()
    assert found['bindings'] == [] and 'button list' in found['errors'][0]


def test_the_probe_goes_on_past_one_button(v4_pro):
    device, fake = v4_pro
    del fake.state.onboard['bindings'][(1, 2, 0)]  # refuses that one
    found = device.probe_onboard_buttons()
    assert len(found['bindings']) == 27 and len(found['errors']) == 1
    assert 'button 0x02 normal' in found['errors'][0]


def test_the_probe_gives_up_on_a_mouse_that_answers_no_button(v4_pro):
    device, fake = v4_pro
    fake.state.onboard['bindings'].clear()
    found = device.probe_onboard_buttons()
    assert found['bindings'] == [] and len(found['errors']) == 3


def test_the_cli_names_an_old_daemon(monkeypatch, capsys):
    from openrazer_win import cli
    monkeypatch.setattr(cli, 'daemon_version_mismatch', lambda: '1.6.6')
    cli._blame_old_daemon()
    err = capsys.readouterr().err
    assert '1.6.6' in err and 'daemon restart' in err
