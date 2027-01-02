"""Regenerate ``docs/devices.json``, the table the documentation site renders.

The table says what each device can do the way Studio sees it: every device in
the bundled database is built on the emulator and asked for its capabilities,
the same report the daemon hands Studio.  So a recipe, a hand-ported protocol
or a capability rule that changes what a device offers changes the table too,
and ``tools/check_generated.py`` catches a table nobody regenerated.

Alongside, each row says where its protocol comes from (upstream OpenRazer, an
open upstream pull request, or this project's own work) and what owners of the
device have reported (``tools/hardware_reports.py``, kept by hand).

Nothing here touches the user's data: the emulated devices keep their state in
a scratch folder that is removed afterwards.
"""
from __future__ import annotations

import glob
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import types
from typing import Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hardware_reports import REPORTS  # noqa: E402
from extract_device_db import LOCAL_DEVICES  # noqa: E402

from openrazer_win._version import UPSTREAM_VERSION  # noqa: E402
from openrazer_win.core.ble_device import BleDevice  # noqa: E402
from openrazer_win.core.manager import WINDOWS_UNREACHABLE, DeviceManager  # noqa: E402
from openrazer_win.core.persistence import Persistence  # noqa: E402
from openrazer_win.daemon.demo import build_demo_backend  # noqa: E402
from openrazer_win.devices import get_database, get_recipes  # noqa: E402
from openrazer_win.devices.database import _load  # noqa: E402
from openrazer_win.devices.recipes import RecipeTable  # noqa: E402
from openrazer_win.keys.codes import MACRO_KEYS, MACRO_TARGETS  # noqa: E402
from openrazer_win.keys.service import BOARD_MACRO_KEYS, load_key_data  # noqa: E402

OUT_PATH = os.path.join(ROOT, 'docs', 'devices.json')
PATCHES = os.path.join(ROOT, 'tools', 'upstream_patches')

#: Effects in the order the site lists them; a zone's effects are indices into this.
EFFECTS = ('static', 'spectrum', 'wave', 'wheel', 'reactive', 'ripple', 'breath_single',
           'breath_dual', 'breath_triple', 'breath_random', 'starlight_single',
           'starlight_dual', 'starlight_random', 'blinking', 'on', 'none', 'custom')

#: Short names of the settings a device has beyond lighting, DPI, poll rate and battery.
FEATURES = (
    ('stages', lambda c: c.get('dpi_stages')),
    ('dpi_steps', lambda c: bool(c.get('dpi_choices'))),
    ('onboard', lambda c: c.get('onboard_buttons')),
    ('scroll', lambda c: c.get('scroll_mode') or c.get('scroll_acceleration')
     or c.get('scroll_smart_reel')),
    ('wheel', lambda c: bool(c.get('scroll_wheel'))),
    ('sensor', lambda c: bool(c.get('sensor'))),
    ('game_mode', lambda c: c.get('game_mode')),
    ('idle', lambda c: c.get('idle_time')),
    ('layout', lambda c: c.get('keyboard_layout')),
    ('keyswitch', lambda c: c.get('keyswitch_optimization')),
    ('sidetone', lambda c: bool((c.get('audio') or {}).get('sidetone_max'))),
    ('equalizer', lambda c: bool((c.get('audio') or {}).get('equalizer_presets'))),
    ('ear_colours', lambda c: c.get('zone_colours')),
    ('layers', lambda c: c.get('software_effects')),
)

#: An added product id in an upstream pull request's patch: ``USB_PID = 0x00E2``.
_PATCH_PID = re.compile(r'^\+\s*USB_PID\s*=\s*0x([0-9A-Fa-f]{4})\s*$', re.MULTILINE)


def own_patches() -> set:
    """Product ids added by this project's own patches, ``zz-local-*.patch``."""
    found = set()
    for path in glob.glob(os.path.join(PATCHES, 'zz-local-*.patch')):
        with open(path, encoding='utf-8') as handle:
            found.update(int(pid, 16) for pid in _PATCH_PID.findall(handle.read()))
    return found


