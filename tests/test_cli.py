"""The command line interface and the host-rendered effects."""
from __future__ import annotations

import threading

import sys

import pytest

from openrazer_win.cli import CliError, build_parser, main, parse_colour
from openrazer_win.daemon.demo import build_demo_backend
from openrazer_win.daemon.server import DaemonServer, DaemonService
from openrazer_win.effects.frame import Frame, get_keymaps, keymap_for


# -- argument parsing -------------------------------------------------------

@pytest.mark.parametrize('text, expected', [
    ('red', (255, 0, 0)),
    ('GREEN', (0, 255, 0)),
    ('#ff0080', (255, 0, 128)),
    ('ff0080', (255, 0, 128)),
    ('#f08', (255, 0, 136)),
    ('255,0,128', (255, 0, 128)),
    ('300,-5,0', (255, 0, 0)),
])
def test_colour_parsing(text, expected):
    assert parse_colour(text) == expected


@pytest.mark.parametrize('text', ['nope', '1,2', '#12345', ''])
def test_bad_colours_are_rejected(text):
    with pytest.raises(CliError):
        parse_colour(text)


def test_parser_exposes_every_command():
    parser = build_parser()
    commands = parser._subparsers._group_actions[0].choices  # noqa: SLF001
    assert set(commands) >= {'list', 'info', 'effect', 'brightness', 'dpi',
                             'poll-rate', 'battery', 'supported', 'daemon', 'doctor'}


def test_no_command_prints_help(capsys):
    assert main([]) == 0
    assert 'usage' in capsys.readouterr().out.lower()


def test_supported_lists_the_database(capsys):
    assert main(['supported', 'viper']) == 0
    output = capsys.readouterr().out
    assert 'Razer Viper' in output
    assert 'devices in total' in output


def test_supported_as_json(capsys):
    assert main(['--json', 'supported', 'blackwidow chroma']) == 0
    import json
    entries = json.loads(capsys.readouterr().out)
    assert entries and all(entry['vid'] == 0x1532 for entry in entries)


def test_doctor_runs_without_hardware(capsys):
    main(['doctor'])
    output = capsys.readouterr().out
    assert 'supported product ids' in output


def test_doctor_explains_the_deathadder_3_5g(capsys, monkeypatch):
    """Issue #29: no Synapse advice for a mouse Windows cannot reach anyway."""
    from openrazer_win import hid
    from openrazer_win.hid.fake import FakeHidBackend, FakeRazerDevice

    backend = FakeHidBackend([FakeRazerDevice(0x0016, 'Razer DeathAdder 3.5G')])
    monkeypatch.setattr(hid, 'get_backend', lambda: backend)
    monkeypatch.setattr('openrazer_win.cli._report_devices_beyond_hid', lambda *a: None)
    monkeypatch.setattr('openrazer_win.cli._report_bluetooth_support', lambda: None)
    main(['doctor'])
    output = capsys.readouterr().out
    assert 'Razer DeathAdder 3.5G takes its settings through a USB request' in output
    assert 'Synapse may be holding' not in output


# -- CLI against a live daemon ----------------------------------------------

@pytest.fixture
def demo_daemon(tmp_path, monkeypatch):
    from openrazer_win.core.persistence import Persistence
    service = DaemonService(backend=build_demo_backend(),
                            persistence=Persistence(str(tmp_path / 'p.json')),
                            enable_effects=True, chroma_port=0, openrgb_port=0)
    service.start()
    server = DaemonServer(service, port=0)
    path = str(tmp_path / 'daemon.json')
    server.endpoint.write(path)
    monkeypatch.setattr('openrazer_win.daemon.protocol.endpoint_path', lambda: path)
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={'poll_interval': 0.05}, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        service.stop()
        thread.join(timeout=2)


def test_list_shows_the_demo_devices(demo_daemon, capsys):
    assert main(['list']) == 0
    output = capsys.readouterr().out
    assert 'Razer Viper' in output
    assert 'DEMO' in output


