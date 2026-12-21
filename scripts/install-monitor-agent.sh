#!/usr/bin/env bash
# Run as root via SSH. Only agent.json is read from stdin.
set -euo pipefail
umask 077
fail() { echo "FerryLite monitor: $*" >&2; exit 1; }
[[ $EUID == 0 ]] || fail 'Root required.'
source /etc/os-release
# Keep existing Ubuntu nodes eligible for monitor retries.
case "${ID:-}:${VERSION_ID:-}:$(uname -m)" in
  ubuntu:*:x86_64|debian:13:x86_64) ;;
  *) fail 'Ubuntu or Debian 13 on x86_64 required.' ;;
esac
exec 9>/run/ferrylite-monitor-install.lock
flock -n 9 || fail 'Installation already in progress.'

name=ferrylite-monitor
unit=/etc/systemd/system/$name.service
binary=/usr/local/bin/$name
config=/etc/$name/agent.json
digest=8edd948cc99119a925bd3b69d31535357a7f76c15ec277cabe6bd0b1668b01fa
tmp=$(mktemp -d /run/ferrylite-monitor.XXXXXXXX)
trap 'rm -rf -- "$tmp"' EXIT

# Re-encode only the expected keys. Never put the token in process arguments.
/usr/bin/python3 -IBS - /var/lib/ferrylite-quota/state.json "$tmp/timezone" 3<&0 > "$tmp/agent.json" <<'PY_AGENT'
import json, os, re, sys
try:
    with os.fdopen(3) as source, open(sys.argv[1]) as state:
        agent, quota = json.load(source), json.load(state)
    day, nic = quota['day'], quota['nic']
    zone = quota.get('timezone', 'local')
    endpoint = agent['endpoint']
    if not isinstance(endpoint, str) or not endpoint.startswith('https://'):
        raise ValueError
    domain, sep, port = endpoint[8:].partition(':')
    if (len(domain) > 253 or '.' not in domain
            or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
                       for label in domain.split('.'))
            or (sep and (not re.fullmatch('[1-9][0-9]{0,4}', port) or int(port) > 65535))):
        raise ValueError
    if not (zone in ('UTC', 'local') and type(day) is int and 1 <= day <= 31
            and re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.:-]{0,14}', nic)
            and set(agent) == {'endpoint', 'token', 'disable_web_ssh', 'disable_auto_update',
                               'month_rotate', 'include_nics'}
            and isinstance(agent['token'], str) and agent['token'].strip()
            and agent['disable_web_ssh'] is True and agent['disable_auto_update'] is True
            and type(agent['month_rotate']) is int and agent['month_rotate'] == day
            and agent['include_nics'] == nic):
        raise ValueError
except (OSError, KeyError, ValueError, TypeError, RecursionError):
    sys.exit('Invalid monitor configuration or quota state.')
with open(sys.argv[2], 'w') as output:
    output.write(zone)
json.dump(agent, sys.stdout, sort_keys=True)
PY_AGENT

cat > "$tmp/unit" <<'UNIT'
[Unit]
Description=FerryLite Komari monitoring agent
Wants=network-online.target
After=network-online.target

[Service]
User=ferrylite-monitor
Group=ferrylite-monitor
StateDirectory=ferrylite-monitor
StateDirectoryMode=0700
WorkingDirectory=/var/lib/ferrylite-monitor
ExecStart=/usr/local/bin/ferrylite-monitor --config /etc/ferrylite-monitor/agent.json
Restart=always
RestartSec=10
UMask=0077
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
LimitCORE=0
StandardOutput=null
StandardError=null

[Install]
WantedBy=multi-user.target
UNIT

units=$(systemctl list-unit-files --type=service --no-legend)
loaded=$(systemctl list-units --all --type=service --plain --no-legend)
units+=$'\n'"$loaded"
if grep -Eiq '^[[:space:]]*komari-agent[^[:space:]]*\.service' <<< "$units"; then
  fail 'Another Komari agent service exists.'
