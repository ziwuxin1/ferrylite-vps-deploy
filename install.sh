#!/usr/bin/env bash
# FerryLite bootstrap. Run as root on a new Ubuntu VPS.
set -euo pipefail
umask 077

usage() {
  echo 'bash install.sh [--local-only] [auto|公网IPv4] [节点名称前缀 [月额度 [重置日 [up|sum]]]]'
  echo 'bash install.sh --sync-only [节点名称前缀]'
  echo '启用限额后可接入 Komari。--local-only 跳过监控，--sync-only 仅补同步。'
  echo '示例  bash install.sh auto HK-VPS 1.5TB 15'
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

# Keep the optional monitor step separate from the completed proxy deployment.
# The verified helper alone reads credentials, binds the installation identity
# and sends the measured configuration to the operator's Komari instance.
sync_komari() (
  local prefix=$1 mode=$2 credential=/run/credentials/ferrylite
  if [[ ! -x /usr/local/sbin/ferry-quota || ! -f /var/lib/ferrylite-quota/state.json ||
        ! -f /var/lib/ferrylite-quota/installation-id ]]; then
    [[ $mode == --sync-optional ]] && return 0
    fail '未找到已启用月流量额度的部署，无法补同步。'
  fi
  if [[ -e /etc/ferrylite-monitor || -e /opt/komari ]]; then
    [[ $mode == --sync-optional ]] || fail '已有监控文件，请先核对现有探针。'
    echo '检测到现有监控文件，已跳过接入，不会覆盖原探针。'
    return 0
  fi
  if [[ -f $credential/komari-host && -f $credential/komari-api-key ]]; then
    mode=--sync-only
  elif [[ -e $credential/komari-host || -e $credential/komari-api-key ||
          -L $credential/komari-host || -L $credential/komari-api-key ]]; then
    fail '临时 Komari 凭据不完整，请同时提供监控地址和 API 密钥。'
  elif [[ ! -t 0 ]]; then
    [[ $mode == --sync-optional ]] && return 0
    fail '请在交互终端补同步，或由系统提供临时 Komari 凭据。'
  fi

  local monitor_revision=335599e7d39cc5263721563a234b99dfeeba3a54
  local deploy_here_sha=56cf829ec5c2bbebbd27ce26734193c704b2d68685a0b4d901616a44501dffb3
  local monitor_sha=c8eef82462a3e80f6d7c0f05b6a726e749223a18246600f1a4c4cf160d496442
  local agent_sha=659ae94d4bd23ee1b89723816fb2c36ec78c101992aeb3947d2faadd0a59bf65
  local base="https://raw.githubusercontent.com/ziwuxin1/ferrylite-vps-deploy/$monitor_revision"
  local tmp file
  tmp=$(mktemp -d /tmp/ferrylite-monitor.XXXXXXXXXX)
  trap 'rm -rf -- "$tmp"' EXIT
  cd -- "$tmp"
  mkdir scripts
  printf '%s  %s\n' "$deploy_here_sha" scripts/deploy-here.sh \
    "$monitor_sha" scripts/monitor.py "$agent_sha" scripts/install-monitor-agent.sh >SHA256SUMS
  echo '正在下载并校验 Komari 接入工具…'
  for file in scripts/deploy-here.sh scripts/monitor.py scripts/install-monitor-agent.sh; do
    curl -qfsSL --proto '=https' --retry 3 --connect-timeout 15 --max-time 90 \
      -o "$file" "$base/$file" || fail '监控工具下载失败，原代理和限额保持不变。'
  done
  sha256sum -c --strict --quiet SHA256SUMS || fail '监控工具的 SHA-256 校验失败，已停止。'
  echo '仅在信任这台 VPS 时输入管理密钥。接入后探针会将本机信息上报至指定的 Komari。' >&2
  bash scripts/deploy-here.sh "$mode" "$prefix" ||
    fail '监控接入未完成，代理和限额保持不变。核对错误后可用 --sync-only 补同步。'
)

main() {
  local action=auto
  case "${1:-}" in
    -h|--help) usage; return 0 ;;
    --local-only) action=local; shift ;;
    --sync-only) action=sync; (( $# <= 2 )) || { usage >&2; exit 2; } ;;
    -*) usage >&2; exit 2 ;;
  esac
  if (( $# > 5 )); then usage >&2; exit 2; fi
  (( EUID == 0 )) || fail '请用 root 登录新 VPS 后执行。'
  source /etc/os-release
  case "${ID:-}:${VERSION_ID:-}:$(uname -m)" in
    ubuntu:24.04:x86_64|ubuntu:26.04:x86_64) ;;
    *) fail '仅支持 Ubuntu 24.04 / 26.04 LTS x86_64。' ;;
  esac
  if [[ $action == sync ]]; then
    sync_komari "${2:-VPS}" --sync-only
    return
  fi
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
  # A disabled quota must never bind a stale state directory to a new VPS.
  if [[ ${3:-} == 0 || -e /var/lib/ferrylite-quota/installation-id ]]; then
    action=local
  fi
  bash "$installer" "$address" "$prefix" "${@:3}"
  echo '部署完成。请通过 SFTP 下载 /root/student-proxy.yaml，勿公开分享。'
  echo '默认 VLESS Reality + Vision + XUDP，另有 HY2 和 SS2022。'
  if [[ $action == auto ]]; then
    sync_komari "$prefix" --sync-optional
  fi
}

main "$@"
