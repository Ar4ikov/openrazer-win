"""The per-device behaviour diff that reviews a change to the generated data.

``tools/compare_recipes.py`` reads its two versions from git; the diff itself
works on payloads in memory, which is what these tests hand it.
"""
from __future__ import annotations

import copy
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools'))
import compare_recipes as cr  # noqa: E402

A = [{'op': 'build', 'fn': 'razer_a', 'args': []}, {'op': 'send'}]
B = [{'op': 'build', 'fn': 'razer_b', 'args': []}, {'op': 'send'}]
#: Nothing that reaches the device: the attribute counts as unsupported.
NOTHING = [{'op': 'return'}]

MOUSE, OTHER_MOUSE, KEYBOARD = 0x00b9, 0x00ba, 0x0201


def _record(pid, name, kind, **fields):
    record = {'name': name, 'vid': 0x1532, 'pid': pid, 'type': kind, 'methods': ['m']}
    record.update(fields)
    return record


def _base() -> cr.Data:
    devices = {'schema': 2, 'devices': [
        _record(MOUSE, 'Mouse', 'mouse'),
        _record(OTHER_MOUSE, 'Other Mouse', 'mouse'),
        _record(KEYBOARD, 'Keyboard', 'keyboard'),
    ]}
    recipes = {
        'schema': 1,
        'pool': [A, B, NOTHING],
        'drivers': {
            'mouse': {
                'write:dpi': {'default': 0, 'pids': {}},
                'write:poll_rate': {'default': 2, 'pids': {'00b9': 0}},
                'read:led_brightness': {'default': 0, 'pids': {}},
                'read:logo_brightness': {'alias': 'read:led_brightness', 'bind': {'led_id': 4}},
            },
            'kbd': {'write:game_mode': {'default': 0, 'pids': {}}},
        },
        'transport': {'mouse': {'default': {'index': 0, 'wait_us': 600}, 'pids': {}}},
        'kraken_pids': [],
        'blade_pids': [],
        'constants': {'LED': 1},
    }
    keys = {'tables': {'t1': [[1, 2]], 't2': [[1, 3]]}, 'default_table': 't1',
            'tables_by_pid': {}, 'no_translation_pids': [], 'vendor_codes': {'1': 'M1'},
            'report_id': 4, 'fn_code': 1}
    return cr.Data(devices, recipes, keys)


def _changed(**edits) -> cr.Data:
    data = copy.deepcopy(_base())
    for edit in edits.values():
        edit(data)
    return data


def _by_pid(changes):
    return {change['pid']: change for change in changes}


def test_identical_data_changes_no_device():
    assert cr.diff(_base(), copy.deepcopy(_base())) == []


def test_a_recipe_for_one_pid_changes_only_that_device():
    head = _changed(edit=lambda d: d.recipes['drivers']['mouse']['write:dpi']['pids'].update(
        {'00b9': 1}))
    changes = cr.diff(_base(), head)
    assert [c['pid'] for c in changes] == ['00b9']
    assert changes[0]['changed'] == ['write:dpi']
    assert changes[0]['recipes']['write:dpi'] == {
        'base': {'steps': A, 'bindings': {}}, 'head': {'steps': B, 'bindings': {}}}


def test_a_renumbered_pool_changes_nothing():
    def renumber(data):
        data.recipes['pool'] = [B, A, NOTHING]
        for entry in data.recipes['drivers']['mouse'].values():
            if 'default' in entry:
                entry['default'] = {0: 1, 1: 0}.get(entry['default'], entry['default'])
                entry['pids'] = {pid: {0: 1, 1: 0}.get(ref, ref)
                                 for pid, ref in entry['pids'].items()}
        data.recipes['drivers']['kbd']['write:game_mode']['default'] = 1
    assert cr.diff(_base(), _changed(edit=renumber)) == []


def test_a_changed_default_reaches_every_device_of_the_driver_without_its_own():
    head = _changed(edit=lambda d: d.recipes['drivers']['mouse']['write:poll_rate'].update(
        {'default': 1}))
    changes = _by_pid(cr.diff(_base(), head))
    # 00b9 has a recipe of its own; the other mouse used to have none at all.
    assert list(changes) == ['00ba']
    assert changes['00ba']['added'] == ['write:poll_rate']
    assert cr.global_changes(_base(), head) == [
        'mouse driver default changed for write:poll_rate']


def test_a_recipe_that_stops_sending_anything_is_a_removed_attribute():
    head = _changed(edit=lambda d: d.recipes['drivers']['mouse']['write:poll_rate'].update(
        {'pids': {}}))
    changes = cr.diff(_base(), head)
    assert [(c['pid'], c['removed']) for c in changes] == [('00b9', ['write:poll_rate'])]


