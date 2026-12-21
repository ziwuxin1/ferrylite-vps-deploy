"""Offline tests for the local VPS entry point. No systemd or Komari access."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/deploy-here.sh'
SOURCE = SCRIPT.read_text(encoding='utf-8')
HERE = {}
exec(SOURCE.split("<<'PY_HERE'\n", 1)[1].split('\nPY_HERE\n', 1)[0], HERE)
SECRET = b'fake-interactive-test-key'


class HereTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_systemd_credential(self):
        path = self.root / 'key'
        path.write_bytes(SECRET)
        metadata = SimpleNamespace(st_mode=stat.S_IFREG | 0o400, st_uid=0, st_nlink=1)
        with patch.object(os, 'O_NOFOLLOW', getattr(os, 'O_NOFOLLOW', 0), create=True), \
             patch.object(os, 'O_NONBLOCK', getattr(os, 'O_NONBLOCK', 0), create=True), \
             patch.object(os, 'fstat', return_value=metadata):
            for mode in (0o400, 0o600):
                metadata.st_mode = stat.S_IFREG | mode
                self.assertEqual(HERE['read_secret'](path).read().encode(), SECRET)
            for mode, uid, links in [(stat.S_IFREG | 0o640, 0, 1), (stat.S_IFREG | 0o600, 1, 1),
                                     (stat.S_IFREG | 0o600, 0, 2), (stat.S_IFIFO | 0o400, 0, 1)]:
                metadata.st_mode, metadata.st_uid, metadata.st_nlink = mode, uid, links
                with self.assertRaises(ValueError):
                    HERE['read_secret'](path)
            metadata.st_mode = stat.S_IFREG | 0o600
            path.write_bytes(SECRET + b'\nsecond-key')
            with self.assertRaises(ValueError):
                HERE['read_secret'](path)

    def test_registration_bound_to_machine_and_installation(self):
        fake = SimpleNamespace(DIRECTORY=self.root, _private_directory=contextlib.nullcontext,
                               _save=lambda p, data: p.write_text(json.dumps(data)))
        bind = HERE['bind']
        machine, installation = b'a' * 32, b'b' * 48
        bind(fake, machine, installation)
        (self.root / 'registration.json').write_text('{}')
        bind(fake, machine, installation)
        for pair in [(b'f' * 32, installation), (machine, b'f' * 48), (machine, b'')]:
            with self.assertRaises(ValueError):
                bind(fake, *pair)
        (self.root / 'identity.json').unlink()
        with self.assertRaises(ValueError):
            bind(fake, machine, installation)

    @unittest.skipUnless(os.name == 'posix' and shutil.which('bash'), 'Bash required')
    def test_offline_shell(self):
        subprocess.run(['bash', '-n', str(SCRIPT)], check=True)
        # Replace host checks, paths and external installers in a disposable checkout.
        root = self.root
        scripts = root / 'scripts'
        scripts.mkdir()
        (root / 'install.sh').write_text('mkdir -p etc/student-proxy; touch etc/student-proxy/config.json; echo "$@" >>calls\n')
        (scripts / 'install-monitor-agent.sh').write_text('grep -qx "agent-only" && echo agent >>calls\n')
        script = SOURCE.replace('[[ $EUID == 0 ]]', 'true').replace('$(uname -m)', 'x86_64')
        script = script.replace('sha256sum -c --strict --quiet SHA256SUMS', 'true')
        for prefix in ('/run/', '/var/lib/', '/etc/', '/proc/', '/root/', '/usr/local/', '/opt/'):
            script = script.replace(prefix, str(root) + prefix)
        script = script.replace('units=$(systemctl', 'systemctl() { echo "${FIXTURE:-}"; }\nunits=$(systemctl', 1)
        # Route all test key material to a stub sink; do not import the real monitor.
        script = script.replace('[[ -t 0 || -e $credential ]]', 'true')
        script = script.replace("if [[ ! -e $credential && ! -L $credential ]]; then",
                                "if true; then").replace("[[ -t 0 ]] || fail", "true || fail")
        script = script.replace("if __name__ == '__main__':", """
assert sys.argv[1:] == ['sync', '--prefix', 'HK-VPS', '0']
assert os.read(3, 4096).splitlines() == [b'monitor.example.invalid', b'fake-interactive-test-key']
assert all('fake-interactive-test-key' not in v for v in os.environ.values())
Path('var/lib/ferrylite-registration').mkdir(exist_ok=True)
Path('var/lib/ferrylite-registration/agent.json').write_text('agent-only')
install_agent(b'agent-only')
if False:""")
        runner = scripts / 'deploy-here.sh'
        runner.write_text(script, encoding='utf-8')
        for name in ('etc', 'run', 'usr/local/sbin', 'var/lib'):
            (root / name).mkdir(parents=True)
        quota = root / 'usr/local/sbin/ferry-quota'
        quota.touch()
        quota.chmod(0o700)
        def run(*args, unit='', host=b'monitor.example.invalid', os_id='debian', version='13'):
            (root / 'etc/os-release').write_text(f'ID={os_id}\nVERSION_ID="{version}"\n')
            done = subprocess.run(['bash', '-x', str(runner), *args], cwd=root, timeout=10,
                                  env={'FIXTURE': unit}, input=host + b'\n' + SECRET + b'\n', capture_output=True)
            self.assertNotIn(SECRET, done.stdout + done.stderr)
            return done.returncode

        args = ('auto', 'HK-VPS', '2TB', '15', 'sum')
        self.assertEqual(run('--sync-optional', 'HK-VPS', host=b''), 0)
        self.assertNotEqual(run(*args, unit='komari-agent.service enabled'), 0)
        self.assertNotEqual(run('auto', 'HK-VPS', '0', '15'), 0)
        for release in ('24.04', '26.04'):
            self.assertNotEqual(run(*args, os_id='ubuntu', version=release), 0)
        self.assertFalse((root / 'calls').exists())
        self.assertEqual(run(*args), 0)
        self.assertNotEqual(run(*args), 0)
        self.assertEqual(run('--sync-only', 'HK-VPS'), 0)
        self.assertEqual((root / 'calls').read_text().splitlines(), ['--local-only auto HK-VPS 2TB 15 sum', 'agent', 'agent'])
        for release in ('24.04', '26.04'):
            self.assertEqual(run('--sync-only', 'HK-VPS', os_id='ubuntu', version=release), 0)
        self.assertNotEqual(run('--sync-only', 'HK-VPS', os_id='ubuntu', version='22.04'), 0)
        self.assertEqual((root / 'calls').read_text().splitlines(),
                         ['--local-only auto HK-VPS 2TB 15 sum'] + ['agent'] * 4)


if __name__ == '__main__':
    unittest.main()
