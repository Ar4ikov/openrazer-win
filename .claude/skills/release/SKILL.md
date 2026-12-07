---
name: release
description: Use when the project owner asks to cut, tag or publish a release of openrazer-win, bump the version, or write the release's changelog sections. Owner only; developers and contributors stop at a merged PR.
---

# Cutting a release (owner only)

A `v*` tag builds the wheel, the command-line exe, the old panel and Studio with its installer,
publishes to PyPI and creates the GitHub release that every installed Studio offers as an update.
There is no undo once Studio installs pick it up, so the release is made from a `main` whose every
commit was reviewed.

If you are not the owner, or an agent working for someone who is not, stop here: tags are
restricted to the owner by a repository ruleset.

## Before

1. `main` is green in CI, including the generated-data check.
2. Everything merged since the last tag has been reviewed (`git log v<last>..main`); any PR that
   touched an owner-reviewed path was reviewed by the owner.
3. `python tools/verify.py` passes locally on `main`.

## The release commit

Bump the version in all of these, to the same `X.Y.Z`:

| File | Field |
|---|---|
| `openrazer_win/_version.py` | `__version__` |
| `pyproject.toml` | `version` |
| `studio/Cargo.toml` and `studio/Cargo.lock` | workspace version (run `cargo update -w` in `studio/`) |
| `gui/Cargo.toml` and `gui/Cargo.lock` | package version (`cargo update -w` in `gui/`) |

Move `[Unreleased]` into `## [X.Y.Z] - YYYY-MM-DD` in **both** `CHANGELOG.md` and
`CHANGELOG.ru.md`. Write for users: bold first sentence saying what they get, issue links as
`([#41](https://github.com/Ar4ikov/openrazer-win/issues/41))`, no "Fixes". Studio shows this text on
its Updates page (`tools/release_notes.py` cuts it out), and `tests/test_release_notes.py` fails if
either language is missing. Russian text: natural, not translated word by word; terms as in
`studio/core/src/ru.rs`.

Commit as `Release X.Y.Z`. Then:

```
pytest -q tests/test_release_notes.py
python tools/release_notes.py vX.Y.Z      # read it: this is what users will see
git tag vX.Y.Z && git push origin main vX.Y.Z
```

## After

1. Watch the Release workflow. The PyPI job waits for approval in the `pypi` environment.
2. Check the release page: `openrazer-studio-setup.exe`, `openrazer-win.exe`,
   `openrazer-win-gui.exe`, the wheel and sdist, `SHA256SUMS.txt`.
3. Reply on every issue the release touches (`issue-triage`, "Replying after a change ships").

## Common mistakes

| Mistake | Instead |
|---|---|
| Version bumped in Python only | All four places plus both lockfiles |
| Russian changelog section missing | Both; the test catches it, CI too late |
| Tagging a commit CI has not checked | Tag only a green `main` |
| Closing issues because the release is out | Reply, and close when reporters confirm |
