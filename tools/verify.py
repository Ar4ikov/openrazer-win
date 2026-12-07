"""Run the checks CI runs, locally, with one summary at the end.

Each stage is a list of commands run from a fixed directory:

``python``
    ``ruff check .``, ``pytest -q`` and ``tools/simulate_devices.py``.
``data``
    ``tools/check_generated.py``: the generated device data is what the
    generators make of the pinned upstream commit.  Needs a clone of upstream
    (``--upstream DIR`` or ``$OPENRAZER_UPSTREAM``) or the network; with
    neither it is skipped, not failed.
``studio``
    ``studio/tools/check_translations.py``, then clippy and the tests of the
    Studio workspace.
``gui``
    clippy and the tests of the classic control panel.

The Rust stages are skipped when ``cargo`` is not on PATH.  Output is captured:
while it runs, one line per command; at the end, a table of every command's
result and time, then the last lines of each failure's output -- short enough
to read in a terminal, or for an agent to act on.

Usage::

    python tools/verify.py [--only python,data,studio,gui] [--fast] [--keep-going]
                           [--upstream DIR]

``--only``        the stages to run, comma-separated (default: all of them)
``--fast``        leave out the tests marked slow
``--keep-going``  run every stage even after one has failed; by default the
                  stage that fails is finished and the ones after it are not run
``--upstream``    a clone of openrazer/openrazer, for the data stage

Exits 1 if anything failed, 0 otherwise (skipped stages do not fail the run).
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from typing import List, NamedTuple, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable

STAGES = ('python', 'data', 'studio', 'gui')
#: Lines of a failed command's output to show.
TAIL = 60
#: ``tools/check_generated.py``'s exit status for "could not get upstream".
UNAVAILABLE = 3


class Command(NamedTuple):
    label: str          # how it is shown: the command as one would type it
    argv: List[str]
    cwd: str


class Result(NamedTuple):
    stage: str
    label: str
    status: str         # PASSED, FAILED, SKIPPED or NOT RUN
    seconds: float
    note: str = ''
    output: str = ''


def commands(stage: str, fast: bool, upstream: Optional[str]) -> list:
    if stage == 'python':
        pytest = [PY, '-m', 'pytest', '-q'] + (['-m', 'not slow'] if fast else [])
        return [
            Command('ruff check .', [PY, '-m', 'ruff', 'check', '.'], ROOT),
            Command('pytest -q' + (' -m "not slow"' if fast else ''), pytest, ROOT),
            Command('python tools/simulate_devices.py',
                    [PY, os.path.join('tools', 'simulate_devices.py')], ROOT),
        ]
    if stage == 'data':
        extra = ['--upstream', upstream] if upstream else []
        return [Command('python tools/check_generated.py' + ''.join(' ' + a for a in extra),
                        [PY, os.path.join('tools', 'check_generated.py')] + extra, ROOT)]
    if stage == 'studio':
        studio = os.path.join(ROOT, 'studio')
        return [
            Command('python tools/check_translations.py',
                    [PY, os.path.join('tools', 'check_translations.py')], studio),
            Command('cargo clippy --workspace --all-targets --locked -- -D warnings',
                    ['cargo', 'clippy', '--workspace', '--all-targets', '--locked', '--',
                     '-D', 'warnings'], studio),
            Command('cargo test --workspace --locked',
                    ['cargo', 'test', '--workspace', '--locked'], studio),
        ]
    if stage == 'gui':
        gui = os.path.join(ROOT, 'gui')
        return [
            Command('cargo clippy --locked -- -D warnings',
                    ['cargo', 'clippy', '--locked', '--', '-D', 'warnings'], gui),
            Command('cargo test --locked', ['cargo', 'test', '--locked'], gui),
        ]
    raise ValueError(stage)


def skip_reason(stage: str) -> Optional[str]:
    """Why a stage cannot run on this machine at all, if it cannot."""
    if stage in ('studio', 'gui') and shutil.which('cargo') is None:
        return 'cargo is not on PATH'
    return None


def run(stage: str, command: Command) -> Result:
    print('[{0}] {1}'.format(stage, command.label), flush=True)
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    started = time.monotonic()
    try:
        proc = subprocess.run(command.argv, cwd=command.cwd, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, encoding='utf-8', errors='replace')
    except OSError as exc:
        return Result(stage, command.label, 'FAILED', time.monotonic() - started,
                      'could not start', str(exc))
    seconds = time.monotonic() - started
    output = proc.stdout or ''
    if proc.returncode == 0:
        return Result(stage, command.label, 'PASSED', seconds, output=output)
    if stage == 'data' and proc.returncode == UNAVAILABLE:
        # No upstream to compare with is not a failed comparison; say why.
        lines = [line for line in output.splitlines() if line.strip()]
        return Result(stage, command.label, 'SKIPPED', seconds,
                      lines[-1] if lines else 'upstream unavailable', output)
    return Result(stage, command.label, 'FAILED', seconds,
                  'exit {0}'.format(proc.returncode), output)


def table(results: list) -> str:
    headers = ('STAGE', 'COMMAND', 'RESULT', 'SECONDS')
    rows = [(r.stage, r.label, r.status, '{0:.1f}'.format(r.seconds)) for r in results]
    widths = [max(len(row[i]) for row in rows + [headers]) for i in range(3)]
    lines = []
    for row, result in zip([headers] + rows, [None] + results):
        line = '{0:<{w0}}  {1:<{w1}}  {2:<{w2}}  {3:>7}'.format(
            *row, w0=widths[0], w1=widths[1], w2=widths[2])
        if result is not None and result.note and result.status != 'FAILED':
            line += '  ({0})'.format(result.note)
        lines.append(line.rstrip())
    return '\n'.join(lines)


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--only', metavar='STAGES', default=','.join(STAGES),
                        help='comma-separated stages: {0}'.format(', '.join(STAGES)))
    parser.add_argument('--fast', action='store_true', help='leave out tests marked slow')
    parser.add_argument('--keep-going', action='store_true',
                        help='run every stage even after one fails')
    parser.add_argument('--upstream', metavar='DIR',
                        help='a clone of openrazer/openrazer for the data stage')
    args = parser.parse_args(argv)
    wanted = [name.strip() for name in args.only.split(',') if name.strip()]
    unknown = [name for name in wanted if name not in STAGES]
    if unknown or not wanted:
        parser.error('--only takes {0}; not {1}'.format(', '.join(STAGES), ', '.join(unknown)))
    # The order is CI's, whatever order --only names them in.
    stages = [name for name in STAGES if name in wanted]
    # A failure's output can carry characters a Windows console's code page
    # has no glyph for; printing it must not be what fails.
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='replace')

    results: list = []
    failed_stage = None
    for stage in stages:
        if failed_stage is not None and not args.keep_going:
            results.append(Result(stage, '-', 'NOT RUN', 0.0,
                                  'after {0} failed'.format(failed_stage)))
            continue
        reason = skip_reason(stage)
        if reason:
            print('[{0}] skipped: {1}'.format(stage, reason), flush=True)
            results.append(Result(stage, '-', 'SKIPPED', 0.0, reason))
            continue
        # The rest of a failing stage still runs: its commands do not depend
        # on each other, and all of a stage's failures are worth seeing at once.
        for command in commands(stage, args.fast, args.upstream):
            result = run(stage, command)
            results.append(result)
            if result.status == 'FAILED' and failed_stage is None:
                failed_stage = stage

    print()
    print(table(results))
    failures = [r for r in results if r.status == 'FAILED']
    for result in failures:
        lines = result.output.rstrip().splitlines()
        shown = lines[-TAIL:]
        print('\n--- {0}: {1} ({2}){3} ---'.format(
            result.stage, result.label, result.note,
            ', last {0} of {1} lines'.format(TAIL, len(lines)) if len(lines) > TAIL else ''))
        print('\n'.join(shown))
    print('\n{0}: {1} passed, {2} failed, {3} skipped, {4} not run'.format(
        'FAILED' if failures else 'OK',
        sum(r.status == 'PASSED' for r in results), len(failures),
        sum(r.status == 'SKIPPED' for r in results),
        sum(r.status == 'NOT RUN' for r in results)))
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
