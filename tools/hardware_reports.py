"""What owners of a device have reported about it on Windows, kept by hand.

``tools/build_docs_data.py`` puts this into ``docs/devices.json``, where the
documentation site shows it next to the device.  Everything else in that table
is generated; this is the one part a person writes, because only a person
with the device can say it works.

A device is listed only when its owner said so in an issue or a pull request,
and the entry names where.  The maintainer's own tests on the emulator do not
count.  When a reporter confirms a fix, add or update their device here in the
same change that closes the issue.

``status`` is one of:

- ``works``: the owner says it works.
- ``partly``: some of it works; ``note`` says what does not, or is unchecked.
- ``pending``: a fix shipped and the owner has not said yet.
- ``no``: it cannot work through Windows' HID stack; ``note`` says why.
"""
from __future__ import annotations

#: Product id -> {status, refs (issue and PR numbers), note (short, English)}.
REPORTS: dict = {
    # -- works ---------------------------------------------------------------
    0x0099: {'status': 'works', 'refs': (23, 27, 60),  # Basilisk V3
             'note': 'Onboard buttons, profiles and lighting checked by two owners.'},
    0x00E2: {'status': 'works', 'refs': (31, 38, 41),  # Basilisk V4 Pro, cable
             'note': 'Lighting, DPI stages, polling, sensor and scroll wheel, on the cable '
                     'and the receiver.'},
    0x00E3: {'status': 'works', 'refs': (31, 38, 41),  # Basilisk V4 Pro, receiver
             'note': 'Lighting, DPI stages, polling, sensor and scroll wheel, on the cable '
                     'and the receiver.'},
    0x028D: {'status': 'works', 'refs': (19,),  # BlackWidow V4 Pro
             'note': "The dial's rotation can't be bound: Windows sees it as plain scrolling."},
    0x025A: {'status': 'works', 'refs': (36, 38),  # BlackWidow V3 Pro, cable
             'note': 'Checked on the cable; the 2.4 GHz receiver was not.'},
    0x057C: {'status': 'works', 'refs': (17,)},  # BlackShark V3 X HyperSpeed, cable
    0x057D: {'status': 'works', 'refs': (17,)},  # BlackShark V3 X HyperSpeed, receiver
    0x1021: {'status': 'works', 'refs': (25,)},  # BlackShark V3 X for PlayStation, receiver
    0x1022: {'status': 'works', 'refs': (25,)},  # BlackShark V3 X for PlayStation, cable
    0x0552: {'status': 'works', 'refs': (21, 57),  # Barracuda X (2022)
             'note': 'The receiver can go quiet after a long idle; the 1.7.4 fix waits for '
                     'a check.'},
    0x00A4: {'status': 'works', 'refs': (22, 80),  # Mouse Dock Pro
             'note': 'A contributor checked it with a Basilisk V3 Pro paired to it.'},
    0x00AB: {'status': 'works', 'refs': (59, 80),  # Basilisk V3 Pro, receiver
             'note': 'Through a Mouse Dock Pro too: battery, DPI and lighting.'},
    0x02C9: {'status': 'works', 'refs': (69, 70),  # BlackWidow V4 Low-profile HyperSpeed, receiver
             'note': 'Checked by a contributor on their own keyboard.'},
    0x007B: {'status': 'works', 'refs': (24,)},  # Viper Ultimate, receiver
    0x005F: {'status': 'works', 'refs': (20,)},  # DeathAdder 2000
    0x0016: {'status': 'works', 'refs': (29,),  # DeathAdder 3.5G
             'note': 'Through the libusb-win32 filter driver, which Studio installs.'},
    0x025D: {'status': 'works', 'refs': (40,)},  # Ornata V2
    0x026B: {'status': 'works', 'refs': (16,),  # Huntsman V2 Tenkeyless
             'note': 'Checked by a contributor on their own keyboard.'},

    # -- partly ----------------------------------------------------------------
    0x0565: {'status': 'partly', 'refs': (5, 7, 87),  # BlackShark V2 HyperSpeed, receiver
             'note': "Hearing your own voice did not work; the 1.8.1 fix waits for a check."},
    0x00E6: {'status': 'partly', 'refs': (86,),  # Viper V4 Pro, receiver
             'note': "Sensor, buttons and receiver read on a contributor's mouse; changing them "
                     'waits for a check.'},
    0x00B9: {'status': 'partly', 'refs': (60,),  # Basilisk V3 X HyperSpeed
             'note': 'Its DPI change shows on screen; no report feature by feature.'},
    0x0040: {'status': 'partly', 'refs': (42, 43),  # Naga 2014
             'note': "Lighting works; the 12 side keys and the wheel's tilt can't be "
                     'remapped on Windows.'},
    0x0F1F: {'status': 'partly', 'refs': (3,),  # Chroma Addressable RGB Controller
             'note': "Custom frames checked on the contributor's own controller."},
    0x0221: {'status': 'partly', 'refs': (60,),  # BlackWidow Chroma V2
             'note': 'Used with Studio by its owner; no report feature by feature.'},
    0x0C05: {'status': 'partly', 'refs': (60,),  # Strider Chroma
             'note': 'Used with Studio by its owner; no report feature by feature.'},
    0x0F08: {'status': 'partly', 'refs': (60,),  # Base Station Chroma
             'note': 'Used with Studio by its owner; no report feature by feature.'},

    # -- a fix shipped, the owner has not said ---------------------------------
    0x0555: {'status': 'pending', 'refs': (32,)},  # BlackShark V2 Pro (2023)
    0x0577: {'status': 'pending', 'refs': (39,)},  # BlackShark V3 Pro, receiver
    0x0576: {'status': 'pending', 'refs': (39,)},  # BlackShark V3 Pro, cable
    0x0A55: {'status': 'pending', 'refs': (72,)},  # BlackShark V3 Pro for Xbox, receiver
    0x0A58: {'status': 'pending', 'refs': (68,),  # BlackShark V3 for Xbox
             'note': 'Only read from until an owner confirms that it answers.'},
    0x0550: {'status': 'pending', 'refs': (78,)},  # Barracuda X (2022), the other receiver
    0x0549: {'status': 'pending', 'refs': (77,)},  # Kraken V3
    0x00F1: {'status': 'pending', 'refs': (73,)},  # Mouse Dock V2 Pro
    0x02D0: {'status': 'pending', 'refs': (67, 71)},  # Huntsman V3 Pro Tenkeyless 8KHz
    0x02E6: {'status': 'pending', 'refs': (66,),  # Huntsman V3 Pro Low-profile TKL 8KHz
             'note': 'Taken to work like the Huntsman V3 Pro Tenkeyless 8KHz.'},
    0x02CC: {'status': 'pending', 'refs': (69, 70)},  # BlackWidow V4 Low-profile HyperSpeed, cable
    0x0277: {'status': 'pending', 'refs': (11,)},  # Pro Type Ultra, cable
    0x027B: {'status': 'pending', 'refs': (11,)},  # Pro Type Ultra, receiver
    0x0203: {'status': 'pending', 'refs': (1,),  # BlackWidow Chroma
             'note': 'Macro keys M1-M5 since 1.3.1.'},
}
