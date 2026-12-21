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
/usr/bin/python3 - /var/lib/ferrylite-quota/state.json 3<&0 > "$tmp/agent.json" <<'PY_AGENT'
import json, os, re, sys
try:
    with os.fdopen(3) as source, open(sys.argv[1]) as state:
        agent, quota = json.load(source), json.load(state)
    day, nic = quota['day'], quota['nic']
    endpoint = agent['endpoint']
    if not isinstance(endpoint, str) or not endpoint.startswith('https://'):
        raise ValueError
    domain, sep, port = endpoint[8:].partition(':')
    if (len(domain) > 253 or '.' not in domain
            or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
                       for label in domain.split('.'))
            or (sep and (not re.fullmatch('[1-9][0-9]{0,4}', port) or int(port) > 65535))):
        raise ValueError
    if not (type(day) is int and 1 <= day <= 31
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
systemctl daemon-reload
systemctl enable --now "$name.service"
systemctl is-active --quiet "$name.service"
