#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
export LC_ALL=C
trap 'echo "Setup stopped at line $LINENO. Send only the error message, not configuration contents." >&2' ERR

[[ $EUID -eq 0 ]] || { echo 'Run as root'; exit 1; }
source /etc/os-release
case "${ID:-}:${VERSION_ID:-}:$(uname -m)" in
  debian:13:x86_64) ;;
  *) echo 'This script requires Debian 13 on x86_64' >&2; exit 1 ;;
esac

# Keep the boot defaults separate from ferry-net's optional 95-* trial.
# Use the same lock so a trial can never be captured as the new baseline.
configure_buffers() (
  if [[ -e /.dockerenv || -e /run/.containerenv ]] || systemd-detect-virt --container --quiet; then
    echo '请在独立 Debian 13 虚拟机上设置网络缓冲区。' >&2
    exit 1
  fi
  local state=/var/lib/ferry-net
  [[ ! -L $state ]] || { echo '网络工具状态目录不能是符号链接。' >&2; exit 1; }
  mkdir -p -- "$state"
  [[ $(stat -c '%u:%a' "$state") == 0:700 ]] || { echo '请检查网络工具状态目录权限。' >&2; exit 1; }
  exec 9<"$state"
  flock -n 9 || { echo '另一个网络工具正在运行，请稍后重试。' >&2; exit 1; }
  /usr/bin/python3 -I - <<'PY_BUFFERS'
from pathlib import Path
import os, sys, tempfile

conf = Path('/etc/sysctl.d/90-ferrylite-tcp.conf')
if os.path.lexists('/var/lib/ferry-net/active') or os.path.lexists(conf.with_name('95-ferry-net.conf')):
    raise SystemExit('已有 ferry-net 调优记录，请先核对 ferry-net check。原设置已保留。')

keys = ('net.core.rmem_max', 'net.core.wmem_max', 'net.ipv4.tcp_rmem', 'net.ipv4.tcp_wmem')
paths = {key: Path('/proc/sys', *key.split('.')) for key in keys}

def read(key):
    fields = paths[key].read_text().split()
    if len(fields) != (3 if key.startswith('net.ipv4.') else 1) or not all(v.isdecimal() for v in fields):
        raise SystemExit(f'无法识别 {key} 的当前值。')
    return ' '.join(fields)

before = {key: read(key) for key in keys}
target = {}
for key, value in before.items():
    fields = value.split()
    # Preserve custom TCP minima, initial values and any larger limits.
    fields[-1] = str(max(int(fields[-1]), 64 * 1024 * 1024))
    target[key] = ' '.join(fields)
data = '# FerryLite TCP buffers\n' + ''.join(f'{k} = {v}\n' for k, v in target.items())
existing = os.path.lexists(conf)
if existing and (conf.is_symlink() or not conf.is_file() or conf.read_bytes() != data.encode()):
    raise SystemExit(f'{conf} 与目标配置不同，未覆盖。')

changed = []
try:
    for key in keys:
        if before[key] != target[key]:
            changed.append(key)
            paths[key].write_text(target[key] + '\n')
        if read(key) != target[key]:
            raise SystemExit(f'{key} 回读校验失败。')
    # Even a machine with matching runtime values may lack a boot file.
    if not existing:
        with tempfile.NamedTemporaryFile(dir=conf.parent) as tmp:
            tmp.write(data.encode())
            tmp.flush()
            os.chmod(tmp.name, 0o644)
            os.link(tmp.name, conf)
except BaseException:
    for key in reversed(changed):
        try:
            if read(key) == target[key]:
                paths[key].write_text(before[key] + '\n')
        except (OSError, SystemExit) as error:
            print(f'请手动核对 {key}，恢复失败 {error}', file=sys.stderr)
    raise
print(f'四项网络缓冲区上限已设为至少 64 MiB，已保存到 {conf}。')
PY_BUFFERS
)

