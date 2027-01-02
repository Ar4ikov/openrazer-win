<div align="center">

# OpenRazer for Windows

**English** · [简体中文](README.zh-CN.md) · [Русский](README.ru.md)

**Control your Razer keyboard, mouse and mousepad on Windows 10 / 11 — without Synapse, without a kernel driver, without a single third-party package.**

[![CI](https://github.com/Ar4ikov/openrazer-win/actions/workflows/ci.yml/badge.svg)](https://github.com/Ar4ikov/openrazer-win/actions/workflows/ci.yml)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/downloads/)
[![License: GPL-2.0-or-later](https://img.shields.io/badge/license-GPL--2.0--or--later-green)](LICENSE)
[![PyPI](https://img.shields.io/pypi/v/openrazer-win)](https://pypi.org/project/openrazer-win/)
[![Devices: 309](https://img.shields.io/badge/devices-309-orange)](https://ar4ikov.github.io/openrazer-win/#devices)

[Documentation](https://ar4ikov.github.io/openrazer-win/) ·
[Supported devices](https://ar4ikov.github.io/openrazer-win/#devices) ·
[Discussions](https://github.com/Ar4ikov/openrazer-win/discussions) ·
[Upstream OpenRazer](https://github.com/openrazer/openrazer)

<a href="https://github.com/Ar4ikov/openrazer-win/discussions"><img src="docs/images/discussions-banner.svg" alt="Discussions are open: ask a question, share an idea, show off your setup" width="860"></a>

</div>

---

[OpenRazer](https://github.com/openrazer/openrazer) is the free Razer driver for Linux: a kernel
module that speaks Razer's vendor USB protocol, plus a D-Bus daemon on top of it. Neither half runs
on Windows.

This is a full port. The protocol layer moves into user space on top of the Windows HID class driver,
D-Bus is replaced by a loopback JSON-RPC daemon, and **every device quirk is transpiled directly from
the upstream C sources** — so all 284 USB devices OpenRazer knows about behave the same way here as they
do on Linux. On top of those come the Pro Type Ultra, the Basilisk V4 Pro, the BlackWidow V4
Low-profile HyperSpeed and the Huntsman V3 Pro Tenkeyless 8KHz from upstream pull requests still in
review, a Bluetooth headset upstream cannot reach at all, and headsets with protocols of their own:
the Kraken V3, the Barracuda X and the BlackShark V2 HyperSpeed, V2 Pro (2023), V3, V3 Pro and V3 X
HyperSpeed.

<p align="center"><img src="docs/images/studio-lighting.png" alt="OpenRazer Studio: a BlackWidow keyboard drawn from its own product photo, lit key by key in layers" width="860"></p>

```console
$ openrazer-win list
Razer BlackWidow Chroma  keyboard   PM1523E01801234     v1.10
Razer Viper              mouse      PM1948H09500666     v1.3

$ openrazer-win effect breath_dual "#ff0080" --colour2 cyan
Razer BlackWidow Chroma: breath_dual on backlight

$ openrazer-win dpi 3200
Razer Viper: dpi (3200, 3200)
```

## Why this exists

| | Synapse | openrazer-win |
|---|---|---|
| Account required | Yes | No |
| Runs in the background | ~200 MB, several services | ~25 MB, one process you start |
| Telemetry | Yes | None — no network access at all |
| Scriptable | No | CLI + Python API + JSON-RPC |
| Works offline / on a locked-down machine | Partially | Fully |
| Source available | No | GPL-2.0-or-later |

## Install

```bash
pip install openrazer-win
```

There is no dependency list to speak of — the port runs on the Python standard library alone. No
compiler, no `hidapi` wheel, no driver signing, no administrator rights, no reboot.

One optional extra exists, for Bluetooth-only devices such as the Kraken Kitty V2 BT:

```bash
pip install "openrazer-win[ble]"
```

That pulls in PyWinRT, because Windows exposes Bluetooth LE through WinRT. Everything on the USB
side keeps working without it.

No Python? Download **`openrazer-studio-setup.exe`** from the
[latest release](https://github.com/Ar4ikov/openrazer-win/releases/latest) and run it: it installs
[OpenRazer Studio](#openrazer-studio) with the daemon, for your account only — no administrator
prompt — and can repair or remove it again at any time. `openrazer-win-gui.exe` in the release is
the classic control panel, a single file with the daemon inside; `openrazer-win.exe` is the command
line, for scripts and terminals. `SHA256SUMS.txt` lists every file's checksum.

> **Close Razer Synapse before using this.** Synapse holds the device open and will fight you for
> control of the LEDs. `openrazer-win doctor` tells you if that is happening.

## Quick start

### Command line

```bash
openrazer-win daemon start          # start the background service
openrazer-win list                  # what is plugged in
openrazer-win info                  # everything about it

openrazer-win effect static red
openrazer-win effect spectrum
openrazer-win effect wave --direction 2
openrazer-win effect breath_dual "#ff0080" --colour2 "#00ffff"
openrazer-win effect ripple green   # host-rendered, follows your typing
openrazer-win effect music cyan     # host-rendered, pulses with whatever is playing

openrazer-win zones                  # list a device's zones
openrazer-win zones red blue        # one colour each: left ear red, right ear blue
openrazer-win effect music red --zone left   # an effect for one ear, the other kept as it is

openrazer-win integration accent on # every device in the Windows accent colour, and following it
openrazer-win integration chroma on # games made for Razer Chroma light your devices
openrazer-win integration openrgb on # OpenRGB, and programs on its SDK, see and light them

openrazer-win profile save night    # remember what is showing now
openrazer-win profile               # list saved profiles
openrazer-win profile load night    # put it back

openrazer-win brightness 60
openrazer-win dpi 1800
openrazer-win dpi-stages 400 800 1600   # the stages its button goes through; --next for a hotkey
openrazer-win poll-rate 1000
openrazer-win keyswitch gaming      # Huntsman V2: no debounce; `typing` puts the delay back
openrazer-win snaptap on            # of two opposing keys, the last pressed wins; see below
openrazer-win battery
```

Every command takes `--device` (serial, product id or a fragment of the name), `--zone`
(`backlight`, `logo`, `scroll`, `left`, `right`, …) and `--json`.

To have the daemon come up with Windows:

```bash
openrazer-win autostart enable      # per-user, no admin rights
openrazer-win autostart status
openrazer-win autostart disable
```

This writes one entry under `HKCU\...\CurrentVersion\Run`, so it also appears in Task Manager's
Startup tab and can be removed from there. Only one daemon runs per Windows session: a second
start, from autostart or anywhere else, steps aside for the one already running.

### Macro keys and the Fn layer

Keyboards with macro keys — M1–M5 on a BlackWidow and the like — work while the daemon runs.
An unbound macro key sends F13–F17, which any program that takes hotkeys can use; a bound one
plays its macro instead:

```bash
openrazer-win macro                               # what each key does
openrazer-win macro set M1 --keys "ctrl+shift+esc"
openrazer-win macro set M2 --text "Hello"
openrazer-win macro set M3 --launch "C:\Windows\notepad.exe"
openrazer-win macro record M4                     # type it, then press Enter
openrazer-win macro clear M1                      # back to F13
```

On the keyboard itself, **Fn+F9** records a macro (press it, press a macro key, type, press Fn+F9
again), **Fn+F10** toggles game mode, which holds back the Windows key, and **Fn+F11/F12** step
the backlight.

This works the way upstream's kernel driver does it: the daemon puts the keyboard in *driver
mode*, where it hands its macro keys and its whole Fn layer to the host, and then does the Fn
layer itself — Fn+F1 is still Mute — with the same per-keyboard tables, generated from the
driver's C. A keyboard is only switched over once all of that is in place for it; if the daemon
cannot read its key report, or runs with `--no-keys`, the keyboard stays in normal mode and keeps
its Fn layer to itself. So does a keyboard with no macro keys, which would gain nothing: its Fn
layer, game mode and volume dial work as they do with no software at all. In driver mode a volume
dial or roller turns into a mouse wheel that Windows cannot tell from the mouse's, so on a board
with both, such as the BlackWidow V4 Pro, it scrolls the page while the daemon handles the keys;
`openrazer-win daemon restart --no-keys` gives it the volume back. `openrazer-win macro watch`
prints the raw key reports, for working out a keyboard that does not respond.

### Mouse side buttons

A mouse's two side buttons — back and forward, *Mouse Button 4* and *5* in Synapse — can be given
a key, a shortcut, a macro, another mouse button or nothing at all, under *Buttons* in Studio or
with the same command:

```bash
openrazer-win macro set MOUSE4 --keys "ctrl+c" -d deathadder   # held as long as the button is
openrazer-win macro set MOUSE5 --button middle -d deathadder
openrazer-win macro clear MOUSE4 -d deathadder                 # back again
```

Most of Razer's mice have no command for what a button does; Synapse reassigns them on the PC
too. The daemon does it with a low-level mouse hook, installed only while a connected mouse has a
side button reassigned. The hook can stop a click but is not told which mouse made it: Windows
names the mouse only to programs that cannot stop the click. So while that mouse is connected its
bindings apply to the side buttons of every mouse.

The bindings, a keyboard's macro keys' as well, belong to the profile in use: switching profiles
switches them, and a new profile starts with none.

The **Basilisk V3**, the **Basilisk V4 Pro**, the **Viper Ultimate** and the **Viper V4 Pro** keep
their buttons in their own memory, so on them the *Buttons* tab also shows the profiles stored on the
mouse (the two Vipers have just the one), what every button does on the normal and the Hypershift
layer, and the macros Synapse saved there. A button changed here is written into the mouse and works on
any computer with nothing running; a profile's buttons can be backed up to a file and restored.
On the Viper Ultimate this is the only way to tell its right-hand side buttons from the left-hand
ones. On the Basilisk V4 Pro all 14 buttons can be rebound, the thumb trigger and the front side
button included; that has been tested on the emulator only so far, so back the profile up first.

On the **Viper V4 Pro**, *Performance* also has the sensor's rotation, lift-off and landing
distances and its dynamic sensitivity (classic, natural or jump); on its wireless receiver,
what each of the three indicator LEDs shows and the radio link quality. DPI can be set one at a
time on it, not only in steps of 50. The DeathAdder V4 Pro's receiver has the same three LEDs.

Other mice may have the same memory. `openrazer-win buttons` reads what one keeps there, and
never writes, so that support for it can be checked before anything is changed on it.

### Python

The API mirrors upstream's `openrazer.client`, so scripts written for Linux usually port by changing
one import:

```python
from openrazer_win.client import DeviceManager

for device in DeviceManager().devices:
    print(device.name, device.serial, device.firmware_version)

    device.fx.static(0, 255, 0)
    device.brightness = 75

    if device.has('dpi'):
        device.dpi = (1800, 1800)
```

Per-key lighting works the same way as upstream's `fx.advanced`:

```python
keyboard = DeviceManager().by_name('BlackWidow')[0]
matrix = keyboard.fx.advanced
for row in range(matrix.rows):
    for column in range(matrix.columns):
        matrix[row, column] = (255, 0, 128)
matrix.draw()
```

Zones can be painted individually, and a device that can take them all in one message does so, so
the two never disagree even for an instant:

```python
headset = DeviceManager().by_name('Kraken Kitty V2 BT')[0]
headset.colour_zones()                          # ['left', 'right']
headset.set_colour_zones([(255, 0, 0), (0, 0, 255)])
headset.fx_for('left').static(0, 255, 0)        # or one ear at a time
headset.fx_for('right').music(0, 0, 255)        # an ear can have an effect of its own
```

Profiles are named snapshots of a device's lighting, kept on the PC — up to ten per device, in
`%LOCALAPPDATA%\openrazer-win\profiles.json`:

```python
device.save_profile('night')
device.profiles                     # [{'name': 'night', 'saved': ..., 'zones': [...]}]
device.load_profile('night')
```

No daemon running? Pass `direct=True` and the library opens the HID handles itself:

```python
DeviceManager(direct=True)
```

### OpenRazer Studio

The app most people want: everything Synapse does for these devices, laid out the way Synapse taught
Razer owners to look for it, in English, Russian or Simplified Chinese.

- **Home** — a tile per device, drawn in its own light as it is lit right now, with what you change
  most beside it: effect, colour, brightness, DPI stage, game mode. *All lights off* puts every
  device in the dark and back.
- **Each device** — listed down the left, with tabs as in Synapse: *Performance* (DPI with stages,
  polling rate, keyswitch optimization, the scroll wheel, the sensor), *Lighting*, *Sound* (on a
  headset that has settings), *Power* (battery, sleep), *Profiles*, *Keys* and *About*. Profiles save
  what a device shows and put it back, and a profile linked to a game or app is applied whenever
  that app is in front.
- **Lighting**, two ways. *Quick effects*: click a part of the device — the logo, the wheel, the
  keys, a Kraken Kitty's cat ears — and pick an effect, its colours and speed (the wave's too,
  on a device whose wave takes one, such as the Mouse Dock Pro); or apply the same look
  to every device at once. *Studio*:
  per-key lighting in layers, Chroma Studio style. Each layer is one effect — static, gradient,
  breathing, spectrum, rainbow wave, starlight, reactive, ripple — painted onto the keys you click or
  drag over; upper layers cover lower ones. The daemon draws the result, so it keeps running with
  Studio closed and comes back after a restart; profiles carry it too.
- **Macros** — a library of macros, built step by step (press, hold, let go, wait), recorded in the
  window, or as text to type or a program to open, then put on any macro key of any keyboard.
- **Integrations** — a catalogue of what works today: **games with Razer Chroma**, the
  **Windows accent colour** on every device, **OpenRGB**, *Music*, and the local API. Each one opens
  a page of its own with its switch, its settings, and what it can and cannot do; what is planned is
  listed under it, to vote on.
- **Batteries** — the tray icon's tooltip and menu list every device's battery under a name of your
  choice, with the last level of a device that is off. A small window, a Windows notification or both
  warn when one runs low, and each device's page says when it was last charged, and to what.
- **Updates** — what changed in each version, in English, Russian or Simplified Chinese, and a new one downloaded and
  installed when you say so. Studio looks about once a day and never interrupts; a new version is a
  small mark in the navigation. It can be skipped, and the checks turned off.
- **Settings** — in sections: language and updates, starting with Windows and the tray, the
  low-battery warning, the daemon, and *Maintenance* with a report to attach when asking for help,
  **Repair** and **Uninstall**.

**Two layouts, and a vote.** Studio can draw its pages as a *List* (headings over thin lines) or as
*Cards* (a box for each group, its buttons along the bottom). Switch at the top of *Settings*, try
both, and [vote for the one to keep](https://github.com/Ar4ikov/openrazer-win/discussions/62).

<table>
<tr>
<td width="50%"><img src="docs/images/studio-layout-list.png" alt="Settings in the list layout"></td>
<td width="50%"><img src="docs/images/studio-layout-cards.png" alt="Settings in the cards layout"></td>
</tr>
<tr>
<td align="center">List</td>
<td align="center">Cards</td>
</tr>
</table>

Each device is drawn from **its own product photo**: Studio traces the photo into a line drawing,
fits the key layout onto the keycaps in it, and finds the logo and wheel where the photo shows them
lit — so every one of the 309 devices gets a drawing of itself, not a generic shape, and the lights
glow where they really are. Without a photo (offline, say) it draws one.

<p align="center"><img src="docs/images/studio-home.png" alt="Studio's home page: each device drawn in its own light, with quick settings" width="820"></p>

**Installing, repairing, removing.** `openrazer-studio-setup.exe` installs to
`%LOCALAPPDATA%\Programs\OpenRazer Studio` and keeps a copy of itself there, which is what
*Settings › Apps › OpenRazer Studio › Modify / Uninstall*, the Start menu's *Repair or remove* entry
and Studio's own settings run. **Repair** compares every file with the one inside the installer and
puts back whatever is missing or damaged — no download — restores the Start menu entry and starting
with Windows, sets aside settings files that no longer read (renamed, not deleted), and clears a
stale note of a daemon that is gone. **Uninstall** closes Studio and the daemon, removes the program,
its shortcuts, its sign-in entry and its Apps & features entry, and asks before touching your
settings. For scripts: `--install --silent [--dir PATH]`, `--repair --silent`,
`--uninstall --silent [--remove-settings | --remove-all-data]`.

The command line, `openrazer-win.exe`, is installed beside Studio. A terminal finds it as
`openrazer-win` only if *Command line in PATH* was ticked during setup; the option starts off.
Otherwise call it by its full path, `"%LOCALAPPDATA%\Programs\OpenRazer Studio\openrazer-win.exe"`, or run the
installer again and tick the option; open a new terminal afterwards.

<p align="center"><img src="docs/images/studio-setup.png" alt="The installer" width="560"></p>

### Classic control panel

`openrazer-win-gui.exe` from the release is the first native Windows app, written in Rust, and is
still shipped as a single file with the daemon inside. Pick a device on the left; on the right:

- **Lighting** — every effect the device has, as tiles with a preview; colours from a picker,
  presets or hex; speed, direction and brightness. Live, host-drawn effects (ripple, smooth wave)
  sit beside the device's own.
- **Performance** — DPI with presets, the DPI stages the mouse button cycles, polling rate,
  keyswitch optimization.
- **Power** — battery, charging, sleep timer, low-battery warning.
- **Macro keys** — what each key does, editing, recording and trying it out. A mouse's side
  buttons are set in Studio or with `openrazer-win macro`, not here.
- **Profiles** — save what is showing under a name, apply it later.

It starts the daemon itself if it is not running — the one built into it, or one beside it or
installed with pip — and *Settings → Start with Windows* has it come up in the tray at sign-in,
keeping the daemon running; closing the window leaves it in the tray. If no daemon can be found at
all, it offers to download Python from python.org, opens the installer, and installs openrazer-win
into it.
Settings also shows the daemon's state — version, devices still being set up — with start, stop and
restart.

<p align="center"><img src="docs/images/control-panel-macros.png" alt="The macro keys page: M1 to M5 with what each one does" width="720"></p>

After `pip install`, `openrazer-win-gui` opens the older, Tk-based panel, which needs nothing
beyond Python.

### Games with Razer Chroma

A game made for Razer Chroma talks to Razer's Chroma SDK, which Synapse installs; without Synapse it
finds none and lights nothing. With **Games with Razer Chroma** on (Studio's *Integrations*, or
`openrazer-win integration chroma on`), the daemon takes the SDK's place:

- It answers the SDK's **REST API** on `localhost:54235`, where Razer's does, so a program written
  against the REST API — some games, and web pages that light the keyboard — works unchanged.
- Most games load the SDK's **DLL** instead, `RzChromaSDK64.dll` or, 32-bit, `RzChromaSDK.dll`.
  Studio carries a stand-in for it, built from [`studio/chroma`](studio/chroma), and puts the right
  one beside a game's program when it is added under *Games*; a game finds a DLL beside it before
  looking anywhere else. The stand-in passes what the game shows to the daemon, never makes the game
  wait, and is taken away again from the list or when Studio is uninstalled — Razer's own DLL, where
  a game ships one, is never touched.

A game draws on kinds of device — the keyboard on Razer's 6 × 22 grid, the mouse on 9 × 7, the
headset, mousepad, keypad and Chroma Link — and the daemon puts each on whatever of that kind is
plugged in: key by key on a keyboard, LED by LED on a strip, a mouse's logo and wheel from where
Razer's grid puts them, a headset's first two LEDs on its ears. Whichever game showed something last
has the devices; when it closes, or goes quiet for fifteen seconds as in Razer's SDK, each device
gets back exactly what it had, host-drawn effects included. Nothing a game shows is saved as your
lighting.

Two limits, honestly. Games with **anti-cheat** — online shooters and the like — may take a DLL they
do not know for a cheat, so leave those out. And games built on Razer's newer SDK check that the
DLL is signed by Razer, which this one cannot be: they light nothing here. Older games, and
everything on the REST API, work. If Synapse is running it holds the port, and Studio says so.

### The Windows accent colour

With **Windows accent colour** on, every device takes the colour Windows is set to, and takes it
again the moment it is changed in *Settings › Personalisation › Colours*; a device plugged in later
is told too. One device or one ear can follow it on its own instead: *Accent colour* is an effect
under *Lighting*, and `openrazer-win effect accent`.

### OpenRGB

[OpenRGB](https://openrgb.org) lights many brands' devices from one program, and programs built on
its SDK — Artemis, effect plugins, scripts using `openrgb-python` — reach devices through it, over a
small protocol on port 6742. With **OpenRGB** on (Studio's *Integrations*, or
`openrazer-win integration openrgb on`), the daemon answers that protocol itself, with every device
it drives in it:

- In OpenRGB, connect to `127.0.0.1`, port `6742`, from the *SDK Client* tab. The Razer devices
  appear beside the rest, and OpenRGB's effects and profiles reach them. A program written against
  the SDK connects the same way.
- Each device is one controller, named and typed as the daemon knows it: a keyboard or keypad is a
  matrix of its keys, a mousepad or a strip a row of LEDs, a mouse's logo and wheel a zone each, a
  headset's ears two zones.
- Its modes are the device's own effects, as far as it has them — Static, Breathing, Spectrum
  Cycle, Wave, Reactive, Starlight, Off — and Direct. An effect chosen in OpenRGB is put on the
  device as Studio would put it there: kept, back after a restart, and in the profile the device
  follows.
- Direct is a colour for each LED, sent as often as a program likes; the newest is passed on, up to
  30 times a second. While a program draws on a device that way it has the device, as a game has it
  through Chroma, and when the last one drawing on it disconnects, the device gets back what it had.
  Nothing drawn in Direct is saved as your lighting.
- A device plugged in or unplugged is announced to the programs connected, which ask for the list
  again.

OpenRGB can drive Razer devices itself, which would have two programs writing to one device: in its
settings, under *Supported Devices*, untick its Razer entries. If OpenRGB's own SDK server is
running, it holds port 6742, and Studio and `openrazer-win integration` say so; choose another port
in Studio, or `openrazer-win integration openrgb on --port 6743`, and connect to that one.

The daemon speaks the SDK's protocol up to version 5. OpenRGB 1.0 and later speak 6 and fall back
to 5 here, as they do with any older server; `openrgb-python` speaks 4. Profiles kept on the server
are not offered — the list is empty — because profiles are Studio's. A device with nothing to
colour LED by LED, such as an LED that is only on or off, has its effects but no Direct, and a
headset with no lights at all is not listed.

## How it works

The Linux stack is a kernel module plus a D-Bus daemon. Neither is available on Windows, so each
layer has a direct replacement:

```
                Linux                                   Windows
    ┌────────────────────────────┐        ┌────────────────────────────────┐
    │ openrazer.client (D-Bus)   │        │ openrazer_win.client (JSON-RPC)│
    ├────────────────────────────┤        ├────────────────────────────────┤
    │ openrazer-daemon           │        │ openrazer_win.daemon           │
    │   D-Bus session bus        │        │   loopback TCP + bearer token  │
    ├────────────────────────────┤        ├────────────────────────────────┤
    │ razer*.ko  (kernel module) │        │ openrazer_win.devices          │
    │   sysfs attributes         │        │   recipes transpiled from the  │
    │   usb_control_msg()        │        │   same C sources               │
    ├────────────────────────────┤        ├────────────────────────────────┤
    │ usbhid / usbcore           │        │ hid.dll + setupapi.dll (ctypes)│
    └────────────────────────────┘        └────────────────────────────────┘
```

**The protocol.** Every Razer peripheral speaks the same vendor protocol: a fixed 90-byte structure
delivered as HID feature report `0x00`, with an XOR checksum over bytes 2–87.
`openrazer_win/protocol/` is a line-by-line port of `razercommon.c` and `razerchromacommon.c`.

**Reaching the device.** The kernel driver sends `usb_control_msg` to a specific USB interface.
Windows exposes each interface as its own HID collection, so the port opens the one whose path
carries the matching `&mi_XX` *and* whose report descriptor declares a 90-byte feature report. When
Windows denies read/write access to a keyboard or mouse collection, the port falls back to a
zero-access handle — feature-report IOCTLs are `FILE_ANY_ACCESS`, so they still work.

**The device quirks — the interesting part.** OpenRazer's drivers encode ~20 000 lines of
per-device behaviour as `switch (device->usb_pid)` statements: which report builder to call, which
LED id, which transaction id. Hand-porting that would be a guaranteed source of drift.

Instead, [`tools/transpile_recipes.py`](tools/transpile_recipes.py) parses the C, folds each switch
against every known product id, and emits a small program per (attribute, device):

```json
[{"op": "build", "fn": "razer_chroma_extended_matrix_effect_static",
  "args": [{"k": "const", "value": 1}, {"k": "var", "name": "led_id"},
           {"k": "rgb", "offset": 0}]},
 {"op": "txid", "value": {"k": "const", "value": 63}},
 {"op": "send"}]
```

639 distinct recipes cover 288 USB devices from upstream and its open pull requests.
`openrazer_win/devices/recipes.py` interprets them at runtime. Tracking a new upstream release means re-running the transpiler, not rewriting Python.

**The device database** comes from the same place: `tools/extract_device_db.py` imports upstream's
`openrazer_daemon.hardware` package with the Linux-only dependencies stubbed out, and dumps every
device class to JSON — names, matrix dimensions, DPI limits, and the exact method list each device
advertises. Capability reporting intersects that list with the recipe table, so a mouse never claims
to have a backlight it does not have.

## What is supported

| Category | Devices |
|---|---:|
| Mice | 123 |
| Keyboards & laptops | 125 |
| Accessories (docks, stands, ARGB controllers) | 19 |
| Headsets (Kraken protocol) | 8 |
| Headsets (Kraken V3) | 1 |
| Headsets (Bluetooth LE) | 1 |
| Headsets (BlackShark V2 HyperSpeed) | 2 |
| Headsets (BlackShark V2 Pro, 2023) | 1 |
| Headsets (BlackShark V3, V3 Pro and their Xbox editions) | 6 |
| Headsets (BlackShark V3 X HyperSpeed) | 4 |
| Headsets (Barracuda X) | 2 |
| Mousepads | 8 |
| Keypads | 7 |
| eGPU enclosures | 2 |
| **Total** | **309** |

A mouse paired to the first slot of a **Mouse Dock Pro** is listed as a device of its own, marked
*(Docked)*, for as long as the dock hears it.

The **DeathAdder 3.5G** and its Black edition need a driver first. They take their settings
through a USB request that Windows' own driver will not send, so `openrazer-win driver install`
(or *Install the driver* on Studio's home page) adds libusb-win32's filter driver to them, after
a UAC prompt. It downloads libusb-win32 1.4.0.2 from its GitHub release, checks every file against
a pinned hash, and filters these two mice only; the mouse keeps working as a mouse.
`openrazer-win driver remove` takes it off again.

181 devices have addressable matrices and 108 report battery level. The full searchable list is
[on the documentation site](https://ar4ikov.github.io/openrazer-win/#devices), or run
`openrazer-win supported`.

**Profiles:** up to ten named lighting snapshots per device, saved on the PC and re-applied on
demand — `openrazer-win profile save night`, `profile load night`.

**Features:** all hardware effects (static, spectrum, wave, wheel, reactive, blinking, breathing ×3,
starlight ×3), per-key custom frames, per-zone brightness, DPI and DPI stages, polling rate up to
8000 Hz, battery level and charging state, idle timeout, low-battery threshold, game mode, macro LED,
keyswitch optimization (Typing or Gaming, Huntsman V2 and V2 Tenkeyless),
scroll mode and acceleration, keyboard layout, addressable-RGB channels, a host-rendered ripple
effect driven by a low-level keyboard hook, and autostart at logon.

### Snap Tap

Of two opposing keys, the one pressed last wins: hold A, press D, and A is released for as long as
D is down, then pressed again if you are still holding it. The Huntsman V2 Tenkeyless does not do
this itself, so the daemon does it on the PC, without Synapse or a driver. Physical keys always go
through: it only adds releases and presses of its own, and holds back the auto-repeat of the key
that lost. It is off until you turn it on, here or under *Performance* in Studio.

```bash
openrazer-win snaptap on                  # shows a warning the first time
openrazer-win snaptap pair add w s        # A and D are paired to begin with
openrazer-win snaptap deny remove cs2.exe # the list of programs it stays out of
openrazer-win snaptap allow add game.exe  # work only in the programs listed
```

> **Snap Tap changes your key presses in software. Some games forbid this: Counter-Strike 2 may kick
> you from official matches, and tournaments or other platforms may go further. Turn it off in those
> games. It does nothing in games running as administrator, and it may not work in every game.**

- It applies to every keyboard, as the hook that changes keys is not told which keyboard pressed
  them, and only while the daemon runs. Keys are matched by position, whatever the layout.
- It pauses for the programs on the deny list, which starts with `cs2.exe`, for any program not on
  the allow list if that has anything on it, and when the program in front cannot be named.
- It stands aside while Alt or a Windows key is held, so shortcuts stay shortcuts. Ctrl does not
  stop it, so you can crouch while strafing.

### Bluetooth

One device in the range has no USB data mode at all: the **Kraken Kitty V2 BT**. Plugging it in
charges it and nothing more, so upstream has no driver for it — there is no USB device for a kernel
module to bind to.

Its lighting protocol was recovered for this port by capturing what Razer Synapse sends over the
air. It turns out to be a vendor GATT service whose UUID spells `Amel-RazerBLE`, driven by write
commands of the form `c4 00 06` followed by one RGB triple per ear, left first. Setting pure red,
green and blue in Synapse produced exactly those bytes, and a control capture with Synapse closed
produced no writes at all. See
[`openrazer_win/protocol/razer_ble.py`](openrazer_win/protocol/razer_ble.py).

The device itself only knows a static colour per zone. Synapse's breathing, spectrum and
audio-reactive modes are drawn by the host, one frame at a time — which is why closing Synapse stops
the traffic dead — so this port renders them the same way, through its own effect engine:
`effect spectrum` and `effect wave` fall back to the frame-by-frame renderer on any device whose
firmware has no such mode, and say so when they do.

Each ear can have an effect of its own: smooth spectrum, smooth wave, music, breathing, starlight or
the Windows accent colour on one, a static colour or another effect on the other. Studio does it when an ear is picked under *Part*; on the command
line it is `--zone left` or `--zone right`. The daemon draws both ears in one frame, so a wave on
both still travels from one ear to the other, and an ear set to a plain colour while the other is
animated joins the drawing rather than being painted over by it.

Brightness, battery level and charging state work over Bluetooth too: the vendor service answers
requests on a notify characteristic, since nothing in it can be read directly. Brightness the device
*does* keep across a power cycle — unlike the colour.

**The headset does not store the colour you set.** It shows what it was last told for as long as
the Bluetooth link is up, and reverts to the colour saved in it — whatever Synapse last wrote — the
moment that link goes. So a colour set here is *held*: re-asserted every couple of seconds for as
long as the daemon runs, which is the same thing Synapse does. A command that writes the *stored* colour does exist — this
headset shipped showing white and has shown Razer green ever since Synapse first set it up — but it
appeared in none of the traffic captured here, which points at the one-off setup Synapse performs on
install. It is not implemented and not guessed at: the device answers an unknown opcode with silence
rather than an error, so guessing would be blind, on the channel where firmware pushes live. Profiles
are the practical answer instead.

Three facts about the link, all confirmed on the hardware, decide how it is managed. Resolving the
characteristic costs about 90 ms, most of that service discovery, which no amount of frame streaming
survives — held open, a write costs about 1 ms. A *connected* BLE device stops advertising
altogether, so discovery keeps a device it is connected to even when a sweep hears nothing, and a
link with nothing left to hold is given up after five seconds so the device becomes visible again.
One consequence worth knowing: while the daemon is holding a device, a `--direct` client will not
find it, because there is no advertisement to find.

Devices are found by listening for advertisements rather than by pairing: a dual-mode headset need
not use its classic Bluetooth address on the LE side (this one advertises one byte away from it),
and Windows creates no device node for an unpaired LE connection. Because a sweep takes a few
seconds, the radio is swept far less often than the USB bus, and a missed advertisement is not
treated as an unplugged device.

### BlackShark V2 HyperSpeed

Windows calls it **Razer BlackShark V2 HS 2.4**: `1532:0565` on its USB receiver, `1532:056E` on its
cable. It has no lights to speak of. What it has is settings, kept in the headset itself, so they
stay with it on a phone or a console:

```bash
openrazer-win headset                  # battery, microphone, sidetone, equalizer ...
openrazer-win headset sidetone 8       # hear your own voice, level 0-15
openrazer-win headset eq game          # flat, game, music, movie or custom
openrazer-win headset eq -3,0,0,0,0,0,0,2,3,3   # your own curve, ten bands in dB
openrazer-win headset sleep 30         # minutes before it turns itself off
```

Studio shows the same under *Sound* and *Power*. In Python, `device.audio` reads it all and
`device.set_equalizer_preset('game')` and its neighbours change it.

On firmware v1.6.11.0 the headset plays sidetone only while its microphone is open. So while
sidetone is on, the daemon keeps the headset's own microphone open, and Windows shows its microphone
indicator; nothing is recorded or saved. If the microphone is disabled in Windows' Sound settings,
sidetone may stay silent, and the daemon's log says so.
Upstream pull request
[openrazer/openrazer#3047](https://github.com/openrazer/openrazer/pull/3047) found the same
requirement on Linux. Whether the headset is switched on is read from the receiver's link
register (`0x20`), falling back to asking the headset itself on firmware without it.

Upstream has no driver for it yet. It speaks neither the control report nor the Kraken's protocol
but a MediaTek one of its own, worked out by the authors of
[razer-blackshark-v2-hyperspeed-webhid](https://github.com/justik13/razer-blackshark-v2-hyperspeed-webhid)
and [Synapse-for-Linux](https://github.com/bbesli/Synapse-for-Linux) and checked on the hardware in
[openrazer/openrazer#2974](https://github.com/openrazer/openrazer/pull/2974) and
[#3047](https://github.com/openrazer/openrazer/pull/3047). The port's tests run against an
emulator of that protocol, and the receiver's registers and link state have also been read from
real hardware: if yours misbehaves, `openrazer-win doctor` lists what Windows sees of it.

What Synapse adds on top is not in the headset, and so not here either: THX Spatial Audio and the
microphone's noise gate and equalizer run on the PC. The mute button is the headset's own, and
Studio only shows where it stands.

### BlackShark V3 X HyperSpeed

`1532:057D` on its USB receiver, `1532:057C` on its cable; and the PlayStation edition (`BlackShark V3 X PS`) uses `1532:1021` on its USB receiver and `1532:1022` on its cable with the same protocol and features. The same kind of headset as the one
above, with its settings kept in itself, and another protocol again: 64-byte feature reports with
a layout of their own. The same command sets it, and Studio shows it under *Sound* and *Power*:

```bash
openrazer-win headset                  # battery, sidetone, equalizer, noise cancelling ...
openrazer-win headset sidetone 8       # level 0-15; "off" is level 0
openrazer-win headset eq game          # default, game, music or movie
openrazer-win headset eq -3,0,0,0,0,0,0,2,3,3   # the curve of the preset chosen, -6 to 6 dB
openrazer-win headset nc on            # the microphone's noise cancelling
openrazer-win headset saving on        # power saving on the radio
openrazer-win headset sleep 30         # minutes before it turns itself off
```

It differs from the V2 HyperSpeed in what it has. Its equalizer is always on and has no custom
preset: each of the four keeps a curve of its own, and setting the bands changes the curve of the
one chosen, in the headset. It does not say whether its microphone is muted, and has no
do-not-disturb mode and no light on its receiver to set.

Nothing is set while the headset is switched off: its receiver would accept the setting, report
success and lose it, so the daemon says the headset is off instead.

Upstream has no driver for it yet either. This follows the one proposed in
[openrazer/openrazer#2899](https://github.com/openrazer/openrazer/pull/2899), whose author tested it
on both product ids. Here it has only been run against an emulator of that protocol, since nobody
here owns the headset: if yours misbehaves, `openrazer-win doctor` lists what Windows sees of it.

It has no way of staying on: the shortest its sleep timer takes is five minutes, and the longest
1092.

### BlackShark V3, V3 Pro and their Xbox editions

The V3 Pro is `1532:0577` on its receiver and `1532:0576` on its cable, the V3 `1532:057A`, the V3
Pro for Xbox `1532:0A55` and `1532:0A4E`, and the V3 for Xbox `1532:0A58`. All of them show their
battery and where their mute button stands. The same command sets the rest:

```bash
openrazer-win headset                  # battery, microphone, sidetone, equalizer ...
openrazer-win headset sidetone 8       # level 0-15
openrazer-win headset eq game          # default, game, movie, music or esports; custom on the Pros
openrazer-win headset eq -3,0,0,0,0,0,0,2,3,3   # the Pros' custom curve, -6 to 6 dB
openrazer-win headset led battery      # what the V3 Pro's receiver shows: link, battery or warning
openrazer-win headset sleep 30         # minutes before it turns itself off
```

The custom curve is kept in the headset's first user slot and replaces what was there. On the Xbox
edition of the V3 Pro the equalizer may be audible only in stereo mode, not THX. Nothing is sent to
the V3 for Xbox but questions, until one of its owners confirms that it answers them.

Upstream has no driver for these. The protocol comes from a capture in
[#39](https://github.com/Ar4ikov/openrazer-win/issues/39) and from open-source projects tested on
these headsets; here it has only been run against an emulator.
`openrazer-win headset trace` prints the last requests and answers, for a report.

### Barracuda X (2022)

`1532:0552`, its USB-C receiver. It keeps the same settings in the same registers as the BlackShark
V2 HyperSpeed and is asked for them in a way of its own: the receiver passes messages on to the
headset through a tunnel, and only while it is told to. The same command sets it, and Studio shows
it under *Sound* and *Power*:

```bash
openrazer-win headset                  # battery, equalizer, do not disturb ...
openrazer-win headset eq game          # flat, game, music, movie or custom
openrazer-win headset eq -3,0,0,0,0,0,0,2,3,3   # the custom curve, ten bands from -5 to 5
openrazer-win headset dnd on           # do not disturb
openrazer-win headset sleep 30         # 0 (never), 5, 15, 30, 45 or 60 minutes
```

The bands are steps of the headset's own rather than decibels. Sidetone, the Bluetooth gaming mode
and switching between paired devices are left alone, as is pairing.

Upstream has no driver for it. This follows [leag/razer-barracuda](https://github.com/leag/razer-barracuda)
(MIT), which worked the protocol out on the headset.

The headset also came with another receiver, `1532:0550`, which has the same settings and packs its
messages differently. Studio reads it at most once a minute, because one user of another program
had the sound go mute when it was asked more often; `openrazer-win battery` and
`openrazer-win headset` ask it right away. This follows
[nightdevx/barracuda-x-battery](https://github.com/nightdevx/barracuda-x-battery) and other projects
tested on that receiver; here it has only been run against an emulator.

The receiver can stop answering altogether while the sound goes on working; one did after hours
with the headset switched off. Studio then says so instead of showing the headset as off, the
daemon's log has a warning, and unplugging the receiver and plugging it back in brings it back.

The Kraken headsets are covered too, through their own protocol: rather than the 90-byte control
report, they expose the lighting controller's RAM, so colours are written to fixed addresses and a
one-byte selector picks the effect. Reading state back from a Kraken is not supported -- the kernel
collects that from unsolicited HID input reports -- so the daemon serves those values from its
persistence file, as upstream's daemon does for devices that cannot report.

The **Kraken V3** (`1532:0549`) speaks a protocol of its own. It has static, spectrum and breathing
effects and brightness, which the daemon sends again on start and after sleep. The commands come
from [openrazer/openrazer#2999](https://github.com/openrazer/openrazer/pull/2999); nobody has
confirmed them on the headset under Windows yet.

## Troubleshooting

Start with:

```bash
openrazer-win doctor
```

It lists every Razer HID collection Windows can see, marks the control interface, and says whether
each product id is in the database.

| Symptom | Cause |
|---|---|
| `no Razer control interface` | Synapse is running, or another program holds the device. Close it. |
| Device listed as `NOT IN DATABASE` | Newer than the bundled data. [Open an issue](https://github.com/Ar4ikov/openrazer-win/issues) with the product id. |
| `device replied not supported` | The firmware refused that command; the device genuinely lacks the feature. |
| Effects reset after sleep | Windows cuts USB power. The daemon replays the stored state when the device reappears. |
| Device is connected but nothing is listed | It may be on a charge-only cable, or be a Bluetooth-only model. `doctor` names what Windows sees it as, and says which of the two it is. |
| A Bluetooth device is powered on but not listed | Install the extra: `pip install "openrazer-win[ble]"`. `doctor` ends with a Bluetooth section that says whether support is present and what the radio can hear. |
| The BlackShark's mute button leaves the microphone at zero in Windows | Synapse 4, by the accounts on Razer's forum, not the headset: with Synapse closed the button simply mutes. Raise the level once in *Sound settings* and close Synapse. |
| Nothing at all listed | Only Razer devices (vendor `1532`) are handled. |
| The control panel says the daemon did not start | It shows what the daemon printed; the same is in `%LOCALAPPDATA%\openrazer-win\daemon-start.log`. |
| Devices do nothing after the daemon starts with Windows | `openrazer-win daemon status` lists devices still waiting to be set up; the daemon keeps retrying them. If it reports an older version, `openrazer-win daemon restart`. |
| OpenRGB lists no Razer devices from here | `openrazer-win integration` says whether the daemon is listening and on which port, and who is connected. Connect from OpenRGB's *SDK Client* tab to `127.0.0.1` and that port. |
| A game made for Razer Chroma lights nothing | `openrazer-win integration` says whether games can reach the daemon, and which is showing something. Add the game under *Integrations › Games* in Studio and restart it. A game built on Razer's newer SDK, which checks Razer's signature, cannot be lit. |
| Macro keys do nothing | `openrazer-win macro` says whether the keyboard's keys are being handled; `openrazer-win macro watch` shows whether its key report arrives at all. |

## Development

```bash
git clone https://github.com/Ar4ikov/openrazer-win
cd openrazer-win
pip install -e ".[dev]"

pytest                              # no hardware needed
ruff check .
python tools/simulate_devices.py    # every capability of all 308 USB devices
```

OpenRazer Studio and its installer are a Rust workspace in `studio/` — `core` (the daemon's
protocol, the look, English, Russian and Simplified Chinese), `app` and `setup`:

```bash
cd studio
cargo run -p openrazer-studio      # talks to whichever daemon is running
cargo clippy --workspace -- -D warnings && cargo test --workspace
python tools/check_translations.py # every string has its Russian and Chinese
```

The installer carries what it installs: set `OPENRAZER_STUDIO_PAYLOAD` to a folder holding
`openrazer-studio.exe` and `openrazer-win.exe` before `cargo build -p openrazer-studio-setup`, then
`tools/installer-cycle.ps1` installs, breaks, repairs and removes it, checking every step.
`OPENRAZER_STUDIO_CAPTURE=shot.png OPENRAZER_STUDIO_PAGE=lighting:0:studio` has Studio screenshot a
page and exit.

The classic control panel is the Rust crate in `gui/` (`cargo run` there).
`openrazer-win-daemon --emulate` gives either one emulated devices to show.

The test suite runs against a built-in device emulator that validates CRCs and answers the protocol,
so the whole stack — transport, recipes, daemon, client, CLI — is exercised without plugging anything
in. `--emulate` does the same for the daemon:

```bash
openrazer-win-daemon --emulate
```

### Re-syncing with upstream

```bash
git clone --depth 1 https://github.com/openrazer/openrazer /tmp/openrazer
python tools/extract_device_db.py  /tmp/openrazer openrazer_win/devices/data/devices.json
python tools/transpile_recipes.py  /tmp/openrazer openrazer_win/devices/data/recipes.json
python tools/transpile_keys.py     /tmp/openrazer openrazer_win/devices/data/keys.json
pytest && python tools/simulate_devices.py
```

New devices and changed quirks are picked up automatically. A device still waiting in an upstream
pull request is kept as that pull request's driver and daemon changes in `tools/upstream_patches/`,
which the generators apply to a scratch copy of the checkout. Once upstream merges it, the
generators say so, and the patch is deleted.

## Credits

All protocol knowledge here is [OpenRazer](https://github.com/openrazer/openrazer)'s work —
years of reverse engineering by Terri Cain, Tim Theede and a long list of contributors. This project
adds a Windows transport and a translation layer; it does not add a single byte of new protocol
research.

Licensed **GPL-2.0-or-later**, the same as upstream, because the device database and the transpiled
recipes are derived from OpenRazer's GPL sources.

Not affiliated with or endorsed by Razer Inc. Razer, Chroma and Synapse are trademarks of Razer Inc.
