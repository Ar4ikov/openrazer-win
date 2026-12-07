---
name: emulator-testing
description: Use when you need to test a protocol hypothesis without the hardware, write or extend a fake device in hid/fake.py, reproduce a reported bug, write byte-level tests for a device, or run the daemon and Studio on emulated devices. Also when a test touches the user's windows, daemon, registry or %LOCALAPPDATA%.
---

# Testing on the emulator

Almost nobody working on this project has the device in question. The emulator is how a change is
tested anyway: the fake device answers the way the source says the real one does, and the tests pin
the exact bytes the port sends. A test that passes on the emulator proves the port does what the
sources say; it does not prove the device agrees. Say which one you have.

## The pieces

| Piece | Where | Use |
|---|---|---|
| `FakeRazerDevice(pid, name, interface=, argb=, headset=)` | `openrazer_win/hid/fake.py` | Answers 90-byte reports, checks the CRC, keeps per-LED, onboard, sensor and wheel state in `.state`; `.sent_reports` records every request |
| `FakeHeadset`, `FakeHeadsetV3X`, `FakeBlackSharkV2Pro`, `FakeBarracuda` | same | Headsets with their own protocols |
| `FakeHidBackend([fakes], libusb=FakeLibusb(...))` | same | What the transport and discovery see |
| `make_device(pid, persistence)` | `tests/conftest.py` | A real `RazerDevice` (or headset class) on a fake; returns `(device, fake)` |
| `last_report(fake, class, id)` | `tests/conftest.py` | The last request matching a command |
| `build_demo_backend(pids)` | `openrazer_win/daemon/demo.py` | A backend with any PIDs, for the daemon and Studio |
| `python tools/simulate_devices.py [--device NAME]` | | Builds every PID and calls every advertised capability |

## Testing a hypothesis

1. **Write down the hypothesis and its source** in the test's docstring: "the dial reports as
   class 0x02 id 0x22 [store, value] — from <capture/project>". If it is a guess, say so.
2. **Teach the fake** what the source says the device does: answer reads, keep state written by
   writes, reject what the real device would reject. Keep the fake strict; a lenient fake hides
   bugs. New headset protocol → a new `Fake<Dev>` class next to the others.
3. **Pin the bytes.** Assert the exact `(command_class, command_id, data_size, arguments)` the port
   sends, and that reading back returns what was written. Copy the shape of
   `tests/test_scroll_wheel.py`: a fixture parametrized over every PID of the device (cable and
   receiver), clearing `fake.state.sent` after the serial read.
4. **Cover the refusal paths**: unsupported PID raises `NotSupported`, a value out of range is
   rejected before anything is sent, a wireless device that is off gets no writes.
5. Run `pytest -q tests/test_<yours>.py`, then the fleet: `python tools/simulate_devices.py`.

When the reporter later runs a test build, compare their `macro watch`/`headset trace`/`doctor`
output with what the fake answered. A difference is the next hypothesis.

## Running the daemon and Studio on fakes

```
set LOCALAPPDATA=<scratch folder>          # never the user's real one
openrazer-win-daemon --emulate             # DEMO_DEVICES from daemon/demo.py
```

To emulate other PIDs, or when the user's own daemon is already running (it holds the
single-instance mutex and the ports), build one in Python instead of stopping theirs:

```python
from openrazer_win.daemon.demo import build_demo_backend
from openrazer_win.daemon.server import DaemonService, DaemonServer
service = DaemonService(build_demo_backend((0x00E2, 0x028D)), enable_keys=False, chroma_port=0)
server = DaemonServer(service, port=0)   # check the constructor signatures in daemon/server.py
```

Check the current signatures in `openrazer_win/daemon/server.py` before relying on the snippet.
Stop what you started when you are done; it may hold port 54235 (Chroma) or 6742 (OpenRGB).

## Rules for tests

- **Never touch the user's session.** No driving the foreground window, no `FindWindowW` by title,
  no stopping the user's daemon or Studio, no writes to the real `%LOCALAPPDATA%` or the real Run
  key (`conftest.py` redirects both; keep it that way).
- **No sleeping.** Timing fixtures set gaps and settle times to zero; wait on conditions, not on
  `time.sleep`.
- **Ports are 0** in tests, so two runs or the user's daemon never collide.
- A test for a thread that stops (effects, OpenRGB) waits until it has both stopped and been
  forgotten, or it flakes on CI.
- Mark a test that walks the whole fleet `@pytest.mark.slow`.
- Tests must pass on Linux too (CI runs the suite there): no `winreg` or `ctypes.windll` at import
  time outside the Windows backend.

## Common mistakes

| Mistake | Instead |
|---|---|
| A fake that accepts anything | Answer only what the source says; reject the rest |
| Asserting "a report was sent" | Assert the exact bytes |
| Only the cable PID in the fixture | Parametrize over every PID |
| Hypothesis presented as fact in the PR | "Emulator only; <hypothesis> from <source>, untested on hardware" |
