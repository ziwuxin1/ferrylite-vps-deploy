"""Exercise the controller boundary without invoking SSH or reaching a server."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import controller as c


class ControllerTest(unittest.TestCase):
    def test_no_remote_commands_before_validation(self):
        remote = Mock()
        with self.assertRaises(ValueError):
            c.provision(remote, '1.1.1.1', 'Demo', '500GB', '32', 'up')
        remote.assert_not_called()
        with self.assertRaises(ValueError):
            c.provision(remote, '1.1.1.1', 'Demo', '500GB', '12', 'up', '500GB', 'UTC')
        remote.assert_not_called()
        c.provision(remote, '1.1.1.1', 'Demo VPS', '500GB', '12', 'up', '18.5GB', 'UTC')
        self.assertEqual(remote.call_args.args[0], "env FERRY_USED=18.5GB FERRY_QUOTA_TZ=UTC "
                         "bash -s -- --local-only 1.1.1.1 'Demo VPS' 500GB 12 up")
        self.assertTrue(remote.call_args.args[1].startswith(b'#!/usr/bin/env bash'))

    def test_invalid_installation_id(self):
        remote = Mock(return_value=b'../../bad\n{}')
        with patch.object(c.monitor, 'sync') as sync, self.assertRaises(c.monitor.MonitorError):
            c.connect_monitor(remote, '1.1.1.1', 22, 'Demo', 'unused')
        sync.assert_not_called()

    def test_only_agent_credentials_go_to_node(self):
        key = 'example-only-trusted-admin-key'
        fields = dict(mode='sum', limit=10**12, nic='enp1s0', day=1)
        conf = b'{"token":"agent-only"}'
        ident = 'f'*48
        remote = Mock(return_value=(ident+'\n'+json.dumps(fields)).encode())
        def register(state, directory, token, prefix):
            self.assertEqual((state, token, prefix), (fields, key, 'Demo'))
            self.assertEqual(directory.name, '1.1.1.1-22-'+ident)
            return 'test-node'
        with tempfile.TemporaryDirectory() as tmp, patch.object(c, 'HOME', Path(tmp)), \
                patch.object(c.monitor, 'sync', side_effect=register), \
                patch.object(c.monitor, 'agent_payload', return_value=conf), \
                patch.object(c.monitor, '_rpc', return_value={'version':'1.6.20','uuid':'test-node'}):
            c.connect_monitor(remote, '1.1.1.1', 22, 'Demo', key)
        self.assertEqual(remote.call_count, 2)
        self.assertNotIn(key, repr(remote.call_args_list))
        command, data = remote.call_args.args
        self.assertNotIn('agent-only', command)
        self.assertEqual(data, conf)


if __name__ == '__main__':
    unittest.main()