fi
for file in "$unit" "$binary" "/etc/$name" "$config" "/var/lib/$name"; do
  [[ ! -L $file ]] || fail "Unexpected symbolic link: $file"
done
if [[ -e $unit ]]; then
  [[ -f $unit && -f $binary && -f $config ]] &&
    cmp -s "$tmp/unit" "$unit" && cmp -s "$tmp/agent.json" "$config" ||
    fail 'Existing service or configuration differs.'
  printf '%s  %s\n' "$digest" "$binary" | sha256sum -c --status - ||
    fail 'Existing agent differs.'
else
  [[ ! -e $binary && ! -e /etc/$name && ! -e /var/lib/$name ]] ||
    fail 'Existing agent files detected.'
  if grep -Eq '^[[:space:]]*ferrylite-monitor\.service[[:space:]]' <<< "$units" ||
     getent passwd "$name" >/dev/null || getent group "$name" >/dev/null; then
    fail 'Existing service or account detected.'
  fi
  curl -qfsSL --proto '=https' --retry 3 --connect-timeout 15 --max-time 180 \
    https://github.com/komari-monitor/komari-agent/releases/download/1.6.20/komari-agent-linux-amd64 \
    -o "$tmp/agent"
  printf '%s  %s\n' "$digest" "$tmp/agent" | sha256sum -c --status - ||
    fail 'Agent SHA-256 mismatch.'
  useradd --system --user-group --no-create-home --home-dir "/var/lib/$name" --shell /usr/sbin/nologin "$name"
  install -d -m 0750 -g "$name" "/etc/$name"
  install -m 0640 -g "$name" "$tmp/agent.json" "$config"
  install -m 0755 "$tmp/agent" "$binary"
  install -m 0644 "$tmp/unit" "$unit"
fi

uid=$(id -u "$name")
gid=$(id -g "$name")
[[ $uid != 0 && $gid != 0 && $(id -G "$name") == "$gid" &&
   $(getent group "$name" | cut -d: -f3) == "$gid" &&
   $(stat -c '%u:%g:%a' "$unit") == 0:0:644 &&
   $(stat -c '%u:%g:%a' "$binary") == 0:0:755 &&
   $(stat -c '%u:%g:%a' "/etc/$name") == "0:$gid:750" &&
   $(stat -c '%u:%g:%a' "$config") == "0:$gid:640" ]] ||
  fail 'Unexpected agent account or file permissions.'

# The 1.6.20 agent opens raw ICMP sockets itself. Grant the capability to the
# service, never to the binary. Keep the original unit and all admin overrides.
/usr/bin/python3 -IBS - "$unit" "$binary" "$config" "$uid" "$gid" "$(<"$tmp/timezone")" <<'PY_SERVICE'
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import time

OPTIONS = b'[Service]\nCapabilityBoundingSet=CAP_NET_RAW\nAmbientCapabilities=CAP_NET_RAW\n'
UTC = OPTIONS + b'Environment=TZ=UTC\n'


class AgentError(ValueError):
    """Safe to print without exposing service environment or arguments."""


def ctl(*args):
    return subprocess.check_output(['systemctl', *args], text=True, timeout=120).strip()


def check_unit(unit, binary, config, dropin):
    expected = dict(FragmentPath=str(unit), User=unit.stem, Group=unit.stem, NoNewPrivileges='yes',
                    CapabilityBoundingSet='cap_net_raw', AmbientCapabilities='cap_net_raw')
    hooks = ('ExecCondition', 'ExecStartPre', 'ExecStartPost', 'ExecReload', 'ExecStop', 'ExecStopPost')
    keys = [*expected, *hooks, 'ExecStart', 'DropInPaths']
    output = ctl('show', '--property=' + ','.join(keys), unit.name)
    fields = dict(line.split('=', 1) for line in output.splitlines() if '=' in line)
    start = fields.get('ExecStart', '')
    for key, value in expected.items():
        actual = fields.get(key, '')
        if key in ('CapabilityBoundingSet', 'AmbientCapabilities'):
            actual = actual.lower()
        if actual != value:
            raise AgentError(f'Incompatible systemd setting: {key}.')
    if str(dropin) not in fields.get('DropInPaths', '').split():
        raise AgentError('Agent override was not loaded.')
    if (any(fields.get(k) for k in hooks) or start.count('path=') != 1
            or f'path={binary} ; argv[]={binary} --config {config} ;' not in start):
        raise AgentError('Unexpected service commands.')


