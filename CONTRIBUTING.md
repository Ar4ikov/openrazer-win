# Contributing

New devices, fixes for existing ones and new features are all welcome, from people and from AI
agents working for them. Three files say how:

- [`AGENTS.md`](AGENTS.md): the rules. Short; read it all, even for a one-line change.
- [`.claude/skills/`](.claude/skills/): step-by-step procedures for each kind of task (researching
  a device, adding one, testing on the emulator, changing Studio, syncing with upstream, answering
  issues). They are plain Markdown: Claude Code loads them by itself, other agents and people read
  them directly. `AGENTS.md` ends with a table of which one to use.
- The pull request template: what every PR has to say, including what was and was not tested on
  real hardware.

## Setting up

```bash
git clone https://github.com/Ar4ikov/openrazer-win
cd openrazer-win
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"     # .venv/bin/pip elsewhere
```

Studio and the control panel need Rust; `rustup` picks up the pinned toolchain from
`studio/rust-toolchain.toml` and `gui/rust-toolchain.toml`. Studio also needs the
`i686-pc-windows-msvc` target for the 32-bit Chroma DLL.

## Before opening a pull request

```bash
python tools/verify.py          # everything CI checks, one summary at the end
```

or the parts you touched:

```bash
ruff check .
pytest -q                               # runs on the emulator, no hardware required
python tools/simulate_devices.py        # every capability of every USB device
python tools/check_generated.py         # the device data matches the generators' output
```

Everything runs against the built-in emulator, so it passes on any machine, Windows or not
(the Rust parts build on Windows only).

## Changelogs

A change people will notice goes in `CHANGELOG.md` and, in Russian, in `CHANGELOG.ru.md`. A release's
text on GitHub is made from both by `tools/release_notes.py`, and Studio shows it on its *Updates*
page. The tests ask for a section in both for the version being released: with none in Russian,
Studio would show Russian readers the English.

## Reporting an unsupported device

Run `openrazer-win doctor` and paste the output into the *Device not detected or not supported*
issue form. It shows the product id, the HID collections Windows exposes, and which one carries the
control interface. If the device is listed as `NOT IN DATABASE`, it is newer than the bundled data.

## Device data comes from upstream

The device database and the per-device quirks are generated from upstream
[OpenRazer](https://github.com/openrazer/openrazer) at the commit pinned in
`openrazer_win/_version.py`, so support for a new device usually starts there. The
[`upstream-sync`](.claude/skills/upstream-sync/SKILL.md) skill moves the pin;
[`add-device`](.claude/skills/add-device/SKILL.md) covers a device that is only in an upstream pull
request (carried as a patch in `tools/upstream_patches/`) or that needs its own protocol.

Do not hand-edit `openrazer_win/devices/data/*.json`. Change the generator instead, so the next
upstream sync does not throw the fix away. CI regenerates the data and fails if it differs.

## Trying an update without publishing one

Build Studio with `OPENRAZER_STUDIO_TEST_FEED` set to a URL that answers like GitHub's list of
releases, and that build takes its releases and installers from there. It is read when building, so
nothing can redirect a released Studio.

## Where things live

| Path | What it holds |
|---|---|
| `openrazer_win/protocol/` | The 90-byte report and its builders — a direct port of the C; headset protocols |
| `openrazer_win/hid/` | The ctypes Windows backend, and the emulator used by the tests |
| `openrazer_win/devices/` | Generated data plus the recipe interpreter and keyboard layouts |
| `openrazer_win/core/` | Transport, device API, discovery, persistence, headset classes |
| `openrazer_win/daemon/` | The JSON-RPC service |
| `openrazer_win/client/` | The public Python API |
| `openrazer_win/effects/` | Frame buffer, keyboard hook, host-rendered effects |
| `openrazer_win/keys/` | Macro keys and the Fn layer of keyboards in driver mode |
| `studio/` | OpenRazer Studio, its installer and the stand-in Chroma DLL, in Rust |
| `gui/` | The old control panel, in Rust; fixes only |
| `tools/` | The transpiler, the database extractor, the fleet simulator, verification and review tools |

## Style

- Python 3.9 compatible; the code reads as 3.9 on purpose (`typing.Optional`, explicit
  `str.format` indices).
- `ruff check .` must pass.
- Comments explain *why*, not *what* — especially where the code mirrors a specific quirk in the
  upstream driver.

## Security

Every pull request is reviewed on the assumption that it could be hostile; see `SECURITY.md`.
Paths that can download, execute, hook input, listen on a port or change the build are listed in
`.github/CODEOWNERS` and need the owner's approval. Keep those changes in their own pull request
and explain them in its *Security-relevant changes* section.
