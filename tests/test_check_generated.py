"""The check that the committed device data is what the generators produce.

The generated JSON is hidden from GitHub's diffs, so ``tools/check_generated.py``
is what keeps it honest.  Its comparison and its summaries are pinned down
here on small dicts; the run against a real upstream clone needs one, named by
``$OPENRAZER_UPSTREAM``, and is marked slow.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

import pytest

from openrazer_win._version import UPSTREAM_COMMIT, UPSTREAM_VERSION

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools'))
import check_generated as cg  # noqa: E402


def test_the_pinned_commit_is_a_full_sha_the_version_names():
    assert re.fullmatch(r'[0-9a-f]{40}', UPSTREAM_COMMIT)
    assert UPSTREAM_VERSION.endswith(UPSTREAM_COMMIT[:7])


# -- comparing -------------------------------------------------------------

def test_key_order_does_not_count_but_types_do():
    assert cg.same({'a': 1, 'b': [1, 2]}, {'b': [1, 2], 'a': 1})
    assert not cg.same({'a': True}, {'a': 1})       # == on parsed JSON says equal
    assert not cg.same([1, 2], [2, 1])


def test_field_changes_name_what_moved_in_a_record():
    old = {'name': 'Mouse', 'dpi_max': 16000, 'methods': ['a', 'b'], 'image': 'x' * 80,
           'gone': 1}
    new = {'name': 'Mouse', 'dpi_max': 30000, 'methods': ['b', 'c'], 'image': 'y' * 80,
           'poll_rates': [125, 1000]}
    assert cg.field_changes(old, new) == [
        'dpi_max 16000 -> 30000',
        'methods +c -a',
        'image changed',
        '-gone',
        '+poll_rates [125,1000]',
    ]


def test_a_list_that_only_moved_says_so():
    assert cg.field_changes({'m': ['a', 'b']}, {'m': ['b', 'a']}) == ['m reordered']


def _device(pid, name, **fields):
    record = {'name': name, 'vid': 0x1532, 'pid': pid, 'type': 'mouse', 'methods': ['x']}
    record.update(fields)
    return record


DEVICES = 'openrazer_win/devices/data/devices.json'
RECIPES = 'openrazer_win/devices/data/recipes.json'
KEYS = 'openrazer_win/devices/data/keys.json'
DOCS = 'docs/devices.json'


def test_devices_summary_lists_pids_added_removed_and_changed():
    old = {'schema': 2, 'devices': [_device(1, 'One'), _device(2, 'Two')]}
    new = {'schema': 2, 'devices': [_device(1, 'One', dpi_max=8000), _device(3, 'Three')]}
    assert cg.summarize(DEVICES, old, new) == [
        'added 0003 Three',
        'removed 0002 Two',
        'changed 0001 One: +dpi_max 8000',
    ]


def test_devices_that_changed_alike_share_a_line():
    old = {'devices': [_device(pid, 'D{0}'.format(pid), methods=['a', 'm']) for pid in (1, 2, 3)]}
    new = {'devices': [_device(pid, 'D{0}'.format(pid), methods=['a']) for pid in (1, 2, 3)]}
    assert cg.summarize(DEVICES, old, new) == ['changed 3 records (0001, 0002, 0003): methods -m']


def test_a_reordered_device_list_is_still_drift():
    one, two = _device(1, 'One'), _device(2, 'Two')
    assert cg.summarize(DEVICES, {'devices': [one, two]}, {'devices': [two, one]}) == [
        'the same records, in a different order']


def test_identical_data_has_nothing_to_say():
    payload = {'devices': [_device(1, 'One')]}
    assert cg.summarize(DEVICES, payload, json.loads(json.dumps(payload))) == []


def _recipes(pool, drivers, **extra):
    payload = {'schema': 1, 'pool': pool, 'drivers': drivers, 'transport': {},
               'kraken_pids': [], 'blade_pids': [], 'constants': {}}
    payload.update(extra)
    return payload


A = [{'op': 'build', 'fn': 'a'}]
B = [{'op': 'build', 'fn': 'b'}]


def test_a_renumbered_pool_is_drift_but_no_attribute_changed():
    old = _recipes([A, B], {'mouse': {'write:x': {'default': 0, 'pids': {'0001': 1}}}})
    new = _recipes([B, A], {'mouse': {'write:x': {'default': 1, 'pids': {'0001': 0}}}})
    assert cg.summarize(RECIPES, old, new) == [
        'pool: renumbered; every attribute resolves to the same recipes']


def test_recipes_summary_says_which_attribute_changed_and_for_which_pids():
    old = _recipes([A, B], {'mouse': {
        'write:x': {'default': 0, 'pids': {}},
        'write:y': {'default': 0, 'pids': {}},
        'write:gone': {'default': 0, 'pids': {}},
    }})
    new = _recipes([A, B], {'mouse': {
        'write:x': {'default': 0, 'pids': {'00b9': 1}},
        'write:y': {'default': 0, 'pids': {'00b9': 1}},
        'write:new': {'default': 1, 'pids': {}},
    }}, transport={'mouse': {'default': {'index': 0}, 'pids': {'00b9': {'index': 2}}}},
        constants={'LED': 1})
    assert cg.summarize(RECIPES, old, new) == [
        'constants: added LED',
        'drivers.mouse: added write:new',
        'drivers.mouse: removed write:gone',
        'drivers.mouse: changed write:x, write:y (pids 00b9)',
        'transport.mouse: added',
    ]


def test_a_changed_driver_default_is_named_as_such():
    old = _recipes([A, B], {'kbd': {'write:x': {'default': 0, 'pids': {}}}})
    new = _recipes([A, B], {'kbd': {'write:x': {'default': 1, 'pids': {}}}})
    assert cg.summarize(RECIPES, old, new) == ['drivers.kbd: changed write:x (default)']


def test_keys_summary_names_the_tables_and_pids():
    old = {'tables': {'t1': [[1, 2]]}, 'tables_by_pid': {'0201': 't1'}, 'fn_code': 1}
    new = {'tables': {'t1': [[1, 3]], 't2': []}, 'tables_by_pid': {'0201': 't2', '0202': 't1'},
           'fn_code': 2}
    assert cg.summarize(KEYS, old, new) == [
        'tables: added t2; changed t1',
        'tables_by_pid: added 0202; changed 0201',
        'fn_code: 1 -> 2',
    ]


def test_docs_summary_is_by_pid():
    row = {'n': 'One', 'p': '0001', 't': 'mouse', 'm': None, 'd': 1, 'b': False, 'i': ''}
    old = {'generated_from': 'openrazer 1', 'count': 1, 'devices': [row]}
    new = {'generated_from': 'openrazer 2', 'count': 1, 'devices': [dict(row, d=2)]}
    assert cg.summarize(DOCS, old, new) == [
        'generated_from: "openrazer 1" -> "openrazer 2"',
        'changed 0001 One: d 1 -> 2',
    ]


def test_a_long_summary_is_cut_short():
    old = {'devices': []}
    new = {'devices': [_device(pid, 'D') for pid in range(cg.MAX_LINES + 5)]}
    lines = cg.summarize(DEVICES, old, new)
    assert len(lines) == cg.MAX_LINES + 1
    assert lines[-1].startswith('... and 5 more lines')


def test_generator_notes_keep_patch_news_and_drop_the_construct_list():
    stderr = '\n'.join([
        'applied pending upstream change a.patch',
        'upstream already carries b.patch; delete it from tools/upstream_patches',
        '--- 2 distinct unhandled constructs ---',
        '    112  kbd: if (offset + 3 > count)',
        '      1  mouse: foo()',
        'warning: duplicate VID:PID 1532:0001 (X)',
        '',
    ])
    assert cg.notes(stderr) == [
        'applied pending upstream change a.patch',
        'upstream already carries b.patch; delete it from tools/upstream_patches',
        '--- 2 distinct unhandled constructs ---',
        'warning: duplicate VID:PID 1532:0001 (X)',
    ]


# -- comparing files, writing them back ------------------------------------

def _write_tree(root, payloads):
    for (committed, _name, _script), payload in zip(cg.GENERATED, payloads):
        path = root / committed
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding='utf-8')


def test_compare_and_write_back(tmp_path, monkeypatch, capsys):
    repo, out = tmp_path / 'repo', tmp_path / 'out'
    fresh = [{'devices': [_device(1, 'One')]}, _recipes([A], {}), {'fn_code': 1},
             {'count': 1, 'devices': []}]
    stale = list(fresh)
    stale[2] = {'fn_code': 2}
    _write_tree(repo, stale)
    out.mkdir()
    for (_committed, name, _script), payload in zip(cg.GENERATED, fresh):
        # Formatting of its own: only the content may count.
        (out / name).write_text(json.dumps(payload, indent=4), encoding='utf-8')
    monkeypatch.setattr(cg, 'ROOT', str(repo))

    drift = cg.compare(str(out))
    assert drift == [KEYS]
    printed = capsys.readouterr().out
    assert 'DIFFERS  {0}\n    fn_code: 2 -> 1'.format(KEYS) in printed
    assert 'ok       {0}'.format(DEVICES) in printed

    cg.write_back(str(out), drift)
    assert json.loads((repo / KEYS).read_text(encoding='utf-8')) == {'fn_code': 1}
    assert cg.compare(str(out)) == []


# -- getting upstream ------------------------------------------------------

def _git(*args, cwd):
    env = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.invalid',
               GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.invalid')
    return subprocess.run(['git', *args], cwd=str(cwd), env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


def test_only_the_trees_the_generators_read_are_taken_from_a_clone(tmp_path):
    clone = tmp_path / 'clone'
    for path in ('driver/razerkbd_driver.c', 'daemon/openrazer_daemon/__init__.py', 'README'):
        (clone / path).parent.mkdir(parents=True, exist_ok=True)
        (clone / path).write_bytes(b'one\ntwo\n')
    _git('init', '-q', cwd=clone)
    _git('add', '.', cwd=clone)
    _git('commit', '-q', '-m', 'upstream', cwd=clone)
    sha = _git('rev-parse', 'HEAD', cwd=clone)
    # The working tree moving on must not matter: the commit is what is read.
    (clone / 'driver' / 'razerkbd_driver.c').write_bytes(b'changed\n')

    dest = tmp_path / 'upstream'
    assert cg.export_upstream(sha, str(dest), str(clone), str(tmp_path)) == str(clone)
    assert (dest / 'driver' / 'razerkbd_driver.c').read_bytes() == b'one\ntwo\n'
    assert (dest / 'daemon' / 'openrazer_daemon' / '__init__.py').exists()
    assert not (dest / 'README').exists()

    with pytest.raises(cg.Unavailable, match='does not have commit'):
        cg.export_upstream('0' * 40, str(tmp_path / 'other'), str(clone), str(tmp_path))
    with pytest.raises(cg.Unavailable, match='not a directory'):
        cg.export_upstream(sha, str(tmp_path / 'x'), str(tmp_path / 'missing'), str(tmp_path))


def test_a_short_or_odd_sha_is_refused(capsys):
    with pytest.raises(SystemExit) as raised:
        cg.main(['--commit', 'ea55c1b'])
    assert raised.value.code == 2
    assert 'full 40-character' in capsys.readouterr().err


@pytest.mark.slow
@pytest.mark.skipif(not os.path.isdir(os.environ.get('OPENRAZER_UPSTREAM', '')),
                    reason='set OPENRAZER_UPSTREAM to a clone of openrazer/openrazer')
def test_the_committed_data_is_what_the_pinned_upstream_gives():
    assert cg.main(['--upstream', os.environ['OPENRAZER_UPSTREAM']]) == 0