def running(service, binary, uid, gid, zone):
    pid = ctl('show', '--property=MainPID', '--value', service)
    if not pid.isdecimal() or int(pid) < 1:
        return False
    proc = Path('/proc') / pid
    try:
        if not (proc / 'exe').samefile(binary):
            return False
        status = (proc / 'status').read_text()
        fields = dict(line.split(':', 1) for line in status.splitlines() if ':' in line)
        # CAP_NET_RAW is bit 13. Check actual process credentials after exec.
        if (fields['Uid'].split() != [uid] * 4 or fields['Gid'].split() != [gid] * 4
                or set(fields['Groups'].split()) - {gid}
                or fields['NoNewPrivs'].strip() != '1'
                or any(int(fields[k], 16) != 1 << 13
                       for k in ('CapEff', 'CapPrm', 'CapBnd', 'CapAmb', 'CapInh'))):
            return False
        if zone == 'UTC' and b'TZ=UTC' not in (proc / 'environ').read_bytes().split(b'\0'):
            return False
    except (FileNotFoundError, ProcessLookupError):
        return False
    return pid == ctl('show', '--property=MainPID', '--value', service)


def replace(path, body):
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    tmp = Path(stream.name)
    try:
        with stream:
            stream.write(body)
        tmp.chmod(0o644)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def check_path(path, directory=False):
    info = path.lstat()
    if info.st_uid or info.st_mode & 0o022:
        raise AgentError('Unsafe systemd override permissions.')
    if directory:
        if not stat.S_ISDIR(info.st_mode):
            raise AgentError('Unsafe systemd directory.')
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o644:
        raise AgentError('Unsafe systemd override.')


def activate(unit, binary, config, uid, gid, zone):
    directory = Path(str(unit) + '.d')
    if not os.path.lexists(directory):
        directory.mkdir()
        directory.chmod(0o755)
    check_path(directory, directory=True)
    path = directory / '50-ferrylite-monitor.conf'
    desired = UTC if zone == 'UTC' else OPTIONS
    previous = None
    if os.path.lexists(path):
        check_path(path)
        previous = path.read_bytes()
        if previous not in (OPTIONS, UTC):
            raise AgentError('Unrecognized systemd override.')
    service = unit.name
    started = active = False
    try:
        if desired != previous:
            replace(path, desired)
        ctl('daemon-reload')
        check_unit(unit, binary, config, path)
        active = ctl('show', '--property=ActiveState', '--value', service) == 'active'
        if desired != previous or not active or not running(service, binary, uid, gid, zone):
            started = True
            ctl('restart', service)
        for _ in range(20):
            if running(service, binary, uid, gid, zone):
                break
            time.sleep(0.1)
        else:
            raise AgentError('Could not confirm monitor identity, CAP_NET_RAW or billing timezone.')
        ctl('is-active', '--quiet', service)
        ctl('enable', service)
    except BaseException:
        try:
            if started:
                ctl('stop', service)
        finally:
            if desired != previous and os.path.lexists(path):
                check_path(path)
                if path.read_bytes() == desired:
                    if previous is None:
                        path.unlink()
                    else:
                        replace(path, previous)
                    ctl('daemon-reload')
                    if started and active:
                        ctl('start', service)
        raise


if __name__ == '__main__':
    def interrupted(*_):
        raise InterruptedError

    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, interrupted)
    try:
        activate(Path(sys.argv[1]), *sys.argv[2:])
    except AgentError as exc:
        sys.exit(f'FerryLite monitor: {exc}')
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        sys.exit('FerryLite monitor: check systemd overrides, service status and CAP_NET_RAW support.')
PY_SERVICE
