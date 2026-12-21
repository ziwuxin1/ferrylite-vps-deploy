"""Offline quota tests. Never read a real interface or contact systemd."""

from contextlib import redirect_stdout
from datetime import datetime
import http.client
from io import StringIO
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
        self.enterContext(patch.dict(os.environ))
        os.environ.pop('FERRY_USED', None)
        os.environ.pop('FERRY_QUOTA_TZ', None)
        self.enterContext(patch.object(q, 'STATE', Path(directory.name) / 'state.json'))
        self.output = self.enterContext(patch.object(q.subprocess, 'check_output'))
        self.run = self.enterContext(patch.object(q.subprocess, 'run'))
        self.clock = self.enterContext(patch.object(q.time, 'time', return_value=midnight('2028-01-31')))
        self.sample = self.enterContext(patch.object(q, 'sample', return_value=counters(100, 200)))

    def init(self, *mode):
        with patch.object(q, 'interface', return_value='eth0'):
            q.update_locked('init', ['0.001GB', '31', '192.0.2.1', *mode])
        return q.read_state()

    def test_dashboard_report_is_current_and_read_only(self):
        with patch.dict(os.environ, FERRY_QUOTA_TZ='UTC', FERRY_USED='0.0005GB'):
            original = self.init('sum')
        self.sample.return_value = counters(210, 310)
        report = q.report()
        self.assertEqual((report['tx'], report['rx'], report['tz']), (500110, 110, 0))
        self.assertEqual(report['sampled'], self.clock.return_value)
        self.assertNotIn('boot_id', report)
        self.assertEqual(original, q.read_state())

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

    def test_calibration(self):
        base = dict(limit=2*10**12, day=17, mode='up')
        self.assertEqual(q.options('2TB', '17', 'up'), base)
        self.assertEqual(q.calibration('2TB', '17', 'up'),
                         dict(base, initial_used=0, timezone='local'))
        for value, size in [('0GB', 0), ('0.000000001', 1), ('18.53', 18530000000),
                            ('18.53GB', 18530000000), ('18.53GiB', 1853*2**30//100),
                            ('1.999999999999TB', 2*10**12-1)]:
            self.assertEqual(q.calibration('2TB', '17', 'up', value, 'UTC'),
                             dict(base, initial_used=size, timezone='UTC'))

    def test_invalid_calibration_rejected_before_init(self):
        for used, zone in [('', 'local'), ('-1', 'UTC'), ('1e-9', 'UTC'), ('1MB', 'UTC'),
                           ('2TB', 'UTC'), ('2000', 'local'), ('2TiB', 'local'),
                           ('0', ''), ('1GB', 'PST'), ('0', 'utc')]:
            with self.subTest(used=used, zone=zone), patch.dict(
                    os.environ, FERRY_USED=used, FERRY_QUOTA_TZ=zone):
                with self.assertRaises(ValueError):
                    q.main(['validate', '2TB', '17', 'up'])
                with self.assertRaises(ValueError):
                    q.update_locked('init', ['2TB', '17', '192.0.2.1'])
                self.assertFalse(q.STATE.exists())
        self.output.assert_not_called()

    def test_used_once_per_install_and_utc_rollover(self):
        reset = midnight('2028-03-17T00:00:00+00:00')
        self.clock.return_value = reset - 1
        with patch.dict(os.environ, FERRY_USED='18.53GB', FERRY_QUOTA_TZ='UTC'), \
                patch.object(q, 'interface', return_value='eth0'):
            self.assertEqual(q.main(['validate', '2TB', '17', 'sum']), 0)
            q.update_locked('init', ['2TB', '17', '192.0.2.1', 'sum'])
        state = q.read_state()
        self.assertEqual((state['tx'], state['rx'], state['initial_used']),
                         (18530000000, 0, 18530000000))
        self.assertEqual((state['timezone'], state['next_reset']), ('UTC', reset))
        with redirect_stdout(StringIO()) as out:
            q.main(['status'])
        self.assertIn('已用 18,530,000,000 / 2,000,000,000,000 字节', out.getvalue())
        self.assertIn('剩余 1,981,470,000,000 字节', out.getvalue())
        self.assertIn('下次重置 2028-03-17 00:00:00 UTC', out.getvalue())

        with self.assertRaises(ValueError):
            self.init()
        self.assertEqual(q.read_state(), state)
        # Later invocations must use persisted billing settings and ignore stale inputs.
        with patch.dict(os.environ, FERRY_USED='2TB', FERRY_QUOTA_TZ='local'):
            self.sample.return_value = counters(110, 203)
            q.update_locked('save', [])
            q.update_locked('tick', [])
            self.assertEqual(q.usage(q.read_state()), 18530000013)
            self.sample.return_value = counters(4, 5, 'second')
            q.update_locked('tick', [])
            self.assertEqual(q.usage(q.read_state()), 18530000022)
            self.clock.return_value = reset
            q.update_locked('save', [])
            state = q.read_state()
            self.assertEqual((q.usage(state), state['initial_used']), (0, 0))
            self.assertEqual(state['next_reset'], midnight('2028-04-17T00:00:00+00:00'))
            self.clock.return_value = midnight('2028-12-28T19:00:00+00:00')
            q.update_locked('tick', [])
            state = q.read_state()
            self.assertEqual(state['next_reset'], midnight('2029-01-17T00:00:00+00:00'))
            self.assertEqual(q.usage(state), 0)

    def test_up_calibration_reaches_limit_and_clamps_remaining(self):
        with patch.dict(os.environ, FERRY_USED='0.000999999'):
            self.init()
        self.sample.return_value = counters(100, 300)
        q.update_locked('save', [])
        self.assertEqual(q.usage(q.read_state()), 999999)
        self.assertEqual(q.main(['allow']), 0)
        self.sample.return_value = counters(102, 300)
        q.update_locked('save', [])
        self.assertEqual(q.main(['allow']), 1)
        with redirect_stdout(StringIO()) as out:
            q.main(['status'])
        self.assertIn('剩余 0 字节', out.getvalue())

    def test_legacy_state_and_invalid_calibration_fields(self):
        old = self.init()
        del old['initial_used'], old['timezone']
        q.persist(old)
        with patch.dict(os.environ, FERRY_USED='0.0005', FERRY_QUOTA_TZ='UTC'):
            self.clock.return_value = old['next_reset']
            q.update_locked('save', [])
        self.assertEqual(q.read_state(), dict(old, next_reset=midnight('2028-03-31')))
        for invalid in [dict(timezone='PST'), dict(initial_used=-1), dict(initial_used=True),
                        dict(initial_used=10**6)]:
            with self.assertRaises(ValueError):
                q.check(dict(old, **invalid))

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
