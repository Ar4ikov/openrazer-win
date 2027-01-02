"""The device table the documentation site renders (``docs/devices.json``).

It is built by asking every device, on the emulator, what it can do; these
check that nothing falls out of it and that it says what the daemon would.
"""
from __future__ import annotations

import json
import os
import sys

import pytest

from openrazer_win.devices import get_database

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools'))
import build_docs_data  # noqa: E402
from hardware_reports import REPORTS  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope='module')
def table(tmp_path_factory):
    # The generator keeps the emulated devices' state in a scratch folder of its
    # own; pointing LOCALAPPDATA at an empty one shows it writes nothing there.
    home = tmp_path_factory.mktemp('appdata')
    saved = {key: os.environ.get(key) for key in ('LOCALAPPDATA', 'APPDATA')}
    os.environ['LOCALAPPDATA'] = os.environ['APPDATA'] = str(home)
    try:
        payload = build_docs_data.build()
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    assert not any(home.iterdir()), 'the generator wrote to the user data folder'
    return payload


def by_pid(table) -> dict:
    return {row['p']: row for row in table['devices']}


def test_every_device_in_the_database_has_a_row(table):
    pids = {'{0:04x}'.format(entry.pid) for entry in get_database()}
    assert set(by_pid(table)) == pids
    assert table['count'] == len(pids)


def test_the_committed_table_is_the_generated_one(table):
    with open(os.path.join(ROOT, 'docs', 'devices.json'), encoding='utf-8') as handle:
        assert json.load(handle) == json.loads(json.dumps(table))


def test_rows_say_what_the_capabilities_say(table):
    rows = by_pid(table)
    # A keyboard with a matrix of keys is per-key; a mouse's LEDs are not keys.
    assert rows['0203']['l']['k'] == 'keys' and rows['0203']['l']['m'] == [6, 22]
    assert rows['0099']['l']['k'] == 'leds'
    # A single-colour backlight has only its brightness; the 3.5G's lights only switch.
    assert rows['011b']['l']['k'] == 'brightness' and rows['011b']['l']['br'] is True
    assert rows['0016']['l']['k'] == 'onoff'
    # The BlackWidow Chroma lists poll rates but cannot set one: none is shown.
    assert 'r' not in rows['0203']
    assert rows['00e3']['r'] == 8000 and rows['00e3']['b'] is True
    # A headset with no lights, and settings of its own.
    assert 'l' not in rows['0565']
    assert {'sidetone', 'equalizer'} <= set(rows['0565']['f'])
    # Krakens take settings without answering, and the 3.5G needs the filter driver.
    assert 'set_only' in rows['0501']['x']
    assert 'filter_driver' in rows['0016']['x']
    assert 'bluetooth' in rows['0562']['x']


def test_macro_keys_come_from_where_the_daemon_finds_them(table):
    rows = by_pid(table)
    assert rows['0203']['k'] == ['M1', 'M2', 'M3', 'M4', 'M5']      # upstream's flag
    assert rows['028d']['k'] == ['M1', 'M2', 'M3', 'M4', 'M5', 'DIAL']   # issue #19
    assert 'k' not in rows['0099']       # a mouse's side buttons are not listed


def test_origins(table):
    rows = by_pid(table)
    assert rows['00e2']['o'] == 'pr' and rows['00e2']['u'] == 2975
    assert rows['0565']['o'] == 'local'
    assert rows['02e6']['o'] == 'local'      # a patch of our own, not upstream's
    assert rows['0203']['o'] == 'upstream'


def test_reports_name_real_devices_and_where_they_were_made():
    pids = {entry.pid for entry in get_database()}
    for pid, report in REPORTS.items():
        assert pid in pids, hex(pid)
        assert report['status'] in ('works', 'partly', 'pending', 'no'), hex(pid)
        assert report['refs'] and all(isinstance(n, int) and n > 0 for n in report['refs'])
        assert report['status'] not in ('partly', 'no') or report.get('note'), hex(pid)


def test_reports_reach_the_table(table):
    rows = by_pid(table)
    assert rows['0099']['s'] == 'works' and rows['0099']['i'] == [23, 27, 60]
    assert sum(table['statuses'].values()) == table['count']
