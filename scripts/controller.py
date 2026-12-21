#!/usr/bin/python3
"""Manage new FerryLite machines from a trusted Linux host via OpenSSH."""
import argparse
import contextlib
import getpass
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time

import horizon
import monitor
import quota

HOME = Path('/var/lib/ferrylite-controller')
HERE = Path(__file__).resolve().parent
KEY = HOME / 'api-key.json'


def authenticate(key):
    if not isinstance(key, str) or not re.fullmatch(r'[!-~]{12,4096}', key):
        raise monitor.MonitorError('请检查 Komari API 密钥格式。')
    try:
        me = monitor._rpc(key, 'common:getMe', {})
    except (ValueError, OSError, http.client.HTTPException):
        raise monitor.MonitorError('无法连接 Komari，请检查网络与证书。') from None
    if me.get('logged_in') is not True or me.get('username') != 'api_key':
        raise monitor.MonitorError('Komari API 身份验证失败。')


def credentials(setup=False):
    with monitor._private_directory(HOME):
        if setup:
            if not sys.stdin.isatty():
                raise monitor.MonitorError('请在交互式终端运行 --setup。')
            monitor.configure_host(input('Komari HTTPS 域名: '))
            key = getpass.getpass('Komari API 密钥（不回显）: ')
            authenticate(key)
            monitor._save(KEY, {'key': key, 'host': monitor.HOST})
        else:
            if not KEY.exists():
                raise monitor.MonitorError('请先在管理机上运行 ferry-deploy --setup。')
            info = KEY.lstat()
            if info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600 or not stat.S_ISREG(info.st_mode):
                raise monitor.MonitorError('请检查管理机密钥文件权限。')
            saved = monitor._load(KEY)
            if 'host' not in saved:
                raise monitor.MonitorError('请用 ferry-deploy --setup 重新绑定域名和密钥。')
            monitor.configure_host(saved['host'])
            key = saved['key']
            authenticate(key)
        return key


@contextlib.contextmanager
def session(ip, port):
    # Keep credentials in their own trust domains. No key forwarding, no PTY
    # for file transfer. Only the master prompts for SSH login/host approval.
    with tempfile.TemporaryDirectory(dir='/run', prefix='ferry-ssh-') as private:
        cmd = ['ssh', '-F', '/dev/null', '-S', private + '/session', '-p', str(port),
               '-o', 'ForwardAgent=no', '-o', 'ConnectTimeout=15', '-o', 'StrictHostKeyChecking=ask']
        dst = 'root@' + ip
        subprocess.run([*cmd, '-MNf', dst], check=True)
        try:
            def remote(command, data=None, capture=False, timeout=1200):
                result = subprocess.run([*cmd, '-o', 'BatchMode=yes', '-T', dst, command],
                                        input=data if data is not None else b'', check=True,
                                        stdout=subprocess.PIPE if capture else None, timeout=timeout)
                return result.stdout
            yield remote
        finally:
            subprocess.run([*cmd, '-O', 'exit', dst], stderr=subprocess.DEVNULL, timeout=12)


def calibration_inputs(args):
    used = args.used if args.used is not None else os.getenv('FERRY_USED')
    zone = 'UTC' if args.utc else os.getenv('FERRY_QUOTA_TZ')
    if used is None:
        used = input('官网本期已用计费流量（重装填已用量，如 18.5GB，新机回车为 0）: ').strip()
    if zone is None:
        zone = input('计费时区（UTC 或 local，回车为 VPS 本地）: ').strip()
    return used or '0', zone or 'local'


def provision(remote, ip, prefix, limit, day, mode, used='0', timezone='local'):
    quota.calibration(limit, day, mode, used, timezone)
    # Send the local, checksummed bootstrap as stdin; arguments are always quoted.
    remote(shlex.join(['env', 'FERRY_USED=' + used, 'FERRY_QUOTA_TZ=' + timezone,
                       'bash', '-s', '--', '--local-only', ip, prefix, limit, day, mode]),
           (HERE.parent / 'install.sh').read_bytes())


