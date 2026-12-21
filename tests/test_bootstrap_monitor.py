"""Exercise the one-line installer using only disposable files and shell stubs."""
from contextlib import ExitStack
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


LAUNCHER = Path(__file__).resolve().parents[1] / 'install.sh'
OPTIONS = ('192.0.2.1', 'HK VPS', '1.5TB', '15', 'up')
INSTALL = 'setup-vps-3in1.sh'
HELPERS = ('deploy-here.sh', 'monitor.py', 'install-monitor-agent.sh')
SETUP = r'''set -eu
echo "installed $*" >> "$ROOT/log"
mkdir -p "$ROOT/etc/student-proxy"
touch "$ROOT/etc/student-proxy/config.json"
if [[ ${3:-2TB} != 0 ]]; then
  mkdir -p "$ROOT/usr/local/sbin" "$ROOT/var/lib/ferrylite-quota"
  touch "$ROOT/usr/local/sbin/ferry-quota"
  chmod 700 "$ROOT/usr/local/sbin/ferry-quota"
  echo '{}' > "$ROOT/var/lib/ferrylite-quota/state.json"
  echo fixture > "$ROOT/var/lib/ferrylite-quota/installation-id"
fi
'''
SYNC = r'''set -eu
echo "sync $1 [$2]" >> "$ROOT/log"
test "$#" = 2
sha256sum -c --strict --quiet SHA256SUMS
'''
STUBS = r'''
local_addresses() { echo 192.0.2.1; }
public_ipv4() { echo 192.0.2.1; }
apt-get() { exit 87; }
systemctl() { exit 88; }
curl() {
  while [[ $# -gt 0 && $1 != -o ]]; do shift; done
  [[ $# == 3 && $3 =~ /[0-9a-f]{40}/scripts/([-a-z0-9.]+)$ ]] || exit 89
  local name=${BASH_REMATCH[1]}
  echo "$name" >> "$ROOT/downloads"
  cp "$ROOT/files/$name" "$2"
}
'''


@unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('bash'), 'Linux and Bash required')
class BootstrapMonitorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.files = self.root / 'files'
        self.creds = self.root / 'run/credentials/ferrylite'
        self.runner = self.root / 'install.sh'
        for folder in (self.files, self.creds, self.root / 'tmp', self.root / 'etc/ssl/certs'):
            folder.mkdir(parents=True)
        (self.root / 'etc/ssl/certs/ca-certificates.crt').write_text('fixture')
        (self.root / 'etc/os-release').write_text('ID=ubuntu\nVERSION_ID=24.04\n')
        for name in ('downloads', 'log'):
            (self.root / name).touch()
        source = LAUNCHER.read_text(encoding='utf-8')
        source = source.replace('(( EUID == 0 ))', 'true').replace('$(uname -m)', 'x86_64')
        source = re.sub(r'/(?:tmp|run|etc|var/lib|usr/local|opt|root)/',
                        lambda match: str(self.root) + match[0], source)
        for field, name, content in (
            ('checksum', INSTALL, SETUP),
            ('deploy_here_sha', HELPERS[0], SYNC),
            ('monitor_sha', HELPERS[1], '# Python fixture\n'),
            ('agent_sha', HELPERS[2], '# Agent fixture\n'),
        ):
            blob = content.encode()
            (self.files / name).write_bytes(blob)
            source, count = re.subn(rf'local {field}=[a-f0-9]{{64}}',
                                    f'local {field}={sha256(blob).hexdigest()}', source)
            self.assertEqual(count, 1, field)
        self.assertIn('main "$@"', source)
        self.runner.write_text(source.replace('main "$@"', STUBS + '\nmain "$@"'), encoding='utf-8')

    def provision(self):
        (self.creds / 'komari-host').write_text('monitor.example.invalid')
        (self.creds / 'komari-api-key').write_text('fake-bootstrap-test-key')

    def lines(self, name):
        return (self.root / name).read_text().splitlines()

    def launch(self, *args, terminal=False, success=True):
        with ExitStack() as stack:
            stdin = subprocess.DEVNULL
            if terminal:
                master, stdin = os.openpty()
                stack.callback(os.close, master)
                stack.callback(os.close, stdin)
            result = subprocess.run(['bash', str(self.runner), *args], cwd=self.root,
                                    env={'ROOT': str(self.root), 'PATH': '/usr/bin:/bin'},
                                    stdin=stdin, capture_output=True, timeout=10)
        self.assertNotIn(b'fake-bootstrap-test-key', result.stdout + result.stderr)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        self.assertEqual(list((self.root / 'tmp').iterdir()), [])

    def test_interactive_setup_offers_optional_sync_after_install(self):
        self.launch(terminal=True)
        self.assertCountEqual(self.lines('downloads'), [INSTALL, *HELPERS])
        self.assertEqual(self.lines('log'), ['installed 192.0.2.1 VPS',
                                             'sync --sync-optional [VPS]'])

    def test_preprovisioned_credentials_trigger_noninteractive_sync(self):
        self.provision()
        self.launch(*OPTIONS)
        self.assertEqual(self.lines('log'), ['installed ' + ' '.join(OPTIONS),
                                             'sync --sync-only [HK VPS]'])

    def test_unattended_without_credentials_and_explicit_retry(self):
        self.launch(*OPTIONS)
        self.assertEqual(self.lines('downloads'), [INSTALL])
        self.launch('--sync-only', 'HK VPS', success=False)
        self.assertEqual(self.lines('downloads'), [INSTALL])
        self.provision()
        self.launch('--sync-only', 'HK VPS')
        self.assertCountEqual(self.lines('downloads'), [INSTALL, *HELPERS])
        self.assertEqual(self.lines('log'), ['installed ' + ' '.join(OPTIONS),
                                             'sync --sync-only [HK VPS]'])

    def test_local_only_never_registers_on_behalf_of_controller(self):
        self.provision()
        self.launch('--local-only', *OPTIONS)
        self.assertEqual(self.lines('downloads'), [INSTALL])
        self.assertEqual(self.lines('log'), ['installed ' + ' '.join(OPTIONS)])

    def test_zero_limit_never_downloads_helpers(self):
        self.provision()
        self.launch(*OPTIONS[:2], '0', terminal=True)
        self.assertEqual(self.lines('downloads'), [INSTALL])

    def test_existing_agent_is_not_adopted(self):
        self.provision()
        (self.root / 'etc/ferrylite-monitor').mkdir()
        self.launch(*OPTIONS)
        self.launch('--sync-only', 'HK VPS', success=False)
        self.assertEqual(self.lines('downloads'), [INSTALL])

    def test_partial_credentials_abort_before_monitor_download(self):
        (self.creds / 'komari-host').write_text('monitor.example.invalid')
        self.launch(*OPTIONS, success=False)
        self.assertEqual(self.lines('downloads'), [INSTALL])

    def test_modified_helper_is_rejected_before_execution(self):
        self.provision()
        (self.files / HELPERS[0]).write_text('echo tampered >> "$ROOT/log"\n')
        self.launch(*OPTIONS, success=False)
        self.assertIn(HELPERS[0], self.lines('downloads'))
        self.assertEqual(self.lines('log'), ['installed ' + ' '.join(OPTIONS)])


if __name__ == '__main__':
    unittest.main()