if [[ ${1:-} == --buffers-only ]]; then
  (( $# == 1 )) || { echo '--buffers-only 不接受其他参数。' >&2; exit 2; }
  # Existing deployments already have Python, flock and systemd.
  [[ -d /run/systemd/system && $(< /proc/1/comm) == systemd ]] || { echo '需要正在运行的 systemd。' >&2; exit 1; }
  configure_buffers
  exit 0
fi
if [[ -e /etc/student-proxy/config.json || -e /root/student-proxy.yaml || -e /etc/systemd/system/student-proxy.service ]]; then
  echo 'Existing installation found; stopped to preserve its configuration.'
  exit 1
fi

# Both the verified online installer and a standalone upload use this preflight.
# Install missing packages without replacing another init system or rebooting.
apt_updated=0
prepare_system() {
  local -a missing=()
  command -v curl >/dev/null || missing+=(curl)
  [[ -s /etc/ssl/certs/ca-certificates.crt ]] || missing+=(ca-certificates)
  [[ -x /usr/bin/python3 ]] || missing+=(python3)
  # Minimal images may omit the tools used for service users and monitor retries.
  command -v useradd >/dev/null || missing+=(passwd)
  command -v flock >/dev/null || missing+=(util-linux)
  command -v cmp >/dev/null || missing+=(diffutils)
  if [[ ! -x /usr/lib/systemd/systemd ]] || ! command -v systemctl >/dev/null; then
    missing+=(systemd)
  fi
  if [[ ! -e /sbin/init && ! -L /sbin/init && ! -e /.dockerenv && ! -e /run/.containerenv ]]; then
    missing+=(systemd-sysv)
  fi
  if (( ${#missing[@]} )); then
    echo "正在安装缺少的依赖 ${missing[*]}"
    apt-get update
    apt_updated=1
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-remove --no-install-recommends "${missing[@]}"
  fi

  if [[ ! -d /run/systemd/system || $(< /proc/1/comm) != systemd ]]; then
    echo 'systemd 未作为 PID 1 运行，尚未创建代理配置。' >&2
    if [[ -e /.dockerenv || -e /run/.containerenv ]] || systemd-detect-virt --container --quiet; then
      echo '当前容器未启动 systemd。请使用以 systemd 启动的 Debian 13 VPS。' >&2
    elif [[ /sbin/init -ef /usr/lib/systemd/systemd ]]; then
      echo '请确认 VPS 能以 systemd 启动，手动重启后重新执行原命令。脚本不会自动重启。' >&2
    else
      echo '请先确认 VPS 的启动方式支持 systemd。脚本不会替换已有的 init。' >&2
    fi
    exit 1
  fi
  if ! systemctl show --property=Version --value >/dev/null; then
    echo '无法连接 systemd 管理器，请检查 systemctl status 后重试。' >&2
    exit 1
  fi
}
prepare_system

# Usage: bash setup-vps-3in1.sh PUBLIC_IPV4 [NODE_NAME_PREFIX [LIMIT [DAY [up|sum]]]]
# Fresh x86_64 VPS running Debian 13.
(( $# <= 5 )) || { echo 'Too many arguments' >&2; exit 2; }
PROXY_SERVER_IP="${1:-}"
PROXY_NODE_PREFIX="${2:-VPS}"
if [[ -z "$PROXY_SERVER_IP" ]]; then
  read -r -p 'VPS public IPv4: ' PROXY_SERVER_IP
fi
export PROXY_SERVER_IP PROXY_NODE_PREFIX
# Use the distro interpreter for python3-yaml, including on minimal images.
/usr/bin/python3 - <<'CHECK_INPUT'
import ipaddress, os
try:
    ip = ipaddress.IPv4Address(os.environ['PROXY_SERVER_IP'])
except ValueError:
    raise SystemExit('Enter the public IPv4 assigned to this VPS.')
if not ip.is_global:
    raise SystemExit('A public IPv4 address is required.')
name = os.environ['PROXY_NODE_PREFIX']
if not name.strip() or len(name) > 48 or any(ord(c) < 32 or c == ',' for c in name):
    raise SystemExit('Node name must be 1-48 characters with no commas or control characters.')
CHECK_INPUT

limit=${3:-}
day=${4:-}
mode=${5:-up}
if [[ -z $limit && -t 0 ]]; then
  read -r -p '每月流量额度（如 500GB、1.5TB，默认单位 GB，0 关闭限额）: ' limit
  [[ -n $limit ]] || { echo '请填写额度，或明确输入 0。' >&2; exit 2; }
fi
# Preserve pre-quota non-interactive calls. Never infer unlimited from a bad date.
limit=${limit:-0}
if [[ $limit == 0 && $# -gt 3 ]]; then echo '不限流量时无需重置日。' >&2; exit 2; fi
if [[ $limit != 0 && -z $day && -t 0 ]]; then
  read -r -p '每月几号重置（1-31）: ' day
  if [[ ! -v FERRY_USED ]]; then
    read -r -p '官网本期已用计费流量（重装填已用量，如 18.5GB，新机回车为 0）: ' FERRY_USED
  fi
  if [[ ! -v FERRY_QUOTA_TZ ]]; then
    read -r -p "计费时区（UTC 或 local，回车为服务器本地 $(date +%Z)）: " FERRY_QUOTA_TZ
  fi
fi
export FERRY_LIMIT="$limit"
if [[ $limit != 0 ]]; then
  export FERRY_USED="${FERRY_USED:-0}" FERRY_QUOTA_TZ="${FERRY_QUOTA_TZ:-local}"
  [[ -n $day ]] || { echo '启用限额需要重置日。' >&2; exit 2; }
  for path in /var/lib/ferrylite-quota /usr/local/sbin/ferry-quota /etc/systemd/system/ferrylite-{quota,usage,snapshot}.*; do
    if [[ -e $path || -L $path ]]; then echo '检测到已有流量配置，已停止。' >&2; exit 1; fi
  done
  if getent passwd ferrylite-quota >/dev/null || getent group ferrylite-quota >/dev/null; then
    echo '流量计量用户或组已存在，已停止。' >&2; exit 1
  fi
fi

/usr/bin/python3 - <<'CHECK_PORTS'
import os, socket
sockets=[]
try:
    if os.environ['FERRY_LIMIT'] != '0':
        s = socket.socket()
        sockets.append(s)
        s.bind(('127.0.0.1', 39119))
    for port,kind in [(443,socket.SOCK_DGRAM),(24443,socket.SOCK_STREAM),(24443,socket.SOCK_DGRAM),(34443,socket.SOCK_STREAM)]:
        s=socket.socket(socket.AF_INET,kind)
        sockets.append(s)
        s.bind(('0.0.0.0',port))
except OSError:
    raise SystemExit('A required port is already occupied; installation stopped.')
finally:
    for s in sockets: s.close()
CHECK_PORTS

if (( ! apt_updated )); then apt-get update; fi
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-remove --no-install-recommends \
  openssl python3-yaml tar gzip iproute2
TASK_TMP=$(mktemp -d /tmp/student-proxy.XXXXXXXX)
trap 'rm -rf -- "$TASK_TMP"' EXIT

if [[ $limit != 0 ]]; then
  quota_revision=22c4e8cbf6ba14a54a379317c66c7c0bdccdc304
  quota_sha=2b698dd27a835b674dd2889ecc126c8af1b6e810144b8c78704462ab523c9708
  curl -qfsSL --proto '=https' --retry 3 --retry-connrefused --connect-timeout 15 --max-time 90 \
    -o "$TASK_TMP/quota.py" "https://raw.githubusercontent.com/ziwuxin1/ferrylite-vps-deploy/$quota_revision/scripts/quota.py"
  printf '%s  %s\n' "$quota_sha" "$TASK_TMP/quota.py" | sha256sum -c -
  /usr/bin/python3 "$TASK_TMP/quota.py" validate "$limit" "$day" "$mode"
fi

# Resolve once so a new release during download cannot change the URL or checksum.
echo '正在查询 sing-box 官方最新稳定版…'
curl -qfsSL --proto '=https' --retry 3 --retry-connrefused --connect-timeout 15 --max-time 60 \
  -H 'Accept: application/vnd.github+json' -H 'Cache-Control: no-cache' \
  -o "$TASK_TMP/release.json" https://api.github.com/repos/SagerNet/sing-box/releases/latest || {
  echo '无法查询 sing-box 最新稳定版，请检查 GitHub API 连接及请求限额。' >&2
  exit 1
}
release=$(/usr/bin/python3 - "$TASK_TMP/release.json" <<'PY_RELEASE'
import json, re, sys

try:
    with open(sys.argv[1], encoding='utf-8') as src:
        release = json.load(src)
except (OSError, ValueError):
    raise SystemExit('Invalid GitHub release response.')

if not isinstance(release, dict) or release.get('draft') is not False or release.get('prerelease') is not False:
    raise SystemExit('Expected a published stable sing-box release.')
tag = release.get('tag_name')
if not isinstance(tag, str) or not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', tag):
    raise SystemExit('Invalid stable sing-box version.')
name = f'sing-box-{tag[1:]}-linux-amd64.tar.gz'
url = f'https://github.com/SagerNet/sing-box/releases/download/{tag}/{name}'
assets = release.get('assets')
if not isinstance(assets, list):
    raise SystemExit('Missing sing-box release assets.')
matches = [a for a in assets if isinstance(a, dict) and a.get('name') == name]
if len(matches) != 1 or matches[0].get('state') != 'uploaded' or matches[0].get('browser_download_url') != url:
    raise SystemExit(f'Expected one official {name} download.')
digest = matches[0].get('digest')
if not isinstance(digest, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
    raise SystemExit(f'Missing or invalid SHA-256 for {name}.')
print(tag[1:], digest[7:])
PY_RELEASE
)
read -r version checksum <<< "$release"
package="sing-box-$version-linux-amd64"
echo "正在下载 sing-box v$version (Linux amd64)…"
curl -qfsSL --proto '=https' --retry 3 --retry-connrefused --connect-timeout 20 --max-time 240 \
  -o "$TASK_TMP/sing-box.tar.gz" \
  "https://github.com/SagerNet/sing-box/releases/download/v$version/$package.tar.gz"
printf '%s  %s\n' "$checksum" "$TASK_TMP/sing-box.tar.gz" | sha256sum -c - || {
  echo 'sing-box 发行包 SHA-256 校验失败，已停止安装。' >&2
  exit 1
}
tar -xzf "$TASK_TMP/sing-box.tar.gz" -C "$TASK_TMP" "$package/sing-box"
configure_buffers
install -d -m 755 /usr/local/lib/student-proxy
install -m 755 "$TASK_TMP/$package/sing-box" /usr/local/lib/student-proxy/sing-box
install -d -m 700 /etc/student-proxy
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -noenc -sha256 -days 825 \
  -subj '/CN=student-proxy.invalid' \
  -addext "subjectAltName=DNS:student-proxy.invalid,IP:${PROXY_SERVER_IP}" \
  -keyout /etc/student-proxy/hy2-key.pem -out /etc/student-proxy/hy2-cert.pem

/usr/bin/python3 - <<'PY_CONFIG'
import base64, hashlib, json, os, pathlib, secrets, ssl, subprocess, uuid
import yaml

root = pathlib.Path(os.environ.get('PROXY_CONFIG_DIR', '/etc/student-proxy')).resolve()
output = pathlib.Path(os.environ.get('PROXY_CLIENT_FILE', '/root/student-proxy.yaml')).resolve()
binary = os.environ.get('PROXY_BINARY', '/usr/local/lib/student-proxy/sing-box')
server_ip = os.environ['PROXY_SERVER_IP']
node_prefix = os.environ['PROXY_NODE_PREFIX']
cert, key = root / 'hy2-cert.pem', root / 'hy2-key.pem'
pair = dict(line.split(':', 1) for line in subprocess.check_output(
    [binary, 'generate', 'reality-keypair'], text=True).splitlines() if ':' in line)
private, public = pair['PrivateKey'].strip(), pair['PublicKey'].strip()
sid = secrets.token_hex(8)
hy_password = secrets.token_urlsafe(32)
ss_password = base64.b64encode(secrets.token_bytes(16)).decode()
user_uuid = str(uuid.uuid4())
fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()

config = {
    'log': {'level': 'warn', 'timestamp': True},
    'dns': {'servers': [{'type': 'udp', 'tag': 'resolver', 'server': '1.1.1.1'}]},
    'inbounds': [
        {'type': 'hysteria2', 'tag': 'hy2-in', 'listen': '0.0.0.0', 'listen_port': 443,
         'users': [{'name': 'shared', 'password': hy_password}], 'ignore_client_bandwidth': True,
         'tls': {'enabled': True, 'alpn': ['h3'], 'certificate_path': str(cert), 'key_path': str(key)}},
        {'type': 'shadowsocks', 'tag': 'ss-in', 'listen': '0.0.0.0', 'listen_port': 24443,
         'method': '2022-blake3-aes-128-gcm', 'password': ss_password},
        {'type': 'vless', 'tag': 'reality-in', 'listen': '0.0.0.0', 'listen_port': 34443,
         'users': [{'name': 'shared', 'uuid': user_uuid, 'flow': 'xtls-rprx-vision'}],
         'tls': {'enabled': True, 'server_name': 'www.microsoft.com',
                 'reality': {'enabled': True, 'private_key': private, 'short_id': [sid],
                             'handshake': {'server': 'www.microsoft.com', 'server_port': 443}}}}
    ],
    'outbounds': [{'type': 'direct', 'tag': 'direct'}],
    'route': {'default_domain_resolver': 'resolver', 'final': 'direct'}
}
(root / 'config.json').write_text(json.dumps(config, indent=2) + '\n')

# The first entry is the default for a fresh Mihomo selector.
nodes = [
    {'name': f'{node_prefix}-Reality-XUDP', 'type': 'vless', 'server': server_ip, 'port': 34443,
     'uuid': user_uuid, 'network': 'tcp', 'tls': True, 'udp': True, 'packet-encoding': 'xudp',
     'flow': 'xtls-rprx-vision', 'servername': 'www.microsoft.com', 'client-fingerprint': 'chrome',
     'reality-opts': {'public-key': public, 'short-id': sid}},
    {'name': f'{node_prefix}-HY2-TCP+UDP', 'type': 'hysteria2', 'server': server_ip, 'port': 443,
     'password': hy_password, 'sni': 'student-proxy.invalid', 'skip-cert-verify': False,
     'fingerprint': fingerprint, 'alpn': ['h3'], 'udp': True},
    {'name': f'{node_prefix}-SS2022-TCP+UDP', 'type': 'ss', 'server': server_ip, 'port': 24443,
     'cipher': '2022-blake3-aes-128-gcm', 'password': ss_password, 'udp': True}
]
local_domains = ['localhost', '+.localhost', '+.lan', '+.local', '+.internal', '+.home.arpa']
rules = ['DOMAIN,localhost,DIRECT']
rules += [f'DOMAIN-SUFFIX,{d},DIRECT' for d in ['localhost', 'lan', 'local', 'internal', 'home.arpa']]
rules += [f'IP-CIDR,{n},DIRECT,no-resolve' for n in
          ['127.0.0.0/8', '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '169.254.0.0/16', '100.64.0.0/10']]
rules += ['IP-CIDR6,::1/128,DIRECT,no-resolve', 'IP-CIDR6,fc00::/7,DIRECT,no-resolve',
          'IP-CIDR6,fe80::/10,DIRECT,no-resolve', 'IP-CIDR6,::/0,REJECT,no-resolve']
for process in ['p4v.exe', 'p4.exe', 'p4vc.exe', 'p4v', 'p4', 'p4vc', 'P4V']:
    rules += [f'PROCESS-NAME,{process},P4', f'PROCESS-NAME,{process},REJECT']
for process in ['ChatGPT.exe', 'Codex.exe', 'codex.exe', 'Claude.exe', 'claude.exe']:
    rules += [f'PROCESS-NAME,{process},VPS', f'PROCESS-NAME,{process},REJECT']
for domain in ['chatgpt.com', 'openai.com', 'oaistatic.com', 'oaiusercontent.com', 'claude.ai',
               'claude.com', 'anthropic.com', 'claudeusercontent.com', 'github.com',
               'githubusercontent.com', 'githubassets.com', 'github.io']:
    rules += [f'DOMAIN-SUFFIX,{domain},VPS', f'DOMAIN-SUFFIX,{domain},REJECT']
rules += ['RULE-SET,cn-domain,DIRECT', 'RULE-SET,cn-ip,DIRECT,no-resolve', 'MATCH,VPS', 'MATCH,REJECT']
client = {
    'mixed-port': 7897, 'allow-lan': False, 'bind-address': '127.0.0.1', 'mode': 'rule',
    'log-level': 'info', 'ipv6': False, 'find-process-mode': 'always',
    'unified-delay': True, 'tcp-concurrent': True,
    'profile': {'store-selected': True, 'store-fake-ip': True},
    'dns': {
        'enable': True, 'listen': '127.0.0.1:1053', 'ipv6': False,
        'enhanced-mode': 'fake-ip', 'fake-ip-range': '198.18.0.1/16',
        'fake-ip-filter': local_domains + ['dns.msftncsi.com', 'www.msftncsi.com', 'www.msftconnecttest.com'],
        'use-hosts': True, 'use-system-hosts': True, 'respect-rules': False,
        'default-nameserver': ['223.5.5.5', '119.29.29.29'], 'proxy-server-nameserver': ['223.5.5.5'],
        'nameserver': ['https://1.1.1.1/dns-query#VPS', 'https://8.8.8.8/dns-query#VPS'],
        'direct-nameserver': ['223.5.5.5', '119.29.29.29'], 'direct-nameserver-follow-policy': True,
        'nameserver-policy': {d: 'system' for d in local_domains}
    },
    'tun': {'enable': True, 'stack': 'system', 'auto-route': True, 'auto-detect-interface': True,
            'strict-route': True, 'dns-hijack': ['any:53', 'tcp://any:53'], 'mtu': 1500,
            'route-exclude-address': ['10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16']},
    'proxies': nodes,
    'proxy-groups': [{'name': 'VPS', 'type': 'select', 'proxies': [n['name'] for n in nodes]},
                     {'name': 'P4', 'type': 'select', 'proxies': ['VPS', 'DIRECT']}],
    'rule-providers': {
        'cn-domain': {'type': 'http', 'behavior': 'domain', 'format': 'mrs', 'interval': 86400,
                      'url': 'https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/meta/geo/geosite/cn.mrs',
                      'path': './ruleset/cn-domain.mrs', 'proxy': 'VPS'},
        'cn-ip': {'type': 'http', 'behavior': 'ipcidr', 'format': 'mrs', 'interval': 86400,
                  'url': 'https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/meta/geo/geoip/cn.mrs',
                  'path': './ruleset/cn-ip.mrs', 'proxy': 'VPS'}
    },
    'rules': rules
}
if os.environ.get('FERRY_LIMIT', '0') != '0':
    token = secrets.token_hex(32)
    (root / 'usage-token').write_text(token + '\n')
    # Tunnel a read-only usage request over this machine's own Reality node.
    # Keep all three static routes usable independently of the monitor.
    client['proxy-providers'] = {
        node_prefix + ' · 月流量': {
            'type': 'http', 'url': 'http://127.0.0.1:39119/quota',
            'proxy': nodes[0]['name'], 'interval': 300,
            'header': {'Authorization': ['Bearer ' + token]},
            'path': './proxy_providers/ferry-' + token[:12] + '.yaml',
            'health-check': {'enable': False}
        }
    }
output.write_text('# Shared private configuration. Keep this file private.\n' +
                  yaml.safe_dump(client, allow_unicode=True, sort_keys=False), encoding='utf-8')
output.chmod(0o600)
print('Created one shared client configuration. Credentials are not displayed.')
PY_CONFIG

/usr/local/lib/student-proxy/sing-box check -c /etc/student-proxy/config.json
if ! getent passwd student-proxy >/dev/null; then
  useradd --system --user-group --home-dir /var/lib/student-proxy --shell /usr/sbin/nologin student-proxy
fi
install -d -m 750 -o student-proxy -g student-proxy /var/lib/student-proxy
chown root:student-proxy /etc/student-proxy
chmod 750 /etc/student-proxy
chown root:student-proxy /etc/student-proxy/config.json /etc/student-proxy/hy2-key.pem /etc/student-proxy/hy2-cert.pem
chmod 640 /etc/student-proxy/config.json /etc/student-proxy/hy2-key.pem /etc/student-proxy/hy2-cert.pem

cat > /etc/systemd/system/student-proxy.service <<'SERVICE'
[Unit]
Description=Shared student proxy
Wants=network-online.target
After=network-online.target
[Service]
User=student-proxy
Group=student-proxy
WorkingDirectory=/var/lib/student-proxy
ExecStart=/usr/local/lib/student-proxy/sing-box run -c /etc/student-proxy/config.json
Restart=on-failure
RestartSec=5
LimitNOFILE=65536
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/var/lib/student-proxy
PrivateTmp=true
UMask=0077
[Install]
WantedBy=multi-user.target
SERVICE
chmod 644 /etc/systemd/system/student-proxy.service
if [[ $limit != 0 ]]; then
  useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin ferrylite-quota
  install -d -m 2750 -g ferrylite-quota /var/lib/ferrylite-quota
  openssl rand -hex 24 > /var/lib/ferrylite-quota/installation-id
  install -m 0640 -g ferrylite-quota /etc/student-proxy/usage-token /var/lib/ferrylite-quota/usage-token
  install -m 0755 "$TASK_TMP/quota.py" /usr/local/lib/student-proxy/quota.py
  ln -s /usr/local/lib/student-proxy/quota.py /usr/local/sbin/ferry-quota
  /usr/local/sbin/ferry-quota init "$limit" "$day" "$PROXY_SERVER_IP" "$mode"
  install -d -m 0755 /etc/systemd/system/student-proxy.service.d
  cat > /etc/systemd/system/student-proxy.service.d/50-quota.conf <<'GATE'
[Unit]
Requires=ferrylite-quota.timer ferrylite-snapshot.service
After=ferrylite-snapshot.service
[Service]
SupplementaryGroups=ferrylite-quota
ExecCondition=/usr/local/sbin/ferry-quota allow
GATE
  cat > /etc/systemd/system/ferrylite-snapshot.service <<'SNAPSHOT'
[Unit]
Description=Persist final FerryLite counters on shutdown
After=network-online.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/ferry-quota save
ExecStop=/usr/local/sbin/ferry-quota save
[Install]
WantedBy=multi-user.target
SNAPSHOT
  cat > /etc/systemd/system/ferrylite-quota.service <<'METER'
[Unit]
Description=Check FerryLite monthly usage
After=network-online.target
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/ferry-quota tick
UMask=0027
METER
  cat > /etc/systemd/system/ferrylite-quota.timer <<'TIMER'
[Unit]
Description=Meter FerryLite traffic every five seconds
[Timer]
OnActiveSec=5s
OnUnitActiveSec=5s
AccuracySec=250ms
[Install]
WantedBy=timers.target
TIMER
  cat > /etc/systemd/system/ferrylite-usage.service <<'USAGE'
[Unit]
Description=Private FerryLite traffic card
After=network.target
[Service]
User=ferrylite-quota
Group=ferrylite-quota
ExecStart=/usr/local/sbin/ferry-quota serve
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
RestrictAddressFamilies=AF_INET
[Install]
WantedBy=multi-user.target
USAGE
  chmod 0644 /etc/systemd/system/student-proxy.service.d/50-quota.conf \
    /etc/systemd/system/ferrylite-{snapshot,quota,usage}.service /etc/systemd/system/ferrylite-quota.timer
fi
if command -v ufw >/dev/null && ufw status | grep -q '^Status: active'; then
  ufw allow 443/udp
  ufw allow 24443/tcp
  ufw allow 24443/udp
  ufw allow 34443/tcp
fi
systemctl daemon-reload
if [[ $limit != 0 ]]; then
  systemctl enable --now ferrylite-snapshot.service ferrylite-quota.timer ferrylite-usage.service
  /usr/local/sbin/ferry-quota status
fi
systemctl enable --now student-proxy
sleep 2
systemctl is-active --quiet student-proxy
if [[ $limit != 0 ]]; then
  systemctl is-active --quiet ferrylite-usage.service
  systemctl is-active --quiet ferrylite-quota.timer
fi
echo 'INSTALLATION COMPLETE. Download /root/student-proxy.yaml through MobaXterm SFTP.'
echo 'Import this shared YAML in a Mihomo client; enable TUN and Rule mode.'
echo 'New profiles default to VLESS Reality + XUDP. HY2 and SS2022 remain available.'
echo 'Provider firewall, if present: allow UDP 443, TCP/UDP 24443, TCP 34443.'
echo 'External connectivity still needs testing. HY2 certificate expires in 825 days.'
