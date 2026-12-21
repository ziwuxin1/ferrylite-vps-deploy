#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
export LC_ALL=C
trap 'echo "Setup stopped at line $LINENO. Send only the error message, not configuration contents." >&2' ERR

[[ $EUID -eq 0 ]] || { echo 'Run as root'; exit 1; }
source /etc/os-release
case "${ID:-}:${VERSION_ID:-}:$(uname -m)" in
  ubuntu:24.04:x86_64|ubuntu:26.04:x86_64) ;;
  *) echo 'This script requires Ubuntu 24.04 or 26.04 LTS on x86_64' >&2; exit 1 ;;
esac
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
      echo '当前容器未启动 systemd。请使用以 systemd 启动的 Ubuntu VPS。' >&2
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

# Usage: bash setup-vps-3in1.sh PUBLIC_IPV4 [NODE_NAME_PREFIX]
# New Ubuntu 24.04 or 26.04 LTS x86_64 VPS only; no credentials are embedded.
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

/usr/bin/python3 - <<'CHECK_PORTS'
import socket
sockets=[]
try:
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
  openssl python3-yaml tar gzip
TASK_TMP=$(mktemp -d /tmp/student-proxy.XXXXXXXX)
trap 'rm -rf -- "$TASK_TMP"' EXIT

# Resolve once so a new release during download cannot change the URL or checksum.
echo '正在查询 sing-box 官方最新稳定版…'
curl -qfsSL --proto '=https' --retry 3 --connect-timeout 15 --max-time 60 \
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
curl -qfsSL --proto '=https' --retry 3 --connect-timeout 20 --max-time 240 \
  -o "$TASK_TMP/sing-box.tar.gz" \
  "https://github.com/SagerNet/sing-box/releases/download/v$version/$package.tar.gz"
printf '%s  %s\n' "$checksum" "$TASK_TMP/sing-box.tar.gz" | sha256sum -c - || {
  echo 'sing-box 发行包 SHA-256 校验失败，已停止安装。' >&2
  exit 1
}
tar -xzf "$TASK_TMP/sing-box.tar.gz" -C "$TASK_TMP" "$package/sing-box"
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
if command -v ufw >/dev/null && ufw status | grep -q '^Status: active'; then
  ufw allow 443/udp
  ufw allow 24443/tcp
  ufw allow 24443/udp
  ufw allow 34443/tcp
fi
systemctl daemon-reload
systemctl enable --now student-proxy
sleep 2
systemctl is-active --quiet student-proxy
echo 'INSTALLATION COMPLETE. Download /root/student-proxy.yaml through MobaXterm SFTP.'
echo 'Import this shared YAML in a Mihomo client; enable TUN and Rule mode.'
echo 'New profiles default to VLESS Reality + XUDP. HY2 and SS2022 remain available.'
echo 'Provider firewall, if present: allow UDP 443, TCP/UDP 24443, TCP 34443.'
echo 'External connectivity still needs testing. HY2 certificate expires in 825 days.'
