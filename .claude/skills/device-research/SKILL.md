---
name: device-research
description: Use when a Razer device is not detected, shows NOT IN DATABASE, behaves wrongly, or someone asks for support of a new device or a feature of one (DPI, lighting zones, battery, buttons, dial, headset settings), before writing any code. Covers reading `openrazer-win doctor` output, finding the protocol, and deciding whether Windows can do it at all.
---

# Device research

Work out **what the device is, where its protocol is documented, and whether it can work on
Windows** before touching code. The output is a short dossier (template at the end) that the
`add-device` skill starts from.

## 1. Identify the device

Ask the reporter (see `issue-triage` for the wording) for:

| Command | What it tells you |
|---|---|
| `openrazer-win doctor` | Versions, daemon state, every Razer HID collection: VID:PID, interface, usage page, input/output/feature report lengths, which collection is the control interface, `NOT IN DATABASE` |
| `openrazer-win --json info` | What the port already knows and reports for a detected device (capabilities, serial, firmware) |
| `openrazer-win macro watch [--device PID]` | Raw vendor reports while they press keys, turn a dial, tilt a wheel |
| `openrazer-win buttons` | What a mouse's onboard buttons are set to (read only) |
| `openrazer-win headset trace` | The last 200 lines of headset tunnel traffic |

Read the doctor output for:
- **PID** and whether there are several (cable vs receiver vs Bluetooth: each is its own PID).
- **The control collection.** Mice and keyboards: 90-byte feature reports (91 with the report id)
  on interface 0 or 2. Headsets use other pages and lengths (BlackShark V2 HyperSpeed: page
  `0xFF14` on interface 3; BlackShark V3 X: page `0xFF82`, 64-byte reports). A length or page you
  have not seen before means a different protocol, not a new entry in a table.
- `NOT IN DATABASE`: newer than the bundled data. Check upstream before anything else.

## 2. Find the protocol, in this order

1. **Upstream OpenRazer master** (`github.com/openrazer/openrazer`): `daemon/openrazer_daemon/hardware/*.py`
   for the device record, `driver/razer*_driver.c` for behaviour. Search the PID in hex
   (`0x02B9`). If it is there, the device arrives with an upstream sync (`upstream-sync` skill).
2. **Open upstream pull requests** for that PID or device name. A PR tested on hardware can be
   carried as a patch (`add-device`, path A). A PR that adds a new kernel module is ported by hand
   (path C).
3. **OpenRGB** `Controllers/RazerController/RazerDevices.cpp`: keyboard matrix layouts and zone
   lists. Its base layout is one column narrower than this port's; account for the shift.
4. **Other open projects**: WebHID or Synapse-for-Linux experiments, razer-barracuda, rztray,
   freenapse, razercfg, published captures. Check the licence before taking anything more than
   facts.
5. **A USB capture** (USBPcap + Wireshark) of Synapse driving the reporter's own device. Facts from
   a capture are fine; Synapse files themselves are not.

Never use Razer or Synapse assets (images, outlines, DLLs, firmware, decompiled code).

Two independent sources that agree count as evidence. One source, or a pattern copied from a
sibling device, is a hypothesis: say so in the dossier and test it with the emulator
(`emulator-testing`).

## 3. Decide whether Windows can do it

Windows only lets a user-mode program send HID reports through the collections the HID stack
exposes. Known dead ends, each now explained in the UI and README instead of worked around:

| Symptom | Why it cannot work |
|---|---|
| The command needs a USB control transfer the HID stack does not offer (e.g. a SET_REPORT on an interface Windows claims) | Needs a filter driver; the DeathAdder 3.5G got the libusb-win32 filter (`openrazer-win driver`), which is an owner decision for each device |
| A dial or roller sends plain wheel or volume events | Windows does not say which device an input event came from, so it cannot be remapped per device |
| A side keypad types digits through a keyboard interface | Same: low-level hooks cannot tell its keys from the keyboard's |
| Feature only exists in Synapse's cloud or host software (e.g. an equalizer with no device command) | Nothing to send; host-side processing is out of scope |

If the answer is "cannot", the work is a sentence in the UI and README, and an honest reply on the
issue. If a workaround would need hooks, timing correlation or a driver, ask the owner before
building it.

## 4. Write the dossier

Post it on the issue or in the PR description:

```
Device: <name>, VID:PID 1532:xxxx (cable), 1532:yyyy (receiver)
Control interface: interface N, usage page 0x...., feature report N bytes
Status in upstream: in master since <commit> | open PR #NNNN (tested on hardware: yes/no) | absent
Protocol source(s): <links>; agreement: <which facts two sources confirm>
Hypotheses (untested): <each, with the conservative default chosen>
Windows feasibility: yes | partly (<what not, why>) | no (<why>)
Change type for add-device: A upstream patch | B sync | C own protocol | D feature | E layout | G buttons
Needs from the reporter: <commands to run, what to try>
```

## Common mistakes

- Guessing a PID's protocol from a similar-looking device and shipping it without saying so.
- Treating a 64-byte or non-`0xFF00` collection as the usual 90-byte protocol.
- Forgetting the second PID (receiver vs cable): both need the same treatment.
- Promising support on the issue before feasibility is known.