def test_info_reports_zones_and_settings(demo_daemon, capsys):
    assert main(['info', 'viper']) == 0
    output = capsys.readouterr().out
    assert 'zone logo' in output
    assert 'dpi' in output


def test_effect_applies_to_the_right_zone(demo_daemon, capsys):
    assert main(['effect', 'static', 'red', '--device', 'viper']) == 0
    assert 'static on logo' in capsys.readouterr().out


def test_effect_reports_failure_for_an_unsupported_effect(demo_daemon, capsys):
    assert main(['effect', 'wheel', '--device', 'viper']) == 1
    assert 'wheel' in capsys.readouterr().err.lower()


def test_brightness_round_trip(demo_daemon, capsys):
    assert main(['brightness', '55', '--device', 'viper']) == 0
    capsys.readouterr()
    assert main(['brightness', '--device', 'viper']) == 0
    # Brightness is an 8-bit value on the wire, so 55% comes back as 54.9%.
    assert '54.9' in capsys.readouterr().out


def test_dpi_round_trip(demo_daemon, capsys):
    assert main(['dpi', '2000', '--device', 'viper']) == 0
    assert '2000' in capsys.readouterr().out


def test_dpi_stages_are_shown_with_the_one_in_use(demo_daemon, capsys):
    assert main(['dpi-stages', '400', '800x1200', '1600', '--active', '2',
                 '--device', 'viper']) == 0
    capsys.readouterr()
    assert main(['dpi-stages', '--device', 'viper']) == 0
    assert capsys.readouterr().out.strip().endswith('stage 2 of 3: 400, [800x1200], 1600')


def test_dpi_stages_go_round_with_next_and_previous(demo_daemon, capsys):
    assert main(['dpi-stages', '400', '800', '1600', '--active', '3', '--device', 'viper']) == 0
    assert main(['dpi-stages', '--next', '--device', 'viper']) == 0
    assert main(['dpi-stages', '--next', '--device', 'viper']) == 0
    assert main(['dpi-stages', '--previous', '--device', 'viper']) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert [line.split(': ')[1] for line in lines] == [
        'stage 3 of 3', 'stage 1 of 3', 'stage 2 of 3', 'stage 1 of 3']
    assert main(['dpi-stages', '--json', '--device', 'viper']) == 0
    assert '"active": 1' in capsys.readouterr().out


@pytest.mark.parametrize('argv, message', [
    (['dpi-stages', '--active', '7'], 'no stage 7'),
    (['dpi-stages', '1', '2', '3', '4', '5', '6'], '1 to 5'),
    (['dpi-stages', '800y'], 'cannot read'),
])
def test_dpi_stages_that_cannot_be_are_refused(demo_daemon, capsys, argv, message):
    assert main(argv + ['--device', 'viper']) == 2
    assert message in capsys.readouterr().err


def test_dpi_stages_need_a_mouse_that_has_them(demo_daemon, capsys):
    assert main(['dpi-stages', '--device', 'huntsman']) == 2
    assert 'no connected mouse has DPI stages' in capsys.readouterr().err


def test_keyswitch_round_trip_and_info(demo_daemon, capsys):
    assert main(['keyswitch', '--device', 'huntsman']) == 0
    assert 'typing' in capsys.readouterr().out
    assert main(['keyswitch', 'gaming', '--device', 'huntsman']) == 0
    assert 'keyswitch optimization gaming' in capsys.readouterr().out
    assert main(['info', 'huntsman']) == 0
    assert 'keyswitch   gaming' in capsys.readouterr().out
    assert main(['info', 'viper']) == 0
    assert 'keyswitch' not in capsys.readouterr().out
    assert main(['keyswitch', 'gaming', '--device', 'viper']) == 2
    assert 'keyswitch optimization' in capsys.readouterr().err


def test_headset_shows_what_it_is_set_to(demo_daemon, capsys):
    assert main(['headset']) == 0
    output = capsys.readouterr().out
    assert 'BlackShark' in output
    assert 'level 5' in output
    assert 'flat' in output
    assert 'after 30 min' in output


