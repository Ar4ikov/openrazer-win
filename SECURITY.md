# Security

## Scope

`openrazer-win` runs on the local machine. Its trust boundary is the daemon:

- The daemon binds **127.0.0.1 only** and refuses any other bind address.
- The listening socket asks for `SO_EXCLUSIVEADDRUSE`, not `SO_REUSEADDR`. Windows, unlike Unix,
  lets a second process bind a port that is already being listened on, so the usual `SO_REUSEADDR`
  default would allow any process running as the user to hijack the socket.
- Each run generates a random bearer token, written to `%LOCALAPPDATA%\openrazer-win\daemon.json`
  with owner-only permissions. Every request must carry it.
- The RPC surface is a **fixed allowlist** of device methods, not `getattr` on the device object.
- Recipe expressions are evaluated by a restricted AST walker that permits only arithmetic,
  comparisons and reads of the request buffer and device response. `eval` is never called.

Anything that can read the endpoint file can already act as the user, so the token defends against
other users on the machine and against local network clients, not against the user themselves.

### Other local listeners

Both listen on 127.0.0.1 only and are off unless the integration is turned on:

- **Chroma REST** on port 54235 (`openrazer_win/chroma/rest.py`), for games that use Razer's
  Chroma SDK. Like Razer's own service it has no authentication and answers any origin, so a web
  page open in a browser can change the lighting while it is on.
- **OpenRGB SDK server** on port 6742 (`openrazer_win/openrgb/server.py`), unauthenticated, as the
  OpenRGB protocol is.

### Network requests

The daemon and command line make one kind of request: `openrazer-win driver install` downloads
libusb-win32 1.4.0.2 from its GitHub release and checks the archive and every file used from it
against SHA-256 values pinned in `openrazer_win/usbfilter.py` before installing anything.

Studio makes these:

| What | Where to | When |
|---|---|---|
| Update check | `api.github.com/repos/Ar4ikov/openrazer-win/releases` | About once a day, unless turned off in Settings |
| Update download | `github.com/Ar4ikov/openrazer-win/releases/download/…` only; checked against the release's `SHA256SUMS.txt` and GitHub's digest | When the user installs an update |
| Device pictures | `https://` image URLs from the bundled device data (Razer's and a few image hosts) | When a device page is shown |
| Python, for the pip-installed daemon | `www.python.org/ftp/python/…`, then `pip install openrazer-win` from PyPI | Only when the user picks that setup path |

Nothing is sent about the user, their devices or their usage.

### Release artifacts

Executables are built by GitHub Actions from a tag and are **not code-signed**. `SHA256SUMS.txt` on
each release lists their checksums. Releases are immutable once published, and only the owner can
create tags.

## Contributions

Pull requests from anyone, including AI agents, are welcome and are reviewed with the assumption
that any of them could be hostile. `AGENTS.md` lists the rules; `MAINTAINING.md` describes the
checks: code-owner review of every security-sensitive path, a risk scan of each pull request's diff
run from the base branch, and a CI job that regenerates the device data from upstream and fails on
any difference.

## Reporting a vulnerability

Open a [security advisory](https://github.com/Ar4ikov/openrazer-win/security/advisories/new), or an
issue if the problem is not sensitive. Please include what you ran, what you expected and what
happened. Something malicious in a release or in the code: always the advisory, not an issue.

## Hardware safety

The port sends the same commands the Linux kernel driver sends, built by the same logic, so it
carries the same risk profile as upstream OpenRazer: it writes lighting, DPI and polling settings,
and never touches firmware.
