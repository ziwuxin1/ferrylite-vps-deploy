"""Exercise Horizon registration against a private, in-memory Komari fixture."""
import contextlib
import copy
import datetime as dt
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import horizon
import monitor


KEY = 'fixture-controller-secret'
TOKEN = 'fixture-agent-secret'
NODE = 'bd7d39bb-f1f2-4af0-88da-3843582abd16'
OTHER = 'c36053b8-bca9-43bf-a2ff-374f9a7436c0'
NOW = dt.datetime(2026, 12, 15, 0, 0, 5, tzinfo=dt.timezone.utc)
RESET = NOW.replace(year=2027, month=1, second=0)
METER = dict(limit=2_000_000_000_000, day=15, mode='up', tz=0)
STATE = dict(limit=METER['limit'], day=15, mode='up', timezone='UTC')
HEAD = '<div>保留已有内容</div>\n<script>window.custom=true;</script>'
TAIL = '\n<footer>after the meter</footer>'


def record(seconds=0, uid=NODE, up=900, down=800):
    stamp = NOW + dt.timedelta(seconds=seconds)
    return dict(uuid=uid, updated_at=stamp.isoformat(), network=dict(totalUp=up, totalDown=down))


class HorizonTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.backup = self.directory / 'horizon-backup.json'
        self.report = dict(METER, sampled=NOW.timestamp(), next_reset=int(RESET.timestamp()),
                           tx=24680, rx=13579, nic='ens3', token=TOKEN)
        self.fetch = Mock(return_value=self.report)
        self.records = [record()]
        self.client = dict(uuid=NODE, token=TOKEN, hidden=False, traffic_limit=METER['limit'],
                           traffic_limit_type='up')
        self.settings = dict(trafficResetDays={OTHER: 3}, trafficResetTz={OTHER: 5.5},
                             trafficCalib={OTHER: {'auto': True}}, layout={'columns': ['one', 'two']})
        self.page = dict(theme='horizon', private_site=False, custom_body=HEAD,
                         theme_settings=copy.deepcopy(self.settings))
        self.writes = []
        self.reads = 0
        self.conflict = self.ignore = None
        self.polls = 0
        for mock in (
            patch.dict(os.environ, {'FERRY_HORIZON': '1'}),
            patch.object(horizon, 'time', Mock(time=Mock(return_value=NOW.timestamp()))),
            patch.object(monitor, '_rpc', self.rpc),
            patch.object(monitor, '_post', self.post),
            patch.object(monitor, '_private_directory', contextlib.nullcontext),
            patch.object(monitor, '_save', self.save),
            patch.object(monitor.http.client, 'HTTPSConnection', side_effect=AssertionError('network access')),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def save(self, path, contents):
        self.assertEqual(path, self.backup)
        self.assertFalse(path.exists(), 'the first backup must be retained')
        path.write_text(json.dumps(contents), encoding='utf-8')

    def rpc(self, key, method, params):
        self.assertEqual(key, KEY)
        if method == 'public:getPublicSettings':
            self.assertEqual(params, {})
            self.reads += 1
            if self.reads == self.conflict:
                self.page['custom_body'] += '<aside>concurrent edit</aside>'
            return copy.deepcopy(self.page)
        if method == 'admin:editSettings':
            self.assertEqual(set(params), {'custom_body'})
            self.writes.append('body')
            if self.ignore != 'body':
                self.page.update(params)
            return None
        self.assertEqual(params, {'uuid': NODE})
        if method == 'admin:getClient':
            return copy.deepcopy(self.client)
        if method == 'public:getClientRecentRecords':
            self.polls += 1
            return copy.deepcopy(self.records)
        self.fail('Unexpected RPC: ' + method)

    def post(self, key, path, data):
        self.assertEqual((key, path), (KEY, '/api/admin/theme/settings?theme=horizon'))
        self.writes.append('theme')
        if self.ignore == 'rejected':
            return {'status': 'error', 'message': KEY}
        if self.ignore != 'theme':
            self.page['theme_settings'] = copy.deepcopy(data)
        return {'status': 'success'}

    def configure(self, state=STATE):
        return horizon.configure(KEY, NODE, self.directory, state, self.fetch)

    def sync(self, state=STATE):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            horizon.sync(KEY, NODE, self.directory, state, self.fetch)
        for secret in (KEY, TOKEN):
            self.assertNotIn(secret, out.getvalue() + err.getvalue() + json.dumps(self.page))
        return out.getvalue(), err.getvalue()

    def test_register_and_retry_preserve_other_meters_settings_body_and_backup(self):
        other = dict(limit=10**12, day=3, mode='sum', tz=5.5)
        original = horizon.render(HEAD, OTHER, other) + TAIL
        self.page['custom_body'] = original
        out, err = self.sync()
        self.assertTrue(out)
        self.assertFalse(err)
        self.assertEqual(self.writes, ['theme', 'body'])
        expected = copy.deepcopy(self.settings)
        expected['trafficResetDays'][NODE] = 15
        expected['trafficResetTz'][NODE] = 0
        expected['trafficCalib'][NODE] = dict(at='2026-12-15T00:00:05.000Z', auto=False,
                                             up=24680, down=13579, cu=900, cd=800)
        self.assertEqual(self.page['theme_settings'], expected)
        body = self.page['custom_body']
        self.assertTrue(body.startswith(HEAD + '\n'))
        self.assertTrue(body.endswith(TAIL))
        self.assertEqual(body.count(horizon.START), 1)
        self.assertIn(json.dumps({NODE: METER, OTHER: other}, sort_keys=True, separators=(',', ':')), body)
        self.assertEqual(json.loads(self.backup.read_text('utf-8')),
                         dict(theme_settings=self.settings, custom_body=original))
        self.report.update(tx=9999999, rx=8888888)
        self.records = []
        self.assertTrue(self.configure())
        self.assertEqual(self.writes, ['theme', 'body'])
        self.assertEqual(self.polls, 1)
        self.assertEqual(self.page['theme_settings'], expected)

    def test_manual_calibration_and_fractional_local_zone(self):
        manual = dict(auto=False, up=333, down=444)
        self.page['theme_settings']['trafficCalib'][NODE] = manual.copy()
        self.client['traffic_limit_type'] = 'sum'
        self.report.update(mode='sum', tz=5.75)
        self.assertTrue(self.configure(dict(STATE, mode='sum', timezone='local')))
        settings = self.page['theme_settings']
        self.assertEqual(settings['trafficCalib'][NODE], manual)
        self.assertEqual(settings['trafficResetTz'][NODE], 5.75)
        self.assertEqual(self.polls, 0)

    def test_disabled_or_legacy_has_no_api_calls(self):
        with patch.object(monitor, '_rpc', side_effect=AssertionError('unexpected lookup')):
            with patch.dict(os.environ, {'FERRY_HORIZON': '0'}):
                self.sync()
            self.sync({k: v for k, v in STATE.items() if k != 'timezone'})
        self.fetch.assert_not_called()
        self.assertFalse(self.writes)

    def test_hidden_private_other_theme_or_wrong_client_skips(self):
        for target, change in ((self.page, dict(theme='other')), (self.page, dict(private_site=True)),
                               (self.page, dict(private_site=None)), (self.client, dict(hidden=True)),
                               (self.client, dict(hidden=None)), (self.client, dict(uuid=OTHER))):
            with self.subTest(change=change), patch.dict(target, change):
                self.assertFalse(self.configure())
        self.fetch.assert_not_called()
        self.assertFalse(self.writes)
        self.assertFalse(self.backup.exists())

    def test_malformed_or_modified_block_is_never_replaced(self):
        body = horizon.render(HEAD, NODE, METER)
        raw = json.dumps({NODE: METER}, sort_keys=True, separators=(',', ':'))
        for bad in (body + body, body.replace(horizon.END, ''), body.replace('<script>', '<script defer>'),
                    body.replace(raw, raw[:-1] + ',' + raw[1:]), body.replace(raw, '[]'),
                    body.replace(NODE, '</script>'), body.replace('"up"', '"sum"')):
            with self.subTest(body=bad[:40]), self.assertRaises((ValueError, monitor.MonitorError)):
                self.page['custom_body'] = bad
                self.configure()
        self.assertFalse(self.writes)
        self.assertFalse(self.backup.exists())

    def test_conflicting_or_malformed_theme_values(self):
        for changes in (dict(trafficResetDays={NODE: 3}), dict(trafficResetTz={NODE: 8}),
                        dict(trafficResetDays=[]), dict(trafficCalib={NODE: 'manual'})):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.page['theme_settings'] = changes
                self.configure()
        self.assertFalse(self.writes)

    def test_competing_change_before_write_and_between_writes(self):
        self.conflict = 2
        with self.assertRaises(ValueError):
            self.configure()
        self.assertFalse(self.writes)
        self.assertIn('concurrent edit', self.page['custom_body'])
        self.conflict = self.reads + 3
        with self.assertRaises(ValueError):
            self.configure()
        self.assertEqual(self.writes, ['theme'])
        self.assertEqual(self.page['custom_body'].count('concurrent edit'), 2)

    def test_rejected_or_unconfirmed_theme_stops_before_body_write(self):
        for self.ignore in ('rejected', 'theme'):
            out, err = self.sync()
            self.assertFalse(out)
            self.assertIn('--sync-only', err)
        self.assertEqual(self.writes, ['theme', 'theme'])
        self.assertEqual(self.page['custom_body'], HEAD)

    def test_unconfirmed_body_retry_does_not_recalibrate(self):
        self.ignore = 'body'
        self.assertTrue(self.sync()[1])
        self.ignore = None
        self.assertTrue(self.configure())
        self.assertEqual(self.writes, ['theme', 'body', 'body'])
        self.assertEqual(self.polls, 1)

    def test_failure_redacts_credentials(self):
        self.fetch.side_effect = TimeoutError(KEY + TOKEN)
        out, err = self.sync()
        self.assertTrue(err)
        self.assertFalse(out)
        self.assertFalse(self.writes)

    def test_invalid_sample_or_mismatched_quota_never_published(self):
        for change in (dict(sampled=NOW.timestamp() - 121), dict(sampled=NOW.timestamp() + 121),
                       dict(sampled=float('nan')), dict(next_reset=int(NOW.timestamp())),
                       dict(next_reset=int(NOW.timestamp()) + 33 * 86400), dict(day=True),
                       dict(limit=10**9), dict(mode='sum'), dict(tz=1), dict(tx=-1), dict(rx=2**53)):
            with self.subTest(change=change), patch.dict(self.report, change), self.assertRaises(ValueError):
                self.configure()
        for change in (dict(traffic_limit=0), dict(traffic_limit_type='sum')):
            with self.subTest(change=change), patch.dict(self.client, change), self.assertRaises(ValueError):
                self.configure()
        self.assertFalse(self.writes)

    def test_only_closest_recent_record_in_current_cycle_is_used(self):
        self.records = [record(uid=OTHER), record(-6), record(24), record(9, up=10, down=20)]
        self.records[-1]['updated_at'] = '2026-12-15T05:30:14.123+05:30'
        self.assertTrue(self.configure())
        baseline = self.page['theme_settings']['trafficCalib'][NODE]
        self.assertEqual((baseline['at'], baseline['cu'], baseline['cd']),
                         ('2026-12-15T00:00:14.123Z', 10, 20))

    def test_stale_wrong_uuid_naive_or_previous_cycle_records_expire(self):
        self.records = [record(uid=OTHER), record(31), record(-6),
                        dict(record(), updated_at='2026-12-15T00:00:05')]
        with self.assertRaises(ValueError):
            self.configure()
        self.assertEqual(self.polls, 10)
        self.assertFalse(self.writes)
        self.assertFalse(self.backup.exists())


if __name__ == '__main__':
    unittest.main()
