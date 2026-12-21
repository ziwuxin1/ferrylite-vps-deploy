#!/usr/bin/env bash
# Run on the new VPS from a trusted FerryLite checkout.
set +x +v +a
set -euo pipefail
umask 077
ulimit -c 0
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
fail() { echo "FerryLite: $*" >&2; exit 1; }
usage() {
  echo 'bash scripts/deploy-here.sh [auto|IPv4 [PREFIX [LIMIT [DAY [up|sum]]]]]'
  echo 'bash scripts/deploy-here.sh --sync-only [PREFIX]'
}
case ${1:-} in
  --help|-h) usage; exit 0 ;;
  --sync-only|--sync-optional) (( $# <= 2 )) || { usage; exit 2; } ;;
  -*) usage; exit 2 ;;
  *) (( $# <= 5 )) || { usage; exit 2; } ;;
esac
[[ $EUID == 0 ]] || fail '请在新 VPS 上使用 root 运行。'
source /etc/os-release
# Keep existing Ubuntu nodes eligible for sync. install.sh checks fresh installs.
case "${ID:-}:${VERSION_ID:-}:$(uname -m)" in
  debian:13:x86_64) ;;
  ubuntu:24.04:x86_64|ubuntu:26.04:x86_64)
    [[ ${1:-} == --sync-only || ${1:-} == --sync-optional ]] || fail '新装需要 Debian 13 x86_64。' ;;
  *) fail '新装需要 Debian 13 x86_64。' ;;
esac
cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
sha256sum -c --strict --quiet SHA256SUMS || fail '请检查仓库是否完整。'
exec 8>/run/ferrylite-deploy-here.lock
flock -n 8 || fail '部署已在运行。'

prefix=${2:-VPS}
registration=/var/lib/ferrylite-registration
resume=0
if [[ ${1:-} == --sync-only && -f $registration/identity.json && -f $registration/registration.json &&
      -f $registration/agent.json && -f /etc/ferrylite-monitor/agent.json ]]; then
  resume=1
fi
credential=/run/credentials/ferrylite/komari-api-key
origin=/run/credentials/ferrylite/komari-host
[[ -t 0 || -e $credential ]] || fail '请用交互终端，或由系统提供临时 Komari 凭据。'
if [[ -e $origin || -L $origin || -e $credential || -L $credential ]]; then
  [[ -f $origin && -f $credential && ! -L $origin && ! -L $credential ]] || fail '请同时提供私有的监控地址和密钥文件。'
else
  unset komari_host
  IFS= read -r -p 'Komari HTTPS 域名（仅输入你自己的域名，直接回车跳过监控）: ' komari_host
  if [[ -z $komari_host ]]; then
    [[ ${1:-} == --sync-optional ]] || fail '未输入监控地址。'
    echo '已跳过监控接入。'
    exit 0
  fi
fi
units=$(systemctl list-unit-files --type=service --no-legend)
units+=$'\n'"$(systemctl list-units --all --type=service --plain --no-legend)"
if grep -Eiq '^[[:space:]]*komari[^[:space:]]*\.service' <<< "$units" ||
   { (( ! resume )) && grep -Eiq '^[[:space:]]*ferrylite-monitor\.service' <<< "$units"; }; then
  fail '已存在监控服务，停止注册。'
fi
for comm in /proc/[0-9]*/comm; do
  if IFS= read -r process 2>/dev/null < "$comm"; then
    case ${process,,} in
      komari*) fail '已存在监控进程。' ;;
      ferrylite-monit*) (( resume )) || fail '已存在监控进程。' ;;
    esac
  fi
done
for item in /etc/ferrylite-monitor /var/lib/ferrylite-monitor /usr/local/bin/ferrylite-monitor /opt/komari; do
  if (( resume )) && [[ $item != /opt/komari ]]; then continue; fi
  [[ ! -e $item && ! -L $item ]] || fail '已存在监控文件，请先核对现有节点。'
done

if [[ ${1:-auto} != --sync-only && ${1:-auto} != --sync-optional ]]; then
  if [[ -e $registration || -L $registration || -e /etc/student-proxy || -e /root/student-proxy.yaml ]] ||
     grep -Eq '^[[:space:]]*student-proxy\.service[[:space:]]' <<< "$units"; then
    fail '检测到已有部署。如仅需重试监控注册，请使用 --sync-only。'
  fi
  limit=${3:-}
  day=${4:-}
  if [[ -t 0 && -z $limit ]]; then read -r -p '月流量额度（例如 500GB、1.5TB）: ' limit; fi
  [[ -n $limit && $limit != 0 ]] || fail '监控同步需要非零额度。'
  [[ -n $day || -t 0 ]] || fail '请提供重置日。'
  bash install.sh --local-only "${1:-auto}" "$prefix" "$limit" "$day" "${5:-up}"
