"""Offline tests for the Windows-to-VPS registration handshake."""
import contextlib
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import windows_deploy as deploy


IP = '1.1.1.1'
KEY = 'example-only-local-key'
TOKEN = 'Z' * 22
NODE = 'c36053b8-bca9-43bf-a2ff-374f9a7436c0'
IDENTITY = 'a' * 48
EXPECTED = dict(limit=1500000000000, day=23, mode='up')
STATE = dict(EXPECTED, nic='ens3')


def line(**changes):
    data = dict(identity=IDENTITY, installed=False, values=STATE)
    data.update(changes)
    return b'FERRY-STATE ' + json.dumps(data).encode() + b'\n'


class WindowsDeployTest(unittest.TestCase):
    def setUp(self):
        host = patch.object(deploy.monitor, 'HOST', 'monitor.example.invalid')
        host.start()
        self.addCleanup(host.stop)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        rpc = patch.object(deploy.monitor, '_rpc')
        self.rpc = rpc.start()
        self.addCleanup(rpc.stop)

    @unittest.skipUnless(os.name == 'nt', 'requires Windows DPAPI')
    def test_validated_key_is_reusable_and_invalid_key_cannot_overwrite_it(self):
        self.rpc.return_value = dict(logged_in=True, username='api_key')
        deploy.save_key(self.home, KEY)
        encrypted = (self.home / 'komari.dpapi').read_bytes()
        self.assertNotIn(KEY.encode(), encrypted)
        self.assertNotIn(deploy.monitor.HOST.encode(), encrypted)
        deploy.monitor.HOST = None
        with patch.object(deploy.getpass, 'getpass', side_effect=AssertionError):
            self.assertEqual(deploy.credentials(self.home), KEY)
        self.assertEqual(deploy.monitor.HOST, 'monitor.example.invalid')
        self.rpc.return_value = dict(logged_in=False)
        with self.assertRaises(deploy.monitor.MonitorError):
            deploy.save_key(self.home, 'example-only-rejected-key')
        self.assertEqual((self.home / 'komari.dpapi').read_bytes(), encrypted)

    def test_rejects_mismatching_or_foreign_installation_before_rpc(self):
        for reply in (b'missing marker', line(identity='../other'), line(installed=True),
                      line(installed=1), line(values=dict(STATE, day=8)),
                      line(values=dict(STATE, limit=10**12)), line(values=dict(STATE, mode='sum'))):
            with self.subTest(reply=reply), self.assertRaises(deploy.monitor.MonitorError):
                deploy.register(reply, self.home, IP, 22, 'HK VPS', EXPECTED, KEY)
        self.rpc.assert_not_called()

    def test_first_registration_then_sync_only(self):
        ssh = self.home / 'System32/OpenSSH/ssh.exe'
        ssh.parent.mkdir(parents=True)
        ssh.touch()
        if os.name != 'nt' and os.geteuid() != 0:
            (self.home / f'{IP}-22-{IDENTITY}').mkdir()
            unlock = patch.object(deploy.monitor, '_private_directory', contextlib.nullcontext)
            unlock.start()
            self.addCleanup(unlock.stop)
        client = dict(uuid=NODE, token=TOKEN, version='1.6.20')

        def rpc(key, method, params):
            self.assertEqual(key, KEY)
            if method == 'common:getMe':
                return dict(logged_in=True, username='api_key')
            if method == 'admin:editClient':
                client.update(params)
                return None
            self.assertIn(method, ('admin:addClient', 'admin:getClient'))
            return client.copy()

        self.rpc.side_effect = rpc
        for retry in (False, True):
            with patch.dict(os.environ, SystemRoot=str(self.home)), \
                    patch.object(subprocess, 'Popen') as spawn, \
                    contextlib.redirect_stdout(io.StringIO()) as log:
                process = spawn.return_value.__enter__.return_value
                state = dict(STATE, timezone='UTC', initial_used=18500000000)
                process.stdout.readline.side_effect = [line(installed=retry, values=state), b'{"tz":0}\n']
                process.wait.return_value = 0
                limit, day = ('', '') if retry else ('1.5TB', '23')
                with patch.object(deploy.horizon, 'sync') as card:
                    deploy.deploy(self.home, KEY, IP, 22, 'HK VPS', limit, day, 'up', retry, '18.5GB', 'UTC')
                    self.assertEqual(card.call_args.args[3], state)
                    self.assertEqual(card.call_args.args[4](), {'tz': 0})
            self.assertEqual(client['traffic_limit'], EXPECTED['limit'])
            self.assertEqual(client['traffic_limit_type'], EXPECTED['mode'])
            self.assertNotIn(KEY, repr(spawn.mock_calls) + log.getvalue())
            self.assertNotIn(TOKEN, repr(spawn.call_args) + log.getvalue())
            self.assertEqual('FERRY_USED=18.5GB FERRY_QUOTA_TZ=UTC' in spawn.call_args.args[0][-1], not retry)
            writes = [call.args[0] for call in process.stdin.write.call_args_list]
            installer = b'' if retry else deploy.asset('install.sh')
            self.assertEqual(writes[0], installer + deploy.asset('scripts/install-monitor-agent.sh'))
            self.assertEqual(json.loads(writes[1]), deploy.monitor._agent(TOKEN, 23, 'ens3'))
        methods = [call.args[1] for call in self.rpc.call_args_list]
        self.assertEqual(methods.count('admin:addClient'), 1)
        self.assertEqual(methods.count('admin:editClient'), 1)

    @unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('bash'),
                         'requires Linux and Bash')
    def test_remote_shell_frames_scripts_and_agent_json(self):
        # Run only stub installers against temporary files, without SSH or systemd.
        state = self.home / 'var/lib/ferrylite-quota'
        state.mkdir(parents=True)
        (state / 'state.json').write_text(json.dumps(STATE))
        (state / 'installation-id').write_text(IDENTITY)
        quota = self.home / 'usr/local/sbin/ferry-quota'
        quota.parent.mkdir(parents=True)
        quota.touch(mode=0o700)
        assets = {'install.sh': b'printf "%s\\n" "$@" > arguments\n',
                  'scripts/install-monitor-agent.sh': b'cat > received\n'}
        for retry in (False, True):
            with patch.object(deploy, 'asset', side_effect=assets.__getitem__):
                command, scripts = deploy.server_request(IP, 'HK VPS', '1.5TB', '23', 'up', retry)
            shell = shlex.split(command)
            self.assertEqual(shell[:-1], ['bash', '-c'])
            script = shell[-1]
            for prefix in ('/var/lib/', '/usr/local/', '/etc/', '/root/', '/opt/'):
                script = script.replace(prefix, str(self.home) + prefix)
            shell[-1] = 'systemctl() { return 0; }\n' + script
            payload = b'{"token":"agent-only"}\n'
            result = subprocess.run(shell, cwd=self.home, capture_output=True,
                                    input=scripts + payload, check=True, timeout=10)
            self.assertEqual(json.loads(result.stdout.removeprefix(b'FERRY-STATE ')),
                             dict(identity=IDENTITY, installed=False, values=STATE))
            self.assertEqual((state / 'received').read_bytes(), payload)
            (state / 'received').unlink()
            arguments = self.home / 'arguments'
            if retry:
                self.assertFalse(arguments.exists())
            else:
                self.assertEqual(arguments.read_text().splitlines(), ['--local-only', IP, 'HK VPS', '1.5TB', '23', 'up'])
                arguments.unlink()


if __name__ == '__main__':
    unittest.main()
