<!--
Thanks for contributing. Fill in every section; "none" is a fine answer.
AGENTS.md has the rules, .claude/skills/ the procedures (for people and AI agents alike).
Reference issues as "(issue #N)", not "Fixes #N": issues close when the reporter confirms.
-->

## What changes for users

<!-- One or two sentences, in the user's terms. -->

## Kind of change

- [ ] New device or device fix (path from the `add-device` skill: A / B / C / D / E / G)
- [ ] Studio UI
- [ ] Upstream sync
- [ ] Bug fix elsewhere
- [ ] Docs / translations
- [ ] Tooling, CI, build or dependencies (owner review)

## Sources

<!-- Where every protocol fact comes from: upstream commit or PR, OpenRGB, another open project,
your own USB capture. Say which facts are guesses. -->

## Tested

- Real hardware: <!-- device and PID you tested on, and what you tried; or "none" -->
- Emulator: <!-- tests added, simulate_devices, screenshots -->
- Not tested: <!-- what still needs a device or a reporter -->

## Security-relevant changes

<!-- Does this PR add or change network access, listeners, process launches, registry or
autostart writes, elevation, driver installation, input hooks, file access outside the app's
data folder, DLL loading, downloads or their hashes, dependencies, CI or build scripts?
List each with the reason, or write "none". -->

## Checklist

- [ ] `python tools/verify.py` passes (or: which stages I ran)
- [ ] No hand-edited generated data (`python tools/check_generated.py` passes)
- [ ] Studio strings have `ru.rs` and `zh.rs` pairs; READMEs changed in all three languages
- [ ] `CHANGELOG.md` and `CHANGELOG.ru.md` updated for user-visible changes
- [ ] No binaries, no Razer/Synapse assets, no code I cannot license as GPL-2.0-or-later
- [ ] Made with an AI agent: <!-- yes (which) / no -->
