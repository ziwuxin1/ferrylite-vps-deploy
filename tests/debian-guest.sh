#!/usr/bin/env bash
# Never run the destructive integration fixture outside our disposable guest.
set -euo pipefail
[[ $EUID == 0 && ${GITHUB_ACTIONS:-} == true && $PWD == /root/fixture ]] || exit 2
[[ $(cat /var/lib/cloud/data/instance-id) == ferry-test ]] || exit 2
source /etc/os-release
[[ $ID:$VERSION_ID == debian:13 && $(cat /proc/1/comm) == systemd ]] || exit 2
export PATH=/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-remove --no-install-recommends curl ca-certificates python3 iproute2 procps kmod diffutils >/dev/null
sha256sum -c SHA256SUMS

echo 'Stop before deployment if the system manager is unreachable'
bash -euo pipefail <<'TEST'
systemctl() { return 1; }
export -f systemctl
if bash scripts/setup-vps-3in1.sh 1.1.1.1 > check.txt 2>&1; then exit 1; fi
grep -Fq '无法连接 systemd 管理器' check.txt
test ! -e /etc/student-proxy/config.json
test ! -e /root/student-proxy.yaml
TEST

echo 'Exercise address selection and reject untrusted downloads'
bash install.sh --help
# Use the real launcher with network and download fixtures, without a TTY.
bash -euo pipefail <<'TEST'
ip() { printf '1: eth0 inet %s/24 scope global eth0\n' $ADDRESSES; }
curl() { echo 'Unexpected download' >&2; exit 90; }
export -f ip curl
for ADDRESSES in "10.0.0.1 100.64.0.3 224.0.0.1" "1.1.1.1 8.8.8.8"; do
  export ADDRESSES
  if bash install.sh > check.txt 2>&1; then exit 1; fi
  grep -q '无法交互输入' check.txt
done
if bash install.sh 192.168.0.1 > check.txt 2>&1; then exit 1; fi
grep -q '有效的公网' check.txt
curl() {
  while [[ $1 != -o ]]; do shift; done
  echo 'echo UNVERIFIED' > "$2"
}
export -f curl
if bash install.sh 1.1.1.1 > check.txt 2>&1; then exit 1; fi
grep -q 'SHA-256 校验失败' check.txt
if grep -q UNVERIFIED check.txt; then exit 1; fi
TEST

echo 'Install on a disposable VM with isolated service networking'
before=$(sysctl -n net.ipv4.tcp_congestion_control net.ipv4.tcp_rmem net.ipv4.tcp_wmem net.core.rmem_max net.core.wmem_max)
mkdir -p /run/systemd/system/student-proxy.service.d
printf '[Service]\nPrivateNetwork=yes\n' | tee /run/systemd/system/student-proxy.service.d/test.conf
# Only address discovery is simulated. Use the actual HTTPS downloads.
bash -eu <<'TEST'
ip() { printf '1: eth0 inet %s/24 scope global eth0\n' 10.0.0.2 1.1.1.1; }
export -f ip
TZ=America/Los_Angeles FERRY_USED=18.5GB FERRY_QUOTA_TZ=UTC bash install.sh auto VPS 2TB 15 </dev/null
TEST
systemctl is-active --quiet student-proxy
systemctl stop student-proxy
test -x /usr/local/sbin/ferry-net
test ! -e /etc/sysctl.d/95-ferry-net.conf
test "$before" = "$(sysctl -n net.ipv4.tcp_congestion_control net.ipv4.tcp_rmem net.ipv4.tcp_wmem net.core.rmem_max net.core.wmem_max)"
echo "Testing network trial, save and rollback in the guest"
ferry-net check
ferry-net apply --mode both --mbps 500 --rtt 160
test "$(sysctl -n net.ipv4.tcp_congestion_control)" = bbr
test ! -e /etc/sysctl.d/95-ferry-net.conf
ferry-net save
test -f /etc/sysctl.d/95-ferry-net.conf
ferry-net rollback
test ! -e /etc/sysctl.d/95-ferry-net.conf
test "$before" = "$(sysctl -n net.ipv4.tcp_congestion_control net.ipv4.tcp_rmem net.ipv4.tcp_wmem net.core.rmem_max net.core.wmem_max)"

echo 'Check calibrated usage, UTC billing and the private usage card'
check_quota() {
  TZ=America/Los_Angeles /usr/bin/python3 -IBS - "$1" <<'PY'
from datetime import datetime, timezone
import fcntl, json, os, subprocess, sys
from pathlib import Path

path = Path('/var/lib/ferrylite-quota/state.json')
fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
fcntl.flock(fd, fcntl.LOCK_EX)
state = json.loads(path.read_text())
initial = int(sys.argv[1])
assert (state['limit'], state['day'], state['mode']) == (2 * 10**12, 15, 'up')
assert state['timezone'] == 'UTC' and state['initial_used'] == initial
# Within this single boot, additional usage cannot exceed all bytes sent by the NIC.
assert initial <= state['tx'] <= initial + state['last_tx']
reset = datetime.fromtimestamp(state['next_reset'], timezone.utc)
assert reset.day == 15 and reset.hour == reset.minute == reset.second == 0
status = subprocess.check_output(['/usr/local/sbin/ferry-quota', 'status'], text=True)
assert f"已用 {state['tx']:,} / {state['limit']:,} 字节" in status
assert f"剩余 {state['limit'] - state['tx']:,} 字节" in status
assert f"下次重置 {reset:%Y-%m-%d %H:%M:%S} UTC" in status
os.close(fd)
PY
}
# The integration test compares Nikki's authenticated header to the locked TX
# counters both before forcing the limit and after the timer resets the period.
check_quota 18500000000
env GITHUB_ACTIONS=true bash tests/quota-integration.sh
check_quota 0

