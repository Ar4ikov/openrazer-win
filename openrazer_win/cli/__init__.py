"""The ``openrazer-win`` command line interface."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from typing import Optional

from .._version import UPSTREAM_VERSION, __version__
from ..client import DaemonUnavailable, DeviceManager
from ..client.rpc import RpcClient, is_daemon_running
from ..core.device import DeviceError
from ..core.transport import (
    is_barracuda_interface, is_blackshark_interface, is_blackshark_v3x_interface,
    is_kraken_v3_interface,
)
from ..daemon.protocol import METHOD_NOT_FOUND, RpcError, endpoint_path
from ..devices.database import get_database
from ..devices.recipes import NotSupported
from ..hid.base import HidError
from ..protocol import barracuda, blackshark_v3x, kraken_v3

COLOURS = {
    'red': (255, 0, 0), 'green': (0, 255, 0), 'blue': (0, 0, 255),
    'white': (255, 255, 255), 'black': (0, 0, 0), 'yellow': (255, 255, 0),
    'cyan': (0, 255, 255), 'magenta': (255, 0, 255), 'orange': (255, 96, 0),
    'purple': (128, 0, 255), 'pink': (255, 64, 128), 'razer': (0, 255, 0),
}

#: Device classes that are plainly not lighting hardware, so an unknown product
#: id in one of them is not a gap worth reporting.
NON_LIGHTING_CLASSES = frozenset((
    'Camera', 'MEDIA', 'AudioEndpoint', 'Ports', 'Bluetooth', 'System',
    'Image', 'USB', 'SoftwareDevice'))

EFFECT_HELP = """\
none, on, static, spectrum, wave, wheel, reactive, blinking, custom,
breath_random, breath_single, breath_dual, breath_triple,
starlight_random, starlight_single, starlight_dual,
ripple, ripple_random, music, accent (host-rendered, need the daemon)

accent lights a device in the colour Windows is set to, and follows it.

On a headset, --zone left or --zone right gives one ear an effect of its own:
  openrazer-win effect music red --zone left
  openrazer-win effect spectrum --zone right"""

#: Effects the host can draw frame by frame for hardware that lacks them.
#: Reached automatically, because "spectrum" is what a user asks for whether or
#: not the firmware happens to implement it.
HOST_RENDERED_FALLBACK = {
    'spectrum': 'spectrum_soft',
    'wave': 'wave_soft',
    'breath_single': 'breath_soft',
    'starlight_single': 'starlight_soft',
}

INTEGRATION_HELP = """\
Examples:
  openrazer-win integration                  what is on, and what it is doing
  openrazer-win integration accent on        every device in the Windows accent
                                             colour, following it when it changes
  openrazer-win integration chroma on        games that support Razer Chroma light
                                             your devices, as they do with Synapse
  openrazer-win integration chroma off
  openrazer-win integration openrgb on       OpenRGB, and programs on its SDK, see
                                             and light your devices, on port 6742
  openrazer-win integration openrgb on --port 6743
                                             on another port, when OpenRGB's own SDK
                                             server has 6742"""

SNAPTAP_HELP = """\
Of two opposing keys, the one pressed last wins: the other is released for as
long as it is overridden. Done on this PC, not in the keyboard, so it applies to
every keyboard, and only while the daemon runs.

Examples:
  openrazer-win snaptap                  what is set, and what it is doing
  openrazer-win snaptap on               asks you to read a warning the first time
  openrazer-win snaptap on --accept      the same, having read it, for scripts
  openrazer-win snaptap off
  openrazer-win snaptap pair add a d     keys by position, whatever the layout
  openrazer-win snaptap pair remove a d  "remove" works the same for deny and allow
  openrazer-win snaptap deny add game.exe       stay out of this program
  openrazer-win snaptap allow add game.exe      work only in the programs listed"""

PROFILE_HELP = """A profile is a named snapshot of a device's settings: per-zone effect,
colours and brightness, the keyswitch mode, DPI and polling rate, what its keys
or side buttons are bound to, and on a keyboard Snap Tap. Devices do not store colours themselves -- the daemon holds
them -- so a profile is kept here and re-applied on demand.

The profile last saved or loaded is the device's active one, marked * in the
list. While the daemon runs, every later change is saved into it.

Examples:
  openrazer-win profile                list saved profiles
  openrazer-win profile save night     record what is set now; it becomes active
  openrazer-win profile load night     put it back and make it active
  openrazer-win profile delete night"""

DPI_STAGES_HELP = """\
The stages are the DPI values the button on the mouse goes through; the one in
use is shown in brackets.  Setting them sends all of them, and which is in use,
to the mouse, which keeps them.

Examples:
  openrazer-win dpi-stages                      show them
  openrazer-win dpi-stages 400 800 1600 3200    four stages, keeping the one in use
  openrazer-win dpi-stages 800x400 1600         X and Y apart for the first
  openrazer-win dpi-stages --active 2           use the second stage
  openrazer-win dpi-stages --next               the next stage, from the last back to the first
  openrazer-win dpi-stages --previous"""

HEADSET_HELP = """\
For headsets that keep their sound settings themselves: the BlackShark V2
HyperSpeed, the BlackShark V3, V3 Pro and V3 X HyperSpeed, and the Barracuda X.
They do not have all the same settings, and one that a headset lacks says so.

