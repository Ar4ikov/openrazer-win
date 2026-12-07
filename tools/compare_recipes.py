"""Show, device by device, what the generated data at a git ref does differently from now.

The recipes are a deduplicated pool referenced by driver, attribute and
product id, and ``.gitattributes`` hides their diff anyway, so a change to
``recipes.json`` says little about which devices it touches.  This resolves,
for every product id in either version of ``devices.json``, the recipe each
attribute ends up with -- through aliases and driver defaults, as
``RecipeTable.lookup`` does at runtime -- along with its USB interface and its
Fn key table, and lists each device for which any of it differs: attributes
that became supported, stopped being supported or changed, and the fields of
its device record that changed.

A sync with upstream uses it to confirm that only the devices meant to change
did; a reviewer uses it on any pull request that touches the generated data.

Usage::

    python tools/compare_recipes.py [--base REF] [--pid HEX ...] [--json]

``--base REF``
    The git ref whose data to compare the working tree's with; ``origin/main``
    by default, else ``main``.
``--pid HEX``
    Only these product ids (``00b9`` or ``0x00b9``).  A product id in neither
    database is compared across every driver.
``--json``
    Print the result as JSON, with the old and new recipe of every changed
    attribute.

Exits 0 whatever it finds -- it is a report -- and 1 on a usage error.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from typing import Iterable, NamedTuple, Optional

TOOLS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TOOLS)
sys.path.insert(0, ROOT)
sys.path.insert(0, TOOLS)

from check_generated import canonical, describe, field_changes, resolve_driver  # noqa: E402
from openrazer_win.devices.database import DRIVER_FOR_TYPE  # noqa: E402
from openrazer_win.devices.recipes import NotSupported, RecipeError, RecipeTable  # noqa: E402

DATA_DIR = 'openrazer_win/devices/data'
DEFAULT_BASES = ('origin/main', 'main')
#: Attribute names to list for a device that came or went, before counting the rest.
MAX_LISTED = 12


class Data(NamedTuple):
    """One version of the generated data; a file that is not there is ``{}``."""

    devices: dict
    recipes: dict
    keys: dict


class UsageError(Exception):
    pass


# -- reading both versions -------------------------------------------------

def _git(args: list) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(['git', *args], cwd=ROOT, capture_output=True)
    except FileNotFoundError:
        raise UsageError('git is not installed') from None


def resolve_base(ref: Optional[str]) -> tuple:
    """``(ref, sha)`` for `ref`, or for the first of the default bases that exists."""
    for candidate in ([ref] if ref else DEFAULT_BASES):
        result = _git(['rev-parse', '--verify', '--quiet', candidate + '^{commit}'])
        if result.returncode == 0:
            return candidate, result.stdout.decode().strip()
    if ref:
        raise UsageError('{0!r} is not a commit in this repository'.format(ref))
    raise UsageError('neither {0} exists here; pass --base REF'.format(' nor '.join(DEFAULT_BASES)))


def load_ref(ref: str) -> Data:
    payloads = []
    for name in Data._fields:
        result = _git(['show', '{0}:{1}/{2}.json'.format(ref, DATA_DIR, name)])
        # The ref was checked already, so a failure means the file is not there yet.
        payloads.append(json.loads(result.stdout.decode('utf-8')) if result.returncode == 0 else {})
    return Data(*payloads)


def load_worktree() -> Data:
    payloads = []
    for name in Data._fields:
        path = os.path.join(ROOT, DATA_DIR, name + '.json')
        if os.path.exists(path):
            with open(path, encoding='utf-8') as handle:
                payloads.append(json.load(handle))
        else:
            payloads.append({})
    return Data(*payloads)


# -- what each device does -------------------------------------------------

def _table(payload: dict) -> RecipeTable:
    return RecipeTable(dict({'pool': [], 'drivers': {}}, **payload))


def _records(payload: dict) -> dict:
    """pid -> device record.  Recipes are keyed by product id alone, as here."""
    out: dict = {}
    for record in payload.get('devices', []):
        out.setdefault(record['pid'], record)
    return out


def drivers_for(record: Optional[dict], every: Iterable[str]) -> list:
    """The drivers whose recipes apply to a device: the one ``DeviceInfo.driver``
    names for its type, or every driver for a product id with no record."""
    if record is None:
        return sorted(every)
    return [DRIVER_FOR_TYPE.get(record.get('type'), 'accessory')]


def fn_keys(keys: dict, pid: int):
    """The Fn key table a keyboard gets, as ``KeyService.table_for`` picks it."""
    pid_key = '{0:04x}'.format(pid)
    if pid_key in keys.get('no_translation_pids', ()):
        return 'not translated'
    name = keys.get('tables_by_pid', {}).get(pid_key, keys.get('default_table'))
    return keys.get('tables', {}).get(name, [])


def behaviour(table: RecipeTable, keys: dict, pid: int, drivers: list,
              tagged: bool = False) -> dict:
    """Everything the data makes `pid` do: name -> recipe (or setting).

    An attribute the device does not support is left out, so comparing two of
    these gives added, removed and changed directly.  With `tagged`, for when
    more than one driver is in play, names carry their driver.
    """
    out = {}
    for driver in drivers:
        tag = driver + '/' if tagged else ''
        for attribute in table.attributes(driver):
            try:
                steps, bindings = table.lookup(driver, attribute, pid)
            except NotSupported:
                continue
            except RecipeError as exc:
                out[tag + attribute] = {'error': str(exc)}
                continue
            out[tag + attribute] = {'steps': steps, 'bindings': bindings}
        # Not an attribute (those are read:/write:/probe:), but behaviour all
        # the same: which USB interface it is spoken to on.
        out[tag + 'transport'] = table.transport_params(driver, pid)
    if pid in table.kraken_pids:
        out['kraken driver'] = True
    if pid in table.blade_pids:
        out['blade laptop'] = True
    if 'kbd' in drivers and keys:
        out['fn keys'] = fn_keys(keys, pid)
    return out


def _parse_pid(text: str) -> int:
    try:
        pid = int(text, 16)
    except ValueError:
        raise UsageError('--pid takes a hex product id like 00b9, not {0!r}'.format(text)) from None
    if not 0 <= pid <= 0xFFFF:
        raise UsageError('--pid {0!r} is not a 16-bit product id'.format(text))
    return pid


def diff(base: Data, head: Data, pids: Optional[Iterable[int]] = None) -> list:
    """Every device whose behaviour or record differs between `base` and `head`.

    Each is a dict: ``pid``, ``name``, ``state`` (added, removed or changed),
    ``record`` (phrases for the record fields that changed), ``added``,
    ``removed`` and ``changed`` (names, as :func:`behaviour` gives them), and
    ``recipes`` (name -> ``{'base': ..., 'head': ...}`` for the changed ones).
    """
    base_table, head_table = _table(base.recipes), _table(head.recipes)
    base_records, head_records = _records(base.devices), _records(head.devices)
    every_driver = set(base.recipes.get('drivers', {})) | set(head.recipes.get('drivers', {}))
    wanted = sorted(set(pids) if pids is not None else set(base_records) | set(head_records))

    out = []
    for pid in wanted:
        old, new = base_records.get(pid), head_records.get(pid)
        listed = old is not None or new is not None
        # A device that is not in one version does nothing there, whatever
        # the driver defaults would say for its product id.
        in_base = old is not None or not listed
        in_head = new is not None or not listed
        # Each version by its own record: a device whose type moved to
        # another driver gets that driver's recipes, which is a change too.
        base_drivers = drivers_for(old, every_driver) if in_base else []
        head_drivers = drivers_for(new, every_driver) if in_head else []
        tagged = len(set(base_drivers) | set(head_drivers)) > 1
        before = behaviour(base_table, base.keys, pid, base_drivers, tagged) if in_base else {}
        after = behaviour(head_table, head.keys, pid, head_drivers, tagged) if in_head else {}

        added = sorted(name for name in after if name not in before)
        removed = sorted(name for name in before if name not in after)
        changed = sorted(name for name in after
                         if name in before and canonical(before[name]) != canonical(after[name]))
        if old is None and new is not None:
            state, record = 'added', []
        elif new is None and old is not None:
            state, record = 'removed', []
        else:
            state = 'changed'
            record = field_changes(old, new) if old and new else []
        if state == 'changed' and not (added or removed or changed or record):
            continue
        shown = new or old
        out.append({
            'pid': '{0:04x}'.format(pid),
            'name': shown['name'] if shown else '(no device record)',
            'type': shown.get('type') if shown else None,
            'state': state,
            'record': record,
            'added': added,
            'removed': removed,
            'changed': changed,
            'recipes': {name: {'base': before[name], 'head': after[name]} for name in changed},
        })
    return out


def global_changes(base: Data, head: Data) -> list:
    """Differences that are no one device's: driver defaults, constants, key codes."""
    lines = []
    drivers = sorted(set(base.recipes.get('drivers', {})) & set(head.recipes.get('drivers', {})))
    for driver in drivers:
        # A changed default shows on every device of the driver that has no
        # recipe of its own for the attribute; saying so here explains why.
        before = resolve_driver(base.recipes, driver)
        after = resolve_driver(head.recipes, driver)
        moved = [name for name in after
                 if 'default' in after[name] and 'default' in before.get(name, {})
                 and canonical(before[name]['default']) != canonical(after[name]['default'])]
        if moved:
            lines.append('{0} driver default changed for {1}'.format(driver, _listed(moved)))
    lines += describe('recipes.json constants', base.recipes.get('constants', {}),
                      head.recipes.get('constants', {}))
    for key in ('vendor_codes', 'report_id', 'fn_code'):
        lines += describe('keys.json ' + key, base.keys.get(key), head.keys.get(key))
    return lines


