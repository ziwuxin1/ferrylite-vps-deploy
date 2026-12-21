#!/usr/bin/env bash
# FerryLite bootstrap. Run as root on a new Ubuntu VPS.
set -euo pipefail
umask 077

usage() {
  echo '用法: bash install.sh [auto|公网IPv4] [节点名称前缀 [月额度 [重置日 [up|sum]]]]'
  echo '示例: bash install.sh auto HK-VPS 1.5TB 15'
}

fail() {
  echo "FerryLite: $*" >&2
  exit 1
}

# Never guess a NAT gateway or send the client address to an IP lookup API.
local_addresses() {
  if command -v ip >/dev/null; then
    ip -4 -o address show up scope global | awk '{split($4, a, "/"); print a[1]}'
  else
    hostname -I
  fi
}

public_ipv4() {
  /usr/bin/python3 - "$1" <<'PY'
import ipaddress
import sys

addresses = set()
for value in sys.argv[1].split():
    try:
        ip = ipaddress.IPv4Address(value)
    except ValueError:
        continue
    if ip.is_global and not ip.is_multicast and not ip.is_reserved:
        addresses.add(ip)
if len(addresses) == 1:
    print(addresses.pop())
PY
}

main() {
  if [[ ${1:-} == --local-only ]]; then shift; fi
  case "${1:-}" in -h|--help) usage; return 0 ;; esac
  if (( $# > 5 )); then usage >&2; exit 2; fi
  (( EUID == 0 )) || fail '请用 root 登录新 VPS 后执行。'
  source /etc/os-release
  case "${ID:-}:${VERSION_ID:-}:$(uname -m)" in
    ubuntu:24.04:x86_64|ubuntu:26.04:x86_64) ;;
    *) fail '仅支持 Ubuntu 24.04 / 26.04 LTS x86_64。' ;;
  esac
  if [[ -e /etc/student-proxy/config.json || -e /root/student-proxy.yaml ||
        -e /etc/systemd/system/student-proxy.service ]]; then
    fail '检测到已有安装，已停止。原配置和密钥保持不变。'
  fi
  # Only bootstrap IP detection and HTTPS here. The verified installer
  # installs systemd when missing and checks the manager before deployment.
  local address=${1:-auto} prefix=${2:-VPS} candidates
  local -a missing=()
  [[ -x /usr/bin/python3 ]] || missing+=(python3)
  command -v curl >/dev/null || missing+=(curl)
  [[ -s /etc/ssl/certs/ca-certificates.crt ]] || missing+=(ca-certificates)
  if (( ${#missing[@]} )); then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-remove --no-install-recommends "${missing[@]}"
  fi
  if [[ "$address" == auto ]]; then
    candidates=$(local_addresses 2>/dev/null) || candidates=''
    address=$(public_ipv4 "$candidates")
    if [[ -z "$address" ]]; then
      echo '没有识别到唯一公网 IPv4。请核对 VPS 商家面板。' >&2
      printf '这台 VPS 的公网 IPv4: ' >&2
      if ! read -r address 2>/dev/null </dev/tty; then
        usage >&2
        fail '无法交互输入。请将公网 IPv4 作为第一个参数。'
      fi
    fi
  fi
  [[ -n "$address" && "$(public_ipv4 "$address")" == "$address" ]] || fail '请输入有效的公网 IPv4。'

  # Pin the audited installer independently of the branch used to get this launcher.
  local revision=711b49954087b613d97218cd5eb4dfb4407d7274
  local checksum=3d822e3469f90a59b0a516294d8c9ce847a1f16b9ff7125077db783fe4ea85e6
  local url="https://raw.githubusercontent.com/ziwuxin1/ferrylite-vps-deploy/$revision/scripts/setup-vps-3in1.sh"
  installer=$(mktemp /tmp/ferrylite.XXXXXXXXXX)
  trap 'rm -f -- "$installer"' EXIT
  echo '正在下载并校验三协议安装脚本…'
  curl -qfsSL --proto '=https' --retry 3 --connect-timeout 15 --max-time 90 -o "$installer" "$url" ||
    fail '下载失败，请检查 GitHub 连接。'
  printf '%s  %s\n' "$checksum" "$installer" | sha256sum -c - ||
    fail '安装脚本的 SHA-256 校验失败，已停止。'
  unset PROXY_BINARY PROXY_CONFIG_DIR PROXY_CLIENT_FILE
  bash "$installer" "$address" "$prefix" "${@:3}"
  echo '部署完成。请通过 SFTP 下载 /root/student-proxy.yaml，勿公开分享。'
  echo '默认 VLESS Reality + Vision + XUDP，另有 HY2 和 SS2022。'
}

main "$@"
