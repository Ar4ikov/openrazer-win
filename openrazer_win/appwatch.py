"""Switch profiles when an app comes to the front, from the daemon (v1.7.1).

The Studio window already does this while it is open (studio/app/src/appwatch.rs);
this runs in the daemon instead, so the single-file openrazer-win.exe and headless
setups get the same behaviour.  Rules live in appwatch.json beside profiles.json and
are re-read when the file changes, so `openrazer-win appwatch ...` can edit them
while the daemon is running.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from typing import Callable, Optional

from .core.persistence import default_config_dir

logger = logging.getLogger(__name__)

DEFAULT_POLL_S = 1.0
DEFAULT_DEBOUNCE_S = 1.5


def config_path() -> str:
    return os.path.join(default_config_dir(), 'appwatch.json')


def normalize_exe(value: Optional[str]) -> str:
    if not value:
        return ''
    name = str(value).replace('/', '\\').rsplit('\\', 1)[-1].strip().lower()
    if name and not name.endswith('.exe'):
        name += '.exe'
    return name


class AppWatchConfig:
    """The rules file: an enabled flag, a default profile per device, exe -> profile rules."""

    def __init__(self, data: Optional[dict] = None):
        data = data if isinstance(data, dict) else {}
        self.enabled = bool(data.get('enabled', False))
        self.poll_interval_s = float(data.get('poll_interval_s', DEFAULT_POLL_S))
        self.debounce_s = float(data.get('debounce_s', DEFAULT_DEBOUNCE_S))
        self.default_profiles: dict = dict(data.get('default_profiles') or {})
        self.rules: list = [dict(r) for r in (data.get('rules') or []) if isinstance(r, dict)]

    @classmethod
    def load(cls, path: str) -> 'AppWatchConfig':
        try:
            with open(path, encoding='utf-8') as handle:
                return cls(json.load(handle))
        except FileNotFoundError:
            return cls()
        except (OSError, ValueError):
            logger.warning('ignoring unreadable appwatch file %s', path, exc_info=True)
            return cls()

    def to_dict(self) -> dict:
        return {
            'enabled': self.enabled,
            'poll_interval_s': self.poll_interval_s,
            'debounce_s': self.debounce_s,
            'default_profiles': self.default_profiles,
            'rules': self.rules,
        }

    def save(self, path: str) -> None:
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        handle = tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=directory or None,
                                             delete=False, prefix='appwatch-', suffix='.json')
        try:
            with handle:
                json.dump(self.to_dict(), handle, indent=1, sort_keys=True, ensure_ascii=False)
            os.replace(handle.name, path)
        except OSError:
            logger.warning('could not write %s', path, exc_info=True)
            try:
                os.unlink(handle.name)
            except OSError:
                pass

    def device_matches(self, selector: str, serial: str, name: str) -> bool:
        key = str(selector or '').strip().lower()
        return not key or key in serial.lower() or key in (name or '').lower()

    def rule_for(self, exe: Optional[str], serial: str, name: str = '') -> Optional[dict]:
        key = normalize_exe(exe)
        if not key:
            return None
        for rule in self.rules:
            if normalize_exe(rule.get('exe')) != key:
                continue
            if not self.device_matches(rule.get('device'), serial, name):
                continue
            return rule
        return None

    def default_for(self, serial: str, name: str = '') -> Optional[str]:
        for selector, profile in self.default_profiles.items():
            if self.device_matches(selector, serial, name):
                return profile
        return None


class AppWatcher:
    """Watches the foreground window and loads profiles through the service."""

    def __init__(self, service, path: Optional[str] = None,
                 foreground: Optional[Callable[[], Optional[str]]] = None,
                 now: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self._service = service
        self._path = path or config_path()
        self._foreground = foreground
        self._now = now
        self._sleep = sleep
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._mtime: Optional[float] = None
        self._cfg = AppWatchConfig.load(self._path)
        self._last_exe: Optional[str] = None
        self._last_change = 0.0
        self._applied: dict = {}

    def _foreground_exe(self) -> Optional[str]:
        if self._foreground is not None:
            return self._foreground()
        try:
            from .keys.snaptap_host import foreground_exe
            return foreground_exe()
        except Exception:
            return None

    def _reload_if_changed(self) -> None:
        try:
            mtime = os.path.getmtime(self._path)
        except OSError:
            return
        if mtime != self._mtime:
            self._mtime = mtime
            self._cfg = AppWatchConfig.load(self._path)

    def _devices(self) -> list:
        try:
            return [(d.serial, getattr(d, 'name', '') or '') for d in self._service.manager.devices]
        except Exception:
            logger.debug('device list unavailable', exc_info=True)
            return []

    def _apply(self, serial: str, profile: str) -> bool:
        try:
            self._service.rpc_profile_load(serial, profile)
            return True
        except Exception as error:
            logger.warning('appwatch: could not load profile %r on %s: %s', profile, serial, error)
            return False

    def tick(self) -> None:
        self._reload_if_changed()
        cfg = self._cfg
        if not cfg.enabled:
            return
        exe = self._foreground_exe()
        now = self._now()
        if exe != self._last_exe:
            self._last_exe = exe
            self._last_change = now
            return
        if now - self._last_change < cfg.debounce_s:
            return
        for serial, name in self._devices():
            rule = cfg.rule_for(exe, serial, name)
            if rule is not None:
                want = (str(rule.get('profile') or ''), True)
            else:
                previous = self._applied.get(serial)
                if previous is not None and previous[1]:
                    default = cfg.default_for(serial, name)
                    want = (default, False) if default else None
                else:
                    want = None
            if want is None:
                continue
            profile, by_rule = want
            current = self._applied.get(serial)
            if current is not None and current[0] == profile:
                self._applied[serial] = (profile, by_rule)
                continue
            if profile and self._apply(serial, profile):
                self._applied[serial] = (profile, by_rule)

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name='appwatch', daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                logger.debug('appwatch tick failed', exc_info=True)
            self._sleep(max(0.05, self._cfg.poll_interval_s))