def upstream_prs() -> dict:
    """Product id -> number of the open upstream pull request it comes from.

    Each ``openrazer-NNNN-*.patch`` in ``tools/upstream_patches`` is that pull
    request.
    """
    found = {}
    for path in sorted(glob.glob(os.path.join(PATCHES, 'openrazer-*.patch'))):
        number = re.match(r'openrazer-(\d+)-', os.path.basename(path))
        if not number:
            continue
        with open(path, encoding='utf-8') as handle:
            for pid in _PATCH_PID.findall(handle.read()):
                found[int(pid, 16)] = int(number.group(1))
    return found


def devices(database, recipes) -> dict:
    """Product id -> the device the daemon would build, on the emulator."""
    scratch = tempfile.mkdtemp(prefix='openrazer-docs-')
    logger = logging.getLogger('openrazer_win')
    level, logger.level = logger.level, logging.CRITICAL
    try:
        persistence = Persistence(os.path.join(scratch, 'persistence.json'))
        pids = [entry.pid for entry in database if not entry.is_bluetooth]
        backend = build_demo_backend(pids, filtered=tuple(WINDOWS_UNREACHABLE),
                                     database=database, recipes=recipes)
        manager = DeviceManager(backend=backend, persistence=persistence, database=database,
                                recipes=recipes, bluetooth=False, libusb=backend.libusb)
        found = {}
        for device in manager.scan(sweep_bluetooth=False):
            device.capabilities()      # asked now, while the scratch folder is there
            found.setdefault(device.info.pid, device)
        for entry in database:
            if entry.is_bluetooth:
                # Its capabilities come from what it is, not from a radio; the
                # address only names the transport, which the table leaves out.
                radio = types.SimpleNamespace(address=0)
                found[entry.pid] = BleDevice(entry, radio, persistence)
                found[entry.pid].capabilities()
        return found
    finally:
        logger.level = level
        shutil.rmtree(scratch, ignore_errors=True)


def lighting(caps: dict) -> Optional[dict]:
    """How the device lights: per key, per LED, by zone, or not at all."""
    zones = caps.get('zones') or {}
    if not zones:
        return None
    effects = {}
    for zone, zone_caps in sorted(zones.items()):
        effects[zone] = [EFFECTS.index(name) for name in zone_caps['effects'] if name in EFFECTS]
    dims = caps.get('matrix_dimensions')
    brightness = any(z.get('brightness') for z in zones.values())
    colour = any(set(z['effects']) - {'none', 'on', 'custom'} for z in zones.values())
    if caps.get('custom_frame') and dims and dims[0] * dims[1] > 1:
        kind = 'keys' if caps['type'] in ('keyboard', 'keypad') and dims[0] > 1 else 'leds'
    elif colour:
        kind = 'zones'
    elif brightness and not any('on' in z['effects'] for z in zones.values()):
        # A single-colour backlight: how bright is all there is to set.
        kind = 'brightness'
    else:
        kind = 'onoff'
    light = {'k': kind, 'z': effects}
    if kind in ('keys', 'leds'):
        light['m'] = list(dims)
    if brightness:
        light['br'] = True
    return light


def macro_keys(entry, device, keys: dict) -> list:
    """The keys of its own a keyboard has for macros, found as the daemon finds them.

    Upstream marks some boards as having M1-M5; others have them only in their
    key table, or in ``BOARD_MACRO_KEYS`` where upstream says nothing (see
    ``KeyService.macro_keys``).  A mouse's side buttons are left out: every
    mouse has those, and they are bound on the PC.
    """
    if entry.type == 'mouse':
        return []
    found = []
    if entry.dedicated_macro_keys:
        found.extend(['M1', 'M2', 'M3', 'M4', 'M5'])
    found.extend(BOARD_MACRO_KEYS.get(entry.pid, ()))
    pid = '{0:04x}'.format(entry.pid)
    if (getattr(device, 'driver', None) == 'kbd' and entry.driver_mode
            and pid not in keys.get('no_translation_pids', ())):
        table = keys['tables'].get(keys['tables_by_pid'].get(pid, keys['default_table']), [])
        found.extend(MACRO_TARGETS[target] for _, target in table if target in MACRO_TARGETS)
    order = list(MACRO_KEYS.values())
    unique = sorted(set(found), key=lambda k: order.index(k) if k in order else len(order))
    return unique


