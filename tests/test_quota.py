"""Offline quota tests. Never read a real interface or contact systemd."""

from datetime import datetime
import http.client
import threading
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / 'scripts/quota.py'
spec = importlib.util.spec_from_file_location('quota', SOURCE)
q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(q)


def midnight(date):
    return int(datetime.fromisoformat(date).timestamp())


def counters(tx, rx, boot='first'):
    return dict(last_tx=tx, last_rx=rx, boot_id=boot)


class QuotaTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(patch.object(q, 'STATE', Path(directory.name) / 'state.json'))
        self.output = self.enterContext(patch.object(q.subprocess, 'check_output'))
        self.run = self.enterContext(patch.object(q.subprocess, 'run'))
        self.clock = self.enterContext(patch.object(q.time, 'time', return_value=midnight('2028-01-31')))
        self.sample = self.enterContext(patch.object(q, 'sample', return_value=counters(100, 200)))

    def init(self, *mode):
        with patch.object(q, 'interface', return_value='eth0'):
            q.update_locked('init', ['0.001GB', '31', '192.0.2.1', *mode])
        return q.read_state()

    def test_validation(self):
        for value, size in [('500', 500*10**9), ('1.5TB', 15*10**11), ('200gb', 200*10**9),
                            ('1GiB', 2**30), ('0.5TiB', 2**39), ('9007.199254740991TB', 2**53-1)]:
            self.assertEqual(q.options(value, '01', 'up')['limit'], size)
        for bad in ['-1', '0', '0.0009', '1e3', '1.2.3', '1PB', '8192TiB', 'nan', '1;echo']:
            with self.assertRaises(ValueError):
                q.main(['validate', bad, '15', 'sum'])
        for day, mode in [('0', 'up'), ('32', 'sum'), ('2.5', 'sum'), ('1', 'other')]:
            with self.assertRaises(ValueError):
                q.main(['validate', '10', day, mode])
        self.assertFalse(q.STATE.exists())

    def test_nic_selection(self):
        devices = json.dumps([dict(ifname='eth0', addr_info=[dict(local='10.0.0.1')]),
                              dict(ifname='eth1', addr_info=[dict(local='192.0.2.1')])])
        self.output.return_value = devices
        self.assertEqual(q.interface('192.0.2.1'), 'eth1')
        self.output.side_effect = [devices, '[{"dev":"eth0"}]', devices,
                                   '[{"dev":"eth0"},{"dev":"eth1"}]']
        self.assertEqual(q.interface('192.0.2.2'), 'eth0')
        with self.assertRaises(ValueError):
            q.interface('192.0.2.2')

    def test_month_boundaries(self):
        for date, day, expected in [('2028-01-31', 31, '2028-03-01'), ('2028-02-28', 29, '2028-02-29'),
                                    ('2027-02-28', 29, '2027-03-01'), ('2027-12-15', 15, '2028-01-15'),
                                    ('2028-03-01', 31, '2028-03-31')]:
            self.assertEqual(q.next_reset(midnight(date), day), midnight(expected))

    def test_deltas_reboot_and_counter_reset(self):
        state = self.init()
        state = q.advance(state, counters(110, 350), self.clock())
        self.assertEqual(q.usage(state), 10)
        state = q.advance(state, counters(7, 400), self.clock())
        self.assertEqual((state['tx'], state['rx']), (17, 200))
        state = q.advance(state, counters(14, 80, 'second'), self.clock())
        self.assertEqual((state['tx'], state['rx']), (31, 280))
        state = q.advance(state, counters(500, 500), midnight('2028-06-03'))
        self.assertEqual((state['tx'], state['rx'], state['pending']), (0, 0, None))
        self.assertEqual(state['next_reset'], midnight('2028-07-01'))

    def test_enforcement_and_retry(self):
        self.init('sum')
        self.sample.return_value = counters(500100, 500200)
        q.update_locked('save', [])
        self.assertEqual(q.main(['allow']), 1)
        self.output.assert_not_called()
        self.run.assert_not_called()
        self.output.return_value = 'active'
        self.run.side_effect = OSError('unavailable')
        with self.assertRaises(OSError):
            q.update_locked('tick', [])
        self.assertEqual(q.read_state()['pending'], 'stop')
        self.run.side_effect = None
        q.update_locked('tick', [])
        self.assertEqual(self.run.call_args.args[0], ['systemctl', '--no-block', 'stop', 'student-proxy'])
        self.output.return_value = 'inactive'
        q.update_locked('tick', [])
        self.assertIsNone(q.read_state()['pending'])
        self.clock.return_value = midnight('2028-03-01')
        q.update_locked('tick', [])
        self.assertEqual(q.main(['allow']), 0)
        self.assertEqual(self.run.call_args.args[0], ['systemctl', '--no-block', 'start', 'student-proxy'])
        self.output.return_value = 'active'
        q.update_locked('tick', [])
        self.assertIsNone(q.read_state()['pending'])
        self.assertEqual(self.run.call_count, 3)

    def test_usage_card_is_private_and_obeys_mode(self):
        self.init()
        self.sample.return_value = counters(101, 205)
        q.update_locked('save', [])
        key = 'a'*64
        with q.usage_server(key, 0) as server:
            self.assertEqual(server.server_address[0], '127.0.0.1')
            thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            thread.start()
            try:
                for token, code in [('',404), ('wrong',404), (key,200)]:
                    conn = http.client.HTTPConnection(*server.server_address, timeout=2)
                    conn.request('GET','/quota',headers={'Authorization':'Bearer '+token})
                    response = conn.getresponse()
                    self.assertEqual(response.status,code)
                    self.assertNotIn(key.encode(),response.read())
                    self.assertEqual(response.getheader('subscription-userinfo'),
                                     'upload=0; download=1; total=1000000' if code==200 else None)
                    conn.close()
            finally:
                server.shutdown()
                thread.join(2)

    def test_failed_reads_and_writes_preserve_state(self):
        old = self.init()
        if os.name == 'posix':
            self.assertEqual(q.STATE.stat().st_mode & 0o777, 0o640)
        with self.assertRaises(ValueError):
            self.init()
        self.sample.return_value = counters(2000100, 200)
        with patch.object(q.os, 'replace', side_effect=OSError), self.assertRaises(OSError):
            q.update_locked('tick', [])
        self.assertEqual(q.read_state(), old)
        q.update_locked('save', [])
        self.sample.side_effect = OSError('lost interface')
        with self.assertRaises(OSError):
            q.update_locked('tick', [])
        self.assertEqual(q.main(['allow']), 1)
        q.STATE.write_text('{}')
        with self.assertRaises(KeyError):
            q.main(['allow'])
        self.run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