# -- reporting -------------------------------------------------------------

def _listed(names: list, limit: int = MAX_LISTED) -> str:
    if len(names) <= limit:
        return ', '.join(names)
    return '{0} and {1} more'.format(', '.join(names[:limit]), len(names) - limit)


def report(changes: list, notes: list, base_label: str) -> str:
    lines = ['Comparing {0} at {1} with the working tree'.format(DATA_DIR, base_label), '']
    for change in changes:
        kind = ' [{0}]'.format(change['type']) if change['type'] else ''
        lines.append('{0} {1}{2}'.format(change['pid'], change['name'], kind))
        if change['state'] in ('added', 'removed'):
            names = change['added'] or change['removed']
            lines.append('    device {0}{1}'.format(change['state'], '; {0} supported: {1}'.format(
                len(names), _listed(names)) if names else ''))
            lines.append('')
            continue
        if change['record']:
            lines.append('    record: ' + '; '.join(change['record']))
        for state in ('changed', 'added', 'removed'):
            if change[state]:
                lines.append('    {0}: {1}'.format(state, ', '.join(change[state])))
        lines.append('')
    if notes:
        lines.append('Not specific to one device:')
        lines += ['    ' + note for note in notes]
        lines.append('')
    count = len(changes)
    if count <= 10:
        names = ['{0} {1}'.format(change['pid'], change['name']) for change in changes]
    else:
        names = [change['pid'] for change in changes]
    lines.append('{0} device{1} changed{2}{3}'.format(
        count, '' if count == 1 else 's', ': ' if names else '', ', '.join(names)))
    return '\n'.join(lines)


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--base', metavar='REF',
                        help='the git ref to compare with (default: origin/main, else main)')
    parser.add_argument('--pid', metavar='HEX', nargs='+', action='extend', default=[],
                        help='only these product ids')
    parser.add_argument('--json', action='store_true', help='print the result as JSON')
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 1
    try:
        pids = [_parse_pid(text) for text in args.pid] or None
        ref, sha = resolve_base(args.base)
        base = load_ref(ref)
    except UsageError as exc:
        print('compare_recipes: {0}'.format(exc), file=sys.stderr)
        return 1
    head = load_worktree()
    changes = diff(base, head, pids)
    notes = global_changes(base, head)
    if args.json:
        json.dump({'base': ref, 'base_sha': sha, 'devices': changes, 'global': notes},
                  sys.stdout, indent=1)
        sys.stdout.write('\n')
    else:
        print(report(changes, notes, '{0} ({1})'.format(ref, sha[:7])))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
