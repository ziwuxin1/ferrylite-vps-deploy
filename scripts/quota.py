#!/usr/bin/env python3
"""Monthly NIC quota for student-proxy. Only the root timer writes state."""

import calendar
import datetime as dt
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time


STATE = Path('/var/lib/ferrylite-quota/state.json')
SERVICE = 'student-proxy'
UNITS = {'GB': 10**9, 'TB': 10**12, 'GIB': 2**30, 'TIB': 2**40}
NIC = re.compile(r'[a-zA-Z0-9_][a-zA-Z0-9_.:-]{0,14}')


def _bytes(value):
    match = re.fullmatch(r'([0-9]{1,16})(?:\.([0-9]{1,16}))?([GT]I?B)?', value.upper())
    if not match:
        raise ValueError('请输入流量，例如 500GB、1.5TB、500GiB 或 1TiB。')
    whole, fraction, unit = match.groups('')
    return int(whole + fraction) * UNITS[unit or 'GB'] // 10**len(fraction)


def options(limit, day, mode):
    size = _bytes(limit)
    if not 10**6 <= size < 2**53:
        raise ValueError('额度必须在 1 MB 到 9007199254740991 字节之间。')
    if not re.fullmatch(r'[0-9]{1,2}', day) or not 1 <= int(day) <= 31:
        raise ValueError('重置日应为 1 到 31。')
    if mode not in ('up', 'sum'):
        raise ValueError('计费方式应为 up 或 sum。')
    return dict(limit=size, day=int(day), mode=mode)


def calibration(limit, day, mode, used='0', timezone='local'):
    config = options(limit, day, mode)
    initial_used = _bytes(used)
    if initial_used >= config['limit']:
        raise ValueError('本期已用流量必须小于月额度。')
    if timezone not in ('local', 'UTC'):
        raise ValueError('计费时区应为 local 或 UTC。')
    return dict(config, initial_used=initial_used, timezone=timezone)


def _install_config(limit, day, mode):
    return calibration(limit, day, mode, os.environ.get('FERRY_USED', '0'),
                       os.environ.get('FERRY_QUOTA_TZ', 'local'))


def next_reset(now, day, timezone='local'):
    """Use billing midnight. A missing day falls on the following first."""
    zone = dt.timezone.utc if timezone == 'UTC' else None
    local = dt.datetime.fromtimestamp(now, zone)
    for offset in (0, 1):
        year, month = divmod(local.year * 12 + local.month - 1 + offset, 12)
        last = calendar.monthrange(year, month + 1)[1]
        date = dt.datetime(year, month + 1, 1, tzinfo=zone) + dt.timedelta(days=min(day - 1, last))
        if date.timestamp() > now:
            return int(date.timestamp())


def interface(address):
    address = str(ipaddress.IPv4Address(address))
    devices = json.loads(subprocess.check_output(['ip', '-j', '-4', 'addr', 'show']))
    live = {item['ifname']: item.get('addr_info', []) for item in devices
            if item['ifname'] != 'lo' and NIC.fullmatch(item['ifname'])}
    names = {name for name, entries in live.items()
             if any(entry.get('local') == address for entry in entries)}
    if not names:  # Provider NAT can leave only a private IPv4 on the VPS.
        routes = json.loads(subprocess.check_output(['ip', '-j', '-4', 'route', 'show', 'default']))
        candidates = [r for r in routes if r.get('dev') in live]
        metric = min((r.get('metric', 0) for r in candidates), default=None)
        names = {r['dev'] for r in candidates if r.get('metric', 0) == metric}
    if len(names) != 1:
        raise ValueError('无法确定唯一的计费网卡，请检查 IPv4 和默认路由。')
    return names.pop()


def sample(nic):
    directory = Path('/sys/class/net') / nic / 'statistics'
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    return dict(boot_id=boot, last_tx=int((directory / 'tx_bytes').read_text()),
                last_rx=int((directory / 'rx_bytes').read_text()))


def usage(state):
    return state['tx'] + (state['rx'] if state['mode'] == 'sum' else 0)


def check(state):
    if not isinstance(state, dict):
        raise ValueError('无效的流量状态，已停止操作。')
    fields = ('limit', 'day', 'tx', 'rx', 'last_tx', 'last_rx', 'next_reset')
    initial = state.get('initial_used', 0)
    if not (all(type(state[k]) is int and state[k] >= 0 for k in fields)
            and 10**6 <= state['limit'] < 2**53 and 1 <= state['day'] <= 31
            and type(initial) is int and 0 <= initial < state['limit'] and initial <= state['tx']
            and state.get('timezone', 'local') in ('local', 'UTC')
            and state['mode'] in ('up', 'sum') and NIC.fullmatch(state['nic'])
            and state['boot_id'] and state['next_reset'] > 0
            and state['blocked'] is (usage(state) >= state['limit'])
            and state['pending'] in (None, 'stop' if state['blocked'] else 'start')):
        raise ValueError('无效的流量状态，已停止操作。')
    return state


def advance(state, current, now):
    """Preserve accrued bytes across restarts. Never charge a stale month twice."""
    updated = {**state, **current}
    if now >= state['next_reset']:
        boundary = next_reset(now, state['day'], state.get('timezone', 'local'))
        updated.update(tx=0, rx=0, next_reset=boundary)
        if 'initial_used' in state:
            updated['initial_used'] = 0
    else:
        for key in ('tx', 'rx'):
            old, new = state['last_' + key], current['last_' + key]
            reset = state['boot_id'] != current['boot_id'] or new < old
            updated[key] += new if reset else new - old
    updated['blocked'] = usage(updated) >= state['limit']
    if updated['blocked'] != state['blocked']:
        updated['pending'] = 'stop' if updated['blocked'] else 'start'
    return check(updated)