fi
[[ -x /usr/local/sbin/ferry-quota && -f /etc/student-proxy/config.json ]] ||
  fail '缺少已配置流量额度的 FerryLite 服务。'
systemctl is-active --quiet ferrylite-quota.timer || fail '流量计量器未运行。'

# The prompt runs in a pipeline subprocess. Never export its value or pass it
# to a program as an argument. A systemd credential is opened in Python.
read_key() {
  if [[ ! -e $credential && ! -L $credential ]]; then
    [[ -t 0 ]] || fail '需要交互终端。'
    unset api_key
    IFS= read -rs -p 'Komari API 密钥（不回显，仅用于本次同步）: ' api_key
    echo >&2
    builtin printf '%s\n%s\n' "$komari_host" "$api_key"
  fi
}

read_key | /usr/bin/python3 -IBS - sync --prefix "$prefix" "$resume" 3<&0 <<'PY_HERE'
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


def read_secret(path, host=False):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) not in (0o400, 0o600)):
            raise ValueError
        value = stream.read(4099)
    pattern = rb'[!-~]{3,270}(?:\r?\n)?' if host else rb'[!-~]{12,4096}(?:\r?\n)?'
    if not re.fullmatch(pattern, value):
        raise ValueError
    return io.StringIO(value.decode('ascii'))


def bind(monitor, machine, installation):
    if not re.fullmatch(rb'[0-9a-f]{32}', machine) or not re.fullmatch(rb'[0-9a-f]{48}', installation):
        raise ValueError
    identity = hashlib.sha256(machine + installation).hexdigest()
    directory = monitor.DIRECTORY
    with monitor._private_directory(directory):
        marker = directory / 'identity.json'
        if marker.exists():
            if json.loads(marker.read_bytes()) != identity:
                raise ValueError
        elif (directory / 'registration.json').exists() or (directory / 'agent.json').exists():
            raise ValueError
        else:
            monitor._save(marker, identity)


def install_agent(payload):
    subprocess.run(['bash', 'scripts/install-monitor-agent.sh'], input=payload, check=True)


if __name__ == '__main__':
    sys.path.insert(0, str(Path.cwd() / 'scripts'))
    import horizon
    import monitor
    monitor.DIRECTORY = Path('/var/lib/ferrylite-registration')
    credential = Path('/run/credentials/ferrylite/komari-api-key')
    try:
        if os.path.lexists(credential):
            hostname = read_secret(credential.with_name('komari-host'), host=True)
            sys.stdin = read_secret(credential)
        else:
            hostname = sys.stdin = os.fdopen(3)
        monitor.configure_host(hostname.readline(274).rstrip('\r\n'))
        bind(monitor, Path('/etc/machine-id').read_bytes().strip(),
             (monitor.STATE.parent / 'installation-id').read_bytes().strip())
        if sys.argv[4] == '1':
            expected = json.loads(monitor.agent_payload(monitor.DIRECTORY))
            if json.loads(Path('/etc/ferrylite-monitor/agent.json').read_bytes()) != expected:
                sys.exit('探针身份不匹配，未更新现有监控。')
        key = sys.stdin.readline(4098).rstrip('\r\n')
        state = json.loads(monitor.STATE.read_bytes())
        node = monitor.sync(state, monitor.DIRECTORY, key, sys.argv[3])
        install_agent(monitor.agent_payload(monitor.DIRECTORY))
        horizon.sync(key, node, monitor.DIRECTORY, state, lambda: json.loads(
            subprocess.check_output(['/usr/local/sbin/ferry-quota', 'report'], timeout=10)))
    except subprocess.SubprocessError:
        sys.exit('探针安装未完成，已保留本机配额。')
    except monitor.MonitorError as error:
        sys.exit(str(error))
    except (ValueError, OSError):
        sys.exit('请检查 HTTPS 域名、本机部署编号、注册记录和凭据权限，勿复制其他机器的注册文件。')
PY_HERE

echo '已核对 Komari 额度并启动本机探针。'