def test_headset_settings_can_be_changed(demo_daemon, capsys):
    assert main(['headset', 'eq', 'game']) == 0
    assert main(['headset', 'sidetone', '9']) == 0
    assert main(['headset', 'sleep', '45']) == 0
    assert main(['headset', 'led', 'battery']) == 0
    assert main(['headset', 'dnd', 'on']) == 0
    capsys.readouterr()
    assert main(['headset']) == 0
    output = capsys.readouterr().out
    assert 'level 9' in output
    assert 'game' in output
    assert 'after 45 min' in output
    assert 'battery' in output


def test_headset_takes_a_curve_of_your_own(demo_daemon, capsys):
    assert main(['headset', 'eq', '1,2,3,4,5,6,0,-1,-2,-3']) == 0
    capsys.readouterr()
    assert main(['headset']) == 0
    assert '1 2 3 4 5 6 0 -1 -2 -3' in capsys.readouterr().out


@pytest.mark.parametrize('before', [[], ['--']])
def test_headset_takes_a_curve_that_starts_below_zero(demo_daemon, capsys, before):
    assert main(['headset', 'eq'] + before + ['-3,0,0,0,0,0,0,2,3,3']) == 0
    capsys.readouterr()
    assert main(['headset']) == 0
    assert '-3 0 0 0 0 0 0 2 3 3' in capsys.readouterr().out


def test_headset_turns_things_off(demo_daemon, capsys):
    assert main(['headset', 'sidetone', 'off']) == 0
    assert main(['headset', 'eq', 'off']) == 0
    capsys.readouterr()
    assert main(['headset']) == 0
    output = capsys.readouterr().out
    assert 'sidetone    off' in output
    assert 'equalizer   off' in output


def test_headset_says_what_it_cannot_do(demo_daemon, capsys):
    assert main(['headset', 'sidetone', '99']) == 1
    assert 'sidetone goes from 0 to 15' in capsys.readouterr().err


def test_headset_setting_without_a_value_is_a_clear_error(demo_daemon, capsys):
    main(['headset', 'dnd'])
    assert 'needs a value' in capsys.readouterr().err


def test_a_device_with_no_sound_settings_has_no_headset_command(demo_daemon, capsys):
    assert main(['headset', '--device', 'viper']) == 1
    assert 'No headset' in capsys.readouterr().out


def test_an_effect_for_everything_passes_over_what_has_no_lights(demo_daemon, capsys):
    assert main(['effect', 'static', 'red']) == 0
    output = capsys.readouterr().out
    assert 'Viper' in output
    assert 'BlackShark' not in output


def test_music_is_an_effect_of_the_daemon(demo_daemon, capsys):
    assert main(['effect', 'music', 'cyan', '--device', 'blackwidow']) == 0
    assert 'music' in capsys.readouterr().out


def test_integrations_are_switched_from_the_command_line(demo_daemon, capsys):
    assert main(['integration']) == 0
    output = capsys.readouterr().out
    assert 'accent      off' in output and 'chroma      off' in output
    assert main(['integration', 'chroma', 'on']) == 0
    assert 'answering games on port' in capsys.readouterr().out
    assert main(['integration', 'chroma', 'off']) == 0
    assert main(['integration', 'accent']) == 2
    assert 'on or off' in capsys.readouterr().err


def test_openrgb_is_switched_and_moved_from_the_command_line(demo_daemon, capsys):
    import socket
    assert main(['integration']) == 0
    assert 'openrgb     off' in capsys.readouterr().out
    probe = socket.socket()
    probe.bind(('127.0.0.1', 0))
    port = probe.getsockname()[1]
    probe.close()
    assert main(['integration', 'openrgb', 'on', '--port', str(port)]) == 0
    assert 'listening on port {0}; nothing connected'.format(port) in capsys.readouterr().out
    assert main(['integration', 'openrgb', 'off']) == 0
    assert main(['integration', '--port', '6743']) == 2
    assert 'a port for what' in capsys.readouterr().err
    assert main(['integration', 'accent', 'on', '--port', '6743']) == 2
    assert 'no port' in capsys.readouterr().err


