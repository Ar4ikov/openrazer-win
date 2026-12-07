---
name: add-device
description: Use when adding support for a Razer device, adding a feature to supported devices (sensor, scroll wheel, onboard buttons, headset setting), or fixing how a device behaves (wrong lighting columns, missing zone, wrong DPI steps). Picks the right kind of change and lists every file it touches and how to verify it.
---

# Adding or fixing a device

Start from a dossier (`device-research` skill): you should know the PID(s), where the protocol
comes from, and whether Windows can do it. Then pick **one** path below. Each path lists the files
it touches; a PR that touches files outside its path needs a reason in the description.

```
Is the device's behaviour in upstream OpenRazer master?
  yes -> path B (sync). Only this device needed? Still a sync; do not hand-edit data.
  in an open upstream PR, same kernel modules -> path A (upstream patch)
  in an open upstream PR that adds a new kernel module, or nowhere upstream -> path C (own protocol)
Device already supported, one capability is missing across a family -> path D (feature)
Lighting is drawn or sent on the wrong keys/columns -> path E (layout)
Mouse buttons / onboard memory -> path G (buttons)
Only Studio's drawing is wrong (outline, zone placement) -> studio-ui-change skill
```

## Path A — device from an open upstream pull request

1. Take the PR's `driver/` and `daemon/` changes, rebase them onto the upstream commit in
   `openrazer_win/_version.py` (`UPSTREAM_COMMIT`), and save as
   `tools/upstream_patches/openrazer-<PR number>-<device>.patch`. Put a few lines on top: the PR
   URL, its author, whether it was tested on hardware.
2. Regenerate (needs an upstream checkout at `UPSTREAM_COMMIT`):
   `python tools/check_generated.py --upstream <checkout> --write`
   It applies every patch and rewrites `devices.json`, `recipes.json`, `keys.json` and
   `docs/devices.json`. Check stderr: every patch must say "applied".
3. If the transpiler fails or warns about a construct it cannot read, extend
   `tools/transpile_recipes.py` (and `NATIVE_HELPERS` in `openrazer_win/devices/recipes.py` for a
   `native` step) instead of editing the output. Owner review is required for `tools/`.
4. `python tools/compare_recipes.py --base origin/main` must list only the new PIDs (and any you
   meant to change).
5. Add a test to `tests/test_upstream_patches.py`: the device is in the database and its key
   recipes produce the bytes the PR's C code sends.
6. Update the device counts in `README.md`, `README.ru.md`, `README.zh-CN.md`, `CONTRIBUTING.md`
   and `docs/index.html` if the total changed.

## Path B — the device is already in upstream master

Run the `upstream-sync` skill. A sync is never partial: the whole database moves to the new
upstream commit.

## Path C — a device with its own protocol (headsets, new kernel modules)

The heaviest path. Model it on an existing one: BlackShark V3 X (`85ffe2d`), BlackShark V2 Pro
(`874218e`), Barracuda (`4a5a5c6`), BlackShark V2 HyperSpeed (`3d61150`). `git show --stat <sha>`
gives the full file list.

| Layer | File | What to add |
|---|---|---|
| Protocol | `openrazer_win/protocol/<dev>.py` | Report builders/parsers and `PRODUCT_IDS` |
| Device | `openrazer_win/core/<dev>.py` | Device class exposing capabilities |
| Routing | `openrazer_win/core/manager.py` | `if meta.pid in <dev>.PRODUCT_IDS` branch |
| Transport | `openrazer_win/core/transport.py` | Only if it needs a new channel type |
| Emulator | `openrazer_win/hid/fake.py` | `Fake<Dev>` answering like the device (see `emulator-testing`) |
| Daemon | `openrazer_win/daemon/demo.py`, `daemon/server.py` | Demo PID; new RPC methods in `DEVICE_METHODS` (owner review) |
| CLI / client | `openrazer_win/cli/__init__.py`, `openrazer_win/client/__init__.py` | Commands for new settings |
| Database | `tools/extract_device_db.py` `LOCAL_DEVICES`, then regenerate | The record upstream does not have |
| Fleet | `tools/simulate_devices.py` | The new device class |
| Tests | `tests/conftest.py` fixture, `tests/test_<dev>.py` | Byte-level tests against the emulator |
| Studio | `ui/audio.rs`, `ui/device.rs`, `ui/edit.rs`, `worker.rs`, `ru.rs`, `zh.rs` | Controls, driven by capabilities |
| Docs | three READMEs, both CHANGELOGs | The device and what it can do |

Route on `<module>.PRODUCT_IDS`, never on names, so the next sync cannot break it. Record every
choice made without hardware (register meanings, defaults) in a comment and in the PR's
"untested" list, and choose the conservative default: refuse writes while a wireless headset is
off, never send a write you could not confirm from a source.

## Path D — a feature for supported devices

Examples: sensor settings (`b026dfd`), wheel acceleration levels (`ca83ee0`).
- `openrazer_win/protocol/<feature>.py`: the commands, with the source of every byte in a comment.
- `openrazer_win/core/device.py`: the PID set (`SENSOR_PIDS`, `SCROLL_WHEEL_PIDS`, …), the
  methods and the capability key.
- `openrazer_win/daemon/server.py`: new methods in `DEVICE_METHODS` (owner review).
- `openrazer_win/hid/fake.py`: emulator state for the feature.
- Studio `ui/device.rs`, `ui/edit.rs`, `worker.rs`, translations.
- `tests/test_<feature>.py` with the exact bytes.

## Path E — keyboard layout and lighting columns

Tables, all keyed by PID: `openrazer_win/devices/layouts.py` (`KEY_COLUMN_SHIFT`,
`KEYS_BACK_FROM`, `KEYS_UNLIT`, `LOGO_CELLS`, `BOARD_KEYS`) and `studio/app/src/layout.rs`
(`board(pid)`). Matrix facts come from OpenRGB's `RazerDevices.cpp`, which is one column
narrower than this port's base layout. Both PIDs of a cable/receiver pair get the same entry.
Check `effects/frame.py`, `chroma/bridge.py` and Studio's `ui/lighting.rs`/`ui/canvas.rs` if the
board has keys outside the base layout. Tests: `tests/test_chroma.py`, `tests/test_cli.py`.

## Path G — mouse buttons and onboard memory

`core/device.py` `ONBOARD_BUTTON_PIDS`, `protocol/buttons.py`, `keys/service.py`, `hid/fake.py`,
`daemon/server.py`, Studio `presses.rs`, `ui/onboard.rs`, `ui/macros.rs`, tests
`test_onboard_buttons.py`, `test_keys.py`. `openrazer_win/keys/` is owner-reviewed: it holds the
global input hooks.

## Every path ends the same way

1. `python tools/verify.py` (or at least `--only python` plus the Studio stage if you touched it).
2. Studio change? Screenshots of the changed panel (`studio-ui-change`).
3. Entries in `CHANGELOG.md` and `CHANGELOG.ru.md`.
4. PR template filled in: change type, sources, **what was tested on hardware and what was not**,
   security-relevant changes (none, usually).

## Common mistakes

| Mistake | Instead |
|---|---|
| Editing `devices.json` or `recipes.json` by hand | Generator, patch or `LOCAL_DEVICES`, then regenerate; CI fails on drift |
| Adding only the cable PID | Every PID of the device (cable, receiver, Bluetooth) |
| `if name == "…"` in Studio | A capability key the device reports |
| Changing how a serial is read for an existing device | Saved settings are keyed by it; leave it |
| Mixing a device with refactors or CI edits | Separate PRs |
| "Tested" without hardware | "Emulator only", and list the hypotheses |
