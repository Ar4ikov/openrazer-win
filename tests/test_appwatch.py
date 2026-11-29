"""Tests for the daemon-side appwatch (per-app profile switching, v1.7.1)."""
import json
import os
import tempfile
import unittest
from types import SimpleNamespace

from openrazer_win.appwatch import AppWatchConfig, AppWatcher, config_path, normalize_exe


class NormalizeExeTest(unittest.TestCase):
    def test_cases(self):
        self.assertEqual(normalize_exe('CS2'), 'cs2.exe')
        self.assertEqual(normalize_exe(r'C:\Games\cs2.exe'), 'cs2.exe')
        self.assertEqual(normalize_exe('Cyberpunk2077.EXE'), 'cyberpunk2077.exe')
        self.assertEqual(normalize_exe(None), '')
        self.assertEqual(normalize_exe(''), '')


class ConfigTest(unittest.TestCase):
    def test_defaults_and_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'appwatch.json')
            cfg = AppWatchConfig()
            self.assertFalse(cfg.enabled)
            cfg.enabled = True
            cfg.rules.append({'exe': 'cs2.exe', 'profile': 'FPS', 'device': None})
            cfg.default_profiles['00c3'] = 'Bureau'
            cfg.save(path)
            loaded = AppWatchConfig.load(path)
            self.assertTrue(loaded.enabled)
            self.assertEqual(loaded.rules[0]['profile'], 'FPS')
            self.assertEqual(loaded.default_profiles['00c3'], 'Bureau')

    def test_missing_and_broken_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = AppWatchConfig.load(os.path.join(tmp, 'nope.json'))
            self.assertFalse(missing.enabled)
            bad = os.path.join(tmp, 'bad.json')
            with open(bad, 'w') as handle:
                handle.write('{nope')
            self.assertFalse(AppWatchConfig.load(bad).enabled)

    def test_rule_for(self):
        cfg = AppWatchConfig({'rules': [
            {'exe': 'cs2.exe', 'profile': 'FPS', 'device': None},
            {'exe': 'game.exe', 'profile': 'RPG', 'device': '00c3'},
        ]})
        rule = cfg.rule_for('CS2.EXE', 'UNKNOWN_153200C3_0000', 'Razer DeathAdder V3 Pro')
        self.assertEqual(rule['profile'], 'FPS')
        rule = cfg.rule_for('game.exe', 'UNKNOWN_153200C3_0000', 'Razer DeathAdder V3 Pro')
        self.assertEqual(rule['profile'], 'RPG')
        self.assertIsNone(cfg.rule_for('game.exe', 'OTHER_SERIAL', 'Other Mouse'))
        self.assertIsNone(cfg.rule_for('unknown.exe', 'X', 'Y'))
        self.assertIsNone(cfg.rule_for(None, 'X', 'Y'))

    def test_default_for_matches_serial_or_name(self):
        cfg = AppWatchConfig({'default_profiles': {'00c3': 'Bureau', 'deathadder': 'Home'}})
        self.assertEqual(cfg.default_for('UNKNOWN_153200C3_0000', 'Razer DeathAdder V3 Pro'), 'Bureau')
        self.assertEqual(cfg.default_for('OTHER', 'Razer DeathAdder V3 Pro'), 'Home')
        self.assertIsNone(cfg.default_for('OTHER', 'Other'))


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def advance(self, dt):
        self.t += dt


class FakeService:
    def __init__(self, serials=(('UNKNOWN_153200C3_0000', 'Razer DeathAdder V3 Pro'),), fail=False):
        self.manager = SimpleNamespace(
            devices=[SimpleNamespace(serial=s, name=n) for s, n in serials])
        self.applied = []
        self.fail = fail

    def rpc_profile_load(self, serial, name):
        if self.fail:
            raise RuntimeError('device gone')
        self.applied.append((serial, name))
        return {'name': name}


class SequenceForeground:
    def __init__(self, exes):
        self.exes = list(exes)
        self.i = 0

    def __call__(self):
        value = self.exes[min(self.i, len(self.exes) - 1)]
        self.i += 1
        return value


def make_watcher(tmp, rules, enabled=True, fail=False, foreground=None):
    path = os.path.join(tmp, 'appwatch.json')
    cfg = AppWatchConfig({'enabled': enabled, 'debounce_s': 1.5, 'rules': rules,
                          'default_profiles': {'00c3': 'Bureau'}})
    cfg.save(path)
    clock = FakeClock()
    service = FakeService(fail=fail)
    watcher = AppWatcher(service, path=path,
                         foreground=foreground or SequenceForeground(['explorer.exe']),
                         now=clock.now, sleep=lambda _s: None)
    return watcher, service, clock, path


class WatcherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_disabled_does_nothing(self):
        watcher, service, clock, _ = make_watcher(
            self.tmp.name, [{'exe': 'cs2.exe', 'profile': 'FPS'}], enabled=False,
            foreground=SequenceForeground(['cs2.exe'] * 5))
        for _ in range(5):
            watcher.tick()
            clock.advance(2.0)
        self.assertEqual(service.applied, [])

    def test_applies_after_debounce(self):
        watcher, service, clock, _ = make_watcher(
            self.tmp.name, [{'exe': 'cs2.exe', 'profile': 'FPS'}],
            foreground=SequenceForeground(['cs2.exe'] * 5))
        watcher.tick()
        clock.advance(1.0)
        watcher.tick()
        self.assertEqual(service.applied, [])
        clock.advance(0.6)
        watcher.tick()
        self.assertEqual(service.applied, [('UNKNOWN_153200C3_0000', 'FPS')])

    def test_debounce_resets_on_change(self):
        watcher, service, clock, _ = make_watcher(
            self.tmp.name,
            [{'exe': 'a.exe', 'profile': 'PA'}, {'exe': 'b.exe', 'profile': 'PB'}],
            foreground=SequenceForeground(['a.exe', 'b.exe', 'a.exe', 'a.exe']))
        watcher.tick()
        clock.advance(1.0)
        watcher.tick()
        clock.advance(1.0)
        watcher.tick()
        self.assertEqual(service.applied, [])
        clock.advance(1.6)
        watcher.tick()
        self.assertEqual(service.applied, [('UNKNOWN_153200C3_0000', 'PA')])

    def test_same_profile_not_reapplied(self):
        watcher, service, clock, _ = make_watcher(
            self.tmp.name, [{'exe': 'cs2.exe', 'profile': 'FPS'}],
            foreground=SequenceForeground(['cs2.exe'] * 6))
        for _ in range(6):
            watcher.tick()
            clock.advance(2.0)
        self.assertEqual(service.applied, [('UNKNOWN_153200C3_0000', 'FPS')])

    def test_default_when_leaving_ruled_app(self):
        watcher, service, clock, _ = make_watcher(
            self.tmp.name, [{'exe': 'cs2.exe', 'profile': 'FPS'}],
            foreground=SequenceForeground(['cs2.exe'] * 3 + ['explorer.exe'] * 3))
        for _ in range(3):
            watcher.tick()
            clock.advance(2.0)
        self.assertEqual(service.applied, [('UNKNOWN_153200C3_0000', 'FPS')])
        for _ in range(3):
            watcher.tick()
            clock.advance(2.0)
        self.assertEqual(service.applied[-1], ('UNKNOWN_153200C3_0000', 'Bureau'))

    def test_failed_apply_retried(self):
        watcher, service, clock, _ = make_watcher(
            self.tmp.name, [{'exe': 'cs2.exe', 'profile': 'FPS'}], fail=True,
            foreground=SequenceForeground(['cs2.exe'] * 4))
        for _ in range(2):
            watcher.tick()
            clock.advance(2.0)
        self.assertEqual(service.applied, [])
        service.fail = False
        for _ in range(2):
            watcher.tick()
            clock.advance(2.0)
        self.assertEqual(service.applied, [('UNKNOWN_153200C3_0000', 'FPS')])

    def test_rule_scoped_to_other_device_not_applied(self):
        watcher, service, clock, _ = make_watcher(
            self.tmp.name, [{'exe': 'cs2.exe', 'profile': 'FPS', 'device': '0x9999'}],
            foreground=SequenceForeground(['cs2.exe'] * 4))
        for _ in range(4):
            watcher.tick()
            clock.advance(2.0)
        self.assertEqual(service.applied, [])

    def test_config_reload_on_change(self):
        watcher, service, clock, path = make_watcher(
            self.tmp.name, [], enabled=True,
            foreground=SequenceForeground(['cs2.exe'] * 4))
        for _ in range(2):
            watcher.tick()
            clock.advance(2.0)
        self.assertEqual(service.applied, [])
        cfg = AppWatchConfig.load(path)
        cfg.rules.append({'exe': 'cs2.exe', 'profile': 'FPS'})
        cfg.save(path)
        os.utime(path, (clock.t + 10, clock.t + 10))
        watcher.tick()
        clock.advance(2.0)
        watcher.tick()
        self.assertEqual(service.applied, [('UNKNOWN_153200C3_0000', 'FPS')])


if __name__ == '__main__':
    unittest.main()