def test_the_accent_colour_is_an_effect_of_the_daemon(demo_daemon, capsys):
    assert main(['effect', 'accent', '--device', 'blackwidow']) == 0
    assert 'accent' in capsys.readouterr().out


def test_daemon_status(demo_daemon, capsys):
    assert main(['daemon', 'status']) == 0
    assert 'running' in capsys.readouterr().out


def test_unknown_device_is_a_clear_error(demo_daemon, capsys):
    assert main(['info', 'not-a-device']) == 2
    assert 'no device matches' in capsys.readouterr().err


# -- frame buffer -----------------------------------------------------------

def test_frame_payload_layout():
    frame = Frame(2, 3)
    frame.set(0, 0, 1, 2, 3)
    frame.set(1, 2, 7, 8, 9)
    payload = frame.to_payload()
    assert len(payload) == 2 * (3 + 3 * 3)
    assert payload[:3] == bytes((0, 0, 2))
    assert payload[3:6] == bytes((1, 2, 3))
    assert payload[12:15] == bytes((1, 0, 2))
    assert payload[-3:] == bytes((7, 8, 9))


def test_frame_ignores_out_of_range_writes():
    frame = Frame(1, 1)
    frame.set(9, 9, 255, 255, 255)
    assert frame.to_payload() == bytes((0, 0, 0)) + bytes(3)


def test_frame_fill_and_clear():
    frame = Frame(2, 2).fill(10, 20, 30)
    assert frame.get(1, 1) == (10, 20, 30)
    assert frame.clear().get(1, 1) == (0, 0, 0)


def test_keymap_covers_a_full_keyboard():
    keymap = keymap_for('keyboard', 'Razer BlackWidow Chroma')
    assert keymap['ESC'] == (0, 1)
    assert keymap['SPACE'][0] == 5
    assert len(keymap) > 100


def test_a_blackwidow_v4_pro_has_its_keys_a_column_on():
    # Issue #19: the dial is where Esc usually is, and M5 is beside the backtick.
    standard = keymap_for('keyboard', 'Razer BlackWidow Chroma')
    keymap = keymap_for('keyboard', 'Razer BlackWidow V4 Pro', 0x028D)
    assert keymap['ESC'] == (0, 2)
    assert keymap['Q'] == (standard['Q'][0], standard['Q'][1] + 1)
    assert (keymap['M5'], keymap['M1'], keymap['M6']) == ((1, 1), (5, 1), (0, 1))
    # Its own keys: the dial, and the media keys over the numpad.
    assert (keymap['DIAL'], keymap['MEDIA_PLAY'], keymap['MUTE']) == ((0, 1), (0, 20), (0, 22))
    # The volume roller has no light, so turning it lights no key (issue #19).
    assert 'VOL_UP' not in keymap and 'VOL_DOWN' not in keymap
    v4 = keymap_for('keyboard', 'Razer BlackWidow V4', 0x0287)
    assert 'DIAL' not in v4 and {k: v for k, v in keymap.items() if k != 'DIAL'} == v4
    assert keymap_for('keyboard', 'Razer BlackWidow V4 X', 0x0293) is standard