def origin(entry, prs: dict, local: set) -> dict:
    """Where the device's protocol comes from."""
    if entry.pid in prs:
        return {'o': 'pr', 'u': prs[entry.pid]}
    if entry.pid in local:
        return {'o': 'local'}
    return {'o': 'upstream'}


def row(entry, device, prs: dict, local: set, keys: dict) -> dict:
    caps = device.capabilities()
    out = {'n': entry.name, 'p': '{0:04x}'.format(entry.pid), 't': entry.type}
    light = lighting(caps)
    if light:
        out['l'] = light
    if caps.get('dpi'):
        out['d'] = caps.get('max_dpi')
    if caps.get('poll_rate') and caps.get('supported_poll_rates'):
        out['r'] = max(caps['supported_poll_rates'])
    if caps.get('battery'):
        out['b'] = True
    features = [name for name, has in FEATURES if has(caps)]
    macro = macro_keys(entry, device, keys)
    if macro:
        out['k'] = macro
    if features:
        out['f'] = features
    notes = []
    if entry.is_bluetooth:
        notes.append('bluetooth')
    if entry.pid in WINDOWS_UNREACHABLE:
        notes.append('filter_driver')
    if caps.get('readback') is False:
        notes.append('set_only')
    if notes:
        out['x'] = notes
    out.update(origin(entry, prs, local))
    report = REPORTS.get(entry.pid)
    if report:
        out['s'] = report['status']
        out['i'] = list(report['refs'])
        if report.get('note'):
            out['sn'] = report['note']
    return out


def build(devices_path: Optional[str] = None, recipes_path: Optional[str] = None,
          keys_path: Optional[str] = None) -> dict:
    """The table, from the bundled data or from the ``devices.json``, ``recipes.json``
    and ``keys.json`` given.

    ``tools/check_generated.py`` passes freshly regenerated files, to see
    whether the committed table is still the one they give.
    """
    database = get_database() if devices_path is None else _load(devices_path)
    if recipes_path is None:
        recipes = get_recipes()
    else:
        with open(recipes_path, encoding='utf-8') as handle:
            recipes = RecipeTable(json.load(handle))
    if keys_path is None:
        keys = load_key_data()
    else:
        with open(keys_path, encoding='utf-8') as handle:
            keys = json.load(handle)
    found = devices(database, recipes)
    prs = upstream_prs()
    local = {int(device['pid']) for device in LOCAL_DEVICES} | own_patches()
    rows = [row(entry, found[entry.pid], prs, local, keys) for entry in database]
    rows.sort(key=lambda item: (item['t'], item['n']))

    statuses: dict = {}
    for item in rows:
        statuses[item.get('s', 'untested')] = statuses.get(item.get('s', 'untested'), 0) + 1
    return {
        'generated_from': 'openrazer {0}'.format(UPSTREAM_VERSION),
        'count': len(rows),
        # Distinct transpiled recipes: the site says how many programs the C became.
        'recipes': len(recipes._pool),
        'statuses': dict(sorted(statuses.items())),
        'effects': list(EFFECTS),
        'devices': rows,
    }


def write(payload: dict, out_path: str = OUT_PATH) -> None:
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'w', encoding='utf-8', newline='\n') as handle:
        json.dump(payload, handle, separators=(',', ':'), ensure_ascii=False)
        handle.write('\n')


def main() -> int:
    payload = build()
    write(payload)
    print('wrote {0}: {1} devices'.format(OUT_PATH, payload['count']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
