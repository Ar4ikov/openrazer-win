---
name: studio-ui-change
description: Use when changing anything a user sees in OpenRazer Studio (studio/app): a panel, control, label, device drawing or outline, translations in ru.rs/zh.rs, or README/CHANGELOG text; also when you need a screenshot of Studio, its installer or the old gui panel to check a change.
---

# Changing Studio's UI

Studio (`studio/app`, Rust + egui) is the app people use; `gui/` is frozen. A UI change is done
when it builds clean, every string is translated, and you have looked at a screenshot of the panel
you changed.

## Rules

- **Capabilities drive what is shown.** A control appears because the device's capabilities
  (from the daemon) contain its key: `caps.audio.*`, `dpi_choices`, `idle_time_choices`,
  `scroll_wheel.levels`, `zones[z].wave_speed`… No `if pid == …` or name checks in UI code; if a
  device needs different UI, give it a different capability in the Python layer.
- **Every string** goes through `t("…")` or `tf("…", args)`, with a pair in
  `studio/core/src/ru.rs` and `studio/core/src/zh.rs`. `python studio/tools/check_translations.py`
  fails on a missing or unused pair. Russian terms match the ones already in `ru.rs`; Studio is
  grammatically feminine in Russian ("Studio обновилась"). If you cannot write Chinese, write your
  best attempt and say so in the PR; do not leave the pair out.
- **Docs move together.** `README.md` → `README.ru.md` and `README.zh-CN.md` in the same PR. A
  user-visible change → `CHANGELOG.md` and `CHANGELOG.ru.md`.
- **No Razer artwork.** Device outlines are traced from product photos by `outline.rs`/`art.rs`;
  never import images or vectors from Synapse or Razer's site.
- `gui/` stays English and only gets fixes.

## Seeing the change: the screenshot hook

Studio takes one screenshot of itself and exits when these are set:

| Variable | Meaning |
|---|---|
| `OPENRAZER_STUDIO_CAPTURE=out.png` | Where to save the screenshot |
| `OPENRAZER_STUDIO_PAGE=` | `home`, `devices:N:<tab>` (e.g. `devices:0:performance`), `lighting:N:quick` / `lighting:N:studio`, `macros` / `macros:0`, `integrations`, `settings`, `updates` / `updates:downloading|ready|installing|failed` |
| `OPENRAZER_STUDIO_SIZE=WxH` | Window size |

The installer has `OPENRAZER_SETUP_CAPTURE`, the old panel `OPENRAZER_GUI_CAPTURE` and
`OPENRAZER_GUI_PAGE` (`settings`, `N:tab[:zone]`). All three executables accept `--self-test`.

Recipe (PowerShell; use a scratch `LOCALAPPDATA` so nothing touches the user's settings):

```powershell
$env:LOCALAPPDATA = "$env:TEMP\studio-shot"
Start-Process openrazer-win-daemon -ArgumentList '--emulate'    # or a scratch daemon, below
$env:OPENRAZER_STUDIO_CAPTURE = "$env:TEMP\studio-shot\devices.png"
$env:OPENRAZER_STUDIO_PAGE = 'devices:0:performance'
cargo run --manifest-path studio/Cargo.toml -p openrazer-studio
```

Then open the PNG and look at it. Attach it to the PR.

- Emulate the device you changed: `openrazer-win-daemon --emulate` only has the demo PIDs. For
  others, build a scratch daemon on `build_demo_backend((pid, …))` (see `emulator-testing`).
- If the user's own Studio or daemon is running, **do not stop it**: the scratch `LOCALAPPDATA`
  gives your Studio its own `daemon.json`, and the scratch daemon uses port 0.
- A panel low on the page can be out of the window: enlarge with `OPENRAZER_STUDIO_SIZE`, or in a
  scratch script trim the capabilities the daemon reports so the panels above it are not shown.
- Screen-capture tools that drive the desktop cannot see the built window reliably; the hook is the
  supported way.

## Before the PR

```
cd studio
python tools/check_translations.py
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
```

## Common mistakes

| Mistake | Instead |
|---|---|
| A new label with only the English text | Pairs in `ru.rs` and `zh.rs` |
| Showing a control for "all mice" | Show it when the capability is present |
| README changed in English only | All three READMEs in the same PR |
| "Looks fine" without a screenshot | Capture the page and look at it |
| Testing against the user's live Studio/daemon | Scratch `LOCALAPPDATA`, scratch daemon |