@pytest.mark.parametrize('pid', [0x02C9, 0x02CC])
def test_full_size_low_profile_has_a_seventh_row(pid):
    keys = keymap_for('keyboard', pid=pid)
    # Observed on the 02C9 receiver. These rows do not share one column offset.
    expected = {
        'ESC': (1, 1), 'F2': (1, 3), '2': (2, 2), 'W': (3, 2), 'E': (3, 3),
        'A': (4, 2), 'Z': (5, 2), 'SPACE': (6, 6), 'UPARROW': (5, 16),
        'NP7': (3, 18), 'NP0': (6, 18), 'TAB': (3, 0), 'CAPSLK': (4, 0),
        'LEFTCTRL': (6, 0), 'RIGHTCTRL': (6, 13), 'RIGHTALT': (6, 10),
        'LEFTSHIFT': (5, 0), 'RIGHTSHIFT': (5, 13), 'H': (4, 7),
        'BACKSPACE': (2, 14), 'RETURN': (4, 14), 'F11': (1, 13),
        'LEFTARROW': (6, 14), 'DOWNARROW': (6, 15), 'INS': (2, 15),
    }
    assert {key: keys[key] for key in expected} == expected
    assert (keys['NUMLK'], keys['NPDASH']) == ((2, 18), (2, 21))
    assert (keys['M1'], keys['M4']) == ((0, 2), (0, 5))
    assert keys['BACKSLASH'] == (3, 13)
    assert keys['MEDIA_PLAY'] == (0, 16)
    assert not {'M5', 'M6', 'LOGO', 'VOL_UP', 'VOL_DOWN', 'MUTE'} & keys.keys()
    assert all(0 <= row <= 6 and 0 <= col < 22 for row, col in keys.values())


def test_a_blackwidow_v3_pro_has_its_keys_a_column_earlier():
    # Issue #36: turning G off in Studio turned H off.
    standard = keymap_for('keyboard', 'Razer BlackWidow Chroma')
    keymap = keymap_for('keyboard', 'Razer BlackWidow V3 Pro Wired', 0x025A)
    assert keymap['ESC'] == (0, 0)
    assert keymap['G'] == (standard['G'][0], standard['G'][1] - 1)
    assert keymap['LOGO'] == (3, 14)
    assert (keymap['MEDIA_PLAY'], keymap['MUTE'], keymap['VOL_UP']) == ((0, 19), (0, 21), (0, 21))
    assert 'M1' not in keymap and 'M6' not in keymap
    assert keymap == keymap_for('keyboard', 'Razer BlackWidow V3 Pro 2.4 Ghz Wireless', 0x025C)


@pytest.mark.parametrize('pid, name', [
    (0x026C, 'Razer Huntsman V2'), (0x026B, 'Razer Huntsman V2 Tenkeyless'),
    (0x0290, 'Razer DeathStalker V2 Pro (Wireless)'), (0x0292, 'Razer DeathStalker V2 Pro (Wired)'),
    (0x0295, 'Razer DeathStalker V2'), (0x0296, 'Razer DeathStalker V2 Pro TKL (Wireless)'),
    (0x02D7, 'Razer BlackWidow V4 Tenkeyless HyperSpeed (Wired)'),
    (0x02D2, 'Razer BlackWidow V4 Low-profile Tenkeyless HyperSpeed (Wireless)')])
def test_other_boards_without_a_macro_column_start_a_column_earlier(pid, name):
    """As OpenRGB lays them out, which had the BlackWidow V3 Pro right (issue #36)."""
    standard = keymap_for('keyboard', 'Razer BlackWidow Chroma')
    keymap = keymap_for('keyboard', name, pid)
    assert (keymap['ESC'], keymap['A'], keymap['LEFTCTRL']) == ((0, 0), (3, 1), (5, 0))
    assert keymap['G'] == (standard['G'][0], standard['G'][1] - 1)
    assert 'M1' not in keymap and 'LOGO' not in keymap


def test_where_a_row_has_a_gap_the_keys_past_it_are_where_they_always_are():
    standard = keymap_for('keyboard', 'Razer BlackWidow Chroma')
    deathstalker = keymap_for('keyboard', 'Razer DeathStalker V2', 0x0295)
    assert (deathstalker['EQUALS'], deathstalker['BACKSPACE']) == ((1, 12), standard['BACKSPACE'])
    tkl = keymap_for('keyboard', 'Razer BlackWidow V4 Tenkeyless HyperSpeed (Wired)', 0x02D7)
    for key in ('F9', 'PAUSE', 'INS', 'PAGEUP', 'DELETE', 'UPARROW', 'SPACE', 'RIGHTARROW'):
        assert tkl[key] == standard[key], key
    for key in ('F8', 'BACKSPACE', 'BACKSLASH', 'RETURN', 'RIGHTSHIFT', 'LEFTALT'):
        assert tkl[key] == (standard[key][0], standard[key][1] - 1), key


