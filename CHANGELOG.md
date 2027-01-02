# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project
uses [semantic versioning](https://semver.org/).

## [1.8.1] - 2027-01-02

### Added

- **BlackShark V3, V3 Pro and their Xbox editions.** Battery, charging and the
  state of the mute button for the V3 Pro (`1532:0577` on its receiver,
  `1532:0576` on its cable), the V3 (`1532:057A`), the V3 Pro for Xbox
  (`1532:0A55`, `1532:0A4E`) and the V3 for Xbox (`1532:0A58`). All but the last
  also have sidetone, the sleep timer and the equalizer presets; the V3 Pros
  have a custom ten-band curve and, on the receiver, a choice of what its light
  shows. The custom curve is kept in the headset's first user slot and replaces
  what was there. The V3 for Xbox is only read from until somebody confirms
  that it answers. On the Xbox edition of the V3 Pro the equalizer may be
  audible only in stereo mode. Tested on the emulator only: the protocol comes
  from a capture in an issue and from open-source projects tested on these
  headsets ([#39](https://github.com/Ar4ikov/openrazer-win/issues/39),
  [#68](https://github.com/Ar4ikov/openrazer-win/issues/68),
  [#72](https://github.com/Ar4ikov/openrazer-win/issues/72)).
- **Barracuda X (2022) on its other receiver, `1532:0550`.** Battery and
  charging cable, equalizer presets and your own curve, do not disturb and the
  sleep timer, in Studio and with `openrazer-win headset`. It is the same
  headset as on `1532:0552`, but this receiver packs its messages differently.
  The headset is asked at most once a minute, because one user of another
  program had the sound go mute when it was asked more often; what you set goes
  through at once. The protocol follows
  [nightdevx/barracuda-x-battery](https://github.com/nightdevx/barracuda-x-battery)
  and other projects tested on this receiver; here it has only been run on the
  emulator ([#78](https://github.com/Ar4ikov/openrazer-win/issues/78)).
- **Kraken V3 (`1532:0549`).** Its light can be set: static colour, spectrum,
  breathing in one, two or random colours, off, and brightness. The daemon sends
  the lighting again on start and after sleep, as the headset is taken to forget
  it without power. The commands come from upstream pull request
  [openrazer/openrazer#2999](https://github.com/openrazer/openrazer/pull/2999),
  whose author tried them on this headset; here it was tested on the emulator
  only ([#77](https://github.com/Ar4ikov/openrazer-win/issues/77)).
- **Four keyboards.** The BlackWidow V4 Low-profile HyperSpeed (full size), on
  its 2.4 GHz receiver or a USB data cable: lighting, brightness, game mode,
  polling rate (125–1000 Hz), battery and charging, checked by a contributor on
  the receiver ([#69](https://github.com/Ar4ikov/openrazer-win/issues/69)). The
  Huntsman V3 Pro Tenkeyless 8KHz (`1532:02D0`), from an upstream pull request
  still in review ([#67](https://github.com/Ar4ikov/openrazer-win/issues/67),
  [#71](https://github.com/Ar4ikov/openrazer-win/issues/71)). The Huntsman V3
  Pro Low-profile Tenkeyless 8KHz (`1532:02E6`), taken to work like that one:
  nobody has confirmed it yet
  ([#66](https://github.com/Ar4ikov/openrazer-win/issues/66)). And the Reclusa X
  Mini 65%, from upstream. The last three were tested on the emulator only.
- **Mouse Dock V2 Pro.** Its lighting, as upstream now has it; tested on the
  emulator only ([#73](https://github.com/Ar4ikov/openrazer-win/issues/73),
  [#74](https://github.com/Ar4ikov/openrazer-win/issues/74)).
- **A mouse that is connected through a Mouse Dock Pro** now appears as a device
  of its own, marked **(Docked)**, with its battery, DPI and lighting. It goes
  away when the dock loses the link and comes back when the mouse reconnects.
  Only the dock's first pairing slot is read. Checked by a contributor with a
  Basilisk V3 Pro ([#79](https://github.com/Ar4ikov/openrazer-win/issues/79),
  [#45](https://github.com/Ar4ikov/openrazer-win/issues/45)).
- **Basilisk V4 Pro: every button can be rebound in the mouse's own memory.**
  All 14 buttons, the thumb trigger and the front side button included, on both
  layers, on the cable and the receiver. Backups now keep the wheel tilt's
  repeat rate, a late or busy reply from a wireless mouse is asked again, and
  Studio says why the buttons could not be read and offers to try again. Tested
  on the emulator only; the button ids and commands come from two projects that
  checked them on real mice. Back up a profile before changing it
  ([discussion #75](https://github.com/Ar4ikov/openrazer-win/discussions/75)).
- **Viper V4 Pro: sensor settings, dynamic sensitivity and receiver lights.**
  The *Performance* tab has the sensor's rotation, lift-off and landing
  distances and its dynamic sensitivity (classic, natural or jump); DPI can be
  set one at a time rather than in steps of 50; its eight buttons and single
  onboard profile are on the *Buttons* tab; and its receiver shows what each of
  the three lights displays and the quality of the radio link. The DeathAdder V4
  Pro's receiver has the same light settings now. A contributor read these from
  a Viper V4 Pro; changing them was tested on the emulator only.

### Changed

- **The DPI and profile hint on screen no longer takes the keyboard from a
  game.** It was an ordinary window, which Windows made the active one at every
  press of the DPI button, with a white flash before it was drawn. It is drawn
  anew: it never becomes active, lets clicks through, slides in and out, and
  comes up as the mouse reports the change instead of up to 200 ms later. A
  sensitivity clutch's hint stays while the clutch is held and shows the DPI it
  goes back to. The DPI and the onboard profile share one hint, with the
  profile's name, and *Settings › Experimental* has a choice of where on the
  screen it goes. A Basilisk V3 and a Basilisk V3 X HyperSpeed are known to
  report their DPI button; it is still off by default. A game in exclusive full screen
  covers it ([#60](https://github.com/Ar4ikov/openrazer-win/issues/60)).
- **The device data is from OpenRazer `d2ef627`.** Besides the devices above it
  brings the BlackWidow V4 X's media keys on Fn and both wave directions on the
  BlackWidow Elite.

### Fixed

- **BlackShark V2 HyperSpeed: another try at sidetone on firmware v1.6.11.0,
  and a headset that is off shows as off at once.** On that firmware the headset
  plays sidetone only while its microphone is open, as upstream pull request
  [openrazer/openrazer#3047](https://github.com/openrazer/openrazer/pull/3047)
  found. While sidetone is on, the daemon now keeps the headset's microphone
  open, so Windows shows its microphone indicator; nothing is recorded or saved.
  Whether the headset is on comes from the receiver's link register, which a
  contributor read on the headset. Nobody has listened for the sidetone yet
  ([#5](https://github.com/Ar4ikov/openrazer-win/issues/5),
  [#7](https://github.com/Ar4ikov/openrazer-win/issues/7)).
- **The low-battery warning no longer takes the keyboard from the program you
  are in.** It is drawn the same way as the hint above.
- **Huntsman V3 Pro TKL: lighting reaches the onboard profile in use**, and its
  brightness can be read. Studio no longer draws a number pad on it or on the
  Huntsman V3 HE Magnetic.
- **A headset's drawing names its ears in Studio's language**, not always in
  English.
- **Sensor rotation stays on when it is switched on at 0°**, so the slider under
  it can be reached (Basilisk V4 Pro and Viper V4 Pro).
- **`openrazer-win headset eq -3,0,…` works as the help says.** A curve that
  began with a negative number was taken for an option. `headset sidetone 0` now
  leaves sidetone off instead of switching it back on.

## [1.8.0] - 2026-12-10

### Added

- **Two layouts for Studio, and a vote on which to keep.** *List* draws
  groups as headings over thin lines, as Linear's settings are; *Cards* puts
  each group in a box with its buttons in a strip along the bottom, as
  Vercel's are. Switch between them at the top of *Settings*; the *Vote*
  button there opens the poll in the project's Discussions ([#62](https://github.com/Ar4ikov/openrazer-win/discussions/62)).
  Every page follows the choice.

- **Experimental: Studio can show a mouse's DPI and profile changes on
  screen.** When the DPI button changes the DPI (and the clutch too, if the
  mouse reports it: nobody has captured that yet), a small hint near the
  bottom of the screen shows the new DPI for a moment, with a bar up to the
  mouse's maximum; switching the onboard profile shows "Profile 2". The
  mouse reports a DPI change by itself in normal mode, and the daemon reads it
  without sending anything to the mouse or putting it in driver mode, only
  while Studio asks. A profile switch comes from Studio's existing check of the
  active profile, so its hint can be up to two seconds late. A report that
  only repeats the DPI the mouse already had, as when a wireless mouse wakes,
  shows nothing. It is off by default: turn it on under *Settings › Experimental*.
  Tested on the emulator only, not on a real mouse ([#60](https://github.com/Ar4ikov/openrazer-win/issues/60)).

### Changed

- **Settings are split into sections**, picked in a menu down the left:
  General, Startup and tray, Notifications, Daemon, Maintenance, Experimental,
  About.
  Repairing Studio is under Maintenance, with resetting its settings and
  uninstalling it in a red "Danger zone" at the end.

- **The device tabs and the Macros page read like Settings**, in either
  layout: settings in groups with their buttons along the bottom, rows
  between thin lines instead of boxes inside boxes, a switch next to its
  name rather than across a wide page, and help that no longer wraps into a
  tall strip beside its control in a narrow column.

- **Integrations are a catalogue.** Each integration has a tile (or a row, in
  the list layout) saying how it stands, and opens a page of its own with its
  switch at the top, its settings, and how it works and what it cannot do
  beside them. A search field filters the catalogue and the ideas not built
  yet.

- **The *Buttons* tab and the README say more exactly why a button press can't
  be traced to its device.** They used to say Windows doesn't tell which mouse
  or keyboard a press came from. It does, through Raw Input, but only to
  programs that can't stop the press; the hook that can stop it isn't told. The
  outcome is unchanged: a mouse's bindings still reach every mouse, and a Naga's
  side keys still type their numbers ([#42](https://github.com/Ar4ikov/openrazer-win/issues/42)).

### Fixed

- **Devices keep working after the PC sleeps or hibernates.** Windows may
  hand a device out again at the same path while the PC is asleep, and the
  daemon kept using the handle it had opened before, so a device could stop
  answering until the daemon was restarted. A failed
  transfer now drops the handle and opens a fresh one, and when the daemon
  notices that the PC was asleep, it sets each device up again, as if just
  plugged in: lighting, driver mode, poll rate and the keys it handles
  ([#60](https://github.com/Ar4ikov/openrazer-win/issues/60)).

- **A device that another program is also talking to says so.** When OpenRGB
  drives a mouse with its own Razer support, its lighting frames land in the
  same reply buffer the daemon reads, and a setting failed with "response does
  not match request". The error now says that another program is most likely
  talking to the device and names the usual ones, and the daemon's log says
  it too, once every ten minutes at most; before, the log had nothing
  ([#59](https://github.com/Ar4ikov/openrazer-win/issues/59)).

## [1.7.5] - 2026-12-07

### Fixed

- **OpenRGB is no longer listed as planned on the *Integrations* page.** It
  has worked since 1.7.0, in its own panel on the same page, and a second
  tile marked *Planned* made it look as if it did not.

## [1.7.4] - 2026-12-07

### Added

- **Profiles keep what keys and buttons are bound to.** A mouse's side buttons
  and a keyboard's macro keys belong to the profile in use: switching
  profiles, by hand or by app, switches them too, and a new profile starts
  with none ([#44](https://github.com/Ar4ikov/openrazer-win/issues/44)). A profile saved before this has no
  bindings in it and leaves the keys as they are.
- **Battery icons in the tray.** *Settings → Batteries in the tray* has a
  switch that gives each device listed there an icon of its own with its
  charge as a number: red when it is low, green while it charges, grey while
  the device is away ([#45](https://github.com/Ar4ikov/openrazer-win/issues/45)).
- **`openrazer-win dpi-stages`** shows a mouse's DPI stages and the one in
  use, sets them, and switches stage by number or with `--next` and
  `--previous`, for a hotkey program such as AutoHotkey to call
  ([#46](https://github.com/Ar4ikov/openrazer-win/issues/46)).

### Fixed

- **A Basilisk V4 Pro's mode button keeps the modes chosen for it.** Plugged
  in again, the mouse does not say which modes its button goes through, so
  Studio showed all three on; with free spin off, Smart Reel then looked
  broken. The modes chosen in Studio are remembered and given back to the
  mouse when it connects ([#41](https://github.com/Ar4ikov/openrazer-win/issues/41)).
- **A Barracuda X whose receiver has stopped answering no longer shows as
  switched off.** The receiver can go quiet after hours with the headset off,
  while the sound keeps working. Studio now says so and that plugging the
  receiver in again brings it back, the daemon logs it once, and it stops
  waiting on the silent receiver over and over ([#57](https://github.com/Ar4ikov/openrazer-win/issues/57)). Thanks
  to the reporter for working out where it fails. Any other error in reading
  a headset is shown too, instead of the last reading.

## [1.7.3] - 2026-12-06

### Added

- **The Basilisk V4 Pro's wheel has the rest of its Synapse settings.** With
  scroll acceleration on, *Performance → Scroll wheel* sets how strong it is,
  1 to 5; with Smart Reel on, how readily a flick sends the wheel into free
  spin. Below them, the modes the button under the wheel goes through can be
  turned off, all but one. A mode turned off while the wheel is in it gives
  way to the first one left, as in Synapse
  ([#41](https://github.com/Ar4ikov/openrazer-win/issues/41)). The bytes are
  Synapse's own, from a capture of its traffic to this mouse.
- **Every part of a device can take the same lighting at once.** On a device
  with more than one part, *Apply to every part* on the *Lighting* page gives
  all of them the effect and colours of the part shown, so *Off* turns the
  whole device dark.

### Fixed

- **The twelve buttons on the side of a Naga, Naga 2012 or Naga 2014 are a
  part of their own.** Studio called their light the whole mouse and drew it
  over the body, so turning it off left the logo and the wheel lit. They are
  *Side buttons* now, drawn where they are
  ([#43](https://github.com/Ar4ikov/openrazer-win/issues/43)).
- **A Naga's *Buttons* tab says why its side buttons are not there.** They
  type 1, 2, 3 and on, like the keys above the letters, and Windows does not
  say which device a key came from, so they cannot be given other jobs
  without the keyboard's number keys getting them too
  ([#42](https://github.com/Ar4ikov/openrazer-win/issues/42)).

## [1.7.2] - 2026-12-05

### Fixed

- **A wireless mouse on its cable with its receiver still plugged in is two
  devices again.** It answers for one serial both ways, and the daemon took
  the two for one: what was meant for the cable went to the receiver, which
  no longer reaches the mouse, so its battery timed out, it did not show as
  charging, and choosing it on the home page opened the receiver's page. The
  link that answers goes by the serial, and the other waits, as a mouse
  asleep does, until the cable is out
  ([#38](https://github.com/Ar4ikov/openrazer-win/issues/38)).
- **A keyboard with no macro keys keeps its volume dial.** The daemon put
  every keyboard it could read into driver mode, where the dial of the Ornata
  V2 and others turns into a mouse wheel and scrolls the page. A keyboard
  with nothing to bind now stays in its normal mode, where its own firmware
  does the Fn layer, game mode and the dial
  ([#40](https://github.com/Ar4ikov/openrazer-win/issues/40)). One with
  macro keys still scrolls while its keys are handled; the README says how
  to give it the volume back.
- **Per-key lighting is no longer a key off on the Huntsman V2 and V2
  Tenkeyless, the DeathStalker V2, V2 Pro and V2 Pro Tenkeyless, and the
  BlackWidow V4 Tenkeyless and its low-profile model.** Like the BlackWidow
  V3 Pro in 1.7.1, they have no macro column, and every key lit one place to
  the right of where it was painted; on the tenkeyless boards the last
  column was not drawn at all. They are laid out as OpenRGB has them, and
  the Huntsman V2's media keys can be painted too. Reactive effects, games
  with Razer Chroma and OpenRGB follow the same layout.
- **The BlackWidow V4 X's six macro keys** are on the *Keys* tab before they
  are first pressed.
- A keyboard that cannot be reached through its receiver, as while it is on
  its cable, no longer fills the daemon's log with a line a minute.

## [1.7.1] - 2026-11-30

### Added

- **Batteries in the tray.** The tray icon's menu lists every device's
  battery, as its tooltip did, and both keep showing the last level of a
  device that is off or gone. *Settings* has a panel where a device can be
  given another name there, left out, or forgotten. By
  [@tehpingwin](https://github.com/tehpingwin) in
  [#35](https://github.com/Ar4ikov/openrazer-win/pull/35).
- **A low-battery warning.** A small window at the bottom of the main
  display says which device is running low, once per discharge, and a
  Windows notification does too if you want one. It comes at 15%, which
  *Settings* changes, along with how long the window stays; it can be turned
  off there ([#35](https://github.com/Ar4ikov/openrazer-win/pull/35)).
- **When a device was last charged, and to what,** at the top of its page
  and on its *Power* tab. The level is read once the battery has rested for
  ten minutes, as it reads high right after charging
  ([#35](https://github.com/Ar4ikov/openrazer-win/pull/35)).
- **The Basilisk V4 Pro's sensor.** Its rotation, its lift-off distance and
  asymmetric cut-off, with a lift-off and a landing distance of their own,
  are in a *Sensor* panel on the *Performance* tab
  ([#31](https://github.com/Ar4ikov/openrazer-win/issues/31)).

### Changed

- **Clicking the tray icon** puts Studio's window back in the tray if it is
  in plain sight, and otherwise brings it to the front
  ([#35](https://github.com/Ar4ikov/openrazer-win/pull/35)).

### Fixed

- **Per-key lighting on the BlackWidow V3 Pro is no longer a key off.** It
  has no macro column, so every key was lit one place to the right of where
  it was painted, and its first column, F1, the up arrow and a few others
  stayed dark. The media keys, the dial and the logo can be painted too.
  Reactive effects and games with Razer Chroma follow the same layout
  ([#36](https://github.com/Ar4ikov/openrazer-win/issues/36)).
- **A wireless mouse asleep as the daemon starts gets its settings back when
  it wakes.** Until it answered for its serial it went by a stand-in, for as
  long as the daemon ran, and the lighting, profiles and side buttons saved
  for it were not applied. The daemon now asks again
  ([#35](https://github.com/Ar4ikov/openrazer-win/pull/35)).
- **Mice with no lighting, such as the DeathAdder V3 Pro, have a *Profiles*
  tab.** A profile holds their DPI and polling rate. Noticed by
  [@milesinthesky](https://github.com/milesinthesky) in
  [#37](https://github.com/Ar4ikov/openrazer-win/pull/37).

## [1.7.0] - 2026-11-28

### Added

- **OpenRGB integration.** Switched on, the daemon answers OpenRGB's SDK
  protocol, so OpenRGB, and the programs built on its SDK, see every device
  openrazer-win drives and light it
  ([#34](https://github.com/Ar4ikov/openrazer-win/issues/34)):
  - a keyboard is a matrix of its keys, and a device with per-LED lighting
    takes a colour per LED in OpenRGB's *Direct* mode; a mouse's logo and
    wheel take a colour each;
  - the device's own effects are OpenRGB modes: Off, Static, Breathing,
    Spectrum Cycle, Wave, Reactive and Starlight, with their colours, speed
    and direction. A mode chosen in OpenRGB is kept, as if chosen in Studio;
  - while a program draws in Direct mode it has the device, and when it
    disconnects the device gets its own lighting back;
  - devices coming and going are announced to connected programs.

  It is off by default and listens on 127.0.0.1 only, on OpenRGB's port
  6742 or another one. Turn it on in Studio's *Integrations* page, or with
  `openrazer-win integration openrgb on [--port N]`, then add 127.0.0.1 and
  the port in OpenRGB's *SDK Client* tab. Untick OpenRGB's own Razer entries
  so that no device is driven by two programs. Protocol versions up to 5
  are spoken, which OpenRGB 0.9 and later use.

## [1.6.13] - 2026-11-28

### Added

- **The scroll wheel in Studio.** Mice whose wheel switches between tactile
  and free spin get a *Scroll wheel* panel on the *Performance* tab, with
  scroll acceleration and Smart Reel where the mouse has them. The Basilisk
  V4 Pro also offers its tactile mode with 48 steps
  ([#31](https://github.com/Ar4ikov/openrazer-win/issues/31)).

### Fixed

- **A polling rate set in Studio survives a daemon restart.** A BlackWidow
  V4 went back to the rate in its onboard memory whenever the daemon took
  it over or handed it back. The daemon now gives every device the rate it
  was last set to, if the device has lost it
  ([#33](https://github.com/Ar4ikov/openrazer-win/issues/33)).
- **DeathAdder 3.5G: Off and All lights off switch off the wheel too.** The
  mouse dropped the second of two quick requests, so the wheel stayed as it
  was. Requests are now spaced out, and the whole state is sent once more
  when the changes stop
  ([#29](https://github.com/Ar4ikov/openrazer-win/issues/29)).
- **The Basilisk V4 Pro's five underglow LEDs are drawn as the band across
  its back** that they are, and its receiver shows a dash rather than DPI 0
  while the mouse is on its cable
  ([#31](https://github.com/Ar4ikov/openrazer-win/issues/31)).
- The hint under the polling rate no longer calls a keyboard a mouse.

## [1.6.12] - 2026-11-26

### Added

- **Razer Basilisk V4 Pro** (1532:00E2 on the cable, 00E3 on its receiver),
  from an upstream pull request tested on the mouse
  ([openrazer/openrazer#2975](https://github.com/openrazer/openrazer/pull/2975)):
  lighting of the logo, the wheel and the five underglow LEDs, DPI and DPI
  stages, polling up to 8000 Hz, battery, sleep timer and low-battery
  warning. This mouse ignores the plain DPI command, so DPI is set by
  rewriting the active stage of its active onboard profile
  ([#31](https://github.com/Ar4ikov/openrazer-win/issues/31)).
- **Razer BlackShark V2 Pro (2023)** on its 2.4 GHz receiver (1532:0555):
  battery and charging, auto-off, sidetone and its level, Do Not Disturb
  and the mute button's state. Its equalizer and receiver light are not
  worked out yet ([#32](https://github.com/Ar4ikov/openrazer-win/issues/32)).
- **Studio remembers each device's last battery level.** A mouse switched
  off behind its receiver reports 0%; Studio shows the last real reading
  instead, faint, with when it was taken. The tray icon's tooltip lists
  every device's battery
  ([#30](https://github.com/Ar4ikov/openrazer-win/issues/30)).

### Changed

- **Device data follows upstream OpenRazer master (ea55c1b)**: also the
  Orochi V2 2026, Viper V4 Pro, BlackWidow V4 Low-profile TKL HyperSpeed,
  Huntsman V3 HE Magnetic TKL 8KHz and Raptor 27 165Hz, the DeathAdder V3
  Pro's 8000 Hz polling, and the retail DeathAdder 2000 from upstream itself
  now. 295 devices.
- **A macro key or side button bound to one key or one shortcut is held**
  while you hold it, and repeats at Windows' own keyboard delay and rate:
  volume up keeps going, as in Synapse. A quick press types it once
  ([#29](https://github.com/Ar4ikov/openrazer-win/issues/29)).
- **Six polling rates are a list** in Studio rather than six squeezed
  buttons.

### Fixed

- **DeathAdder 3.5G on Studio's home page**: *All lights off* switches off
  its lights, which have no brightness; the DPI list offers its own steps;
  its effect reads *On* from the start
  ([#29](https://github.com/Ar4ikov/openrazer-win/issues/29)).
- **Uninstalling Studio takes libusb-win32's filter driver off** the mice it
  was put on, after asking for administrator rights, and deletes the files
  it downloaded ([#29](https://github.com/Ar4ikov/openrazer-win/issues/29)).

## [1.6.11] - 2026-11-24

### Added

- **Razer DeathAdder 3.5G and 3.5G Black can be set up, through a driver.**
  Windows' own driver will not send the request these mice take their
  settings by. libusb-win32's filter driver can, and it sits on top of the
  mouse's driver, so the mouse keeps working as a mouse. Studio's home page
  offers *Install the driver*, and so does `openrazer-win driver install`.
  Both ask for administrator rights, download libusb-win32 1.4.0.2 from its
  GitHub release, check every file against a pinned hash, and put the
  filter on these two mice only. Then Studio sets the DPI (450, 900, 1800 or
  3500, the only steps the mouse has), the polling rate and, on the 3.5G,
  the logo and wheel lights. The mouse forgets its settings when unplugged,
  so they are sent again every time it turns up. *Remove* under *About*, or
  `openrazer-win driver remove`, takes the filter off. Not yet tried on the
  mouse itself ([#29](https://github.com/Ar4ikov/openrazer-win/issues/29)).

## [1.6.10] - 2026-11-24

### Changed

- **Razer DeathAdder 3.5G and 3.5G Black: said plainly that Windows can't
  set them up.** They predate the report every other Razer device takes,
  and upstream sets them with a USB request that Windows lets no program
  send. The daemon log used to blame another program for holding the
  mouse. Now the log, `openrazer-win doctor` and Studio's home page say
  what is really going on, and `openrazer-win supported`, the device list
  and the README mark both mice as not reachable on Windows. They still
  work, with the settings they have
  ([#29](https://github.com/Ar4ikov/openrazer-win/issues/29)).

### Fixed

- **The README promised a Buttons tab in the classic control panel.** Side
  buttons are set in Studio or with `openrazer-win macro`; the README now
  says so, in all three languages. The Chinese README's device counts were
  also out of date.

## [1.6.9] - 2026-11-23

### Fixed

- **Studio kept a whole CPU core busy while it sat in the tray.** A hidden
  window gets no paint messages, and the window library, once anything asked
  for a repaint, kept polling for one: 4% of a 24-thread CPU, until some
  event happened to stop it. Closing the window now parks it minimized, off
  the screen, the taskbar and Alt+Tab, and Studio draws nothing while it is
  there ([#28](https://github.com/Ar4ikov/openrazer-win/issues/28), thanks
  @Himijimmy).

## [1.6.8] - 2026-11-23

### Added

- **Razer Viper Ultimate: all four side buttons can be remapped, each pair
  on its own.** Windows hears both pairs as the same Back and Forward, so the
  bindings now go into the mouse's own memory, as on the Basilisk V3. The
  mouse keeps no list of profiles, and Studio edits the one it uses.
  Its owner worked this out and checked it on the mouse, on the cable and on
  the receiver ([#24](https://github.com/Ar4ikov/openrazer-win/issues/24),
  thanks @tehpingwin).
- **Razer BlackWidow V4 and V4 Pro: the M keys and the dial light up in
  Studio's preview.** Windows never hears of them, so Studio now asks the
  daemon (the new `keys.presses` call). In the Keys tab the dial is now
  "Dial (press)" ([#19](https://github.com/Ar4ikov/openrazer-win/issues/19)).

### Fixed

- **Razer Basilisk V3: Studio drew its lights the wrong way round.** The
  wheel and the logo were swapped, and the side LEDs were mirrored
  ([#27](https://github.com/Ar4ikov/openrazer-win/pull/27), thanks
  @tejas-911).
- **Razer BlackShark V2 HyperSpeed: "Hear your own voice" could be on and
  silent.** Turned on with its level at 0, it played nothing. It now sends
  the level again after it, and starts at the factory level, 10, when the
  stored level is 0 ([#5](https://github.com/Ar4ikov/openrazer-win/issues/5)).
- **`openrazer-win buttons` against an older daemon** now says which version
  is running and how to restart it, not just "method not exposed over RPC".

## [1.6.7] - 2026-11-22

### Added

- **Razer BlackShark V3 X HyperSpeed for PlayStation**, on its receiver
  (`1532:1021`) and its cable (`1532:1022`): the same headset and settings
  as the BlackShark V3 X HyperSpeed, tested on both by its contributor
  ([#25](https://github.com/Ar4ikov/openrazer-win/pull/25), thanks @iamydp).
- **Studio in Simplified Chinese**, with Windows' language followed and the
  fonts Windows has for it; and `README.zh-CN.md`
  ([#26](https://github.com/Ar4ikov/openrazer-win/pull/26), thanks
  @IppearPeng). The command line stays in English.
- **`openrazer-win buttons`** reads what a mouse keeps in its own button
  memory, on any mouse, without writing anything: the first step to
  remapping all four side buttons of the Viper Ultimate on the mouse itself
  ([#24](https://github.com/Ar4ikov/openrazer-win/issues/24)).

### Fixed

- **Studio's per-key preview missed half the keys.** Shift, Ctrl, Alt, Win,
  the brackets, the quote, Insert, Delete, Page Up and Down, the numpad's
  operators, Num Lock, Print Screen, Scroll Lock and Pause did nothing; a
  digit lit the numpad's too; and Tab moved the focus, after which no key
  did anything until a click. The preview now asks Windows which keys went
  down, while its window has the focus
  ([#19](https://github.com/Ar4ikov/openrazer-win/issues/19)).
- **Razer BlackWidow V4 and V4 Pro: the macro keys are listed from the
  start.** M1 appeared alone, once pressed, and looked like a binding nobody
  made. An unbound key now reads "Not set: sends F13"
  ([#19](https://github.com/Ar4ikov/openrazer-win/issues/19)).
- **Studio said it was the newest version when it was not.** The list of
  releases was read once a day, so right after an update it knew nothing
  newer. While the version running is the newest it knows, it now looks
  again every six hours
  ([#19](https://github.com/Ar4ikov/openrazer-win/issues/19)).
- The documentation site's device list was left empty by #25, and is
  rebuilt.

## [1.6.6] - 2026-11-18

### Added

- **Onboard button remapping and profile reading (Razer Basilisk V3).** The
  daemon can list the profiles stored on the mouse, with their names and which
  one is active, read what every button does on both the normal and the
  Hypershift layer, rebind a button into the mouse's own memory, and back up
  and restore a profile's bindings. A rebind is read back from the mouse and
  undone if the mouse kept something else. Bindings the port has no name for
  are shown as raw bytes and carried through a backup unchanged. The macros
  Synapse stored on the mouse are read too, with what each one types. Unlike
  the side-button reassignment of 1.6.5, which is done on the PC, these live in
  the mouse and work with nothing running. In Studio they sit at the top of
  the mouse's *Buttons* tab: the profiles in the colours of the light under
  the mouse (picking one switches the mouse to it, and the mouse's own profile
  button is followed), and a key combo can be recorded by pressing it. Only
  the Basilisk V3 is offered it so far
  ([#23](https://github.com/Ar4ikov/openrazer-win/pull/23), thanks
  @tejas-911).
- **The wave's speed in Studio.** Where the wave takes a speed, as on the
  Mouse Dock Pro, *Speed* under *Adjustments* is a slider, faster to the
  right. The byte behind it is a delay: on the dock 10 is a fast wave and 200
  a slow one ([#22](https://github.com/Ar4ikov/openrazer-win/issues/22)).

### Fixed

- **Studio showed one profile's per-key layers under another, and the next
  edit saved them there.** After a switch, the page read the daemon's saved
  state before asking which effect the daemon now drew, so it took the layers
  of the profile just left, and a profile with no layers went on showing the
  last one's. Studio now asks first, shows each profile its own layers or a
  fresh base, and sends an edit still waiting to go out before it switches
  ([#19](https://github.com/Ar4ikov/openrazer-win/issues/19)).
- **Razer BlackWidow V4 Pro and V4: turning the volume roller lit the Mute
  key** under the effects that light a pressed key, such as Ripple and
  Studio's Reactive layers. The roller has no light of its own
  ([#19](https://github.com/Ar4ikov/openrazer-win/issues/19)).

## [1.6.5] - 2026-11-17

### Added

- **Mouse side buttons can be reassigned**, as in Synapse: a key or a
  shortcut (held for as long as the button is), a macro from the library,
  text, a program, another mouse button, or nothing. Under *Buttons* in
  Studio, or `openrazer-win macro set MOUSE4 --keys "ctrl+c"`. Razer's mice
  have no command for this, so it is done on the PC, by a mouse hook that is
  only installed while a connected mouse has a side button reassigned.
  Windows does not say which mouse a button came from: while that mouse is
  connected, its bindings apply to the side buttons of every mouse
  ([#20](https://github.com/Ar4ikov/openrazer-win/issues/20)).
- **`openrazer-win headset trace`** prints the last requests a Barracuda X
  was sent and what came back, for a bug report.

### Fixed

- **Razer Barracuda X: settings failed with "did not answer" or "unexpected
  answer 00000000 to the read length".** Before asking for settings, Razer's
  software asks the receiver for longer reads. The receiver it was tried on
  answered with a length of 0, or not at all, where the reference project's
  answered 240, and 1.6.4 stopped there. The answer is now only noted, and a
  receiver that does not answer it is not asked again. A register that goes
  unanswered is named in the error
  ([#21](https://github.com/Ar4ikov/openrazer-win/issues/21)).
- **Razer BlackShark V3 X HyperSpeed: the sleep timer starts at 5 minutes.**
  The headset refuses anything shorter, as it refuses 0
  ([#17](https://github.com/Ar4ikov/openrazer-win/issues/17)).
- **`--wave-speed` takes 1 to 255 and says so.** 0 and 256 were taken and
  quietly sent as 1 and 255
  ([#22](https://github.com/Ar4ikov/openrazer-win/issues/22)).

## [1.6.4] - 2026-11-16

### Added

- **Razer Barracuda X (2022)**, on its USB-C receiver (`1532:0552`): battery
  level and charging, the sleep timer (never, 5, 15, 30, 45 or 60 minutes),
  the equalizer's presets and its custom curve, and do not disturb, under
  *Sound* and *Power* in Studio and with `openrazer-win headset`. The headset
  has the registers of the BlackShark V2 HyperSpeed behind a transport of its
  own, which follows the MIT-licensed
  [leag/razer-barracuda](https://github.com/leag/razer-barracuda). It has
  only run against an emulator here
  ([#21](https://github.com/Ar4ikov/openrazer-win/issues/21)).
- **Razer DeathAdder 2000, retail edition** (`1532:005F`): DPI, polling rate,
  and the logo and scroll wheel lights with their brightness and breathing.
  It is the DeathAdder 2000 already supported under a second product id, as
  [openrazer/openrazer#2931](https://github.com/openrazer/openrazer/pull/2931)
  found on the mouse itself
  ([#20](https://github.com/Ar4ikov/openrazer-win/issues/20)).
- **A speed for the device's own wave**, experimental: `openrazer-win effect
  wave --wave-speed 1-255` on devices with the newer lighting commands (the
  Mouse Dock Pro among them). It sets the one byte of that command the
  driver always sends as 40; which way is faster has not been seen on a
  device here ([#22](https://github.com/Ar4ikov/openrazer-win/issues/22)).

### Fixed

- **Razer Mouse Dock Pro: effects failed with "device replied timeout".** The
  dock answers only commands sent with transaction id `0xFF`. Its effects
  were, but the mode command every effect starts with went out as `0x3F`, as
  it does upstream, and the dock refused it. Static, spectrum, wave,
  breathing, off and what the daemon draws itself now all go through
  ([#22](https://github.com/Ar4ikov/openrazer-win/issues/22)).
- **Studio: keys painted a moment ago went back to what they were.** Click
  several keys quickly and an earlier one could lose its colour again: Studio
  took the daemon's copy of the layers while the last edit was still on its
  way there, and the next click was then made on that older copy. It now
  waits until the daemon has what was sent
  ([#19](https://github.com/Ar4ikov/openrazer-win/issues/19)).
- **Razer BlackWidow V4 Pro: the lights round the wrist rest are in their
  places.** Three down each side, one in each corner (LED 7·4 and LED 7·17)
  and twelve along the front, as their owner found them
  ([#19](https://github.com/Ar4ikov/openrazer-win/issues/19)).
- **Reactive effects answer the macro keys and the dial.** In driver mode a
  keyboard reports M1–M5 and its dial to the daemon alone, so Reactive, Ripple
  and reactive layers never saw them. They do now, and on the BlackWidow V4
  and V4 Pro the media keys and the volume roller light up too
  ([#19](https://github.com/Ar4ikov/openrazer-win/issues/19)).
- **Studio: a light that is off keeps an outline.** Underglow lights and
  other round spots vanished from the drawing once nothing lit them, and
  could no longer be found to click on.
- **Razer BlackShark V3 X HyperSpeed: the sleep timer no longer offers 0.**
  The headset has no way of staying on and refuses 0, which Studio showed as
  "command 0x03 failed". The timer now starts at 1 minute, and
  `openrazer-win headset sleep` takes up to 1092 minutes
  ([#17](https://github.com/Ar4ikov/openrazer-win/issues/17)).

## [1.6.3] - 2026-11-13

### Fixed

- **Razer BlackWidow V4 Pro and BlackWidow V4: per-key lighting was one key
  off.** These two boards keep a column of their own before Esc, for the dial
  (or M6) and the macro keys, so every other key is one column further on
  than on any other Razer keyboard. Studio drew them as an ordinary board:
  painting Q lit Tab, Esc, Space, Enter and the keys at the end of each row
  could not be lit at all, and the "logo" was a media key. Studio now draws
  them as they are: the dial and M1–M5 (M6 on the V4), the four media keys,
  nine underglow lights down each side and, on the V4 Pro, twenty round the
  wrist rest, with no logo and no lights along the top. Reactive effects and
  what games draw through Chroma land on the right keys too. The order of
  the underglow lights follows one report and has not been seen on the
  keyboard here ([#19](https://github.com/Ar4ikov/openrazer-win/issues/19)).
- **Dragging over the keys in Studio selects them**, and Alt + drag takes
  them out of the layer. The rectangle was drawn, and then nothing happened,
  on every keyboard.

## [1.6.2] - 2026-11-12

### Added

- **Razer BlackShark V3 X HyperSpeed**, on its receiver (`1532:057D`) and on
  its cable (`1532:057C`): battery, sleep timer, sidetone, the equalizer's
  presets and their curves, the microphone's noise cancelling and power
  saving, under *Sound* and *Power* in Studio and with `openrazer-win
  headset`. It follows the driver proposed upstream in
  [openrazer/openrazer#2899](https://github.com/openrazer/openrazer/pull/2899),
  and has only run against an emulator here
  ([#17](https://github.com/Ar4ikov/openrazer-win/issues/17)).
- **Keyswitch optimization** on the Razer Huntsman V2 and V2 Tenkeyless, as in
  Synapse: *Typing* keeps a debounce delay, *Gaming* has none. `openrazer-win
  keyswitch`, or *Performance* in Studio and the control panel.
- **Snap Tap**, without Synapse: of two opposing keys, the one pressed last
  wins. The daemon does it on the PC, for every keyboard. It is off until you
  turn it on with `openrazer-win snaptap on` or under *Performance* in Studio,
  after reading a warning: some games forbid it. So far it has only run
  against simulated key events.
- **Profiles that keep themselves.** The profile last created or applied is
  the device's active one, and every later change is saved into it. Switching
  profiles also sets the keyswitch mode, DPI, polling rate and, on keyboards,
  Snap Tap, which a profile never turns on before its warning is accepted. A
  device's first profile is of what it has now; later ones start from the
  defaults, keeping the DPI and polling rate, and Studio's *Duplicate* copies
  one. `profile save` now makes the profile active, and `profile` marks it
  with `*`; for clients, `profile.create` and `active`.

### Fixed

- **The daemon is ready sooner after sign-in.** It sets up USB devices before
  listening for Bluetooth ones, and stops listening at once on a PC without a
  Bluetooth radio, which used to cost about 6 seconds.
- **Studio no longer waits on a daemon that is gone.** A stale `daemon.json`
  is recognised at once, and Studio shows *Looking for devices…* instead of
  "No Razer devices found" until the daemon's first search has finished.
- **A setting read from a keyboard that is still busy is waited for.** A
  Huntsman V2 Tenkeyless answers with an echo of the question until its reply
  is ready, so its polling rate could read back wrong after a change.

## [1.6.1] - 2026-11-06

### Added

- **Razer Pro Type Ultra**: `1532:0277` on its cable and `1532:027B` on its
  HyperSpeed receiver. Upstream has not merged it yet, so it comes from the
  pull request that adds it there (openrazer/openrazer#2888), tested by its
  author on the keyboard. Static, breathing and off for its white backlight,
  brightness, battery and charging. It has only run against an emulator here.
  Reported in [#11](https://github.com/Ar4ikov/openrazer-win/issues/11).

## [1.6.0] - 2026-11-06

### Added

- **Games with Razer Chroma.** Games made for Razer Chroma light your devices
  without Synapse: health, ammunition, the keys a game uses. Switch it on in
  Studio's *Integrations*, then add a game under *Games*: Studio puts a
  stand-in for Razer's Chroma SDK DLL beside it, 64- or 32-bit as the game is.
  The daemon also answers the SDK's REST API on `localhost:54235`, as Synapse
  does. When the game closes, your own lighting comes back. Games with
  anti-cheat should be left out, and games built on Razer's newer SDK, which
  check Razer's signature, light nothing.
- **The Windows accent colour on every device**, following it when it changes.
  It is a switch in *Integrations*, and an effect, *Accent colour*, for one
  device or one ear.
- **Breathing and starlight** on devices that cannot do them themselves, the
  Kraken Kitty V2 BT among them, on the whole headset or on one ear.
- `openrazer-win integration` shows and switches both integrations.

### Changed

- Removing Studio takes its Chroma DLL back from the games it was given to.

## [1.5.4] - 2026-11-06

### Added

- **An effect for each ear of the Kraken Kitty V2 BT.** Smooth spectrum, smooth
  wave and music can go on one ear, with a colour or another effect on the
  other. In Studio, pick *Left ear* or *Right ear* under *Part* and choose an
  effect; on the command line, `openrazer-win effect music red --zone left`.
  Studio says *Each ear on its own* while it runs, and it comes back with the
  daemon.

### Changed

- *Smooth wave* on the headset goes from one ear to the other, rather than
  pulsing on both at once.
- Studio's preview of *Smooth spectrum* runs across the device the way the
  daemon draws it.

### Fixed

- Studio drew the Kraken Kitty V2 BT dark, whatever it was showing.
- A colour set on one ear while the daemon was drawing an effect was painted
  over by the next frame.

## [1.5.3] - 2026-11-04

### Added

- **Studio updates itself.** A new *Updates* page shows what changed in each
  version, and downloads and installs a new one when you say so: no browser and
  no clicking through the installer. Studio closes for a few seconds and opens
  again, with your settings, profiles and macros where they were. This is the
  first version that can do it, so the first such update is the next one.
- **Quietly.** Studio asks GitHub about once a day, not while Windows is
  starting, and if that fails it says nothing and tries again later. A new
  version is a small mark beside *Updates* and no more: no pop-ups. A version can
  be skipped, and the checks turned off.
- A download that breaks carries on from where it stopped, and the installer is
  checked against the checksum published with the release before it runs.
- `setup --update` updates an installation from a script.

### Changed

- A release's text on GitHub now says what changed in it, in English and in
  Russian.
- An update keeps what was changed since installing: starting with Windows, the
  desktop and Start menu entries and `PATH`. They used to go back to the choices
  made when installing.

### Fixed

- When the installer closed Studio, a dead icon stayed in the tray until the
  pointer passed over it.
- The installer's window can no longer be closed half way through copying files.

## [1.5.2] - 2026-11-02

### Added

- **Razer BlackShark V2 HyperSpeed**, which Windows calls *Razer BlackShark V2
  HS 2.4*: `1532:0565` on its receiver and `1532:056E` on its cable. Upstream
  has no driver for it yet, so its MediaTek protocol is implemented here from
  what others worked out and checked on the hardware
  (openrazer/openrazer#2974); it has only run against an emulator of that
  protocol in this project. Battery, charging and the sleep timer; hearing your
  own voice and how loudly; the equalizer's presets and a curve of your own;
  do not disturb; the receiver's light; and where the mute button stands. All
  of it is stored in the headset, so nothing is written when it is found. Studio
  has a *Sound* tab for it, and the command line `openrazer-win headset`.
  THX Spatial Audio and the microphone's noise gate run on the PC under Synapse
  and are not in the headset, so they are not here.
- **A *Music* effect**: a device with addressable lights pulses with whatever
  the PC is playing, from any program, in a colour of your choice, from the
  middle outwards as it gets louder. It reads the meter Windows keeps on the
  sound output, so it asks for no permission and captures nothing. Studio lists
  it with the other effects, and *Integrations* now says it works.

### Changed

- With the BlackShark open, Studio warns that Razer Synapse can leave the
  microphone level in Windows at zero when the mute button is used. That is
  Synapse's doing, by the accounts on Razer's forum, and closing it stops it.
- Studio's device page has no *Profiles* tab for a device with nothing to light,
  since a profile is lighting.
- A command for every device (`effect`, `brightness`) passes over devices with
  no lights, rather than reporting each as a failure.
- `doctor` shows the input and output report sizes of each HID collection.
- Both apps read WebP product pictures.

## [1.5.1] - 2026-10-27

### Changed

- **Studio has a new interface**, built the way Razer Synapse is: devices down
  the left, each with tabs for performance, lighting, power, profiles, keys and
  details; settings in titled panels, a label on the left and its control on
  the right; sliders with a box to type the value in; dropdowns, switches and
  fields that look like what they are; and controls that keep their size, so
  nothing jumps when something is chosen. Lighting is now a tab of each
  device. The installer looks the same.

### Fixed

- The device page showed 800 DPI and no polling rate when the daemon reported
  them after the first refresh; it now shows what the device says.
- **One Bluetooth headset could be listed twice**, each entry with a battery
  level of its own. A headset heard under a second LE address became a second
  device; the classic address it advertises in both is now what makes it one.
  Two headsets of the same model are still two.
- **The Kraken Kitty's cat ears were not part of its lighting zones** in
  Studio's drawing. They light with the cup on their side -- left with left --
  and now glow with it, and with both cups for the whole headset.
- A thin part of a device, such as a headset's headband, was cut off its
  drawing along with the cable; only a loose end is taken for a cable now.
  Black devices photographed on near-black keep their whole outline, and the
  outline no longer shows its pixel steps when drawn large.

### Added

- Studio tells devices with the same name apart by the end of their serial,
  and *About* shows a Bluetooth headset's address as Windows shows it.

## [1.5.0] - 2026-10-27

### Added

- **OpenRazer Studio**, a new app (`studio/`), and an installer for it. It is
  laid out the way Razer Synapse is: *Home* with every device and its most
  used settings, *Devices*, *Lighting*, *Macros*, *Integrations* and
  *Settings*, in English and Russian. The classic control panel is still
  released beside it, unchanged.
  - **Devices drawn from their own photos.** Each device's product photo is
    traced into a line drawing; a keyboard's key layout is fitted onto the
    keycaps in it (ANSI or ISO, with or without macro keys), and a mouse's
    logo and wheel are found where the photo shows them lit. The drawing
    glows in the device's current lighting, key by key.
  - **Per-key lighting in layers** (*Lighting › Studio*): static, gradient,
    breathing, spectrum, rainbow wave, starlight, reactive and ripple layers,
    painted onto keys by clicking or dragging, with a live preview.
  - **Profiles by app**: a profile linked to a game or program is applied
    while it is in front, and a default one when it is not.
  - A **macro library**: macros built step by step, recorded in the window,
    or text and programs, put on any macro key.
  - *All lights off*, one look on every device, a warning (and a button) when
    Razer Synapse is running, devices that are plugged in but not supported,
    update checks, and a report to attach when asking for help.
- **An installer that can repair and remove what it installs.**
  `openrazer-studio-setup.exe` installs Studio and the daemon for the current
  user, with no administrator prompt, and registers in *Settings › Apps*.
  Repair compares every file with the copy inside it and puts back anything
  missing or damaged, restores the Start menu entry and starting with
  Windows, and sets aside settings files that no longer read. Uninstall
  removes everything it put on the machine and asks before removing
  settings. Both work without a download, and silently for scripts.
- The daemon draws **layered per-key lighting** itself (`effect.set` with
  `layers`), so it keeps going with no window open. A stack of static layers
  is sent once rather than redrawn every frame.
- **Host-drawn effects survive a restart**: the daemon remembers the live
  effect of each device -- layers, ripple, smooth wave -- and starts it again
  when the device comes back, and profiles save and restore it.
- Release files come with `SHA256SUMS.txt`.

### Changed

- Giving the backlight an effect of the device's own now stops and forgets a
  host-drawn effect on it, whichever program asked -- before, only the
  control panel knew to stop it first.
- `effect.set` reports an effect a device cannot draw as *not supported* and a
  malformed one as *invalid parameters*, rather than as an internal error;
  `effect.status` includes each running effect's options.

### Fixed

- Host-drawn effects on an ARGB controller switched it to custom mode after
  writing each frame, which wipes the frame on that controller.

### Security

- The control panel no longer depends on glib 0.18, which has an unsound
  iterator ([GHSA-wrw7-89jp-8q8g](https://github.com/advisories/GHSA-wrw7-89jp-8q8g)).
  It only ever came in through the tray library's Linux backend, so the
  Windows build never contained it; that library is now on 0.26 with its
  D-Bus backend, which needs no GTK.

## [1.4.2] - 2026-10-27

### Fixed

- **The daemon opened a console window, and closing it killed the
  daemon.** The panel started the daemon detached from any console; the
  frozen daemon runs its real program as a child, which then found no
  console to inherit and was given a new, visible one. It now starts with a
  console that has no window, so nothing shows. `openrazer-win daemon
  start` had the same problem and the same fix.
- **A headset ear that had been turned off could not be lit again.** The
  panel blanked the ear's effect a moment after one was chosen, taking the
  colour picker with it, and "Static" lit the ear in its stored colour --
  black. An ear now reads as lit or dark from its colour, "Both ears" shows
  the colour of whichever ear is lit, and choosing an effect replaces black
  colours with defaults.
- Lighting zones were listed back to front.

### Added

- The Kraken Kitty V2 BT has a picture, in the colour it is: *About* lets
  you pick Quartz, White or Black, since the headset does not say which it
  is. Photos on a dark backdrop are cut out to sit cleanly in the panel.

## [1.4.1] - 2026-10-27

### Fixed

- **The control panel could not start the daemon on a machine that had
  only the control panel**, and pointed at a log that did not exist.
  Reported on a laptop with Python 3.14: the panel found that Python on
  `PATH` and ran the daemon in it, but openrazer-win was not installed
  there, so it died on its first import -- before it could create even the
  folder its log goes in.

  - The control panel now **carries the daemon inside it**, so the one
    download is all there is. It is unpacked once per version to
    `%LOCALAPPDATA%\openrazer-win\bin`.
  - A Python is only used if it really runs openrazer-win; each one found
    is asked, rather than trusted for being called `python`.
  - Each way of running the daemon is tried in turn, and what it printed is
    kept in `daemon-start.log` and shown in the panel when none comes up.
  - With no daemon anywhere, the panel offers to set one up: it downloads
    the Python 3.13 installer from python.org and opens it, then installs
    openrazer-win into it with pip -- or into a Python already there.

- The daemon no longer copies its whole log into a `stderr` that is a file.

### Changed

- Tested on Python 3.14 as well.

## [1.4.0] - 2026-10-27

### Added

- **A new control panel, written in Rust.** `openrazer-win-gui.exe` in the
  release is now a native Windows app rather than the Tk window:

  - a device list with product pictures, and per device **Lighting** --
    every effect as a tile with a preview, a colour picker with presets and
    hex, speed, direction and brightness, live effects beside the device's
    own -- **Performance** (DPI with presets, DPI stages, polling rate),
    **Power** (battery, sleep timer, low-battery warning), **Macro keys**
    (bind, record, try out), **Profiles** and the device's details;
  - **Settings** shows the daemon's state -- version, devices still being
    set up, whether macro keys are handled -- with start, stop and restart,
    and warns when the daemon is from another version;
  - it starts the daemon itself, without a console window, from beside it,
    from `PATH` or as a Python module, so the two release files in one
    folder are all there is to it;
  - **Start with Windows** brings it up in the tray at sign-in, keeping the
    daemon running, and closing the window leaves it there. A second launch
    brings the running one forward instead of starting another;
  - every daemon call runs off the UI thread, so a slow Bluetooth call never
    freezes the window.

  The Tk panel is still what `openrazer-win-gui` opens after `pip install`.

- `macro.set` accepts a written key sequence (`{"type": "keys", "sequence":
  "ctrl+c"}`), so every client shares the daemon's table of key names.

- The emulated keyboard of `--emulate` has a key report, so macro keys can
  be tried without hardware.

### Fixed

- **Breathing, reactive, blinking and starlight forgot their colours.** Only
  a static colour was saved, so after a replug or a sleep these effects came
  back in whatever colours an earlier static had left, and profiles recorded
  the same stale colours. Each effect now saves its colours, speed and
  direction, and every one of them is restored, including wheel, triple
  breathing and starlight, which restore skipped.

- A frozen `autostart enable` registers the control panel in the tray rather
  than the console build, whose window closed the daemon with it.

- The test suite no longer leaves a scratch registry key behind.

## [1.3.1] - 2026-10-27

### Added

- **Macro keys work** ([#1](https://github.com/Ar4ikov/openrazer-win/issues/1)). M1-M5
  on a BlackWidow and the like did nothing without Synapse. In driver mode
  a Razer keyboard hands its macro keys -- and its whole Fn layer -- to the
  host; on Linux the kernel driver takes them over, and now the daemon does
  the same here, from the same logic:

  - an unbound macro key sends F13-F17, like upstream, so any program that
    takes hotkeys can use it;
  - a bound one plays its macro: a key sequence, a piece of text, or a
    program, document or URL to open -- `openrazer-win macro set M1 --keys
    "ctrl+shift+esc"`, `--text`, `--launch`, `--disable`;
  - `openrazer-win macro record M2` records one, and so does **Fn+F9** on
    the keyboard, as on Linux;
  - **Fn+F10** toggles game mode, holding back the Windows key, and
    **Fn+F11/F12** step the backlight;
  - the rest of the Fn layer keeps working -- Fn+F1 is still Mute -- through
    the per-keyboard translation tables of upstream's driver, generated
    into `keys.json` by the new `tools/transpile_keys.py`.

  A keyboard is only switched to driver mode once its key report can be read
  and the keyboard hook is in place; otherwise, or with the daemon's new
  `--no-keys`, it stays in normal mode and keeps its Fn layer to itself.
  `openrazer-win macro watch` prints the raw key reports, for working out a
  keyboard that does not respond. Bindings are kept in
  `%LOCALAPPDATA%\openrazer-win\macros.json`.

- **Seven more device entries**, from upstream: the Cobra HyperSpeed and its
  receiver, the Viper V3 Pro SE wired and wireless, the Joro, and the Blade
  16 and 18 (2026). Device data now comes from
  OpenRazer master at 477f4d6, which carries everything in the 3.12.4
  release.

- `openrazer-win daemon restart`, and "Start with Windows" in the control
  panel.

### Fixed

- **A daemon started with Windows did nothing to the devices**, while one
  started by hand worked. Several things combined at logon:
  - a device that would not take its settings yet -- normal at logon for a
    Bluetooth headset, heard before Windows will hold a link to it -- was
    tried once and never again. Set-up is now retried until it takes, and
    `daemon status` names what is still waiting;
  - a Bluetooth call that timed out raised an error nothing caught, ending
    start-up silently;
  - the daemon only started answering once every device was set up, so the
    control panel took it for not running and started a second one, and
    the two fought over the hardware. It answers at once now, sets devices
    up in the background, and only one daemon runs per session;
  - the radio was swept once a minute while every client request waited for
    the sweep; it is now swept outside the lock, every 10 seconds for the
    first three minutes, and at once when a client asks for a rescan;
  - the console build registered itself for logon, opening a console window
    whose closing killed the daemon; the windowless build is registered
    instead, and an entry pointing at an executable that has since moved is
    repointed.

- **Setting the device mode did nothing on most keyboards.** The catch-all
  recipe started with a stop, because the transpiler treated `if
  (is_blade_laptop(device))` as undecidable. Regenerating against upstream
  turned up more driver logic that had been dropped: device-mode switches
  inside handlers (the Charging Pad and Mouse Dock Pro around their
  effects), `fallthrough` between cases, and the device mode the kernel puts
  accessories in when it binds -- most of them into driver mode, "just to
  function". All of it is now transpiled and run.

- The Naga V2 Pro's lighting, and the Huntsman V3 Pro 8KHz writing lighting
  to a profile it is not showing -- both upstream fixes, which needed the
  Naga Trinity effect builders and the active-profile query ported.

- Brightness on devices that inherit it from upstream's base class, such as
  the Mamba and the Firefly ([#2](https://github.com/Ar4ikov/openrazer-win/pull/2),
  thanks @VoyagerVPN).

- The Chroma Addressable RGB Controller: the right report id on Windows, and
  custom mode before the frame rather than after it, which wiped the
  colours ([#3](https://github.com/Ar4ikov/openrazer-win/pull/3), thanks
  @VoyagerVPN).

- A device seen for the first time was sent default lighting nobody had
  chosen, and changing only the brightness saved "spectrum" beside it to be
  replayed later ([#4](https://github.com/Ar4ikov/openrazer-win/pull/4),
  thanks @VoyagerVPN, and a follow-up covering Krakens and the Bluetooth
  headset).

- The test suite wrote to the real daemon log and Run key of whoever ran it.

## [1.3.0] - 2026-09-08

### Added

- **Named lighting profiles, for every device.** `openrazer-win profile save
  night` records what a device is showing -- per-zone effect, colours and
  brightness -- and `profile load night` puts it back. Up to ten per device,
  kept on the PC in `%LOCALAPPDATA%\openrazer-win\profiles.json`, which is
  plain readable JSON. Also `device.profiles`, `save_profile()`,
  `load_profile()` and `delete_profile()` in the Python API.

  This is the practical answer to a Bluetooth device not storing its colour:
  the daemon holds the colour, and a profile is how you keep more than one and
  switch between them. Nothing about it is Bluetooth-specific, so it works on
  keyboards and mice too.

- **Brightness on the Bluetooth headset.** Opcode `0xC1`, captured from
  Synapse's slider. It can also be read back, and unlike the colour the device
  keeps it across a power cycle. Loading a profile applies brightness too;
  reconnecting does not, because the device already knows it.

- **Battery level over Bluetooth.** `openrazer-win battery` now works on the
  headset: opcode `0x21` answered 0x57 while Synapse displayed 87%. The device
  also pushes the value unprompted when it changes. Charging state is read the
  same way, with the caveat that only the discharging value has been observed.

- **A request/response layer for Bluetooth devices.** The vendor service turns
  out to answer requests on its notify characteristic, which is how anything is
  read at all -- nothing in it is readable by a plain GATT read. Requests are
  retried, because they travel as unacknowledged Write Commands and one can be
  lost on the air.

### Changed

- **The Bluetooth protocol is now documented as a command set, not one
  command.** Everything is `<opcode> <kind> <length> <payload>`, and reads and
  writes of a setting differ by bit 0x80 -- a rule pinned down by seeing the
  auto-shutoff timer both ways as `0x27`/`0xA7`, then confirmed by predicting
  `0x41` for reading brightness and finding it works.

- Three more captures established that the device has **no effects of its
  own**: breathing and spectrum in Synapse produced 737 colour writes with 495
  distinct values in 105 seconds, and the fades between colours are drawn the
  same way. The lighting off-timers write nothing to the device at all.

- **A Bluetooth device held by another program is now named as such.** Windows
  answers GATT enumeration with AccessDenied while Razer Synapse holds the
  service, which used to surface as "device has no characteristic" -- reporting
  a working headset as the wrong hardware.

### Fixed

- A correction to 1.2.3's changelog: it said no command exists to store a
  colour in the device. That was more than the evidence supported. This headset
  shipped showing white and has shown green since Synapse first configured it,
  so something does write a stored colour; it simply was not in any traffic
  captured here, which points at the one-off setup Synapse performs on install.
  It remains unimplemented and, on a channel where the device answers unknown
  opcodes with silence, not worth guessing at.

## [1.2.3] - 2026-09-08

### Fixed

- **A colour set on the Bluetooth headset reverted after about five seconds.**
  Reported against 1.2.2, and traced to 1.2.2's own idle disconnect.

  The headset does not store the colour it is told. It shows it for as long as
  the link is up and reverts to the colour saved in it -- whatever Synapse last
  wrote, which is why it went back to a green nobody here had set -- the moment
  the link drops. 1.2.2 released an idle link after five seconds, so the colour
  went with it.

  A colour is now *held*: re-asserted every couple of seconds for as long as
  the daemon runs, the same thing Synapse does. An animation frame is not held,
  since the next frame is along in a moment, and switching the lighting off
  stops holding it -- so a device with nothing to show still releases its link
  and goes back to advertising.

### Known limitation

- Writing a colour into the headset's own memory, so that it survives with
  nothing connected, is not implemented. The vendor service has two more
  characteristics than the one this port drives -- one of them write-with-
  response, which is where a save would plausibly live -- but no capture of
  that exchange exists, and unknown opcodes are not worth guessing at against
  a device's flash.

## [1.2.2] - 2026-09-08

### Fixed

- **"device ... has no characteristic" on a device that plainly has it.** A
  write failed three times running against a headset that was advertising and
  whose GATT carries that characteristic -- enumerating it by hand a moment
  later listed all three services.

  Windows' service cache can answer both successfully and *empty* for a device
  that is not currently connected, and an empty service list is
  indistinguishable from a device that lacks the characteristic, so a working
  headset was reported as the wrong hardware. The cache is still consulted
  first, because warm it answers in milliseconds against about three seconds
  uncached, but a fruitless answer is retried uncached rather than believed.
  The two failures are also reported differently now: no services came back,
  versus the services are there and the characteristic is not among them.

## [1.2.1] - 2026-09-08

### Fixed

- **A Bluetooth device disappeared from the device list shortly after being
  used, and its lighting was then left being driven by something unreachable.**
  Reported from 1.2.0 as colours resetting and then the lighting going dark,
  flickering occasionally.

  The cause: a BLE peripheral stops advertising while it has a link up --
  verified on the hardware, a scan during a live connection hears nothing at
  all. 1.2.0 held the link open after every write, for the sake of frame
  streaming, so the device went silent; the next sweep concluded it had gone
  and dropped it. That was self-perpetuating, because whatever held the link
  kept it up, so the device never advertised again and was never rediscovered.
  Four separate faults came out of it, all fixed:

  - An idle link is now given up after five seconds, so a device at rest goes
    back to advertising and stays visible both to this port and to everything
    else on the machine. A link in active use is kept, so effects still stream
    at about 1 ms a frame.
  - Discovery no longer takes silence as proof of absence: a device it is
    connected to is kept in the list even when a sweep hears nothing.
  - A host-rendered effect no longer outlives its device. It used to keep
    writing to hardware that was no longer listed -- and because it was not
    listed, `effect none` answered "no supported Razer devices found", so there
    was no way to stop it short of killing the daemon.
  - `ripple` and `ripple_random` are refused on a device with fewer than eight
    addressable cells. A ripple spreads outward from the key that was pressed,
    so on the headset's two ears every press covered the whole thing at once --
    a blink, not a ripple -- and that is what was driving the lighting dark and
    flickering. Clock-driven effects like `spectrum` and `wave`, which do work
    across two zones, are unaffected.

  If a daemon is stuck in this state after 1.2.0, `openrazer-win daemon stop`
  releases the device; 1.2.1 does not get into it.

## [1.2.0] - 2026-09-08

### Added

- **The Kraken Kitty V2 BT, over Bluetooth LE.** This headset has no USB data
  mode at all -- plugging it in only charges it -- so there is no USB device
  for a kernel module to bind to, and upstream has never covered it. Its
  lighting protocol was recovered for this port from a Bluetooth HCI capture of
  Razer Synapse: a vendor GATT service whose UUID spells `Amel-RazerBLE`, taking
  write commands of the form `c4 00 06` followed by one RGB triple per ear.
  Setting pure red, green and blue in Synapse produced exactly those bytes, and
  a control capture with Synapse closed produced no writes at all. Confirmed on
  the hardware, including which triple is which ear.

  Only what was observed is implemented. The device itself knows a static
  colour per zone; Synapse's breathing, spectrum and audio-reactive modes are
  drawn by the host one frame at a time -- which is why closing Synapse stops
  the traffic dead -- so this port renders them through its own effect engine
  instead of pretending the hardware has them.

- **Per-zone colours, in a single write.** `openrazer-win zones red blue` gives
  each zone its own colour -- on the headset, one per ear, left first. Two
  separate writes would light one ear before the other, visibly, so devices
  that can take every zone in one message do. The Python API gains
  `device.colour_zones()` and `device.set_colour_zones([...])`, and the GUI's
  existing zone picker covers the ears with no change. `--zone left` also works
  on `effect`, and `--zone` defaults to both ears.

- **Effects the hardware lacks are drawn by the host.** `effect spectrum` and
  `effect wave` now fall back to the frame-by-frame renderer on a device whose
  firmware has no such mode, and say so. This is how Synapse does it too: the
  Bluetooth headset only knows a static colour per ear, and everything moving is
  streamed to it. The renderers existed already but nothing reached them; the
  Python API exposes them as `fx.spectrum_soft()` and `fx.wave_soft()`.

- **An optional `[ble]` extra.** Windows exposes Bluetooth LE through WinRT, so
  the Bluetooth path needs PyWinRT: `pip install "openrazer-win[ble]"`. The USB
  side keeps its no-dependency promise, and `doctor` says which state you are
  in.

### Changed

- **Bluetooth devices are found by advertisement, not by pairing.** A dual-mode
  headset need not use its classic Bluetooth address on the LE side -- this one
  advertises one byte away from it -- and Windows creates no device node for an
  unpaired LE connection, so scanning is the only reliable way in. Because a
  sweep takes seconds, the radio is swept on a much lazier schedule than the
  hot-plug poll, and a missed advertisement is not treated as an unplugged
  device.

  Devices are identified by the product id Razer puts in its manufacturer data,
  which also carries the classic Bluetooth address. That matters because a
  device splits what it says across packets: this headset sends its local name
  in one and its manufacturer data in another, so filtering per packet on the
  company id threw the name away and left the device unidentifiable. The local
  name is now only a fallback.

- **`doctor` no longer says Bluetooth is out of reach.** For a device the
  database marks Bluetooth-only it now says so, says that plugging it in only
  charges it, and either confirms the support is installed or gives the command
  to install it -- rather than advising a USB data cable that does not exist for
  that model. The report ends with what the radio can currently hear.

- **A Bluetooth connection is held open rather than rebuilt per write.**
  Resolving the characteristic costs about 90 ms, most of it GATT service
  discovery, which no amount of frame streaming survives; held open, a write
  costs about 1 ms. The link is re-resolved once, transparently, if the device
  drops it, so a headset that went to sleep recovers by itself. All Bluetooth
  work now runs on one long-lived event loop thread, so a held connection is
  never owned by an event loop that has already been torn down.

- Devices this port adds on top of upstream now live in the extractor rather
  than being hand-written into the generated database, so re-running it against
  a newer OpenRazer cannot silently drop them.

## [1.1.2] - 2026-09-08

### Changed

- **`doctor` now explains devices it cannot reach.** A Razer device connected
  over Bluetooth, or plugged into a charge-only cable, is obviously attached
  from the user's point of view but is completely absent from the HID
  enumeration, so the report was an unhelpful "none -- is the device plugged
  in?". It now also lists what Windows *does* see the device as, and says why
  that form is not controllable: this port drives lighting over USB HID, and
  many bundled cables carry power only. Where a headset also exposes a
  Bluetooth serial port -- the proprietary channel vendor software uses to
  reach it wirelessly -- the report says so, rather than claiming Bluetooth is
  audio-only. Devices that are plainly not lighting hardware, like a webcam,
  are named as such rather than reported as gaps in the database.

## [1.1.0] - 2026-09-08

### Added

- **Kraken headsets.** The eight Kraken models speak a different protocol from
  the rest of the range: rather than the 90-byte control report, they expose
  the lighting controller's RAM over 37-byte HID output reports on interface 3.
  Colours are written to fixed addresses and a one-byte selector picks the
  effect. Ported from `razerkraken_driver.c` by hand -- unlike the other three
  drivers it has no product-id switch tables to transpile -- covering off,
  static, spectrum, custom and one-, two- and three-colour breathing, with the
  RAM layout and the available effects following the controller generation.

  Reading state back from a Kraken is not supported: the kernel collects it
  from unsolicited HID input reports, so the daemon serves those values from
  its persistence file instead.

### Changed

- Host-rendered effects are offered only where they can be seen. A mouse with a
  single addressable LED reports a 1x1 matrix, and the CLI and GUI were both
  listing ripple for it.

## [1.0.1] - 2026-09-08

Fixes for the shipped executables. Neither problem could happen when running
from source, which is why 1.0.0 went out with them.

### Fixed

- **The GUI asked to start the daemon in a loop.** `openrazer-win-gui.exe`
  ignored its command line, so when the control panel offered to start the
  daemon and relaunched itself, the new process opened a second control panel --
  which offered again, and again. The frozen GUI entry point now dispatches to
  the CLI whenever it is given arguments, and only opens a window when it is
  not. The panel also reports failure in a dialog with the path to the log,
  instead of leaving an empty device list.
- **`Failed to remove temporary directory` after `daemon start`.** A onefile
  child inherits `_MEIPASS2` from its parent and therefore reuses the parent's
  extraction directory, which the parent then cannot delete. Those variables
  are now stripped from the spawned daemon's environment.
- **A detached daemon had no way to report why it failed.** Its output went to
  `DEVNULL`, and a windowed build has no `sys.stderr` at all -- attaching a log
  handler to `None` would have broken logging itself. The daemon now keeps a
  bounded rotating log at `%LOCALAPPDATA%\openrazer-win\daemon.log`, which
  `doctor` and the failure messages point at.

## [1.0.0] - 2026-09-07

First release. A complete port of OpenRazer to Windows 10 and 11 (amd64).

### Added

- **User-space HID transport** built on `hid.dll` and `setupapi.dll` through ctypes, replacing the
  Linux kernel module. Selects the control interface by matching the USB interface number the
  driver addresses *and* the 90-byte feature report length, and falls back to a zero-access handle
  when Windows reserves read/write on a keyboard or mouse collection.
- **Protocol layer** ported line by line from `razercommon.c` and `razerchromacommon.c`: the
  90-byte report, its XOR checksum, and 92 report builders.
- **Transpiled device quirks.** `tools/transpile_recipes.py` parses OpenRazer's C drivers, folds
  every `switch (device->usb_pid)` against each known product id, and emits 565 recipes covering
  all 267 devices. A runtime interpreter executes them, so tracking upstream is a regeneration
  rather than a rewrite.
- **Device database** extracted from upstream's `openrazer_daemon.hardware` package: names, types,
  matrix dimensions, DPI limits and per-device method lists.
- **Daemon** serving newline-delimited JSON-RPC 2.0 over loopback TCP, authenticated with a random
  bearer token in an owner-only file. The listening socket takes `SO_EXCLUSIVEADDRUSE` so no other
  local process can hijack it. Watches for hot-plug, restores persisted lighting state, and exposes
  a fixed method allowlist.
- **Client library** mirroring upstream's `openrazer.client`, with an in-process `direct=True` mode
  for scripts that do not want a daemon.
- **Command line** (`openrazer-win`) covering devices, effects, brightness, DPI, DPI stages,
  polling rate, battery, the daemon lifecycle, and a `doctor` command that diagnoses detection
  problems.
- **Tk control panel** (`openrazer-win-gui`), stdlib-only.
- **Host-rendered ripple** driven by a `WH_KEYBOARD_LL` hook that observes key presses without
  swallowing or synthesising input.
- **Device emulator** that validates CRCs and answers the protocol, so the entire stack is testable
  without hardware. 208 tests plus a fleet simulation covering every capability of all 267 devices.
- **Autostart** via the per-user `Run` key (`openrazer-win autostart enable`), so the daemon comes
  up at logon without administrator rights or a Windows service.
- Standalone `openrazer-win.exe` and `openrazer-win-gui.exe` builds.

### Known limitations

- Macro recording and playback are not ported; upstream implements them on Linux input events.
- The Kraken headset family uses a separate protocol that is not covered.
- Razer Synapse must be closed: it holds the device open and competes for the LEDs.

[1.5.1]: https://github.com/Ar4ikov/openrazer-win/releases/tag/v1.5.1
[1.5.0]: https://github.com/Ar4ikov/openrazer-win/releases/tag/v1.5.0
[1.4.2]: https://github.com/Ar4ikov/openrazer-win/releases/tag/v1.4.2
[1.4.1]: https://github.com/Ar4ikov/openrazer-win/releases/tag/v1.4.1
[1.4.0]: https://github.com/Ar4ikov/openrazer-win/releases/tag/v1.4.0
[1.3.1]: https://github.com/Ar4ikov/openrazer-win/releases/tag/v1.3.1
[1.1.2]: https://github.com/Ar4ikov/openrazer-win/releases/tag/v1.1.2
[1.1.0]: https://github.com/Ar4ikov/openrazer-win/releases/tag/v1.1.0
[1.0.1]: https://github.com/Ar4ikov/openrazer-win/releases/tag/v1.0.1
[1.0.0]: https://github.com/Ar4ikov/openrazer-win/releases/tag/v1.0.0
