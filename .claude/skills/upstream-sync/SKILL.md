---
name: upstream-sync
description: Use when moving the device database to a newer upstream OpenRazer commit, when a device is in upstream master but not here, when adding, rebasing or deleting a patch in tools/upstream_patches/, or when check_generated.py reports drift or a patch that no longer applies.
---

# Syncing with upstream OpenRazer

The device database, recipes and key tables are generated from upstream OpenRazer at one pinned
commit (`UPSTREAM_COMMIT` in `openrazer_win/_version.py`) plus the patches in
`tools/upstream_patches/`. A sync moves that pin. Its danger is silent: the transpiler can drop a
quirk and every test still pass, so the per-device comparison in step 5 is not optional.

## Procedure

1. **Pick the commit**: upstream **master**, not a release tag (tags sit on the `stable` branch and
   lag master). Note its full SHA.
2. **Get the tree** at that commit. Either let the tool fetch it, or use a local clone (its working
   tree may be anywhere; the tool reads the commit with `git archive`):
   ```
   git clone https://github.com/openrazer/openrazer ../openrazer-upstream   # once
   git -C ../openrazer-upstream fetch origin master
   ```
3. **Regenerate**:
   ```
   python tools/check_generated.py --upstream ../openrazer-upstream --commit <SHA> --write
   ```
   Read stderr for each patch:
   - "applied …": still needed.
   - "upstream already carries …; delete it": delete the patch file and regenerate.
   - "… no longer applies": rebase the patch onto `<SHA>` (or delete it if upstream took the change
     in another form) and regenerate.
4. **Pin it**: set `UPSTREAM_COMMIT = '<SHA>'` and `UPSTREAM_VERSION = '<last tag>+<SHA[:7]>'` in
   `openrazer_win/_version.py`, then `python tools/build_docs_data.py` (the site's data carries
   the version name). Then `python tools/check_generated.py` (no `--write`) must pass: that is
   exactly what CI runs.
5. **Compare every device**:
   ```
   python tools/compare_recipes.py --base origin/main
   ```
   Every PID it lists must be explained: a new device, or an upstream fix you can point to in the
   upstream log. An unexplained difference is a transpiler bug until shown otherwise. Past ones:
   helper calls dropped, `fallthrough` mishandled, catch-all `default:` folded into the wrong
   devices, empty stubs replacing working recipes.
6. **Watch for removals.** Upstream sometimes deletes something the port still relies on
   (`DEDICATED_MACRO_KEY_PIDS` was kept in `tools/extract_device_db.py` after upstream dropped
   it). A device or attribute that disappears in step 5 needs a decision, not a shrug.
7. **Hand-ported devices** are not regenerated: Kraken headsets and everything in `LOCAL_DEVICES`
   (BlackShark, Barracuda, V3 X…) keep their records. If upstream now has one of them, decide
   whether to switch it to the generated path, in a separate PR.
8. **Verify**: `python tools/verify.py`, and `python tools/simulate_devices.py` must cover the new
   devices.
9. **Counts**: if the number of devices changed, update `README*.md`, `CONTRIBUTING.md`,
   `docs/index.html`.
10. **Commit message**: subject "Sync with upstream OpenRazer at <SHA[:7]>"; body lists new
    devices, deleted/rebased patches, and the result of step 5 ("only the 4 new PIDs differ" or
    each difference with its reason).

## Carrying an upstream pull request as a patch

- Name: `tools/upstream_patches/openrazer-<PR>-<device>.patch`. A local fix that is not an
  upstream PR gets a `zz-local-` prefix so it applies last.
- Contents: only the `driver/` and `daemon/` hunks, rebased onto `UPSTREAM_COMMIT`, with a header
  (lines before the first `diff --git`) giving the PR URL, author, and hardware-test status.
- Delete it as soon as a sync reports upstream carries it.
- `tests/test_upstream_patches.py` gets a test for what the patch adds.

## Common mistakes

| Mistake | Instead |
|---|---|
| Syncing to a release tag | Master at a specific SHA |
| Reading the upstream working tree | The tool reads the commit via `git archive`; pass `--commit` |
| Accepting "tests pass" as proof | Explain every PID `compare_recipes.py` lists |
| Editing generated JSON to fix one device | Fix the generator or the patch, regenerate |
| Bumping `UPSTREAM_VERSION` but not `UPSTREAM_COMMIT` | Both; CI regenerates from `UPSTREAM_COMMIT` |
