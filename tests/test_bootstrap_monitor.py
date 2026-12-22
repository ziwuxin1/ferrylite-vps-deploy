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
NET = 'ferry-net.sh'
HELPERS = ('deploy-here.sh', 'monitor.py', 'install-monitor-agent.sh', 'horizon.py', 'horizon-meter.html')
SETUP = r'''set -eu
if [[ $1 == --buffers-only && $# == 1 ]]; then
  echo buffers >> "$ROOT/log"
  exit 0
fi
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
sysctl() { exit 88; }
modprobe() { exit 88; }
tc() { exit 88; }
flock() { exit 88; }
cmp() { exit 88; }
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
        self.osfile = self.root / 'etc/os-release'
        self.binary = self.root / 'usr/local/sbin/ferry-net'
        for folder in (self.files, self.creds, self.root / 'tmp', self.root / 'etc/ssl/certs'):
            folder.mkdir(parents=True)
        (self.root / 'etc/ssl/certs/ca-certificates.crt').write_text('fixture')
        self.osfile.write_text('ID=debian\nVERSION_ID="13"\n')
        for name in ('downloads', 'log'):
            (self.root / name).touch()
        source = LAUNCHER.read_text(encoding='utf-8')
        source = source.replace('(( EUID == 0 ))', 'true').replace('$(uname -m)', 'x86_64')
        source = re.sub(r'/(?:tmp|run|etc|var/lib|usr/local|opt|root)/',
                        lambda match: str(self.root) + match[0], source)
        for field, name, content in (
            ('checksum', INSTALL, SETUP),
            ('net_sha', NET, '#!/bin/bash\necho unexpected >> "$ROOT/log"\n'),
            ('deploy_here_sha', HELPERS[0], SYNC),
            ('monitor_sha', HELPERS[1], '# Python fixture\n'),
            ('agent_sha', HELPERS[2], '# Agent fixture\n'),
            ('horizon_sha', HELPERS[3], '# Dashboard fixture\n'),
            ('meter_sha', HELPERS[4], '<!-- Card fixture -->\n'),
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
        self.assertEqual(self.lines('downloads'), [INSTALL, NET, *HELPERS])
        self.assertEqual(self.lines('log'), ['installed 192.0.2.1 VPS',
                                             'sync --sync-optional [VPS]'])

    def test_debian_installs_verified_binary_without_executing_it(self):
        self.launch('--local-only', *OPTIONS)
        self.assertEqual(self.lines('downloads'), [INSTALL, NET])
        self.assertEqual(self.binary.read_bytes(), (self.files / NET).read_bytes())
        self.assertTrue(os.access(self.binary, os.X_OK))
        self.launch('--net-only')
        self.assertEqual(self.lines('downloads'), [INSTALL, NET])
        self.assertEqual(self.lines('log'), ['installed ' + ' '.join(OPTIONS)])

    def test_net_only_installs_just_the_verified_tool_on_debian(self):
        self.provision()
        self.launch('--net-only')
        self.assertEqual(self.lines('downloads'), [NET])
        self.assertEqual(self.binary.read_bytes(), (self.files / NET).read_bytes())
        self.assertTrue(os.access(self.binary, os.X_OK))
        self.assertEqual(self.lines('log'), [])

    def test_debian_net_only_fails_closed_without_running_proxy(self):
        binary = self.binary
        (self.files / NET).write_text('echo tampered >> "$ROOT/log"\n')
        self.launch('--net-only', success=False)
        self.assertFalse(binary.exists())
        self.assertEqual(list(binary.parent.iterdir()), [])
        binary.write_text('existing')
        self.launch('--net-only', success=False)
        self.assertEqual(binary.read_text(), 'existing')
        self.assertEqual(self.lines('downloads'), [NET])
        self.assertEqual(self.lines('log'), [])

    def test_buffers_only_with_existing_node_skips_proxy_and_monitor(self):
        self.provision()
        (self.root / 'root').mkdir()
        profile = self.root / 'root/student-proxy.yaml'
        profile.write_text('unchanged')
        self.launch('--buffers-only')
        self.assertEqual(self.lines('downloads'), [INSTALL])
        self.assertEqual(self.lines('log'), ['buffers'])
        self.assertEqual(profile.read_text(), 'unchanged')
        self.assertFalse(self.binary.exists())

    def test_buffers_only_checks_download_and_arguments(self):
        (self.files / INSTALL).write_text('echo tampered >> "$ROOT/log"\n')
        self.launch('--buffers-only', *OPTIONS, success=False)
        self.launch('--buffers-only', success=False)
        self.assertEqual(self.lines('downloads'), [INSTALL])
        self.assertEqual(self.lines('log'), [])

    def test_bad_helper_does_not_break_debian_registration_or_sync(self):
        self.provision()
        (self.files / NET).write_text('bad digest')
        self.launch(*OPTIONS)
        self.assertFalse(self.binary.exists())
        self.assertEqual(self.lines('downloads').count(NET), 1)
        self.assertEqual(self.lines('log')[-1], 'sync --sync-only [HK VPS]')
        self.launch('--sync-only', 'HK VPS')
        self.assertEqual(self.lines('downloads').count(NET), 1)

    def test_fresh_and_network_only_reject_unsupported_releases_before_download(self):
        self.launch('--net-only', *OPTIONS, success=False)
        for distro, version in (('ubuntu', '24.04'), ('ubuntu', '26.04'), ('debian', '12'), ('debian', '14')):
            with self.subTest(distro=distro, version=version):
                self.osfile.write_text(f'ID={distro}\nVERSION_ID="{version}"\n')
                self.launch(*OPTIONS, success=False)
                self.launch('--local-only', *OPTIONS, success=False)
                self.launch('--net-only', success=False)
                self.launch('--buffers-only', success=False)
        self.assertEqual(self.lines('downloads'), [])
        self.assertEqual(self.lines('log'), [])

    def test_ubuntu_can_only_sync_an_existing_quota(self):
        self.provision()
        quota = self.root / 'usr/local/sbin/ferry-quota'
        quota.parent.mkdir(parents=True)
        quota.touch(mode=0o700)
        state = self.root / 'var/lib/ferrylite-quota'
        state.mkdir(parents=True)
        (state / 'state.json').write_text('{}')
        (state / 'installation-id').write_text('fixture')
        for version in ('24.04', '26.04'):
            with self.subTest(version=version):
                self.osfile.write_text(f'ID=ubuntu\nVERSION_ID="{version}"\n')
                self.launch('--sync-only', 'HK VPS')
        self.osfile.write_text('ID=ubuntu\nVERSION_ID="22.04"\n')
        self.launch('--sync-only', 'HK VPS', success=False)
        self.assertEqual(self.lines('downloads'), list(HELPERS) * 2)
        self.assertEqual(self.lines('log'), ['sync --sync-only [HK VPS]'] * 2)
        self.assertFalse(self.binary.exists())

    def test_preprovisioned_credentials_trigger_noninteractive_sync(self):
        self.provision()
        self.launch(*OPTIONS)
        self.assertEqual(self.lines('downloads'), [INSTALL, NET, *HELPERS])
        self.assertEqual(self.lines('log'), ['installed ' + ' '.join(OPTIONS),
                                             'sync --sync-only [HK VPS]'])

    def test_unattended_without_credentials_and_explicit_retry(self):
        self.launch(*OPTIONS)
        self.assertEqual(self.lines('downloads'), [INSTALL, NET])
        self.launch('--sync-only', 'HK VPS', success=False)
        self.assertEqual(self.lines('downloads'), [INSTALL, NET])
        self.provision()
        self.launch('--sync-only', 'HK VPS')
        self.assertEqual(self.lines('downloads'), [INSTALL, NET, *HELPERS])
        self.assertEqual(self.lines('log'), ['installed ' + ' '.join(OPTIONS),
                                             'sync --sync-only [HK VPS]'])

    def test_local_only_never_registers_on_behalf_of_controller(self):
        self.provision()
        self.launch('--local-only', *OPTIONS)
        self.assertEqual(self.lines('downloads'), [INSTALL, NET])
        self.assertEqual(self.lines('log'), ['installed ' + ' '.join(OPTIONS)])

    def test_zero_limit_skips_monitor_helpers_only(self):
        self.provision()
        self.launch(*OPTIONS[:2], '0', terminal=True)
        self.assertEqual(self.lines('downloads'), [INSTALL, NET])

    def test_existing_agent_is_not_adopted(self):
        self.provision()
        (self.root / 'etc/ferrylite-monitor').mkdir()
        self.launch(*OPTIONS)
        self.launch('--sync-only', 'HK VPS', success=False)
        self.assertEqual(self.lines('downloads'), [INSTALL, NET])

    def test_partial_credentials_abort_before_monitor_download(self):
        (self.creds / 'komari-host').write_text('monitor.example.invalid')
        self.launch(*OPTIONS, success=False)
        self.assertEqual(self.lines('downloads'), [INSTALL, NET])

    def test_modified_helper_is_rejected_before_execution(self):
        self.provision()
        (self.files / HELPERS[0]).write_text('echo tampered >> "$ROOT/log"\n')
        self.launch(*OPTIONS, success=False)
        self.assertIn(HELPERS[0], self.lines('downloads'))
        self.assertEqual(self.lines('log'), ['installed ' + ' '.join(OPTIONS)])


if __name__ == '__main__':
    unittest.main()