def persist(state):
    # The root-owned setgid directory gives new files the read-only group.
    fd, path = tempfile.mkstemp(dir=STATE.parent)
    try:
        with os.fdopen(fd, 'w') as file:
            json.dump(check(state), file, separators=(',', ':'))
            file.flush()
            os.chmod(path, 0o640)
            os.fsync(file.fileno())
        os.replace(path, STATE)
    finally:
        Path(path).unlink(missing_ok=True)


def enforce(state):
    action = state['pending']
    if not action:
        return
    # A queued job can still fail. Keep retrying until the result is confirmed.
    status = subprocess.check_output(
        ['systemctl', 'show', '--property=ActiveState', '--value', SERVICE],
        text=True, timeout=10).strip()
    if status in (('inactive', 'failed') if action == 'stop' else ('active',)):
        persist({**state, 'pending': None})
    elif status not in ('deactivating', 'activating'):
        subprocess.run(['systemctl', '--no-block', action, SERVICE], check=True, timeout=10)


def read_state():
    return check(json.loads(STATE.read_text()))


def report():
    """Get a current, read-only billing sample for the dashboard handshake."""
    state = read_state()
    now = time.time()
    current = advance(state, sample(state['nic']), now)
    fields = ('limit', 'day', 'mode', 'tx', 'rx', 'next_reset')
    offset = 0 if state.get('timezone') == 'UTC' else time.localtime(now).tm_gmtoff / 3600
    return dict({k: current[k] for k in fields}, sampled=now, tz=offset)


def usage_server(token, port=39119):
    """Mihomo requests this over the server's existing encrypted proxy."""
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from hmac import compare_digest

    if not re.fullmatch('[0-9a-f]{64}', token):
        raise ValueError('Invalid usage token.')

    class Handler(BaseHTTPRequestHandler):
        timeout = 3

        def log_message(self, *args):
            pass

        def do_GET(self):
            auth = self.headers.get('Authorization', '').encode('latin-1')
            if self.path != '/quota' or not compare_digest(auth, ('Bearer ' + token).encode()):
                self.send_error(404)
                return
            try:
                state = read_state()
            except (OSError, ValueError, KeyError, TypeError):
                self.send_error(503)
                return
            # Isolate the usage card from routing. Never distribute private node keys.
            body = b'proxies:\n  - {name: "Quota info only", type: reject}\n'
            incoming = state['rx'] if state['mode'] == 'sum' else 0
            self.send_response(200)
            self.send_header('Content-Type', 'application/yaml')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Subscription-Userinfo',
                             f"upload={incoming}; download={state['tx']}; total={state['limit']}")
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return HTTPServer(('127.0.0.1', port), Handler)


def update_locked(command, args):
    if command == 'init':
        if os.path.lexists(STATE):
            raise ValueError('已存在流量状态，拒绝重置。')
        limit, day, address = args[:3]
        config = _install_config(limit, day, args[3] if len(args) == 4 else 'up')
        nic = interface(address)
        current = sample(nic)
        boundary = next_reset(time.time(), config['day'], config['timezone'])
        # The provider's starting total counts once, including for bidirectional plans.
        persist(dict(config, nic=nic, **current, tx=config['initial_used'], rx=0,
                     blocked=False, next_reset=boundary, pending=None))
        return
    old = read_state()
    state = advance(old, sample(old['nic']), time.time())
    if state != old:
        persist(state)
    if command == 'tick':
        enforce(state)


def update(command, args):
    import fcntl
    if os.geteuid() != 0:
        raise PermissionError('流量状态仅允许 root 修改。')
    fd = os.open(STATE.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        update_locked(command, args)
        os.fsync(fd)
    finally:
        os.close(fd)


def main(args):
    if args == ['serve']:
        token = (STATE.parent / 'usage-token').read_text().strip()
        with usage_server(token) as server:
            server.serve_forever()
    elif args and args[0] == 'validate' and len(args) == 4:
        _install_config(*args[1:])
    elif args == ['report']:
        print(json.dumps(report()))
    elif args in (['allow'], ['status']):
        state = read_state()
        if args == ['allow']:
            return int(state['blocked'])
        mode = '出站' if state['mode'] == 'up' else '双向'
        status = '已达限额' if state['blocked'] else '未达限额'
        if state.get('timezone') == 'UTC':
            reset = time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime(state['next_reset']))
        else:
            reset = time.strftime('%Y-%m-%d %H:%M:%S %Z', time.localtime(state['next_reset']))
        used = usage(state)
        print(f"网卡 {state['nic']}（{mode}）  已用 {used:,} / {state['limit']:,} 字节"
              f"  剩余 {max(0, state['limit'] - used):,} 字节  {status}  下次重置 {reset}")
    elif args in (['tick'], ['save']) or (len(args) in (4, 5) and args[0] == 'init'):
        update(args[0], args[1:])
    else:
        raise ValueError('quota.py init LIMIT DAY IP [up|sum] | validate LIMIT DAY MODE | '
                         'tick | save | allow | status | report')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        print(f'FerryLite quota: {error}', file=sys.stderr)
        sys.exit(1)
