"""Check that the committed device data is exactly what the generators make of upstream.

``openrazer_win/devices/data/{devices,recipes,keys}.json`` and
``docs/devices.json`` are generated from upstream OpenRazer, and
``.gitattributes`` hides their diffs on GitHub -- so a hand edit, or data made
from another upstream commit or with a stale patch, would pass review unseen.
This regenerates all four from the upstream commit ``UPSTREAM_COMMIT`` names
(``openrazer_win/_version.py``), with ``tools/upstream_patches/`` applied the
way the generators always apply them, and compares each with the committed
file after parsing both: formatting and line endings do not count, content
does.

Usage::

    python tools/check_generated.py [--upstream DIR] [--commit SHA] [--write] [--keep DIR]

``--upstream DIR``
    A clone of openrazer/openrazer to take the commit from.  It is read with
    ``git archive``, so its working tree and branch do not matter.  Defaults
    to ``$OPENRAZER_UPSTREAM``; with neither, just that one commit is fetched
    from GitHub into a scratch directory.
``--commit SHA``
    The full 40-character upstream commit; ``UPSTREAM_COMMIT`` by default.
``--write``
    Copy the regenerated files over the committed ones.  Syncing with upstream
    is ``--upstream DIR --commit NEWSHA --write``, then bumping
    ``UPSTREAM_VERSION`` and ``UPSTREAM_COMMIT`` and reviewing what changed per
    device with ``tools/compare_recipes.py``.
``--keep DIR``
    Keep the regenerated files in DIR.

Exits 0 when everything matches (or was written), 1 when anything differs or
a generator fails, and 3 when the upstream commit could not be had at all --
no git, no network, a clone without the commit -- so ``tools/verify.py`` can
tell "could not check" from "checked, and it is wrong".
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from typing import Callable, Optional

TOOLS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TOOLS)
sys.path.insert(0, ROOT)
sys.path.insert(0, TOOLS)

import upstream_source  # noqa: E402
from openrazer_win._version import UPSTREAM_COMMIT  # noqa: E402

UPSTREAM_URL = 'https://github.com/openrazer/openrazer.git'
SHA_RE = re.compile(r'^[0-9a-f]{40}$')
RAZER_VID = 0x1532

#: The exit status for "the upstream commit could not be had".
EXIT_UNAVAILABLE = 3

#: (committed file, name in the output directory, generator).  The generator
#: is ``None`` for the documentation table, built in-process from the
#: regenerated database by ``tools/build_docs_data.py``.
GENERATED = (
    ('openrazer_win/devices/data/devices.json', 'devices.json', 'extract_device_db.py'),
    ('openrazer_win/devices/data/recipes.json', 'recipes.json', 'transpile_recipes.py'),
    ('openrazer_win/devices/data/keys.json', 'keys.json', 'transpile_keys.py'),
    ('docs/devices.json', 'docs-devices.json', None),
)

#: How many lines of difference to print per file; the rest is counted.
MAX_LINES = 40
#: How many names to list in one line before counting the rest.
MAX_NAMES = 10
#: Values longer than this are said to have changed rather than printed.
MAX_VALUE = 48


class Unavailable(Exception):
    """The upstream commit could not be had: not a failed check, an impossible one."""


# -- getting upstream ------------------------------------------------------

def _git(args: list, timeout: float = 600) -> subprocess.CompletedProcess:
    # No credential prompt can be answered here, and a hung fetch should end.
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
    try:
        return subprocess.run(['git', *args], capture_output=True, env=env, timeout=timeout)
    except FileNotFoundError:
        raise Unavailable('git is not installed') from None
    except subprocess.TimeoutExpired:
        raise Unavailable('git {0} gave no answer in {1:.0f}s'.format(
            ' '.join(args[-3:]), timeout)) from None


def _last_line(raw: bytes) -> str:
    lines = [line.strip() for line in raw.decode('utf-8', 'replace').splitlines() if line.strip()]
    return lines[-1] if lines else 'no message'


def _archive(repo: str, rev: str) -> bytes:
    # With core.autocrlf off the tree is byte-for-byte the commit on every
    # platform, not CRLF on a Windows machine that converts on checkout.
    result = _git(['-C', repo, '-c', 'core.autocrlf=false', 'archive', '--format=tar', rev,
                   *upstream_source.READ_DIRS])
    if result.returncode:
        raise Unavailable('git archive {0} failed in {1}: {2}'.format(
            rev, repo, _last_line(result.stderr)))
    return result.stdout


def _extract(data: bytes, dest: str) -> None:
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        if hasattr(tarfile, 'data_filter'):
            archive.extractall(dest, filter='data')
            return
        # Python without extraction filters (3.9 before 3.9.17): refuse any
        # member that would land outside `dest`, which is all 'data' adds
        # that matters for a git archive.
        root = os.path.realpath(dest)
        for member in archive.getmembers():
            target = os.path.realpath(os.path.join(dest, member.name))
            if member.issym() or member.islnk() or not (
                    target == root or target.startswith(root + os.sep)):
                raise Unavailable('refusing to extract {0!r} from the upstream archive'.format(
                    member.name))
        archive.extractall(dest)


def export_upstream(sha: str, dest: str, clone: Optional[str], scratch: str) -> str:
    """Put the ``driver`` and ``daemon`` trees of upstream `sha` in `dest`.

    From `clone` when given, otherwise fetched from GitHub into `scratch`.
    Returns where they came from, for the log.
    """
    if clone:
        if not os.path.isdir(clone):
            raise Unavailable('{0} is not a directory'.format(clone))
        if _git(['-C', clone, 'rev-parse', '--git-dir']).returncode:
            raise Unavailable('{0} is not a git clone of openrazer/openrazer'.format(clone))
        if _git(['-C', clone, 'cat-file', '-e', sha + '^{commit}']).returncode:
            raise Unavailable('{0} does not have commit {1}; run git -C {0} fetch origin'.format(
                clone, sha))
        data = _archive(clone, sha)
        source = clone
    else:
        repo = os.path.join(scratch, 'git')
        init = _git(['init', '-q', repo])
        if init.returncode:
            raise Unavailable('git init failed: {0}'.format(_last_line(init.stderr)))
        fetch = _git(['-C', repo, 'fetch', '-q', '--depth', '1', UPSTREAM_URL, sha])
        if fetch.returncode:
            raise Unavailable('could not fetch {0} from {1}: {2}'.format(
                sha, UPSTREAM_URL, _last_line(fetch.stderr)))
        data = _archive(repo, 'FETCH_HEAD')
        source = UPSTREAM_URL
    os.makedirs(dest, exist_ok=True)
    _extract(data, dest)
    return source


# -- regenerating ----------------------------------------------------------

def notes(stderr: str) -> list:
    """The lines of a generator's stderr worth passing on.

    Which pending patches applied and which upstream has taken ("upstream
    already carries ...; delete it") are; so are warnings.  The transpiler's
    list of C constructs it does not model is the same few dozen lines on
    every run, so only its heading is kept.
    """
    kept = []
    in_list = False
    for line in stderr.splitlines():
        if not line.strip():
            continue
        if line.startswith('---'):
            in_list = True
            kept.append(line.strip())
        elif in_list and line[:1].isspace():
            continue
        else:
            in_list = False
            kept.append(line.rstrip())
    return kept


def regenerate(upstream: str, out_dir: str) -> int:
    """Run every generator on `upstream`, writing into `out_dir`; 0 on success."""
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    shown: list = []
    for _committed, name, script in GENERATED:
        out_path = os.path.join(out_dir, name)
        if script is None:
            continue
        result = subprocess.run(
            [sys.executable, os.path.join(TOOLS, script), upstream, out_path],
            cwd=ROOT, capture_output=True, encoding='utf-8', errors='replace', env=env)
        if result.returncode:
            print('{0} failed (exit {1}):'.format(script, result.returncode), file=sys.stderr)
            print((result.stdout + result.stderr).rstrip(), file=sys.stderr)
            return 1
        # The three generators apply the same patches, so say each note once.
        for line in notes(result.stderr):
            if line not in shown:
                shown.append(line)
                print(line, file=sys.stderr)
        # They write in text mode, so CRLF on Windows; the repository keeps
        # LF, and a kept or written copy should be the file it replaces.
        upstream_source._to_lf(out_path)

    import build_docs_data
    docs_out = os.path.join(out_dir, 'docs-devices.json')
    try:
        # The table asks each device what it can do, which the recipes and key
        # tables decide as much as the database: all the regenerated ones go in.
        build_docs_data.write(build_docs_data.build(os.path.join(out_dir, 'devices.json'),
                                                    os.path.join(out_dir, 'recipes.json'),
                                                    os.path.join(out_dir, 'keys.json')),
                              docs_out)
    except Exception as exc:  # noqa: BLE001 - a broken database is a failed check
        print('build_docs_data.py failed on the regenerated database: {0!r}'.format(exc),
              file=sys.stderr)
        return 1
    return 0


# -- comparing -------------------------------------------------------------

def canonical(value) -> str:
    """`value` as text that only its content decides.

    Key order and whitespace do not count; ``true`` against ``1`` does, which
    ``==`` on parsed JSON would let through.
    """
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def same(a, b) -> bool:
    return canonical(a) == canonical(b)


def _names(items: list, limit: int = MAX_NAMES) -> str:
    items = [str(item) for item in items]
    if len(items) <= limit:
        return ', '.join(items)
    return '{0} and {1} more'.format(', '.join(items[:limit]), len(items) - limit)


def _short(value) -> Optional[str]:
    text = canonical(value)
    return text if len(text) <= MAX_VALUE else None


def _scalar_list(value) -> bool:
    return isinstance(value, list) and all(
        not isinstance(item, (dict, list)) for item in value)


def _list_change(old: list, new: list) -> str:
    """``+a +b -c`` for two lists of scalars; "reordered" if only the order moved."""
    old_keys = {canonical(item) for item in old}
    new_keys = {canonical(item) for item in new}
    marks = ['+{0}'.format(item) for item in new if canonical(item) not in old_keys]
    marks += ['-{0}'.format(item) for item in old if canonical(item) not in new_keys]
    if not marks:
        return 'reordered' if len(old) == len(new) else 'duplicates changed'
    if len(marks) > MAX_NAMES:
        marks = marks[:MAX_NAMES] + ['({0} more)'.format(len(marks) - MAX_NAMES)]
    return ' '.join(marks)


def field_changes(old: dict, new: dict) -> list:
    """One short phrase per field of a record that differs between `old` and `new`."""
    out = []
    fields = list(old) + [field for field in new if field not in old]
    for field in fields:
        if field not in new:
            out.append('-{0}'.format(field))
        elif field not in old:
            shown = _short(new[field])
            out.append('+{0}'.format(field) if shown is None else '+{0} {1}'.format(field, shown))
        elif not same(old[field], new[field]):
            before, after = old[field], new[field]
            if _scalar_list(before) and _scalar_list(after):
                out.append('{0} {1}'.format(field, _list_change(before, after)))
            else:
                was, now = _short(before), _short(after)
                if was is None or now is None:
                    out.append('{0} changed'.format(field))
                else:
                    out.append('{0} {1} -> {2}'.format(field, was, now))
    return out


_MISSING = object()


def describe(name: str, old, new) -> list:
    """How one top-level value differs, in a line or two; nothing when it does not."""
    if old is _MISSING:
        return ['{0}: added'.format(name)]
    if new is _MISSING:
        return ['{0}: removed'.format(name)]
    if same(old, new):
        return []
    if isinstance(old, dict) and isinstance(new, dict):
        parts = []
        added = [key for key in new if key not in old]
        removed = [key for key in old if key not in new]
        changed = [key for key in new if key in old and not same(old[key], new[key])]
        if added:
            parts.append('added {0}'.format(_names(added)))
        if removed:
            parts.append('removed {0}'.format(_names(removed)))
        if changed:
            parts.append('changed {0}'.format(_names(changed)))
        return ['{0}: {1}'.format(name, '; '.join(parts) or 'differs')]
    if _scalar_list(old) and _scalar_list(new):
        return ['{0}: {1}'.format(name, _list_change(old, new))]
    if isinstance(old, list) and isinstance(new, list):
        return ['{0}: {1} -> {2} items, contents differ'.format(name, len(old), len(new))]
    was, now = _short(old), _short(new)
    if was is None or now is None:
        return ['{0}: changed'.format(name)]
    return ['{0}: {1} -> {2}'.format(name, was, now)]


def describe_top_level(old: dict, new: dict, skip: tuple = ()) -> list:
    lines = []
    for key in list(old) + [key for key in new if key not in old]:
        if key not in skip:
            lines += describe(key, old.get(key, _MISSING), new.get(key, _MISSING))
    return lines


def _index(rows: list, key: Callable) -> dict:
    out: dict = {}
    for row in rows:
        k = key(row)
        while k in out:         # a duplicate is kept, under a key of its own
            k = (k, 'again')
        out[k] = row
    return out


def diff_records(old_rows: list, new_rows: list, key: Callable, label: Callable) -> list:
    """Which records were added, removed or changed, and in which fields."""
    old_by = _index(old_rows, key)
    new_by = _index(new_rows, key)
    lines = []
    for k, row in new_by.items():
        if k not in old_by:
            lines.append('added {0}'.format(label(row)))
    for k, row in old_by.items():
        if k not in new_by:
            lines.append('removed {0}'.format(label(row)))
    # A sync often makes one change to many records (a method dropped from
    # every keyboard), so records that changed alike share a line.
    alike: dict = {}
    for k, row in new_by.items():
        if k in old_by and not same(old_by[k], row):
            changes = field_changes(old_by[k], row) if isinstance(row, dict) else []
            alike.setdefault('; '.join(changes) or 'differs', []).append(row)
    for change, rows in alike.items():
        if len(rows) == 1:
            lines.append('changed {0}: {1}'.format(label(rows[0]), change))
        else:
            lines.append('changed {0} records ({1}): {2}'.format(
                len(rows), _names([label(row).split(' ', 1)[0] for row in rows]), change))
    if not lines and not same(old_rows, new_rows):
        lines.append('the same records, in a different order')
    return lines


def _device_key(record) -> tuple:
    return (record.get('vid'), record.get('pid')) if isinstance(record, dict) else (record,)


def device_label(record: dict) -> str:
    vid, pid = record.get('vid'), record.get('pid')
    text = '{0:04x}'.format(pid) if isinstance(pid, int) else str(pid)
    if isinstance(vid, int) and vid != RAZER_VID:
        text = '{0:04x}:{1}'.format(vid, text)
    return '{0} {1}'.format(text, record.get('name', '?'))


def diff_devices(old: dict, new: dict) -> list:
    lines = describe_top_level(old, new, skip=('devices',))
    return lines + diff_records(old.get('devices', []), new.get('devices', []),
                                _device_key, device_label)


def diff_docs(old: dict, new: dict) -> list:
    lines = describe_top_level(old, new, skip=('devices',))
    return lines + diff_records(
        old.get('devices', []), new.get('devices', []),
        lambda row: row.get('p') if isinstance(row, dict) else canonical(row),
        lambda row: '{0} {1}'.format(row.get('p', '?'), row.get('n', '?')))


def resolve_driver(payload: dict, driver: str) -> dict:
    """A driver's attributes with pool references replaced by the recipes they name.

    The pool is deduplicated and numbered in the order recipes are met, so one
    new recipe renumbers everything after it; what matters is the recipe each
    attribute and product id ends up with.
    """
    pool = payload.get('pool', [])

    def recipe(ref):
        if isinstance(ref, int) and 0 <= ref < len(pool):
            return pool[ref]
        return {'missing pool entry': ref}

    out = {}
    for attribute, entry in (payload.get('drivers', {}).get(driver) or {}).items():
        if isinstance(entry, dict) and 'default' in entry:
            out[attribute] = {
                'default': recipe(entry['default']),
                'pids': {pid: recipe(ref) for pid, ref in (entry.get('pids') or {}).items()},
            }
        else:
            out[attribute] = entry
    return out


#: Stands in for "no recipe of its own" when comparing per-pid recipes.
_MISSING_RECIPE = {'no recipe of its own': True}


def _attribute_change(old: dict, new: dict) -> str:
    """Where in one attribute's entry the difference is: its default, which pids."""
    if 'default' not in old or 'default' not in new:
        return 'alias' if 'alias' in old or 'alias' in new else 'entry'
    parts = []
    if not same(old['default'], new['default']):
        parts.append('default')
    old_pids, new_pids = old.get('pids', {}), new.get('pids', {})
    pids = sorted(pid for pid in set(old_pids) | set(new_pids)
                  if not same(old_pids.get(pid, _MISSING_RECIPE),
                              new_pids.get(pid, _MISSING_RECIPE)))
    if pids:
        parts.append('pids {0}'.format(_names(pids, 6)))
    return ', '.join(parts) or 'entry'


def diff_recipes(old: dict, new: dict) -> list:
    lines = describe_top_level(old, new, skip=('drivers', 'pool', 'transport'))
    old_drivers, new_drivers = old.get('drivers', {}), new.get('drivers', {})
    drivers_same = True
    for driver in list(old_drivers) + [d for d in new_drivers if d not in old_drivers]:
        if driver not in new_drivers:
            lines.append('drivers.{0}: removed'.format(driver))
            drivers_same = False
            continue
        if driver not in old_drivers:
            lines.append('drivers.{0}: added, {1} attributes'.format(
                driver, len(new_drivers[driver])))
            drivers_same = False
            continue
        before, after = resolve_driver(old, driver), resolve_driver(new, driver)
        added = [a for a in after if a not in before]
        removed = [a for a in before if a not in after]
        # Grouped by where they changed, which is mostly "for these new pids".
        changed: dict = {}
        for attribute in after:
            if attribute in before and not same(before[attribute], after[attribute]):
                where = _attribute_change(before[attribute], after[attribute])
                changed.setdefault(where, []).append(attribute)
        if added or removed or changed:
            drivers_same = False
        if added:
            lines.append('drivers.{0}: added {1}'.format(driver, _names(added)))
        if removed:
            lines.append('drivers.{0}: removed {1}'.format(driver, _names(removed)))
        for where, attributes in changed.items():
            lines.append('drivers.{0}: changed {1} ({2})'.format(
                driver, _names(attributes, 6), where))
    if not same(old.get('pool'), new.get('pool')):
        if drivers_same and same(old_drivers, new_drivers):
            lines.append('pool: differs, but no attribute uses it differently')
        elif drivers_same:
            lines.append('pool: renumbered; every attribute resolves to the same recipes')
        else:
            lines.append('pool: {0} -> {1} recipes'.format(
                len(old.get('pool') or []), len(new.get('pool') or [])))
    old_transport, new_transport = old.get('transport', {}), new.get('transport', {})
    for driver in list(old_transport) + [d for d in new_transport if d not in old_transport]:
        before = old_transport.get(driver, _MISSING)
        after = new_transport.get(driver, _MISSING)
        if before is _MISSING or after is _MISSING or not (
                isinstance(before, dict) and isinstance(after, dict)):
            lines += describe('transport.{0}'.format(driver), before, after)
            continue
        for key in list(before) + [k for k in after if k not in before]:
            lines += describe('transport.{0}.{1}'.format(driver, key),
                              before.get(key, _MISSING), after.get(key, _MISSING))
    return lines


def diff_keys(old: dict, new: dict) -> list:
    return describe_top_level(old, new)


#: Committed file -> how to describe a difference in it.
DESCRIBERS = {
    'openrazer_win/devices/data/devices.json': diff_devices,
    'openrazer_win/devices/data/recipes.json': diff_recipes,
    'openrazer_win/devices/data/keys.json': diff_keys,
    'docs/devices.json': diff_docs,
}


def summarize(path: str, old, new) -> list:
    """Readable lines on how `new` differs from `old`; empty when they are the same."""
    if same(old, new):
        return []
    describer = DESCRIBERS.get(path)
    if describer is None or not isinstance(old, dict) or not isinstance(new, dict):
        lines = describe('content', old, new)
    else:
        lines = describer(old, new) or ['differs, in a way not described here']
    if len(lines) > MAX_LINES:
        rest = len(lines) - MAX_LINES
        lines = lines[:MAX_LINES] + ['... and {0} more lines (--keep DIR to see the files)'.format(
            rest)]
    return lines


def _load_json(path: str):
    with open(path, encoding='utf-8') as handle:
        return json.load(handle)


def compare(out_dir: str) -> list:
    """Print how each regenerated file compares; return the committed paths that differ."""
    drift = []
    for committed, name, _script in GENERATED:
        fresh = _load_json(os.path.join(out_dir, name))
        try:
            current = _load_json(os.path.join(ROOT, committed))
        except (OSError, ValueError) as exc:
            print('DIFFERS  {0}\n    cannot read the committed file: {1}'.format(committed, exc))
            drift.append(committed)
            continue
        lines = summarize(committed, current, fresh)
        if lines:
            drift.append(committed)
            print('DIFFERS  {0}'.format(committed))
            for line in lines:
                print('    ' + line)
        else:
            print('ok       {0}'.format(committed))
    return drift


def write_back(out_dir: str, paths: list) -> None:
    for committed, name, _script in GENERATED:
        if committed in paths:
            target = os.path.join(ROOT, committed)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(out_dir, name), target)
            print('wrote {0}'.format(committed))


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--upstream', metavar='DIR', default=os.environ.get('OPENRAZER_UPSTREAM'),
                        help='a clone of openrazer/openrazer (default: $OPENRAZER_UPSTREAM, '
                             'else fetch from GitHub)')
    parser.add_argument('--commit', metavar='SHA', default=UPSTREAM_COMMIT,
                        help='the upstream commit (default: UPSTREAM_COMMIT)')
    parser.add_argument('--write', action='store_true',
                        help='copy the regenerated files over the committed ones')
    parser.add_argument('--keep', metavar='DIR', help='keep the regenerated files in DIR')
    args = parser.parse_args(argv)
    sha = args.commit.strip().lower()
    if not SHA_RE.match(sha):
        parser.error('--commit takes a full 40-character hex SHA, not {0!r}'.format(args.commit))

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='openrazer-check-') as work:
        try:
            source = export_upstream(sha, os.path.join(work, 'upstream'), args.upstream, work)
        except Unavailable as exc:
            print('cannot check the generated data: {0}'.format(exc), file=sys.stderr)
            return EXIT_UNAVAILABLE
        print('regenerating from openrazer {0} ({1})'.format(sha[:12], source))
        sys.stdout.flush()
        out_dir = os.path.abspath(args.keep) if args.keep else os.path.join(work, 'out')
        os.makedirs(out_dir, exist_ok=True)
        if regenerate(os.path.join(work, 'upstream'), out_dir):
            return 1
        sys.stderr.flush()
        drift = compare(out_dir)
        if args.keep:
            print('kept the regenerated files in {0}'.format(out_dir))
        if args.write:
            write_back(out_dir, drift)

    print('took {0:.1f}s'.format(time.monotonic() - started))
    if args.write:
        if sha != UPSTREAM_COMMIT:
            print('\nNow, in openrazer_win/_version.py, set UPSTREAM_COMMIT = {0!r} and end '
                  'UPSTREAM_VERSION with +{1}; then run python tools/build_docs_data.py, so '
                  'docs/devices.json names the new version.'.format(sha, sha[:7]))
        if drift:
            print('Review what changed per device with: python tools/compare_recipes.py')
        return 0
    if drift:
        print('\nThe committed data is not what the generators make of openrazer {0}. Never '
              'edit it by hand: if a generator or tools/upstream_patches/ changed on purpose, '
              'run python tools/check_generated.py --write and commit the result.'.format(sha[:12]))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
