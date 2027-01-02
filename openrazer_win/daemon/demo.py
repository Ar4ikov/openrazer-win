"""Emulated hardware, so the daemon, CLI and tray can be tried without a device."""
from __future__ import annotations

from ..devices.database import get_database
from ..devices.recipes import get_recipes
from ..hid.fake import FakeHidBackend, FakeLibusb, FakeRazerDevice
from ..protocol import (
    barracuda, blackshark, blackshark_v2pro, blackshark_v3, blackshark_v3x, kraken_v3,
)

#: Two keyboards, a mouse, a mousepad and a headset that has settings rather
#: than lights -- enough to exercise every code path.  The Huntsman V2 Tenkeyless
#: is here for keyswitch optimization, which the BlackWidow does not have.
DEMO_DEVICES = (0x0203, 0x0078, 0x0C00, blackshark.PID_WIRELESS, 0x026B)


def build_demo_backend(product_ids=DEMO_DEVICES, filtered=(), database=None,
                       recipes=None) -> FakeHidBackend:
    """`filtered`: product ids libusb-win32's filter driver is emulated on.

    `database` and `recipes` default to the bundled ones; ``tools/build_docs_data.py``
    passes freshly regenerated ones."""
    database = database or get_database()
    recipes = recipes or get_recipes()
    backend = FakeHidBackend(libusb=FakeLibusb(filtered))
    for index, pid in enumerate(product_ids):
        meta = database.get(0x1532, pid)
        if meta is None:
            continue
        params = recipes.transport_params(meta.driver, meta.pid)
        # A Kraken takes output reports on its own collection, on interface 3.
        kraken = pid in recipes.kraken_pids
        backend.add(FakeRazerDevice(
            pid, meta.name, interface=3 if kraken else params.get('index') or 0,
            serial='DEMO{0:012d}'.format(index + 1),
            argb=meta.driver == 'accessory', kraken=kraken,
            # Keyboards expose the vendor collection their macro keys report on.
            keys=meta.driver == 'kbd',
            headset=(pid in blackshark.PRODUCT_IDS or pid in blackshark_v3x.PRODUCT_IDS
                     or pid in blackshark_v3.PRODUCT_IDS or pid in kraken_v3.PRODUCT_IDS
                     or pid in barracuda.PRODUCT_IDS or pid in blackshark_v2pro.PRODUCT_IDS)))
    return backend