Examples:
  openrazer-win headset                  show what it is set to
  openrazer-win headset sidetone 8       hear your own voice, level 0-15
  openrazer-win headset sidetone off
  openrazer-win headset eq game          flat, game, music, movie or custom;
                                         on the V3 X: default, game, music, movie;
                                         the V3 has esports too, the V3 Pro custom
  openrazer-win headset eq off
  openrazer-win headset eq -3,0,0,0,0,0,0,2,3,3
                                         your own curve: ten bands, -9 to 6 dB;
                                         on the V3 X it is the curve of the preset
                                         chosen, -6 to 6 dB; on the V3 Pro its
                                         custom preset, -6 to 6 dB; on the Barracuda
                                         X steps of its own, -5 to 5
  openrazer-win headset dnd on           do not disturb
  openrazer-win headset led battery      off, link, battery or warning;
                                         the V3 Pro has no off
  openrazer-win headset nc on            the microphone's noise cancelling
  openrazer-win headset saving on        power saving on the radio
  openrazer-win headset trace            the Barracuda X and the BlackShark V3: the
                                         last requests and answers, for a bug report
  openrazer-win headset sleep 30         minutes before it turns off, 0 for never;
                                         the V3 X has no never and starts at 5, the
                                         Barracuda X takes 0, 5, 15, 30, 45 or 60,
                                         the V3 Pro 0, 15, 30, 45 or 60, and the V3
                                         the same without 0"""

ZONES_HELP = """\
Examples:
  openrazer-win zones                  list the zones
  openrazer-win zones red blue         left ear red, right ear blue
  openrazer-win zones "#ff8800"        every zone the same"""


class CliError(Exception):
    """A user-facing error; printed without a traceback."""


def parse_colour(text: str) -> tuple:
    """Accept ``red``, ``#ff0080``, ``ff0080`` or ``255,0,128``."""
    text = text.strip().lower()
    if text in COLOURS:
        return COLOURS[text]
    if ',' in text:
        parts = [int(part) for part in text.split(',')]
        if len(parts) != 3:
            raise CliError('colour needs three components: {0}'.format(text))
        return tuple(max(0, min(255, part)) for part in parts)
    hexed = text.lstrip('#')
    if len(hexed) == 3:
        hexed = ''.join(char * 2 for char in hexed)
    if len(hexed) != 6:
        raise CliError('cannot parse colour {0!r}; try red, #ff0080 or 255,0,128'
                       .format(text))
    try:
        value = int(hexed, 16)
    except ValueError as error:
        raise CliError('cannot parse colour {0!r}'.format(text)) from error
    return ((value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF)


def open_manager(args) -> DeviceManager:
    try:
        return DeviceManager(direct=args.direct)
    except DaemonUnavailable as error:
        raise CliError(
            '{0}\n\nStart it with:  openrazer-win daemon start\n'
            'Or work without it:  openrazer-win --direct ...'.format(error)) from error


def pick_devices(manager: DeviceManager, selector: Optional[str]) -> list:
    devices = manager.devices
    if not devices:
        raise CliError('no supported Razer devices found')
    if not selector or selector == 'all':
        return devices
    lowered = selector.lower()
    exact = [d for d in devices
             if lowered in (d.serial.lower(), '{0:04x}'.format(d.product_id))]
    if exact:
        return exact
    matches = manager.by_name(selector)
    if not matches:
        raise CliError('no device matches {0!r}; try: openrazer-win list'.format(selector))
    return matches


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_list(args) -> int:
    with open_manager(args) as manager:
        devices = manager.devices
        if args.json:
            print(json.dumps([{
                'serial': d.serial, 'name': d.name, 'type': d.type,
                'pid': '{0:04x}'.format(d.product_id),
                'firmware': d.firmware_version,
            } for d in devices], indent=2))
            return 0
        if not devices:
            print('No supported Razer devices found.')
            print('Run "openrazer-win doctor" to see what is attached.')
            return 1
        width = max(len(d.name) for d in devices)
        for device in devices:
            print('{0:<{1}}  {2:<9}  {3:<18}  {4}'.format(
                device.name, width, device.type, device.serial,
                device.firmware_version or ''))
    return 0


def cmd_info(args) -> int:
    with open_manager(args) as manager:
        payload = []
        for device in pick_devices(manager, args.device):
            capabilities = device.capabilities
            entry = {'name': device.name, 'serial': device.serial,
                     'type': device.type,
                     'pid': '{0:04x}'.format(device.product_id),
                     'firmware': device.firmware_version,
                     'capabilities': capabilities}
            for key, getter in (('battery', 'battery_level'),
                                ('charging', 'is_charging'),
                                ('dpi', 'dpi'), ('poll_rate', 'poll_rate'),
                                ('keyswitch_optimization', 'keyswitch_optimization')):
                flag = {'charging': 'battery'}.get(key, key)
                if capabilities.get(flag):
                    try:
                        entry[key] = getattr(device, getter)
                    except (RpcError, NotSupported):
                        entry[key] = None
            payload.append(entry)

        if args.json:
            print(json.dumps(payload, indent=2, default=str))
            return 0

        for entry in payload:
            capabilities = entry['capabilities']
            print('{0}  ({1})'.format(entry['name'], entry['type']))
            print('  serial      {0}'.format(entry['serial']))
            print('  product id  0x{0}'.format(entry['pid']))
            print('  firmware    {0}'.format(entry['firmware'] or 'unknown'))
            transport = capabilities.get('transport') or {}
            if capabilities.get('protocol') == 'razer-ble':
                # No HID interface to speak of; the address is what identifies it.
                print('  bluetooth   {0}  (LE, vendor GATT service)'.format(
                    transport.get('path') or '?'))
            elif transport:
                print('  interface   mi_{0:02d}  ({1} us wait)'.format(
                    transport.get('interface') or 0, transport.get('wait_us')))
            dimensions = capabilities.get('matrix_dimensions')
            if dimensions:
                print('  matrix      {0} rows x {1} columns'.format(*dimensions))
            for zone, zone_caps in capabilities.get('zones', {}).items():
                effects = ', '.join(zone_caps['effects']) or 'none'
                print('  zone {0:<14} {1}'.format(zone, effects))
                if zone_caps['brightness']:
                    print('  {0:<19} brightness supported'.format(''))
            if 'dpi' in entry:
                print('  dpi         {0} (max {1})'.format(
                    entry['dpi'], capabilities.get('max_dpi')))
            if 'poll_rate' in entry:
                print('  poll rate   {0} Hz  (supported: {1})'.format(
                    entry['poll_rate'],
                    ', '.join(str(r) for r in capabilities.get(
                        'supported_poll_rates', []))))
            if entry.get('keyswitch_optimization'):
                print('  keyswitch   {0}'.format(entry['keyswitch_optimization']))
            if 'battery' in entry and entry['battery'] is not None:
                print('  battery     {0}%{1}'.format(
                    entry['battery'], ' (charging)' if entry.get('charging') else ''))
            print()
    return 0


def cmd_effect(args) -> int:
    colour = parse_colour(args.colour) if args.colour else (0, 255, 0)
    colour2 = parse_colour(args.colour2) if args.colour2 else (0, 0, 255)
    colour3 = parse_colour(args.colour3) if args.colour3 else (255, 0, 0)

    with open_manager(args) as manager:
        failures = 0
        for device in pick_devices(manager, args.device):
            if not args.device and not device.zones:
                continue        # nothing on it lights up
            zone = args.zone or device.zone_for_effect(
                'custom' if args.effect in ('ripple', 'ripple_random', 'music', 'accent')
                else args.effect)
            fx = device.fx_for(zone)
            effect = args.effect
            rendered = False
            if effect in HOST_RENDERED_FALLBACK and not fx.has(effect):
                # The Bluetooth headset, for one, only knows a static colour.
                # Synapse fakes the rest by streaming frames, and so can we.
                effect = HOST_RENDERED_FALLBACK[effect]
                rendered = True
            try:
                _apply_effect(fx, effect, colour, colour2, colour3, args)
            except (RpcError, NotSupported, DaemonUnavailable) as error:
                print('{0}: {1}'.format(device.name, error), file=sys.stderr)
                failures += 1
                continue
            if not args.quiet:
                print('{0}: {1} on {2}{3}'.format(
                    device.name, args.effect, zone,
                    '  (host-rendered)' if rendered else ''))
    return 1 if failures else 0


def _apply_effect(fx, effect: str, colour, colour2, colour3, args) -> None:
    if effect == 'none':
        fx.none()
    elif effect == 'on':
        fx.on()
    elif effect == 'static':
        fx.static(*colour)
    elif effect == 'spectrum':
        fx.spectrum()
    elif effect == 'spectrum_soft':
        fx.spectrum_soft()
    elif effect == 'wave_soft':
        fx.wave_soft(*colour)
    elif effect == 'wave':
        fx.wave(args.direction, speed=getattr(args, 'wave_speed', None))
    elif effect == 'wheel':
        fx.wheel(args.direction)
    elif effect == 'reactive':
        fx.reactive(*colour, speed=args.speed)
    elif effect == 'blinking':
        fx.blinking(*colour)
    elif effect == 'breath_random':
        fx.breath_random()
    elif effect == 'breath_single':
        fx.breath_single(*colour)
    elif effect == 'breath_dual':
        fx.breath_dual(*colour, *colour2)
    elif effect == 'breath_triple':
        fx.breath_triple(*colour, *colour2, *colour3)
    elif effect == 'starlight_random':
        fx.starlight_random(args.speed)
    elif effect == 'starlight_single':
        fx.starlight_single(*colour, speed=args.speed)
    elif effect == 'starlight_dual':
        fx.starlight_dual(*colour, *colour2, speed=args.speed)
    elif effect == 'ripple':
        fx.ripple(*colour)
    elif effect == 'ripple_random':
        fx.ripple_random()
    elif effect == 'music':
        fx.music(*colour)
    elif effect == 'breath_soft':
        fx.breath_soft(*colour)
    elif effect == 'starlight_soft':
        fx.starlight_soft(*colour)
    elif effect == 'accent':
        fx.accent()
    elif effect == 'custom':
        fx.advanced.fill(colour).draw()
    else:
        raise CliError('unknown effect {0!r}\n\nAvailable:\n{1}'.format(
            effect, EFFECT_HELP))


def cmd_zones(args) -> int:
    """Give each of a device's zones its own colour, in one go."""
    colours = [parse_colour(text) for text in args.colours]
    with open_manager(args) as manager:
        failures = 0
        for device in pick_devices(manager, args.device):
            names = device.colour_zones()
            if not names:
                print('{0}: no addressable lighting zones'.format(device.name),
                      file=sys.stderr)
                failures += 1
                continue
            if not colours:
                print('{0}: {1}'.format(device.name, ', '.join(names)))
                continue
            wanted = colours * len(names) if len(colours) == 1 else colours
            if len(wanted) != len(names):
                print('{0} has {1} zones ({2}); give that many colours, or one'
                      .format(device.name, len(names), ', '.join(names)),
                      file=sys.stderr)
                failures += 1
                continue
            try:
                device.set_colour_zones(wanted)
            except (RpcError, NotSupported, DaemonUnavailable, ValueError) as error:
                print('{0}: {1}'.format(device.name, error), file=sys.stderr)
                failures += 1
                continue
            if not args.quiet:
                print('{0}: {1}'.format(device.name, ', '.join(
                    '{0}=#{1:02x}{2:02x}{3:02x}'.format(zone, *colour)
                    for zone, colour in zip(names, wanted))))
    return 1 if failures else 0


def cmd_profile(args) -> int:
    """Save, re-apply and remove named lighting profiles."""
    action = args.action
    if action in ('save', 'load', 'delete') and not args.name:
        raise CliError('"{0}" needs a profile name'.format(action))

    with open_manager(args) as manager:
        failures = 0
        for device in pick_devices(manager, args.device):
            try:
                if action == 'list':
                    _print_profiles(device, args)
                    continue
                result = getattr(device, action + '_profile')(args.name)
            except (RpcError, NotSupported, DaemonUnavailable) as error:
                print('{0}: {1}'.format(device.name, error), file=sys.stderr)
                failures += 1
                continue
            if not args.quiet:
                verb = {'save': 'saved', 'load': 'applied',
                        'delete': 'deleted'}[action]
                print('{0}: profile {1!r} {2}'.format(
                    device.name, result.get('name', args.name), verb))
    return 1 if failures else 0


MACRO_HELP = """\
Macro keys -- M1-M5 on a BlackWidow and the like -- work while the daemon runs.
Unbound, a macro key sends F13-F17 (M1-M5), which any program that takes
hotkeys can use.  Bound, it plays its macro instead:

  openrazer-win macro                              what is bound, per keyboard
  openrazer-win macro set M1 --keys "ctrl+shift+esc"
  openrazer-win macro set M2 --text "Hello"
  openrazer-win macro set M3 --launch "C:\\Windows\\notepad.exe"
  openrazer-win macro set M4 --disable             make the key do nothing
  openrazer-win macro record M5                    type the macro, then Enter
  openrazer-win macro clear M1                     back to sending F13

On the keyboard itself, Fn+F9 records a macro: press it, press a macro key,
type, then Fn+F9 again.  "macro watch" prints the raw key reports, for
working out a keyboard that does not respond.

A mouse's side buttons are MOUSE4 (back) and MOUSE5 (forward), reassigned on
the PC while the daemon runs.  A single key or shortcut is held for as long as
the button is.  Windows does not say which mouse a button came from, so a
binding applies to that button on every mouse while this one is connected:

  openrazer-win macro set MOUSE4 --keys "ctrl+c" -d deathadder
  openrazer-win macro set MOUSE5 --button middle -d deathadder
  openrazer-win macro clear MOUSE4 -d deathadder   back and forward again
"""


def _macro_client():
    try:
        return RpcClient(timeout=10.0)
    except DaemonUnavailable as error:
        raise CliError('{0}\n\nMacro keys need the daemon:  openrazer-win daemon start'.format(
            error)) from error


def _macro_devices(client, selector) -> list:
    devices = client.call('devices.list')
    if selector:
        needle = selector.lower()
        chosen = [d for d in devices if needle in (d['serial'].lower(), '{0:04x}'.format(d['pid']))
                  or needle in d['name'].lower()]
        if not chosen:
            raise CliError('no device matches {0!r}'.format(selector))
        return chosen
    listed = []
    for device in devices:
        info = client.call('macro.list', serial=device['serial'])
        if info['keys'] or info['bindings']:
            listed.append(device)
    if not listed:
        raise CliError('no keyboard with macro keys, and no mouse, is connected')
    return listed


def cmd_macro(args) -> int:
    from ..keys.codes import describe_event, parse_sequence

    if args.action == 'watch':
        return _macro_watch(args)
    client = _macro_client()
    try:
        devices = _macro_devices(client, args.device)
        if args.action == 'list':
            status = client.call('keys.status')
            for device in devices:
                info = client.call('macro.list', serial=device['serial'])
                state = 'handled' if info['handled'] else (
                    'not handled -- keys are idle' if status['running'] else
                    'not handled (the daemon runs with --no-keys)')
                print('{0}  ({1})'.format(device['name'], state))
                for key in info['keys'] or sorted(info['bindings']):
                    action = info['bindings'].get(key)
                    if action is None:
                        what = 'default'
                    elif action['type'] == 'keys':
                        downs = [describe_event(e) for e in action['events'] if e['down']]
                        what = 'keys: {0}'.format(' '.join(downs[:12]) + (
                            ' ...' if len(downs) > 12 else ''))
                    elif action['type'] == 'text':
                        what = 'text: {0!r}'.format(action['text'])
                    elif action['type'] == 'launch':
                        what = 'launch: {0}'.format(action['target'])
                    elif action['type'] == 'button':
                        what = 'mouse button: {0}'.format(action['button'])
                    else:
                        what = 'disabled'
                    print('  {0:<6} {1}'.format(key, what))
            return 0

        if not args.key:
            raise CliError('"macro {0}" needs a key, such as M1, or a mouse\'s MOUSE4 or '
                           'MOUSE5'.format(args.action))
        key = args.key.upper()
        if len(devices) > 1:
            raise CliError('several devices match; pick one with --device')
        serial = devices[0]['serial']

        if args.action == 'clear':
            client.call('macro.delete', serial=serial, key=key)
            print('{0}: back to its default'.format(key))
            return 0
        if args.action == 'set':
            if args.keys:
                try:
                    action = {'type': 'keys', 'events': parse_sequence(args.keys)}
                except ValueError as error:
                    raise CliError(str(error)) from error
            elif args.text:
                action = {'type': 'text', 'text': args.text}
            elif args.launch:
                action = {'type': 'launch', 'target': args.launch}
            elif args.button:
                action = {'type': 'button', 'button': args.button}
            elif args.disable:
                action = {'type': 'disabled'}
            else:
                raise CliError('say what the key does: --keys, --text, --launch, --button '
                               'or --disable')
            client.call('macro.set', serial=serial, key=key, action=action)
            print('{0}: bound'.format(key))
            return 0
        if args.action == 'record':
            client.call('macro.record_start', serial=serial, key=key)
            print('Recording {0}: type the macro, then press Enter here.'.format(key))
            try:
                input()
            finally:
                saved = client.call('macro.record_stop')
            if saved:
                print('{0}: recorded {1} key events'.format(key, len(saved['events'])))
            else:
                print('{0}: nothing recorded; it is back to its default'.format(key))
            return 0
        if args.action == 'play':
            client.call('macro.play', serial=serial, key=key)
            return 0
    except RpcError as error:
        raise CliError(str(error)) from error
    finally:
        client.close()
    return 0


def _macro_watch(args) -> int:
    """Print every vendor key report, straight from the hardware."""
    import threading

    from ..hid import get_backend
    from ..keys.service import is_event_collection, parse_report
    from ..protocol.report import VENDOR_ID

    backend = get_backend()
    infos = [i for i in backend.enumerate(vendor_id=VENDOR_ID) if is_event_collection(i)]
    if args.device:
        infos = [i for i in infos if args.device.lower() in '{0:04x}'.format(i.product_id)]
    readers = []
    for info in infos:
        try:
            readers.append(backend.open_input(info))
            print('listening on {0}'.format(info.describe()))
        except (HidError, OSError) as error:
            print('cannot read {0}: {1}'.format(info.describe(), error))
    if not readers:
        print('No readable Razer key collections.  Is the keyboard plugged in?')
        return 1
    print('Press macro keys and Fn combinations; Ctrl+C to stop.  A keyboard only '
          'reports these in driver mode, so keep the daemon running.')
    stop = threading.Event()

    def follow(reader):
        while not stop.is_set():
            try:
                report = reader.read(0.5)
            except (HidError, OSError):
                return
            if report:
                codes = parse_report(report)
                print('{0:04x}  {1}  {2}'.format(
                    reader.info.product_id, report.hex(' '),
                    '' if codes is None else 'held: ' + (
                        ' '.join('{0:02x}'.format(c) for c in sorted(codes)) or 'nothing')))

    threads = [threading.Thread(target=follow, args=(r,), daemon=True) for r in readers]
    for thread in threads:
        thread.start()
    try:
        while True:
            stop.wait(1.0)
    except KeyboardInterrupt:
        stop.set()
    for reader in readers:
        reader.close()
    return 0


def _print_profiles(device, args) -> None:
    profiles = device.profiles
    if args.json:
        print(json.dumps({'device': device.name, 'profiles': profiles}, indent=2))
        return
    if not profiles:
        print('{0}: no saved profiles'.format(device.name))
        print('  save one with:  openrazer-win profile save <name>')
        return
    print('{0}:'.format(device.name))
    width = max(len(entry['name']) for entry in profiles)
    for entry in profiles:
        print('  {0} {1:<{2}}  {3}  ({4})'.format(
            '*' if entry.get('active') else ' ', entry['name'], width, entry.get('saved') or '',
            ', '.join(entry.get('zones') or []) or 'no zones'))


def cmd_brightness(args) -> int:
    with open_manager(args) as manager:
        for device in pick_devices(manager, args.device):
            if not args.device and not device.zones:
                continue        # nothing on it lights up
            fx_zone = args.zone or device.zone_with_brightness()
            if args.value is None:
                try:
                    print('{0}: {1}%'.format(
                        device.name,
                        device._call('get_brightness', zone=fx_zone)))
                except (RpcError, NotSupported) as error:
                    print('{0}: {1}'.format(device.name, error), file=sys.stderr)
                continue
            device._call('set_brightness', args.value, zone=fx_zone)
            if not args.quiet:
                print('{0}: brightness {1}% on {2}'.format(
                    device.name, args.value, fx_zone))
    return 0


def cmd_dpi(args) -> int:
    with open_manager(args) as manager:
        for device in pick_devices(manager, args.device):
            if not device.has('dpi'):
                continue
            if args.x is None:
                print('{0}: {1}'.format(device.name, device.dpi))
                continue
            device.dpi = (args.x, args.y if args.y is not None else args.x)
            if not args.quiet:
                print('{0}: dpi {1}'.format(device.name, device.dpi))
    return 0


#: How many DPI stages a mouse takes, as in upstream and Studio.
MAX_DPI_STAGES = 5


def parse_stage(text: str) -> tuple:
    """A DPI stage as typed: ``800``, or ``800x1200`` for X and Y apart."""
    x, separator, y = text.strip().lower().partition('x')
    try:
        return int(x), int(y) if separator else int(x)
    except ValueError as error:
        raise CliError('cannot read DPI stage {0!r}; try 800 or 800x1200'.format(text)) from error


def _show_stage(stage) -> str:
    return str(stage[0]) if stage[0] == stage[1] else '{0}x{1}'.format(*stage)


def cmd_dpi_stages(args) -> int:
    """The DPI stages the button on a mouse goes through, and which is in use
    (issue #46): switching stage from a script or a hotkey program."""
    with open_manager(args) as manager:
        found = []
        for device in pick_devices(manager, args.device):
            if not device.has('dpi_stages'):
                continue
            active, stages = device.dpi_stages
            if args.stages or args.active is not None or args.next or args.previous:
                wanted = [parse_stage(text) for text in args.stages] or list(stages)
                if not 1 <= len(wanted) <= MAX_DPI_STAGES:
                    raise CliError('a mouse takes 1 to {0} DPI stages, not {1}'.format(
                        MAX_DPI_STAGES, len(wanted)))
                if args.active is not None:
                    active = args.active
                elif args.next:
                    active = active % len(wanted) + 1
                elif args.previous:
                    active = (active - 2) % len(wanted) + 1
                else:
                    active = min(max(active, 1), len(wanted))
                if not 1 <= active <= len(wanted):
                    raise CliError('there is no stage {0}: {1} has {2}'.format(
                        active, device.name, len(wanted)))
                device.set_dpi_stages(active, wanted)
                active, stages = device.dpi_stages
            found.append({'device': device.name, 'serial': device.serial,
                          'active': active, 'stages': [list(stage) for stage in stages]})
        if not found:
            raise CliError('no connected mouse has DPI stages')
    if args.json:
        print(json.dumps(found, indent=2))
    elif not args.quiet or not (args.stages or args.active is not None or args.next
                                or args.previous):
        for entry in found:
            shown = ['[{0}]'.format(_show_stage(stage)) if i + 1 == entry['active']
                     else _show_stage(stage) for i, stage in enumerate(entry['stages'])]
            print('{0}: stage {1} of {2}: {3}'.format(
                entry['device'], entry['active'], len(entry['stages']), ', '.join(shown)))
    return 0


def cmd_poll_rate(args) -> int:
    with open_manager(args) as manager:
        for device in pick_devices(manager, args.device):
            if not device.has('poll_rate'):
                continue
            if args.rate is None:
                print('{0}: {1} Hz'.format(device.name, device.poll_rate))
                continue
            device.poll_rate = args.rate
            if not args.quiet:
                print('{0}: poll rate {1} Hz'.format(device.name, device.poll_rate))
    return 0


def cmd_keyswitch(args) -> int:
    with open_manager(args) as manager:
        found = False
        for device in pick_devices(manager, args.device):
            if not device.has('keyswitch_optimization'):
                continue
            found = True
            if args.mode is None:
                print('{0}: {1}'.format(device.name, device.keyswitch_optimization))
                continue
            device.keyswitch_optimization = args.mode
            if not args.quiet:
                print('{0}: keyswitch optimization {1}'.format(
                    device.name, device.keyswitch_optimization))
        if not found:
            # A mode that went nowhere must not look as if it was set.
            raise CliError('no connected keyboard has keyswitch optimization')
    return 0


def cmd_battery(args) -> int:
    with open_manager(args) as manager:
        found = False
        for device in pick_devices(manager, args.device):
            if not device.has('battery'):
                continue
            found = True
            _read_afresh(device)
            print('{0}: {1}%{2}'.format(
                device.name, device.battery_level,
                ' (charging)' if device.is_charging else ''))
        if not found:
            print('No battery-powered devices connected.')
    return 0


def _shown(enabled: bool) -> str:
    return 'on ' if enabled else 'off'


def cmd_integration(args) -> int:
    try:
        client = RpcClient(timeout=10.0)
    except DaemonUnavailable as error:
        raise CliError('{0}\n\nIntegrations need the daemon:  openrazer-win daemon start'.format(
            error)) from error
    try:
        if args.name:
            if args.state is None:
                raise CliError('on or off?  openrazer-win integration {0} on'.format(args.name))
            params = {'name': args.name, 'enabled': args.state == 'on'}
            if args.port is not None:
                params['port'] = args.port
            status = client.call('integration.set', **params)
        elif args.port is not None:
            raise CliError('a port for what?  openrazer-win integration openrgb on --port {0}'.format(
                args.port))
        else:
            status = client.call('integration.status')
    except RpcError as error:
        raise CliError(str(error)) from error
    finally:
        client.close()
    if args.json:
        print(json.dumps(status, indent=2))
        return 0
    accent = status['accent']
    colour = ('#{0:02X}{1:02X}{2:02X}'.format(*accent['colour'])
              if accent.get('colour') else 'not available here')
    print('accent      {0}   Windows accent colour {1}'.format(_shown(accent['enabled']), colour))
    chroma = status['chroma']
    line = 'chroma      {0}'.format(_shown(chroma['enabled']))
    if chroma.get('listening'):
        line += '   answering games on port {0}'.format(chroma['port'])
    elif chroma.get('error'):
        line += '   {0}'.format(chroma['error'])
    print(line)
    for app in chroma.get('apps') or []:
        print('            {0}{1}'.format(app, '  (showing)' if app == chroma.get('showing') else ''))
    failed = chroma['enabled'] and not chroma.get('listening')
    openrgb = status.get('openrgb')
    if openrgb is not None:     # absent from daemons before 1.7.0
        line = 'openrgb     {0}'.format(_shown(openrgb['enabled']))
        if openrgb.get('listening'):
            clients = openrgb.get('clients') or []
            line += '   listening on port {0}; {1}'.format(
                openrgb['port'], 'connected: ' + ', '.join(clients) if clients else 'nothing connected')
        elif openrgb.get('error'):
            line += '   {0}'.format(openrgb['error'])
        print(line)
        failed = failed or (openrgb['enabled'] and not openrgb.get('listening'))
    return 1 if failed else 0


def _snaptap_changes(args, status: dict) -> dict:
    """What ``snaptap.set`` should be told for this command line."""
    from ..keys.codes import canonical_name

    if args.action == 'pair':
        if len(args.items) != 2:
            raise CliError('openrazer-win snaptap pair add|remove KEY KEY')
        pairs = [list(pair) for pair in status['pairs']]
        if args.verb == 'add':
            return {'pairs': pairs + [args.items]}
        wanted = {canonical_name(item) for item in args.items}
        left = [pair for pair in pairs if set(pair) != wanted]
        if len(left) == len(pairs):
            raise CliError('no such pair: {0}'.format(' '.join(args.items)))
        return {'pairs': left}
    if len(args.items) != 1:
        raise CliError('openrazer-win snaptap {0} add|remove PROGRAM.exe'.format(args.action))
    programs = list(status[args.action])
    name = args.items[0].strip().lower()
    if args.verb == 'add':
        return {args.action: programs + [name]}
    if name not in programs:
        raise CliError('{0} is not on the {1} list'.format(name, args.action))
    programs.remove(name)
    return {args.action: programs}


def cmd_snaptap(args) -> int:
    lists = args.action in ('pair', 'deny', 'allow')
    if lists != (args.verb is not None) or (args.items and not lists):
        raise CliError('openrazer-win snaptap [on|off | pair|deny|allow add|remove ...]')
    try:
        client = RpcClient(timeout=10.0)
    except DaemonUnavailable as error:
        raise CliError('{0}\n\nSnap Tap needs the daemon:  openrazer-win daemon start'.format(
            error)) from error
    try:
        status = client.call('snaptap.status')
        if args.action == 'on':
            changes = {'enabled': True}
            if not status['acknowledged']:
                from ..keys.snaptap import WARNING
                print(WARNING, file=sys.stderr)
                if not args.accept:
                    if not sys.stdin.isatty():
                        raise CliError('nothing to answer with here; having read that, add --accept')
                    if input('Turn Snap Tap on? [y/N] ').strip().lower() not in ('y', 'yes'):
                        print('Left off.')
                        return 0
                changes['acknowledged'] = True
            status = client.call('snaptap.set', **changes)
        elif args.action == 'off':
            status = client.call('snaptap.set', enabled=False)
        elif lists:
            status = client.call('snaptap.set', **_snaptap_changes(args, status))
    except RpcError as error:
        raise CliError(str(error)) from error
    finally:
        client.close()
    if args.json:
        print(json.dumps(status, indent=2))
        return 0
    print('snap tap    {0}   applies to every keyboard'.format(_shown(status['enabled'])))
    if status['enabled']:
        print('            Some games forbid this. Turn it off in those games.')
        if status['running']:
            state = 'paused: {0}'.format(status['paused']) if status['paused'] else 'working'
            print('state       {0}  (in front: {1})'.format(state, status['foreground'] or 'unknown'))
        else:
            print('state       not working: see the daemon log')
    print('pairs       {0}'.format(', '.join(
        ' + '.join(key[4:] for key in pair) for pair in status['pairs']) or 'none'))
    print('deny        {0}'.format(', '.join(status['deny']) or 'none'))
    print('allow       {0}'.format(', '.join(status['allow']) or 'every program not denied'))
    latency = status['latency_us']
    if latency['samples']:
        print('hook        p50 {p50} us, p99 {p99} us, max {max} us, {samples} keys'.format(**latency))
    return 1 if status['enabled'] and not status['running'] else 0


def cmd_headset(args) -> int:
    with open_manager(args) as manager:
        headsets = [device for device in pick_devices(manager, args.device)
                    if device.has('audio')]
        if not headsets:
            print('No headset with sound settings connected.')
            return 1
        failures = 0
        for device in headsets:
            try:
                if args.setting == 'trace':
                    lines = device._call('get_trace')
                    print('{0}: the last {1} requests and answers'.format(device.name, len(lines)))
                    for line in lines:
                        print('  ' + line)
                elif args.setting:
                    _set_headset(device, args.setting, args.value)
                else:
                    _show_headset(device)
            except (RpcError, NotSupported, DeviceError) as error:
                print('{0}: {1}'.format(device.name, error), file=sys.stderr)
                failures += 1
    return 1 if failures else 0


def cmd_buttons(args) -> int:
    with open_manager(args) as manager:
        mice = [device for device in pick_devices(manager, args.device)
                if device.type == 'mouse']
        if not mice:
            print('No mouse connected.')
            return 1
        failures = 0
        for device in mice:
            try:
                found = device._call('probe_onboard_buttons')
            except (RpcError, NotSupported, DeviceError) as error:
                print('{0}: {1}'.format(device.name, error), file=sys.stderr)
                failures += 1
                if isinstance(error, RpcError) and error.code == METHOD_NOT_FOUND:
                    _blame_old_daemon()
                    break
                continue
            _show_buttons(device.name, found)
    return 1 if failures else 0


def _blame_old_daemon() -> None:
    """Say so when the daemon that answered is older than this command (#24)."""
    running = daemon_version_mismatch()
    if running:
        print('The daemon running is version {0}, this is {1}. Restart it with\n'
              '  openrazer-win daemon restart\n'
              'or quit the old one from its tray icon, then try again.'.format(
                  running, __version__), file=sys.stderr)


def _show_buttons(name: str, found: dict) -> None:
    print(name)
    if not found['verified']:
        print("  (read only: the port has not changed this mouse's buttons yet)")
    if found['profiles']:
        print('  profiles    {0}, active {1}'.format(
            ', '.join(str(p) for p in found['profiles']), found['active']))
    for row in found['bindings']:
        print('  {0:<12} {1:<10} {2}'.format(row['name'], row['layer'], row['action']))
    for error in found['errors']:
        print('  ! ' + error)
    if not found['bindings'] and not found['errors']:
        print('  no buttons listed')


def _read_afresh(device) -> None:
    """Have a headset asked now that is otherwise asked once a minute.

    The daemon answers Studio's polling from what it read last; whoever types a
    command wants to know how things stand.
    """
    if device.capabilities.get('cached_readings'):
        device._call('refresh_readings')


def _show_headset(device) -> None:
    _read_afresh(device)
    audio = device.audio
    print(device.name)
    if not audio['connected']:
        print('  switched off, or out of range of its receiver')
        return
    print('  battery     {0}%{1}'.format(
        device.battery_level, ' (charging)' if device.is_charging else ''))
    # Not every headset has every setting: one it lacks is not in what it reports.
    if 'microphone_muted' in audio:
        print('  microphone  {0}'.format('muted' if audio['microphone_muted'] else 'on'))
    if 'sidetone' in audio:
        print('  sidetone    {0}'.format(
            'level {0}'.format(audio['sidetone_level']) if audio['sidetone'] else 'off'))
    if 'equalizer_preset' in audio:
        print('  equalizer   {0}'.format(
            audio['equalizer_preset'] if audio.get('equalizer', True) else 'off'))
    if 'equalizer_bands' in audio:
        per_preset = device.capabilities['audio'].get('equalizer_curve_per_preset')
        print('  {0}   {1}'.format('its curve' if per_preset else 'custom EQ',
                                 ' '.join(str(g) for g in audio['equalizer_bands'])))
    for key, label in (('do_not_disturb', 'do not disturb'),
                       ('microphone_noise_cancelling', 'noise cancelling'),
                       ('power_saving', 'power saving')):
        if key in audio:
            print('  {0}  {1}'.format(label, 'on' if audio[key] else 'off'))
    if 'dongle_led' in audio:
        print('  receiver    {0}'.format(audio['dongle_led']))
    if device.capabilities.get('idle_time'):
        print('  turns off   {0}'.format(
            'after {0} min'.format(device.idle_time // 60) if device.idle_time else 'never'))


def _on_off(value: Optional[str]) -> bool:
    if value in ('on', 'off'):
        return value == 'on'
    raise CliError('say on or off')


def _set_headset(device, setting: str, value: Optional[str]) -> None:
    if value is None:
        raise CliError('{0} needs a value; see openrazer-win headset --help'.format(setting))
    try:
        if setting == 'sidetone':
            if value not in ('on', 'off'):
                level = int(value)
                device.set_sidetone_level(level)
                # Switching it on at 0 would bring back a level to hear it at.
                value = 'on' if level else 'off'
            device.set_sidetone(_on_off(value))
        elif setting == 'eq':
            if value in ('on', 'off'):
                device.set_equalizer(_on_off(value))
            elif ',' in value:
                device.set_equalizer_bands([int(gain) for gain in value.split(',')])
            else:
                device.set_equalizer_preset(value)
        elif setting == 'dnd':
            device.set_do_not_disturb(_on_off(value))
        elif setting == 'led':
            device.set_dongle_led(value)
        elif setting == 'nc':
            device.set_microphone_noise_cancelling(_on_off(value))
        elif setting == 'saving':
            device.set_power_saving(_on_off(value))
        elif setting == 'sleep':
            device.idle_time = int(value) * 60
    except ValueError as error:
        raise CliError('cannot read {0!r} as a number'.format(value)) from error


def _byte_from_one(text: str) -> int:
    """A number 1-255, for argparse: the device would take 0 and 256 as something else."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError('{0!r} is not a number'.format(text)) from None
    if not 1 <= value <= 255:
        raise argparse.ArgumentTypeError('{0} is outside 1-255'.format(value))
    return value


def cmd_supported(args) -> int:
    database = get_database()
    entries = database.find(args.search) if args.search else list(database)
    if args.json:
        print(json.dumps([entry.to_dict() for entry in entries], indent=2))
        return 0
    by_type: dict = {}
    for entry in entries:
        by_type.setdefault(entry.type, []).append(entry)
    from ..core.manager import WINDOWS_UNREACHABLE

    for device_type in sorted(by_type):
        print('{0} ({1})'.format(device_type, len(by_type[device_type])))
        for entry in sorted(by_type[device_type], key=lambda e: e.name):
            out_of_reach = '  (needs a driver)' if entry.pid in WINDOWS_UNREACHABLE else ''
            print('  {0:04x}  {1}{2}'.format(entry.pid, entry.name, out_of_reach))
    print('\n{0} devices in total.'.format(len(entries)))
    if any(entry.pid in WINDOWS_UNREACHABLE for entry in entries):
        print('"Needs a driver": Windows\' own driver cannot send what it takes. '
              '`openrazer-win driver install` puts libusb-win32\'s filter on it.')
    return 0


def _driver_pids(args) -> list:
    from ..core.manager import WINDOWS_UNREACHABLE
    from ..hid import get_backend
    from ..protocol.report import VENDOR_ID

    if args.pid:
        try:
            pids = sorted({int(text, 16) for text in args.pid})
        except ValueError as error:
            raise CliError('--pid takes a hex product id, like 0016') from error
        unknown = [pid for pid in pids if pid not in WINDOWS_UNREACHABLE]
        if unknown:
            raise CliError('the filter driver is only for {0}, not {1}'.format(
                ', '.join('{0:04x}'.format(p) for p in sorted(WINDOWS_UNREACHABLE)),
                ', '.join('{0:04x}'.format(p) for p in unknown)))
        return pids
    try:
        collections = get_backend().enumerate(vendor_id=VENDOR_ID)
    except Exception:  # noqa: BLE001 - nothing attached is the same answer
        collections = []
    return sorted({info.product_id for info in collections} & set(WINDOWS_UNREACHABLE))


def cmd_driver(args) -> int:
    """Install, remove or check libusb-win32's filter on the DeathAdder 3.5G (issue #29)."""
    from .. import usbfilter

    pids = _driver_pids(args)
    if args.action == 'status':
        library = usbfilter.open_library()
        reachable = [pid for pid in pids if library is not None and library.present(0x1532, pid)]
        status = {'installed': library is not None, 'version': usbfilter.VERSION,
                  'attached': ['{0:04x}'.format(p) for p in pids],
                  'reachable': ['{0:04x}'.format(p) for p in reachable]}
        if args.json:
            print(json.dumps(status))
            return 0
        print('libusb-win32 {0}'.format('installed' if library is not None else 'not installed'))
        if not pids:
            print('No DeathAdder 3.5G is plugged in.')
        for pid in pids:
            print('{0:04x}  {1}'.format(pid, 'reached through the filter' if pid in reachable
                                        else 'no filter on it yet: openrazer-win driver install'))
        return 0

    if args.action == 'remove' and not args.pid:
        # Off every mouse it was put on, plugged in or not.
        pids = sorted(set(pids) | set(usbfilter.recorded_pids()))
    if not pids and not (args.action == 'remove' and args.purge):
        raise CliError('no DeathAdder 3.5G is plugged in; plug it in first, or name it with '
                       '--pid 0016')
    if args.action == 'install':
        action = usbfilter.install
    else:
        def action(pids):
            return usbfilter.remove(pids, purge=args.purge)
    if not usbfilter.is_admin():
        if args.result:
            raise CliError('this needs administrator rights')
        return _driver_elevated(args, pids)

    try:
        done = action(pids)
        outcome = {'ok': True, 'done': done}
    except (usbfilter.DriverError, OSError, subprocess.SubprocessError) as error:
        outcome = {'ok': False, 'error': str(error)}
    if args.result:
        with open(args.result, 'w', encoding='utf-8') as handle:
            json.dump(outcome, handle)
    return _driver_report(outcome, args)


def _driver_elevated(args, pids: list) -> int:
    """Run this same command as administrator and report what it did."""
    import tempfile

    from ..elevate import Declined, run_elevated

    handle, result = tempfile.mkstemp(prefix='openrazer-driver-', suffix='.json')
    os.close(handle)
    try:
        command = ['driver', args.action, '--result', result]
        if args.purge:
            command.append('--purge')
        for pid in pids:
            command += ['--pid', '{0:04x}'.format(pid)]
        try:
            code = run_elevated(command)
        except Declined as error:
            raise CliError(str(error)) from error
        try:
            with open(result, encoding='utf-8') as source:
                outcome = json.load(source)
        except (OSError, ValueError):
            outcome = {'ok': False, 'error': 'the administrator run ended ({0}) without saying '
                                             'what it did'.format(code)}
    finally:
        try:
            os.remove(result)
        except OSError:
            pass
    return _driver_report(outcome, args)


def _driver_report(outcome: dict, args) -> int:
    if outcome.get('ok') and not args.result:
        # The daemon looks again, so the mouse turns up (or goes) without a restart.
        try:
            client = RpcClient(timeout=10.0)
            try:
                client.call('daemon.rescan')
            finally:
                client.close()
        except Exception:  # noqa: BLE001 - no daemon running is fine
            pass
    if args.json:
        print(json.dumps(outcome))
    elif outcome.get('ok'):
        for line in outcome.get('done', []):
            print(line)
        print('Done.')
    else:
        print('error: {0}'.format(outcome.get('error')), file=sys.stderr)
    return 0 if outcome.get('ok') else 1


def cmd_daemon(args) -> int:
    if args.action == 'status':
        return _daemon_status(args)
    if args.action == 'stop':
        return 0 if stop_daemon(report=True) else 1
    if args.action == 'restart':
        stop_daemon(report=False)
        return _daemon_start(args)
    if args.action == 'run':
        from ..daemon import logs
        from ..daemon.server import serve
        logs.configure(getattr(args, 'verbose', False))
        serve(enable_effects=not args.no_effects,
              enable_keys=not getattr(args, 'no_keys', False))
        return 0
    return _daemon_start(args)


def stop_daemon(report: bool = True, timeout: float = 10.0) -> bool:
    """Ask the daemon to exit and wait until it has.  True if one was stopped."""
    try:
        client = RpcClient(timeout=5.0)
        client.call('daemon.shutdown')
        client.close()
    except DaemonUnavailable as error:
        # Clear the leftover endpoint file, or every later command reports
        # a connection failure against a daemon that is long gone.
        from ..daemon.protocol import Endpoint
        Endpoint.remove()
        if report:
            print('daemon is not running ({0})'.format(error))
        return False
    except RpcError as error:
        if report:
            print('daemon refused the shutdown request ({0})'.format(error))
        return False
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and is_daemon_running():
        time.sleep(0.2)
    if report:
        print('daemon stopped')
    return True


def daemon_version_mismatch() -> Optional[str]:
    """The running daemon's version, if it is not this one.

    The daemon outlives upgrades: a new client talking to the old daemon gets
    the old daemon's bugs, which reads as the new release not fixing them.
    """
    try:
        client = RpcClient(timeout=3.0)
        info = client.call('daemon.version')
        client.close()
    except (DaemonUnavailable, RpcError, OSError):
        return None
    version = info.get('version')
    return version if version and version != __version__ else None


def _daemon_status(args) -> int:
    try:
        client = RpcClient(timeout=3.0)
        info = client.call('daemon.version')
        devices = client.call('devices.list')
        effects = client.call('effect.status')
        client.close()
    except (DaemonUnavailable, RpcError) as error:
        print('daemon: not running ({0})'.format(error))
        return 1
    if args.json:
        print(json.dumps({'daemon': info, 'devices': devices, 'effects': effects},
                         indent=2))
        return 0
    print('daemon      running (pid {0})'.format(info['pid']))
    print('version     {0}  (openrazer {1})'.format(info['version'], info['upstream']))
    if info['version'] != __version__:
        print('            not this version ({0}): openrazer-win daemon restart'.format(
            __version__))
    if info.get('state') == 'starting':
        print('state       still finding devices')
    for name in info.get('pending') or []:
        print('waiting     {0} (found, not answering yet)'.format(name))
    print('uptime      {0}s'.format(info['uptime']))
    print('backend     {0}'.format(info['backend']))
    print('devices     {0}'.format(len(devices)))
    for device in devices:
        print('              {0}  {1}'.format(device['name'], device['serial']))
    active = effects.get('active') or {}
    print('effects     {0}'.format(
        ', '.join('{0}={1}'.format(k, v) for k, v in active.items()) or 'none active'))
    return 0


#: PyInstaller puts these in the environment of a running onefile app.  A child
#: that inherits them believes it is the same launch and reuses the parent's
#: extraction directory, so the parent cannot delete it on exit -- that is the
#: "Failed to remove temporary directory" warning.
_PYINSTALLER_ENV = ('_MEIPASS2', '_PYI_ARCHIVE_FILE', '_PYI_APPLICATION_HOME_DIR',
                    '_PYI_PARENT_PROCESS_LEVEL')


def daemon_command() -> list:
    """How to launch the daemon from wherever this code is running.

    A PyInstaller build has no importable ``-m`` target, so the frozen binary
    re-invokes itself.  Both frozen entry points accept CLI arguments, so this
    works from ``openrazer-win.exe`` and ``openrazer-win-gui.exe`` alike.
    """
    if getattr(sys, 'frozen', False):
        return [sys.executable, 'daemon', 'run']
    return [sys.executable, '-m', 'openrazer_win.daemon.main']


def child_environment() -> dict:
    """A copy of the environment safe to hand to a spawned daemon."""
    environment = dict(os.environ)
    for name in _PYINSTALLER_ENV:
        environment.pop(name, None)
    return environment


def daemon_creation_flags() -> int:
    """How to start the daemon so it outlives this console and shows nothing.

    A console of its own without a window, in a process group of its own --
    not ``DETACHED_PROCESS``, which leaves it no console at all.  The frozen
    daemon is a one-file build whose bootloader runs the real program as a
    child, and so is pip's ``openrazer-win.exe`` launcher; a detached parent
    left that child nothing to inherit, so Windows opened a new, visible
    console for it, and closing that window killed the daemon.
    """
    return (getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)
            | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0x00000200))


def start_daemon_detached(no_effects: bool = False, timeout: float = 15.0,
                          no_keys: bool = False) -> bool:
    """Spawn the daemon so it outlives this process.  True once it answers.

    Shared with the GUI, which needs the same behaviour without an argparse
    namespace to hand over.
    """
    if is_daemon_running():
        return True
    command = daemon_command()
    if no_effects:
        command.append('--no-effects')
    if no_keys:
        command.append('--no-keys')
    creationflags = 0
    if sys.platform == 'win32':
        creationflags = daemon_creation_flags()
    subprocess.Popen(command, creationflags=creationflags,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL, close_fds=True,
                     env=child_environment())

    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if is_daemon_running():
            return True
        time.sleep(0.25)
    return False


def _daemon_start(args) -> int:
    from ..daemon import autostart
    try:
        refreshed = autostart.refresh()
    except autostart.AutostartError:
        refreshed = None
    if refreshed:
        print('autostart pointed at a program that no longer exists; now:\n  {0}'.format(
            refreshed))
    if is_daemon_running():
        print('daemon is already running')
        running = daemon_version_mismatch()
        if running:
            print('it is version {0}, this is {1}; restart it to use this one:\n'
                  '  openrazer-win daemon restart'.format(running, __version__))
        return 0
    if start_daemon_detached(getattr(args, 'no_effects', False),
                             no_keys=getattr(args, 'no_keys', False)):
        print('daemon started')
        return 0
    from ..daemon.logs import log_path
    print('daemon did not come up. Its log is at:\n  {0}\n'
          'Or run it in the foreground:  openrazer-win daemon run'.format(log_path()),
          file=sys.stderr)
    return 1


def cmd_autostart(args) -> int:
    from ..daemon.autostart import AutostartError, disable, enable, status

    try:
        if args.action == 'status':
            command = status()
            if args.json:
                print(json.dumps({'enabled': command is not None,
                                  'command': command}, indent=2))
                return 0
            if command is None:
                print('autostart: off')
                print('Turn it on with:  openrazer-win autostart enable')
                return 1
            print('autostart: on')
            print('command:   {0}'.format(command))
            return 0

        if args.action == 'disable':
            if disable():
                print('autostart disabled')
            else:
                print('autostart was already off')
            return 0

        command = enable(args.no_effects)
        print('autostart enabled; the daemon will start at logon')
        print('command:   {0}'.format(command))
        print('\nRemove it later with:  openrazer-win autostart disable')
        print('It also shows up in Task Manager under Startup apps.')
        return 0
    except AutostartError as error:
        raise CliError(str(error)) from error


def cmd_doctor(args) -> int:
    from ..hid import get_backend, is_supported_platform
    from ..protocol.report import VENDOR_ID
    from ..core.transport import FEATURE_BUFFER_SIZE

    print('openrazer-win {0}  (device data from openrazer {1})'.format(
        __version__, UPSTREAM_VERSION))
    print('python       {0}'.format(sys.version.split()[0]))
    print('platform     {0}'.format(sys.platform))
    if not is_supported_platform():
        print('\nThis is not Windows, so only the emulator backend is available.')

    database = get_database()
    print('database     {0} supported product ids'.format(len(database)))
    print('endpoint     {0}{1}'.format(
        endpoint_path(), '' if os.path.exists(endpoint_path()) else '  (absent)'))
    from ..daemon.logs import log_path
    print('daemon log   {0}{1}'.format(
        log_path(), '' if os.path.exists(log_path()) else '  (absent)'))
    print('daemon       {0}'.format(
        'running' if is_daemon_running() else 'not running'))

    try:
        backend = get_backend()
    except Exception as error:  # noqa: BLE001 - report, do not crash
        print('\nHID backend unavailable: {0}'.format(error))
        return 1

    collections = backend.enumerate(vendor_id=VENDOR_ID)
    print('\nRazer HID collections ({0}):'.format(len(collections)))
    if not collections:
        print('  none -- is the device plugged in?')

    def reachable(info) -> bool:
        if info.product_id in blackshark_v3x.PRODUCT_IDS:
            # Two of its collections take 64-byte reports; one has the feature report.
            return is_blackshark_v3x_interface(info)
        if info.product_id in barracuda.PRODUCT_IDS:
            return is_barracuda_interface(info)
        if info.product_id in kraken_v3.PRODUCT_IDS:
            return is_kraken_v3_interface(info)
        return info.feature_length == FEATURE_BUFFER_SIZE or is_blackshark_interface(info)

    from ..core.manager import WINDOWS_UNREACHABLE

    for info in collections:
        control = ' <- control interface' if reachable(info) else ''
        known = database.get(info.vendor_id, info.product_id)
        print('  {0}{1}'.format(info.describe(), control))
        print('      {0}'.format(known.name if known else 'NOT IN DATABASE'))
    for pid in sorted({info.product_id for info in collections} & set(WINDOWS_UNREACHABLE)):
        known = database.get(VENDOR_ID, pid)
        print('\n{0} {1}, so Windows\' own driver cannot set it up. '
              '`openrazer-win driver install` (or Studio) adds libusb-win32\'s filter '
              'driver, which can; `openrazer-win driver` shows whether it is on.'.format(
                  known.name if known else '1532:{0:04x}'.format(pid), WINDOWS_UNREACHABLE[pid]))

    others = [info for info in collections if info.product_id not in WINDOWS_UNREACHABLE]
    if others and not any(reachable(info) for info in others):
        print('\nNo collection exposes the 90-byte feature report.')
        print('Razer Synapse may be holding the device -- close it and retry.')

    _report_devices_beyond_hid(collections, database)
    _report_bluetooth_support()
    return 0


def _report_bluetooth_device(known) -> None:
    """What to say about a Razer device Windows has paired over Bluetooth."""
    from ..ble import is_available

    if known is not None and known.is_bluetooth:
        print('      Bluetooth-only device -- plugging it in only charges it. '
              'openrazer-win drives its lighting over Bluetooth LE.')
        if is_available():
            print('      Bluetooth support is installed. If it is powered on '
                  'and not in the device list, run: openrazer-win list')
        else:
            print('      Bluetooth support is not installed. Add it with:')
            print('          pip install "openrazer-win[ble]"')
        return

    print('      Paired over Bluetooth. Lighting for this model is driven '
          'over USB HID.')
    print('      Connect it with a USB *data* cable; many bundled cables '
          'only carry power.')


def _report_bluetooth_support() -> None:
    """Whether the Bluetooth path is usable, and what it can currently see."""
    from ..ble import is_available, scan
    from ..protocol import razer_ble

    if not is_available():
        print('\nBluetooth LE: support not installed '
              '(pip install "openrazer-win[ble]")')
        return
    print('\nBluetooth LE: listening for Razer advertisements ...')
    try:
        advertisers = scan(seconds=4.0)
    except Exception as error:  # noqa: BLE001 - report, do not crash
        print('  scan failed: {0}'.format(error))
        return
    if not advertisers:
        print('  nothing advertising -- power the device on and keep it '
              'near the machine')
        return
    database = get_database()
    from ..protocol.report import VENDOR_ID
    for advertiser in advertisers:
        known = (database.get(VENDOR_ID, advertiser.product_id)
                 if advertiser.product_id else None)
        if known is None and advertiser.name in razer_ble.ADVERTISED_NAMES:
            known = database.get(
                VENDOR_ID, razer_ble.ADVERTISED_NAMES[advertiser.name][0])
        print('  {0:012X}  {1:>4} dBm  {2}'.format(
            advertiser.address, advertiser.rssi,
            advertiser.name or '<no name>'))
        if advertiser.product_id is not None:
            print('      advertises product id {0:04x}{1}'.format(
                advertiser.product_id,
                '  ({0})'.format(known.name) if known else
                '  -- not in the database'))
        elif known is not None:
            print('      {0}'.format(known.name))
        else:
            print('      not a Razer model this port knows')


def _report_devices_beyond_hid(collections, database) -> None:
    """Explain Razer hardware Windows has, but not as a usable HID collection.

    A headset paired over Bluetooth, or plugged into a charge-only cable, is
    obviously connected from where the user is standing while being completely
    absent from the HID enumeration.  Saying what Windows *does* see it as
    turns a blank list into an answer.
    """
    from ..hid.devices import list_attached, summarise
    from ..protocol.report import VENDOR_ID

    seen_over_hid = {info.product_id for info in collections}
    others = [entry for entry in summarise(list_attached(vendor_id=VENDOR_ID))
              if entry['product_id'] not in seen_over_hid]
    if not others:
        return

    print('\nOther Razer devices Windows can see ({0}):'.format(len(others)))
    for entry in others:
        product_id = entry['product_id']
        known = database.get(VENDOR_ID, product_id) if product_id else None
        print('  {0:<11} {1}  {2}'.format(
            entry['transport'],
            '{0:04x}'.format(product_id) if product_id else '????',
            entry['name']))
        if entry['transport'].startswith('Bluetooth'):
            _report_bluetooth_device(known)
        elif known is not None:
            print('      Attached, but exposing no lighting control interface.')
        elif NON_LIGHTING_CLASSES.intersection(entry['classes']):
            print('      {0} -- not a device openrazer-win controls.'.format(
                ', '.join(entry['classes'])))
        else:
            print('      Not in the database. Worth reporting this product id.')


# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='openrazer-win',
        description='Control Razer devices on Windows.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='Effects:\n' + EFFECT_HELP)
    parser.add_argument('--version', action='version',
                        version='openrazer-win {0} (openrazer {1})'.format(
                            __version__, UPSTREAM_VERSION))
    parser.add_argument('--direct', action='store_true',
                        help='talk to the hardware directly instead of via the daemon')
    parser.add_argument('--json', action='store_true', help='machine-readable output')
    parser.add_argument('--quiet', '-q', action='store_true', help='suppress progress output')
    subparsers = parser.add_subparsers(dest='command')

    def add(name, handler, help_text, **kwargs):
        sub = subparsers.add_parser(name, help=help_text, **kwargs)
        sub.set_defaults(handler=handler)
        return sub

    add('list', cmd_list, 'list connected devices')

    info = add('info', cmd_info, 'show everything known about a device')
    info.add_argument('device', nargs='?', help='serial, product id or name fragment')

    effect = add('effect', cmd_effect, 'apply a lighting effect',
                 formatter_class=argparse.RawDescriptionHelpFormatter,
                 epilog='Effects:\n' + EFFECT_HELP)
    effect.add_argument('effect')
    effect.add_argument('colour', nargs='?', help='name, #rrggbb or r,g,b')
    effect.add_argument('--colour2', '--color2', dest='colour2')
    effect.add_argument('--colour3', '--color3', dest='colour3')
    effect.add_argument('--device', '-d')
    effect.add_argument('--zone', '-z')
    effect.add_argument('--speed', type=int, default=1, choices=(1, 2, 3, 4))
    effect.add_argument('--direction', type=int, default=1, choices=(0, 1, 2))
    effect.add_argument('--wave-speed', type=_byte_from_one, metavar='1-255',
                        help="experimental: the speed byte of the device's own wave "
                             '(its usual is 40), on devices whose wave takes one')

    zones = add('zones', cmd_zones,
                "colour each zone separately (the headset's two ears)",
                formatter_class=argparse.RawDescriptionHelpFormatter,
                epilog=ZONES_HELP)
    zones.add_argument('colours', nargs='*',
                       help='one colour per zone, in the order "zones" lists them')
    zones.add_argument('--device', '-d')

    profile = add('profile', cmd_profile,
                  'save and re-apply named lighting profiles',
                  formatter_class=argparse.RawDescriptionHelpFormatter,
                  epilog=PROFILE_HELP)
    profile.add_argument('action', nargs='?', default='list',
                         choices=('list', 'save', 'load', 'delete'))
    profile.add_argument('name', nargs='?')
    profile.add_argument('--device', '-d')

    macro = add('macro', cmd_macro, 'bind, record and test macro keys',
                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=MACRO_HELP)
    macro.add_argument('action', nargs='?', default='list',
                       choices=('list', 'set', 'clear', 'record', 'play', 'watch'))
    macro.add_argument('key', nargs='?', help="M1-M5, another macro key the keyboard has, "
                       "or a mouse's MOUSE4 or MOUSE5")
    macro.add_argument('--device', '-d')
    what = macro.add_mutually_exclusive_group()
    what.add_argument('--keys', help='keys to press, e.g. "ctrl+c" or "win+e, enter"')
    what.add_argument('--text', help='text to type')
    what.add_argument('--launch', help='a program, document or URL to open')
    what.add_argument('--button', choices=('left', 'right', 'middle', 'back', 'forward'),
                      help='click a mouse button instead')
    what.add_argument('--disable', action='store_true', help='make the key do nothing')

    brightness = add('brightness', cmd_brightness, 'get or set brightness')
    brightness.add_argument('value', nargs='?', type=float)
    brightness.add_argument('--device', '-d')
    brightness.add_argument('--zone', '-z')

    dpi = add('dpi', cmd_dpi, 'get or set mouse DPI')
    dpi.add_argument('x', nargs='?', type=int)
    dpi.add_argument('y', nargs='?', type=int)
    dpi.add_argument('--device', '-d')

    stages = add('dpi-stages', cmd_dpi_stages,
                 'show or set the DPI stages a mouse switches between, and which is in use',
                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=DPI_STAGES_HELP)
    stages.add_argument('stages', nargs='*', metavar='DPI',
                        help='the stages in order: 800, or 800x1200 for X and Y apart')
    which = stages.add_mutually_exclusive_group()
    which.add_argument('--active', '-a', type=int, metavar='N',
                       help='use stage N, counted from 1')
    which.add_argument('--next', action='store_true', help='use the stage after this one')
    which.add_argument('--previous', action='store_true',
                       help='use the stage before this one')
    stages.add_argument('--device', '-d')
    stages.add_argument('--json', action='store_true')

    poll = add('poll-rate', cmd_poll_rate, 'get or set the polling rate in Hz')
    poll.add_argument('rate', nargs='?', type=int)
    poll.add_argument('--device', '-d')

    keyswitch = add('keyswitch', cmd_keyswitch,
                    'get or set keyswitch optimization: typing keeps a debounce '
                    'delay, gaming has none')
    keyswitch.add_argument('mode', nargs='?', choices=('typing', 'gaming'))
    keyswitch.add_argument('--device', '-d')

    battery = add('battery', cmd_battery, 'show battery level')
    battery.add_argument('--device', '-d')

    headset = add('headset', cmd_headset, "show or change a headset's sound settings",
                  formatter_class=argparse.RawDescriptionHelpFormatter,
                  epilog=HEADSET_HELP)
    headset.add_argument('setting', nargs='?',
                         choices=('sidetone', 'eq', 'dnd', 'led', 'nc', 'saving', 'sleep',
                                  'trace'))
    headset.add_argument('value', nargs='?')
    headset.add_argument('--device', '-d')

    buttons = add('buttons', cmd_buttons,
                  "show what a mouse's buttons are set to in its own memory (read only)")
    buttons.add_argument('--device', '-d')

    integration = add('integration', cmd_integration,
                      'turn integrations on and off: the Windows accent colour, Chroma '
                      'games, OpenRGB',
                      formatter_class=argparse.RawDescriptionHelpFormatter,
                      epilog=INTEGRATION_HELP)
    integration.add_argument('name', nargs='?', choices=('accent', 'chroma', 'openrgb'))
    integration.add_argument('state', nargs='?', choices=('on', 'off'))
    integration.add_argument('--port', type=int,
                             help='for openrgb: the port to listen on (default 6742)')
    integration.add_argument('--json', action='store_true')

    snaptap = add('snaptap', cmd_snaptap,
                  'of two opposing keys, the one pressed last wins; on every keyboard',
                  formatter_class=argparse.RawDescriptionHelpFormatter,
                  epilog=SNAPTAP_HELP)
    snaptap.add_argument('action', nargs='?', choices=('on', 'off', 'pair', 'deny', 'allow'))
    snaptap.add_argument('verb', nargs='?', choices=('add', 'remove'))
    snaptap.add_argument('items', nargs='*', metavar='item')
    snaptap.add_argument('--accept', action='store_true',
                         help='you have read the warning shown by the first "on"')
    snaptap.add_argument('--json', action='store_true')

    supported = add('supported', cmd_supported, 'list every device the port knows')
    supported.add_argument('search', nargs='?', default='')

    daemon = add('daemon', cmd_daemon, 'start, stop or inspect the daemon')
    daemon.add_argument('action', nargs='?', default='start',
                        choices=('start', 'stop', 'restart', 'status', 'run'))
    daemon.add_argument('--no-effects', action='store_true',
                        help='disable host-rendered effects and the keyboard hook')
    daemon.add_argument('--no-keys', action='store_true',
                        help='leave keyboards in normal mode: no macro keys, Fn handled '
                             'by the keyboard itself')
    daemon.add_argument('--verbose', '-v', action='store_true')

    autostart = add('autostart', cmd_autostart,
                    'run the daemon automatically at logon')
    autostart.add_argument('action', nargs='?', default='status',
                           choices=('enable', 'disable', 'status'))
    autostart.add_argument('--no-effects', action='store_true',
                           help='start it without host-rendered effects')

    add('doctor', cmd_doctor, 'diagnose device detection problems')

    driver = add('driver', cmd_driver,
                 'the libusb-win32 filter driver, for the DeathAdder 3.5G (asks for '
                 'administrator rights to install or remove it)')
    driver.add_argument('action', nargs='?', default='status',
                        choices=('status', 'install', 'remove'))
    driver.add_argument('--pid', action='append', default=[],
                        help='product id in hex (0016 or 0029); default: those plugged in')
    driver.add_argument('--json', action='store_true')
    driver.add_argument('--purge', action='store_true',
                        help='remove: also delete the downloaded libusb-win32 files')
    driver.add_argument('--result', help=argparse.SUPPRESS)
    return parser


#: A list of numbers that begins with a minus: a headset's equalizer curve.
_NEGATIVE_LIST = re.compile(r'-\d+(,\s*[-+]?\d+)+,?')


def _keep_lists(argv: list) -> list:
    """``argv`` with such lists marked as values.

    argparse lets a lone negative number through and takes anything else that
    starts with a minus for an option.  One that starts with a space it takes as
    it is, and ``int`` does not mind the space."""
    return [' ' + text if _NEGATIVE_LIST.fullmatch(text) else text for text in argv]


def main(argv: Optional[list] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(_keep_lists(sys.argv[1:] if argv is None else argv))
    if not getattr(args, 'command', None):
        parser.print_help()
        return 0
    try:
        return args.handler(args)
    except CliError as error:
        print('error: {0}'.format(error), file=sys.stderr)
        return 2
    except (RpcError, NotSupported) as error:
        print('error: {0}'.format(error), file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
