#!/usr/bin/env bash
# FerryLite bootstrap for Debian 13. Existing Ubuntu nodes can still retry sync.
set -euo pipefail
umask 077

usage() {
  echo 'bash install.sh [--local-only] [auto|公网IPv4] [节点名称前缀 [月额度 [重置日 [up|sum]]]]'
  echo 'bash install.sh --sync-only [节点名称前缀]'
  echo 'bash install.sh --net-only    Debian 13 单独安装 ferry-net，不改网络参数'
  echo 'bash install.sh --buffers-only    仅补设 64 MiB 缓冲区上限并永久保存，不改节点或 YAML'
  echo 'Debian 13 新装会自动保存这四项上限。'
  echo '启用限额后可接入 Komari。--local-only 跳过监控，--sync-only 仅补同步。'
  echo '示例  bash install.sh auto HK-VPS 1.5TB 15'
  echo '重装示例  FERRY_USED=18.5GB FERRY_QUOTA_TZ=UTC bash install.sh auto MyNode 1.5TB 15 up'
  echo 'FERRY_HORIZON=0 可跳过公开 Horizon 卡片和主题设置同步。'
}

fail() {
  echo "FerryLite: $*" >&2
  exit 1
}

# The optional tuning tool is separate from the installer's TCP defaults.
install_net() (
  local net_revision=9268c8ef4a2e24a1347c4762041c4c68029700e1
  local net_sha=c39a3c7741a2962cd3ad9549116b5173073e287183eba897d86277848be4512e
  local dest=/usr/local/sbin/ferry-net tmp
  local url="https://raw.githubusercontent.com/ziwuxin1/ferrylite-vps-deploy/$net_revision/scripts/ferry-net.sh"
  local -a missing=()
  if [[ -e $dest || -L $dest ]]; then
    [[ -f $dest && ! -L $dest && -x $dest ]] &&
      printf '%s  %s\n' "$net_sha" "$dest" | sha256sum --check --status - ||
      fail '已有其他版本或同名文件，请先核对 /usr/local/sbin/ferry-net，未覆盖。'
  fi
  command -v curl >/dev/null || missing+=(curl)
  [[ -s /etc/ssl/certs/ca-certificates.crt ]] || missing+=(ca-certificates)
  command -v sysctl >/dev/null || missing+=(procps)
  command -v modprobe >/dev/null || missing+=(kmod)
  command -v flock >/dev/null || missing+=(util-linux)
  command -v cmp >/dev/null || missing+=(diffutils)
  command -v tc >/dev/null || missing+=(iproute2)
  if (( ${#missing[@]} )); then
    apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-remove \
      --no-install-recommends "${missing[@]}" || fail '无法安装网络工具依赖。'
  fi
  if [[ ! -e $dest ]]; then
    mkdir -p -m 0755 /usr/local/sbin || fail '无法创建工具目录。'
    tmp=$(mktemp /usr/local/sbin/.ferry-net.XXXXXXXX) || fail '无法创建临时文件。'
    trap 'rm -f -- "$tmp"' EXIT
    curl -qfsSL --proto '=https' --retry 3 --retry-connrefused --connect-timeout 15 --max-time 60 -o "$tmp" "$url" ||
      fail '网络工具下载失败。'
    printf '%s  %s\n' "$net_sha" "$tmp" | sha256sum --check --status - ||
      fail '网络工具 SHA-256 校验失败。'
    chmod 0755 "$tmp" && ln -T -- "$tmp" "$dest" || fail '无法安全安装网络工具。'
  fi
  echo '网络工具已就绪。运行 ferry-net check 查看现状，ferry-net plan --mode both 预览建议。'
)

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
  if [[ -e /opt/komari || ( -e /etc/ferrylite-monitor && ( $mode != --sync-only ||
        ! -f /var/lib/ferrylite-registration/identity.json || ! -f /etc/ferrylite-monitor/agent.json ) ) ]]; then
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

  local monitor_revision=db978745a48aabfd406cc94f69a85dc5d0c0e018
  local deploy_here_sha=e8b69f410589263c93c55ecd76b8e56caa17875a5ef160f2790eb74bc40db49f
  local monitor_sha=354dc6ba79620f3f595ec60c20f4e764e76569788860f4ae134d4cad5aad375e
  local agent_sha=05bc85a70ddac8353a9c9f2154c9da74eea74b6ff502348f19e41dd73464354e
  local horizon_sha=32bd8b39ff6d6176ab9912a3d7bf7d1ea161f07d69da58a0518859c9e06ab679
  local meter_sha=cffc50106f9fa7b4da87f3ec196f4baa84d74b1e3d07f42cea75142d345daee8
  local base="https://raw.githubusercontent.com/ziwuxin1/ferrylite-vps-deploy/$monitor_revision"
  local tmp file
  tmp=$(mktemp -d /tmp/ferrylite-monitor.XXXXXXXXXX)
  trap 'rm -rf -- "$tmp"' EXIT
  cd -- "$tmp"
  mkdir scripts
  printf '%s  %s\n' "$deploy_here_sha" scripts/deploy-here.sh \
    "$monitor_sha" scripts/monitor.py "$agent_sha" scripts/install-monitor-agent.sh \
    "$horizon_sha" scripts/horizon.py "$meter_sha" scripts/horizon-meter.html >SHA256SUMS
  echo '正在下载并校验 Komari 接入工具…'
  for file in scripts/deploy-here.sh scripts/monitor.py scripts/install-monitor-agent.sh scripts/horizon.py scripts/horizon-meter.html; do
    curl -qfsSL --proto '=https' --retry 3 --retry-connrefused --connect-timeout 15 --max-time 90 \
      -o "$file" "$base/$file" || fail '监控工具下载失败，原代理和限额保持不变。'
  done
  sha256sum -c --strict --quiet SHA256SUMS || fail '监控工具的 SHA-256 校验失败，已停止。'
  echo '仅在信任这台 VPS 时输入管理密钥。接入后探针会将本机信息上报至指定的 Komari。' >&2
  if [[ ${FERRY_HORIZON:-1} != 0 ]]; then
    echo '公开 Horizon 站点将同步本节点计费设置并添加流量卡片。FERRY_HORIZON=0 可关闭。' >&2
  fi
  bash scripts/deploy-here.sh "$mode" "$prefix" ||
    fail '监控接入未完成，代理和限额保持不变。核对错误后可用 --sync-only 补同步。'
)

run_installer() (
  # Pin the audited installer independently of the branch used to get this launcher.
  local revision=18dfae386230632f7a5e7257edac830fdd56cc12
  local checksum=c0f6fe8abde232c00430c7ffd3c3cc2b9eed8090e7197d19f6102a3153afa149
  local url="https://raw.githubusercontent.com/ziwuxin1/ferrylite-vps-deploy/$revision/scripts/setup-vps-3in1.sh"
  local installer
  installer=$(mktemp /tmp/ferrylite.XXXXXXXXXX)
  trap 'rm -f -- "$installer"' EXIT
  echo '正在下载并校验安装脚本…'
  curl -qfsSL --proto '=https' --retry 3 --retry-connrefused --connect-timeout 15 --max-time 90 -o "$installer" "$url" ||
    fail '下载失败，请检查 GitHub 连接。'
  printf '%s  %s\n' "$checksum" "$installer" | sha256sum -c - ||
    fail '安装脚本的 SHA-256 校验失败，已停止。'
  unset PROXY_BINARY PROXY_CONFIG_DIR PROXY_CLIENT_FILE
  bash "$installer" "$@"
)

main() {
  local action=auto
  case "${1:-}" in
    -h|--help) usage; return 0 ;;
    --local-only) action=local; shift ;;
    --buffers-only) action=buffers; (( $# == 1 )) || { usage >&2; exit 2; } ;;
    --net-only) action=net; (( $# == 1 )) || { usage >&2; exit 2; } ;;
    --sync-only) action=sync; (( $# <= 2 )) || { usage >&2; exit 2; } ;;
    -*) usage >&2; exit 2 ;;
  esac
  if (( $# > 5 )); then usage >&2; exit 2; fi
  (( EUID == 0 )) || fail '请用 root 登录新 VPS 后执行。'
  source /etc/os-release
  case "${ID:-}:${VERSION_ID:-}:$(uname -m)" in
    debian:13:x86_64) ;;
    ubuntu:24.04:x86_64|ubuntu:26.04:x86_64)
      [[ $action == sync ]] || fail '新装和网络工具需要 Debian 13 x86_64。原 Ubuntu 节点可用 --sync-only。' ;;
    *) fail '新装需要 Debian 13 x86_64。' ;;
  esac
  if [[ $action == net ]]; then
    install_net
    return
  fi
  if [[ $action == sync ]]; then
    sync_komari "${2:-VPS}" --sync-only
    return
  fi
  if [[ $action == buffers ]]; then
    run_installer --buffers-only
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

  # A disabled quota must never bind a stale state directory to a new VPS.
  if [[ ${3:-} == 0 || -e /var/lib/ferrylite-quota/installation-id ]]; then
    action=local
  fi
  run_installer "$address" "$prefix" "${@:3}"
  echo '部署完成。请通过 SFTP 下载 /root/student-proxy.yaml，勿公开分享。'
  echo '默认 VLESS Reality + Vision + XUDP，另有 HY2 和 SS2022。'
  install_net || echo '代理安装已完成。网络工具未就绪，可用 --net-only 单独重试。' >&2
  if [[ $action == auto ]]; then
    sync_komari "$prefix" --sync-optional
  fi
}

main "$@"