def connect_monitor(remote, ip, port, prefix, key, expected=None):
    # Refuse to adopt another server's monitoring identity, even by accident.
    raw = remote("""set -eu
        test -x /usr/local/sbin/ferry-quota
        systemctl is-active --quiet ferrylite-quota.timer
        if systemctl list-unit-files --type=service --no-legend | grep -qi '^komari-agent'; then
          echo 'Existing Komari agent detected. No new node registered.' >&2
          exit 1
        fi
        cd /var/lib/ferrylite-quota
        cat installation-id state.json
        """, capture=True, timeout=30)
    identity, data = raw.split(b'\n', 1)
    if not re.fullmatch(rb'[0-9a-f]{48}', identity):
        raise monitor.MonitorError('无效的部署编号。')
    state = json.loads(data)
    if expected and any(state.get(k) != v for k, v in expected.items()):
        raise monitor.MonitorError('新机计费设置与输入不符，未写入 Komari。')
    folder = HOME / f'{ip}-{port}-{identity.decode()}'
    node = monitor.sync(state, folder, key, prefix)
    script = (HERE / 'install-monitor-agent.sh').read_text(encoding='utf-8')
    # Only the agent JSON goes on stdin. Keep credentials out of process arguments.
    remote('bash -c ' + shlex.quote(script), monitor.agent_payload(folder))
    verify_agent(key, node)
    horizon.sync(key, node, folder, state, lambda: json.loads(
        remote('/usr/local/sbin/ferry-quota report', capture=True, timeout=15)))


def verify_agent(key, node):
    print('已回读 Komari 额度并启动探针。节点编号', node, flush=True)
    for _ in range(12):
        try:
            info = monitor._rpc(key, 'admin:getClient', {'uuid': node})
            if info.get('version') and info.get('uuid') == node:
                print('Komari 已收到探针的机器信息。')
                return
        except (OSError, ValueError, http.client.HTTPException):
            break
        time.sleep(3)
    raise monitor.MonitorError('已写入额度，尚未确认探针上报。请检查网络后用 --sync-only 重试。')


def main():
    parser = argparse.ArgumentParser(description='在管理机通过 SSH 部署新 VPS，并同步到 Komari')
    parser.add_argument('ip', nargs='?', help='新机公网 IPv4')
    parser.add_argument('--port', type=int, default=22)
    parser.add_argument('--prefix', default='VPS')
    parser.add_argument('--mode', choices=('up', 'sum'), default='up')
    parser.add_argument('--used', help='官网本期已用计费流量，如 18.5GB')
    parser.add_argument('--utc', action='store_true', help='按 UTC 零点重置')
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--setup', action='store_true', help='在管理机保存并验证 Komari 密钥')
    actions.add_argument('--check', action='store_true', help='只检查 Komari API 身份')
    actions.add_argument('--sync-only', action='store_true', help='仅同步已启用限额的 FerryLite 新机')
    args = parser.parse_args()
    os.umask(0o077)
    if os.geteuid() != 0:
        parser.error('需要在受信任的管理机上以 root 执行。')
    if args.setup or args.check:
        if args.ip:
            parser.error('设置或检查时不需要提供 IP。')
        credentials(args.setup)
        print('Komari API 验证成功。')
        return
    if not args.ip or not 1 <= args.port <= 65535 or not re.fullmatch(r'[\w. -]{1,48}',args.prefix) or not args.prefix.strip():
        parser.error('请检查主机、SSH 端口和名称前缀。')
    ip = ipaddress.IPv4Address(args.ip)
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        parser.error('请使用新 VPS 的独立公网 IPv4。')
    expected = None
    if args.sync_only and (args.used is not None or args.utc):
        parser.error('只同步不会修改本机计量，请移除 --used 和 --utc。')
    key = credentials()
    if not args.sync_only:
        limit = input('月流量额度（例如 500GB 或 1.5TB）: ').strip()
        day = input('每月重置日（1-31）: ').strip()
        used, zone = calibration_inputs(args)
        expected = quota.calibration(limit, day, args.mode, used, zone)
    with session(str(ip), args.port) as remote:
        if not args.sync_only:
            provision(remote, str(ip), args.prefix, limit, day, args.mode, used, zone)
        try:
            connect_monitor(remote, str(ip), args.port, args.prefix, key, expected)
        except Exception:
            print('监控同步未完成。保留本机计量和已注册的节点，排查后用 --sync-only 重试。', file=sys.stderr)
            raise


if __name__ == '__main__':
    try:
        main()
    except monitor.MonitorError as exc:
        sys.exit(str(exc))
    except (ValueError, OSError, KeyError, EOFError, TypeError, subprocess.SubprocessError):
        sys.exit('请检查额度、日期、SSH 连接与安装输出。未自动重装或清空用量。')
