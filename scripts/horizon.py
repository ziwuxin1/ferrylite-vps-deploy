"""Optional Horizon 1.10 cycle display. Never put controller credentials in a page."""
import calendar
import copy
import datetime as dt
import http.client
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import zipfile

import monitor


START = '<!-- FerryLite managed meters v1 -->'
END = '<!-- /FerryLite managed meters v1 -->'
SLOT = '__FERRY_METERS__'
SETTINGS = '/api/admin/theme/settings?theme=horizon'
UUID = re.compile(r'[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}')


def template():
    if hasattr(__loader__, 'archive'):
        with zipfile.ZipFile(__loader__.archive) as bundle:
            return bundle.read('scripts/horizon-meter.html').decode('utf-8')
    return Path(__file__).with_name('horizon-meter.html').read_text('utf-8')


def valid_meter(uid, data):
    return (isinstance(uid, str) and UUID.fullmatch(uid) and isinstance(data, dict)
            and set(data) == {'limit', 'day', 'mode', 'tz'}
            and type(data['limit']) is int and 10**6 <= data['limit'] < 2**53
            and type(data['day']) is int and 1 <= data['day'] <= 31
            and data['mode'] in ('up', 'sum')
            and type(data['tz']) in (int, float) and -12 <= data['tz'] <= 14
            and (data['tz'] * 4) % 1 == 0)


def render(body, uid, meter):
    """Replace our exact block only. Do not re-emit arbitrary data inside a script."""
    if not isinstance(body, str) or not valid_meter(uid, meter):
        raise ValueError
    before, after = template().split(SLOT)
    left, right = START + '\n' + before, after + '\n' + END
    meters = {}
    head, tail = body + ('\n' if body else ''), ''
    if 'FerryLite managed meters' in body:
        if body.count('FerryLite managed meters') != 2 or body.count(left) != 1 or body.count(right) != 1:
            raise ValueError
        head, rest = body.split(left)
        raw, tail = rest.split(right)
        meters = json.loads(raw, object_pairs_hook=monitor._unique_fields)
        if not isinstance(meters, dict) or not all(valid_meter(k, v) for k, v in meters.items()):
            raise ValueError
    if uid in meters and meters[uid] != meter:
        raise ValueError
    meters[uid] = meter
    return head + left + json.dumps(meters, sort_keys=True, separators=(',', ':')) + right + tail


def _config(key):
    data = monitor._rpc(key, 'public:getPublicSettings', {})
    if data.get('theme') != 'horizon' or data.get('private_site') is not False:
        return None
    settings, body = data['theme_settings'], data['custom_body']
    if not isinstance(settings, dict) or not isinstance(body, str):
        raise ValueError
    return settings, body


def _bytes(value):
    if type(value) is not int or not 0 <= value < 2**53:
        raise ValueError
    return value


def _sample(key, uid, report):
    """Anchor the displayed total to the closest fresh report for this node."""
    sampled, boundary = report['sampled'], report['next_reset']
    if (type(sampled) not in (int, float) or not math.isfinite(sampled)
            or type(boundary) is not int or not sampled < boundary <= sampled + 32 * 86400
            or abs(time.time() - sampled) > 120):
        raise ValueError
    # Do not carry a prior cycle into the new one, even if registration straddled midnight.
    zone = dt.timezone(dt.timedelta(hours=report['tz']))
    when = dt.datetime.fromtimestamp(sampled, zone)
    current = when.replace(hour=0, minute=0, second=0, microsecond=0)
    if current.day < report['day']:
        current = current.replace(day=1) - dt.timedelta(days=1)
    start = current.replace(day=min(report['day'], calendar.monthrange(current.year, current.month)[1]))
    for attempt in range(10):
        records = monitor._rpc(key, 'public:getClientRecentRecords', {'uuid': uid})
        candidates = []
        for item in records:
            if item.get('uuid') != uid:
                continue
            stamp = dt.datetime.fromisoformat(item['updated_at'].replace('Z', '+00:00'))
            if stamp.tzinfo is None:
                continue
            distance = abs(stamp.timestamp() - sampled)
            if distance <= 30 and start <= stamp and stamp.timestamp() < boundary:
                candidates.append((distance, stamp, item['network']))
        if candidates:
            _, stamp, network = min(candidates, key=lambda entry: entry[0])
            return dict(at=stamp.astimezone(dt.timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z'),
                        up=_bytes(report['tx']), down=_bytes(report['rx']),
                        cu=_bytes(network['totalUp']), cd=_bytes(network['totalDown']), auto=False)
        if attempt != 9:
            time.sleep(2)
    raise ValueError


def configure(key, uid, directory, state, fetch):
    """No public mutation for hidden nodes, unknown themes or legacy quota clients."""
    original = _config(key)
    if original is None:
        return False
    settings, body = original
    client = monitor._rpc(key, 'admin:getClient', {'uuid': uid})
    if client.get('uuid') != uid or client.get('hidden') is not False:
        return False
    report = fetch()
    meter = {k: report[k] for k in ('limit', 'day', 'mode', 'tz')}
    if (not valid_meter(uid, meter) or any(report[k] != state[k] for k in ('limit', 'day', 'mode'))
            or (state['timezone'] == 'UTC' and meter['tz'] != 0)
            or client.get('traffic_limit') != meter['limit']
            or client.get('traffic_limit_type') != meter['mode']):
        raise ValueError
    new_body = render(body, uid, meter)
    updated = copy.deepcopy(settings)
    for field, value in [('trafficResetDays', meter['day']), ('trafficResetTz', meter['tz'])]:
        values = updated.setdefault(field, {})
        if not isinstance(values, dict) or values.get(uid, value) != value:
            raise ValueError
        values[uid] = value
    baselines = updated.setdefault('trafficCalib', {})
    if not isinstance(baselines, dict):
        raise ValueError
    # Retries never rebase counters or overwrite a user's manual calibration.
    if uid not in baselines:
        baselines[uid] = _sample(key, uid, report)
    elif not isinstance(baselines[uid], dict):
        raise ValueError
    if (updated, new_body) == original:
        return True
    with monitor._private_directory(directory):
        backup = directory / 'horizon-backup.json'
        if not os.path.lexists(backup):
            monitor._save(backup, dict(theme_settings=settings, custom_body=body))
        # Komari replaces the entire theme map. Fail closed on competing changes.
        if _config(key) != original:
            raise ValueError
        if updated != settings:
            reply = monitor._post(key, SETTINGS, updated)
            if reply.get('status') != 'success' or _config(key) != (updated, body):
                raise ValueError
        if new_body != body:
            monitor._rpc(key, 'admin:editSettings', {'custom_body': new_body})
            if _config(key) != (updated, new_body):
                raise ValueError
    return True


def sync(key, uid, directory, state, fetch):
    if os.getenv('FERRY_HORIZON') == '0' or 'timezone' not in state:
        return
    try:
        if configure(key, uid, directory, state, fetch):
            print('Horizon 本节点流量卡片与计费设置已回读确认。')
        else:
            print('未检测到公开的 Horizon 节点，已跳过主题修改。')
    except (ValueError, KeyError, TypeError, OSError, AttributeError, RecursionError, OverflowError,
            subprocess.SubprocessError, http.client.HTTPException, monitor.MonitorError):
        print('Horizon 卡片未完全确认。请检查主题配置与探针上报后，用原部署端 --sync-only 重试。'
              '本机限额和探针保持不变。', file=sys.stderr)