def test_the_huntsman_v2_has_its_media_keys_and_the_pro_tkl_no_print_screen():
    huntsman = keymap_for('keyboard', 'Razer Huntsman V2', 0x026C)
    assert (huntsman['MEDIA_BACK'], huntsman['MUTE']) == ((0, 17), (0, 20))
    assert 'VOL_UP' not in huntsman
    tkl = keymap_for('keyboard', 'Razer DeathStalker V2 Pro TKL (Wired)', 0x0298)
    assert not {'PRTSCR', 'SCRLK', 'PAUSE'} & set(tkl)


@pytest.mark.parametrize('pid, name', [
    (0x02A7, 'Razer Huntsman V3 Pro TKL'), (0x02D0, 'Razer Huntsman V3 Pro Tenkeyless 8KHz'),
    (0x02E6, 'Razer Huntsman V3 Pro Low-profile Tenkeyless 8KHz'),
    (0x02EA, 'Razer Huntsman V3 HE Magnetic Tenkeyless 8KHz')])
def test_a_tenkeyless_board_in_a_wide_matrix_has_no_numpad(pid, name):
    """Upstream gives them the 6 x 22 of a full-size board (issue #71)."""
    standard = keymap_for('keyboard', 'Razer BlackWidow Chroma')
    keymap = keymap_for('keyboard', name, pid)
    for key in ('ESC', 'F12', 'A', 'INS', 'PAGEUP', 'RIGHTARROW', 'SPACE'):
        assert keymap[key] == standard[key], key
    assert not {'NP0', 'NP5', 'NUMLK', 'M1', 'LOGO'} & set(keymap)
    assert ('PRTSCR' in keymap) == (pid == 0x02EA)
    if pid != 0x02EA:
        assert (keymap['MEDIA_PLAY'], keymap['VOL_UP']) == ((0, 16), (0, 18))


def test_keymap_families_are_distinct():
    keymaps = get_keymaps()
    assert set(keymaps) >= {'default', 'tartarus', 'orbweaver'}
    assert keymap_for('keypad', 'Razer Tartarus V2') is not keymaps['default']


def test_virtual_key_table_maps_letters_and_function_keys():
    from openrazer_win.effects.keyboard_hook import VK_TO_KEY
    assert VK_TO_KEY[0x41] == 'A'
    assert VK_TO_KEY[0x70] == 'F1'
    assert VK_TO_KEY[0x60] == 'NP0'
    assert VK_TO_KEY[0x31] == '1'
    keymap = keymap_for('keyboard', 'Razer BlackWidow Chroma')
    assert VK_TO_KEY[0x5B] == 'SUPER'
    unmapped = sorted({name for name in VK_TO_KEY.values() if name not in keymap})
    assert unmapped == [], 'virtual keys with no matrix position: {0}'.format(unmapped)
    from openrazer_win.effects.keyboard_hook import EXTENDED_OVERRIDES
    assert all(name in keymap for name in EXTENDED_OVERRIDES.values())


# -- autostart --------------------------------------------------------------

def test_autostart_round_trip(capsys):
    """Enable, read back and disable the logon entry.

    Runs against a scratch key (see conftest), so it needs no elevation and
    leaves nothing in the real Run key.  Skipped where there is no registry.
    """
    pytest.importorskip('winreg')
    from openrazer_win.daemon import autostart

    try:
        assert main(['autostart', 'enable']) == 0
        assert 'autostart enabled' in capsys.readouterr().out

        assert main(['autostart', 'status']) == 0
        assert 'autostart: on' in capsys.readouterr().out

        assert main(['autostart', 'disable']) == 0
        assert 'disabled' in capsys.readouterr().out

        assert main(['autostart', 'status']) == 1
        assert 'autostart: off' in capsys.readouterr().out
    finally:
        autostart.disable()


