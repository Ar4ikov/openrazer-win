"""Regenerate ``docs/devices.json``, the table the documentation site renders.

Keeps the published device list in step with the bundled database without
shipping the full record (methods, recipes) to every page load.
"""
from __future__ import annotations

import json
import os
import sys
from typing import Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from openrazer_win._version import UPSTREAM_VERSION  # noqa: E402
from openrazer_win.devices import get_database  # noqa: E402
from openrazer_win.devices.database import _load  # noqa: E402

OUT_PATH = os.path.join(ROOT, 'docs', 'devices.json')


def build(devices_path: Optional[str] = None) -> dict:
    """The table, from the bundled database or from the ``devices.json`` at `devices_path`.

    ``tools/check_generated.py`` passes a freshly regenerated database, to see
    whether the committed table is still the one it gives.
    """
    database = get_database() if devices_path is None else _load(devices_path)
    rows = []
    for entry in database:
        rows.append({
            'n': entry.name,
            'p': '{0:04x}'.format(entry.pid),
            't': entry.type,
            'm': list(entry.matrix_dims) if entry.matrix_dims else None,
            'd': entry.dpi_max,
            'b': 'get_battery' in entry.methods,
            'i': entry.image or '',
        })
    rows.sort(key=lambda row: (row['t'], row['n']))

    return {
        'generated_from': 'openrazer {0}'.format(UPSTREAM_VERSION),
        'count': len(rows),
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
