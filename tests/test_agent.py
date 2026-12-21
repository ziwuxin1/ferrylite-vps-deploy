"""Validate agent input, systemd activation and process checks without an agent download."""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/install-monitor-agent.sh'
SOURCE = SCRIPT.read_text(encoding='utf-8')
VALIDATE = SOURCE.split("<<'PY_AGENT'\n", 1)[1].split('\nPY_AGENT\n', 1)[0]
SERVICE = SOURCE.split("<<'PY_SERVICE'\n", 1)[1].split('\nPY_SERVICE\n', 1)[0]
CONFIG = dict(endpoint='https://monitor.example.invalid', token='sampleCredential012345',
              disable_auto_update=True, disable_web_ssh=True, month_rotate=1, include_nics='ens3')


class AgentTest(unittest.TestCase):
    def validate(self, raw, **extra):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / 'state.json'
            zone = Path(tmp) / 'timezone'
            state.write_text(json.dumps(dict(day=1, nic='ens3', **extra)), encoding='utf-8')
            result = subprocess.run([sys.executable, '-IBS', '-c', 'import os; os.dup2(0, 3)\n' + VALIDATE,
                                     str(state), str(zone)], input=raw, text=True, capture_output=True)
            result.zone = zone.read_text() if zone.exists() else None
            return result

    def test_repeatable(self):
        first = self.validate(json.dumps(CONFIG))
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(json.loads(first.stdout), CONFIG)
        self.assertEqual(first.zone, 'local')
        self.assertEqual(self.validate(json.dumps(CONFIG, sort_keys=True)).stdout, first.stdout)

    def test_zone_only_from_quota(self):
        for zone in ('local', 'UTC'):
            result = self.validate(json.dumps(CONFIG), timezone=zone)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.zone, zone)
            self.assertEqual(json.loads(result.stdout), CONFIG)
        result = self.validate(json.dumps(CONFIG), timezone='UTC\nUser=root')
        self.assertNotEqual(result.returncode, 0)
        self.assertIsNone(result.zone)

    def test_invalid_without_credential_leak(self):
        for change in (dict(month_rotate=True), dict(month_rotate=2), dict(include_nics='eth0'),
                       dict(token=' '), dict(disable_auto_update=False), dict(disable_web_ssh=1),
                       dict(endpoint='http://monitor.example.invalid'), dict(ignore_unsafe_cert=True),
                       dict(endpoint='https://name@other.invalid'), dict(endpoint='https://site.invalid/evil'),
                       dict(endpoint='https://site.invalid:66666'), dict(timezone='UTC')):
            with self.subTest(change=change):
                result = self.validate(json.dumps({**CONFIG, **change}))
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, '')
                self.assertNotIn(CONFIG['token'], result.stderr)


class ServiceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.unit = self.root / 'ferrylite-monitor.service'
        self.folder = Path(str(self.unit) + '.d')
        self.override = self.folder / '50-ferrylite-monitor.conf'
        self.proc = self.root / 'proc' / '123'
        self.proc.mkdir(parents=True)
        self.binary = str(self.proc / 'exe')
        Path(self.binary).touch()
        self.config = '/etc/ferrylite-monitor/agent.json'
        self.status = dict(Uid='920 920 920 920', Gid='921 921 921 921', Groups='921', NoNewPrivs='1',
                           CapEff='2000', CapPrm='2000', CapBnd='2000', CapAmb='2000', CapInh='2000')
        self.set_status()
        (self.proc / 'environ').write_bytes(b'LANG=C\0TZ=UTC\0')
        self.properties = dict(
            User=self.unit.stem, Group=self.unit.stem, FragmentPath=str(self.unit),
            ExecStart=f'{{ path={self.binary} ; argv[]={self.binary} --config {self.config} ; ignore_errors=no }}',
            DropInPaths=f'{self.override} /run/systemd/system/extra.conf',
            CapabilityBoundingSet='cap_net_raw', AmbientCapabilities='cap_net_raw', NoNewPrivileges='yes')
        self.calls = []
        self.active = False
        self.service = {'__name__': 'service_test'}
        exec(SERVICE, self.service)
        self.service.update(ctl=self.systemctl, time=Mock(),
                            Path=lambda p: self.proc.parent if p == '/proc' else Path(p))
        if os.name != 'posix' or os.getuid() != 0:
            self.service['check_path'] = Mock()

    def set_status(self, **changes):
        fields = self.status | changes
        (self.proc / 'status').write_text(''.join(f'{k}:\t{v}\n' for k, v in fields.items()))

    def systemctl(self, command, *args):
        self.calls.append(command)
        if command == 'show':
            if args[0] == '--property=ActiveState':
                return 'active' if self.active else 'inactive'
            if args[0] == '--property=MainPID':
                return '123' if self.active else '0'
            return '\n'.join(f'{k}={v}' for k, v in self.properties.items())
        if command in ('start', 'restart', 'stop'):
            self.active = command != 'stop'

    def activate(self, zone='local'):
        self.service['activate'](self.unit, self.binary, self.config, '920', '921', zone)

    def test_install_upgrade_and_repeat(self):
        self.folder.mkdir(mode=0o755)
        admin = self.folder / 'extra.conf'
        admin.write_bytes(b'[Service]\nPrivateNetwork=yes\n')
        self.activate()
        self.assertEqual(self.override.read_bytes(),
                         b'[Service]\nCapabilityBoundingSet=CAP_NET_RAW\nAmbientCapabilities=CAP_NET_RAW\n')
        self.activate()
        self.assertEqual(self.calls.count('restart'), 1)
        self.activate('UTC')
        self.assertTrue(self.override.read_bytes().endswith(b'Environment=TZ=UTC\n'))
        self.assertEqual(self.calls.count('restart'), 2)
        self.assertEqual(admin.read_bytes(), b'[Service]\nPrivateNetwork=yes\n')

    def test_existing_unrecognized_override_untouched(self):
        self.folder.mkdir(mode=0o755)
        self.override.write_text('custom')
        with self.assertRaises(ValueError):
            self.activate()
        self.assertEqual(self.override.read_text(), 'custom')
        self.assertFalse(self.calls)

    def test_unsafe_file_metadata(self):
        code = {'__name__': 'check_path'}
        exec(SERVICE, code)
        for metadata in (dict(st_uid=1), dict(st_nlink=2), dict(st_mode=stat.S_IFLNK | 0o777),
                         dict(st_mode=stat.S_IFREG | 0o666)):
            info = dict(st_uid=0, st_nlink=1, st_mode=stat.S_IFREG | 0o644) | metadata
            with self.subTest(metadata=metadata), self.assertRaises(ValueError):
                code['check_path'](SimpleNamespace(lstat=lambda: SimpleNamespace(**info)))

    def test_incompatible_effective_settings_rejected_before_restart(self):
        for key, value in (('User', 'root'), ('ExecStart', '/other'), ('ExecStartPre', '/other'),
                           ('CapabilityBoundingSet', 'cap_net_admin cap_net_raw'),
                           ('AmbientCapabilities', ''), ('NoNewPrivileges', 'no'), ('DropInPaths', '')):
            old, self.properties[key] = self.properties.get(key, ''), value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.activate()
            self.properties[key] = old
            self.assertFalse(self.override.exists())
            self.assertNotIn('restart', self.calls)

    def test_runtime_identity_and_capabilities(self):
        self.active = True
        for key, value in (('Uid', '0 0 0 0'), ('Gid', '0 0 0 0'), ('Groups', '921 0'), ('CapEff', '0000'),
                           ('CapBnd', '3000'), ('CapAmb', '0000'), ('NoNewPrivs', '0')):
            self.set_status(**{key: value})
            with self.subTest(key=key):
                self.assertFalse(self.service['running'](self.unit.name, self.binary, '920', '921', 'local'))

    def test_failure_restores_active_legacy_agent_and_allows_retry(self):
        self.active = True
        self.set_status(CapEff='0')
        with self.assertRaises(ValueError):
            self.activate()
        self.assertFalse(self.override.exists())
        self.assertEqual(self.calls[-3:], ['stop', 'daemon-reload', 'start'])
        self.assertNotIn('enable', self.calls)
        self.set_status()
        self.activate()
        self.assertTrue(self.active)

    def test_missing_utc_reverts_previous_override(self):
        self.activate()
        previous = self.override.read_bytes()
        (self.proc / 'environ').write_bytes(b'LANG=C\0')
        with self.assertRaises(ValueError):
            self.activate('UTC')
        self.assertEqual(self.override.read_bytes(), previous)
        self.assertTrue(self.active)

    def test_start_error_does_not_enable_failed_install(self):
        def fail_on_restart(command, *args):
            if command == 'restart':
                raise subprocess.CalledProcessError(1, 'restart')
            return self.systemctl(command, *args)

        self.service['ctl'] = fail_on_restart
        with self.assertRaises(subprocess.CalledProcessError):
            self.activate()
        self.assertFalse(self.override.exists())
        self.assertFalse(self.active)
        self.assertNotIn('enable', self.calls)


if __name__ == '__main__':
    unittest.main()