echo 'Install management CLI and test agent with no external network'
bash scripts/install-controller.sh
/usr/local/sbin/ferry-deploy --help
bash -euo pipefail <<'TEST'
mkdir -p /run/systemd/system/ferrylite-monitor.service.d
printf '[Service]\nPrivateNetwork=yes\n' > /run/systemd/system/ferrylite-monitor.service.d/test.conf
systemctl daemon-reload
install_agent() {
  /usr/bin/python3 -IBS - <<'PY' | bash scripts/install-monitor-agent.sh
from pathlib import Path
import json
state = json.loads(Path('/var/lib/ferrylite-quota/state.json').read_text())
print(json.dumps(dict(token='temporary-test-fixture', month_rotate=state['day'],
                      include_nics=state['nic'], disable_web_ssh=True,
                      disable_auto_update=True, endpoint='https://monitor.example.invalid')))
PY
}
install_agent
trap 'systemctl stop ferrylite-monitor' EXIT
sleep 3
test "$(systemctl show -p PrivateNetwork --value ferrylite-monitor)" = yes
systemctl is-active --quiet ferrylite-monitor
pid=$(systemctl show -p MainPID --value ferrylite-monitor)
/usr/bin/python3 -IBS - "$pid" <<'PY'
import json, os, pwd, stat, sys
from pathlib import Path

proc = Path('/proc') / sys.argv[1]
agent = pwd.getpwnam('ferrylite-monitor')
assert agent.pw_uid != 0 and agent.pw_gid != 0
assert (proc / 'exe').samefile('/usr/local/bin/ferrylite-monitor')
assert 'security.capability' not in os.listxattr('/usr/local/bin/ferrylite-monitor')
fields = dict(line.split(':', 1) for line in (proc / 'status').read_text().splitlines())
assert fields['Uid'].split() == [str(agent.pw_uid)] * 4
assert fields['Gid'].split() == [str(agent.pw_gid)] * 4
assert fields['NoNewPrivs'].strip() == '1'
for key in ('CapEff', 'CapBnd', 'CapPrm', 'CapInh', 'CapAmb'):
    assert int(fields[key], 16) == 1 << 13  # CAP_NET_RAW only
assert b'TZ=UTC' in (proc / 'environ').read_bytes().split(b'\0')
config = Path('/etc/ferrylite-monitor/agent.json')
info = config.stat()
assert (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (0, agent.pw_gid, 0o640)
assert json.loads(config.read_text())['month_rotate'] == 15
PY

echo 'Test raw ICMP on loopback with the installed service permissions'
properties=()
for key in User Group NoNewPrivileges CapabilityBoundingSet AmbientCapabilities PrivateNetwork; do
  properties+=("--property=$(systemctl show -p "$key" ferrylite-monitor)")
done
systemd-run --quiet --wait --pipe --collect "${properties[@]}" /usr/bin/python3 -IBS - <<'PY'
import socket

# Echo identifier and sequence are both 1. Each header includes its checksum.
request = bytes.fromhex('0800 f7fd 0001 0001')
reply = bytes.fromhex('0000 fffd 0001 0001')
with socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_ICMP) as sock:
    sock.settimeout(3)
    sock.sendto(request, ('127.0.0.1', 0))
    for _ in range(2):  # Linux may also deliver the outbound echo to the socket.
        packet, peer = sock.recvfrom(1024)
        if peer[0] == '127.0.0.1' and packet[(packet[0] & 15) * 4:] == reply:
            break
    else:
        raise AssertionError('No matching loopback ICMP reply')
PY

echo 'Reusing an identical agent configuration must not restart the process'
install_agent
test "$(systemctl show -p MainPID --value ferrylite-monitor)" = "$pid"
systemctl is-active --quiet ferrylite-monitor
TEST

echo 'Verify generated client and server settings without printing secrets'
/usr/bin/python3 - <<'PY'
import json, pathlib, yaml
path = pathlib.Path('/root/student-proxy.yaml')
assert path.stat().st_mode & 0o777 == 0o600
client = yaml.safe_load(path.read_text())
server = json.loads(pathlib.Path('/etc/student-proxy/config.json').read_text())
selector = next(g for g in client['proxy-groups'] if g['name'] == 'VPS')
nodes = {n['name']: n for n in client['proxies']}
main, hy2, ss = [nodes[name] for name in selector['proxies']]
assert [main['type'], hy2['type'], ss['type']] == ['vless', 'hysteria2', 'ss']
assert main['name'] == 'VPS-Reality-XUDP'
assert all(n['server'] == '1.1.1.1' for n in nodes.values())
assert all(n['udp'] is True for n in nodes.values())
assert main['network'] == 'tcp' and main['packet-encoding'] == 'xudp'
inbound = next(i for i in server['inbounds'] if i['type'] == 'vless')
assert main['port'] == inbound['listen_port'] == 34443
assert main['flow'] == inbound['users'][0]['flow'] == 'xtls-rprx-vision'
assert main['uuid'] == inbound['users'][0]['uuid']
PY

echo 'Check repeat-install protection'
if bash install.sh > repeat.txt 2>&1; then exit 1; fi
grep -q '已有安装' repeat.txt
if bash scripts/setup-vps-3in1.sh 1.1.1.1 TEST > repeat.txt; then exit 1; fi
grep -q 'Existing installation found' repeat.txt