def test_a_stale_autostart_entry_is_repointed():
    pytest.importorskip('winreg')
    import winreg

    from openrazer_win.daemon import autostart

    stale = r'"C:\nowhere\old\openrazer-win-gui.exe" daemon run --no-effects'
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, autostart.RUN_KEY,
                            0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, autostart.VALUE_NAME, 0, winreg.REG_SZ, stale)
    try:
        refreshed = autostart.refresh()
        assert refreshed == autostart.daemon_launch_command(no_effects=True)
        assert autostart.status() == refreshed
        # Pointing at something that exists, it is left alone.
        assert autostart.refresh() is None
    finally:
        autostart.disable()


def test_the_executable_is_read_out_of_a_command_line():
    from openrazer_win.daemon.autostart import command_executable

    assert command_executable(r'"C:\Program Files\x.exe" daemon run') == \
        r'C:\Program Files\x.exe'
    assert command_executable(r'C:\x.exe -m y') == r'C:\x.exe'


def test_a_frozen_autostart_uses_the_windowless_build(tmp_path, monkeypatch):
    from openrazer_win.daemon.autostart import daemon_launch_command

    console = tmp_path / 'openrazer-win.exe'
    windowed = tmp_path / 'openrazer-win-gui.exe'
    console.write_bytes(b'')
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, 'executable', str(console))
    assert 'openrazer-win.exe' in daemon_launch_command()
    windowed.write_bytes(b'')
    command = daemon_launch_command()
    assert 'openrazer-win-gui.exe' in command and command.endswith('--background')


def test_the_launch_command_is_quoted_and_windowless():
    from openrazer_win.daemon.autostart import daemon_launch_command

    command = daemon_launch_command()
    assert 'openrazer_win.daemon.main' in command or 'daemon run' in command
    assert daemon_launch_command(no_effects=True).endswith('--no-effects')
    # A path with spaces must survive as one argument.
    import subprocess
    assert subprocess.list2cmdline(['a b', 'c']) == '"a b" c'


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows consoles')
def test_a_started_daemon_s_own_children_get_no_console_window():
    """The frozen daemon's bootloader runs the real program as a child.

    Started with ``DETACHED_PROCESS``, that child found no console to inherit,
    so Windows gave it a new, visible one -- and closing it killed the daemon.
    The child must share its parent's console, and that console has no window.
    """
    import subprocess

    from openrazer_win.cli import daemon_creation_flags

    report = ('import ctypes; k = ctypes.windll.kernel32; ids = (ctypes.c_uint32 * 8)(); '
              'print(k.GetConsoleProcessList(ids, 8), bool(k.GetConsoleWindow()))')
    parent = ('import subprocess, sys; print(subprocess.run([sys.executable, "-c", {0!r}], '
              'capture_output=True, text=True).stdout.strip())').format(report)
    result = subprocess.run([sys.executable, '-c', parent], creationflags=daemon_creation_flags(),
                            capture_output=True, text=True, timeout=60)
    sharing, window = result.stdout.split()
    assert int(sharing) >= 2, 'the child got a console of its own'
    assert window == 'False'


def test_stopping_a_dead_daemon_clears_the_stale_endpoint(tmp_path, monkeypatch, capsys):
    """A crashed daemon leaves its endpoint file behind.

    Without cleanup every later command reports a connection failure against a
    process that no longer exists, instead of simply saying it is not running.
    """
    from openrazer_win.daemon.protocol import Endpoint, find_free_port

    path = tmp_path / 'daemon.json'
    monkeypatch.setattr('openrazer_win.daemon.protocol.endpoint_path', lambda: str(path))
    Endpoint('127.0.0.1', find_free_port(), 'token', 999999, '1.0.0').write(str(path))
    assert path.exists()

    assert main(['daemon', 'stop']) == 1
    output = capsys.readouterr().out
    assert 'not running' in output
    assert not path.exists(), 'the stale endpoint file should have been removed'