def test_an_alias_binding_change_is_seen_through_the_alias():
    head = _changed(edit=lambda d: d.recipes['drivers']['mouse']['read:logo_brightness'].update(
        {'bind': {'led_id': 5}}))
    changes = _by_pid(cr.diff(_base(), head))
    assert sorted(changes) == ['00b9', '00ba']
    assert changes['00b9']['changed'] == ['read:logo_brightness']
    assert changes['00b9']['recipes']['read:logo_brightness']['head']['bindings'] == {
        'led_id': 5}


def test_a_changed_record_field_is_reported_without_any_recipe_change():
    def faster(data):
        data.devices['devices'][0]['poll_rates'] = [125, 8000]
    changes = cr.diff(_base(), _changed(edit=faster))
    assert [(c['pid'], c['record'], c['changed']) for c in changes] == [
        ('00b9', ['+poll_rates [125,8000]'], [])]


def test_a_new_device_lists_everything_it_supports():
    def add(data):
        data.devices['devices'].append(_record(0x00bb, 'New Mouse', 'mouse'))
    changes = cr.diff(_base(), _changed(edit=add))
    assert len(changes) == 1
    change = changes[0]
    assert (change['pid'], change['name'], change['state']) == ('00bb', 'New Mouse', 'added')
    # What the driver default gives it counts: before, the device was not there.
    assert change['added'] == ['read:led_brightness', 'read:logo_brightness', 'transport',
                               'write:dpi']


def test_a_removed_device_is_reported_as_such():
    def drop(data):
        del data.devices['devices'][1]
    changes = cr.diff(_base(), _changed(edit=drop))
    assert [(c['pid'], c['state']) for c in changes] == [('00ba', 'removed')]
    assert 'write:dpi' in changes[0]['removed']


def test_a_changed_interface_is_behaviour_too():
    head = _changed(edit=lambda d: d.recipes['transport']['mouse']['pids'].update(
        {'00ba': {'index': 2, 'wait_us': 600}}))
    changes = cr.diff(_base(), head)
    assert [(c['pid'], c['changed']) for c in changes] == [('00ba', ['transport'])]


def test_a_keyboard_s_fn_table_is_compared_by_content():
    moved = _changed(edit=lambda d: d.keys['tables_by_pid'].update({'0201': 't2'}))
    assert [(c['pid'], c['changed']) for c in cr.diff(_base(), moved)] == [
        ('0201', ['fn keys'])]
    # Renaming a table changes nothing a keyboard does.
    def rename(data):
        data.keys['tables'] = {'renamed': data.keys['tables']['t1']}
        data.keys['default_table'] = 'renamed'
    assert cr.diff(_base(), _changed(edit=rename)) == []


def test_a_device_moved_to_another_driver_takes_that_driver_s_recipes():
    def retype(data):
        data.devices['devices'][2]['type'] = 'mouse'
    changes = _by_pid(cr.diff(_base(), _changed(edit=retype)))
    assert list(changes) == ['0201']
    change = changes['0201']
    assert change['record'] == ['type "keyboard" -> "mouse"']
    # Two drivers are in play, so the names say whose recipe each is.
    assert change['removed'] == ['fn keys', 'kbd/transport', 'kbd/write:game_mode']
    assert change['added'] == ['mouse/read:led_brightness', 'mouse/read:logo_brightness',
                               'mouse/transport', 'mouse/write:dpi']


def test_only_the_pids_asked_for_are_compared():
    head = _changed(edit=lambda d: d.recipes['drivers']['mouse']['write:dpi'].update(
        {'default': 1}))
    assert [c['pid'] for c in cr.diff(_base(), head)] == ['00b9', '00ba']
    assert [c['pid'] for c in cr.diff(_base(), head, pids=[OTHER_MOUSE])] == ['00ba']


def test_a_pid_in_neither_database_is_compared_across_every_driver():
    head = _changed(edit=lambda d: d.recipes['drivers']['kbd']['write:game_mode'].update(
        {'pids': {'0f00': 1}}))
    changes = cr.diff(_base(), head, pids=[0x0f00])
    assert [(c['pid'], c['name'], c['changed']) for c in changes] == [
        ('0f00', '(no device record)', ['kbd/write:game_mode'])]


def test_the_report_ends_with_the_count():
    head = _changed(edit=lambda d: d.recipes['drivers']['mouse']['write:dpi'].update(
        {'default': 1}))
    text = cr.report(cr.diff(_base(), head), cr.global_changes(_base(), head), 'main (abc1234)')
    assert text.splitlines()[0] == (
        'Comparing openrazer_win/devices/data at main (abc1234) with the working tree')
    assert '00b9 Mouse [mouse]\n    changed: write:dpi' in text
    assert 'mouse driver default changed for write:dpi' in text
    assert text.splitlines()[-1] == '2 devices changed: 00b9 Mouse, 00ba Other Mouse'


def test_a_bad_pid_is_a_usage_error(capsys):
    assert cr.main(['--pid', 'zz']) == 1
    assert 'hex product id' in capsys.readouterr().err
