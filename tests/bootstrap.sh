#!/usr/bin/env bash
# Run from the repository root on a GitHub runner with Docker.
set -euo pipefail
line=$(grep -F 'raw.githubusercontent.com/ziwuxin1/ferrylite-vps-deploy/main/install.sh' README.md |
  grep -E ' && bash /root/ferrylite\.sh$')
bash -n -c "$line"
grep -Fxq "$line" docs/deploy.md
for page in docs/regions/*.md; do
  region=$(basename "$page" .md)
  grep -Fxq "$line auto ${region^^}-VPS" "$page"
done

# The outer command must not run a stale installer when APT fails.
apt-get() { return 83; }
export -f apt-get
status=0
PATH=/nonexistent /bin/bash -c "$line" || status=$?
test "$status" = 83
unset -f apt-get

# Fetch this push's launcher instead of main. Use an explicit fixture address
# so a container without a public interface never needs a terminal.
line=${line/\/main\//"/$GITHUB_SHA/"}
net_sha=$(sha256sum scripts/ferry-net.sh | cut -d' ' -f1)
docker run --rm -i --cap-drop NET_ADMIN --cap-drop SYS_MODULE \
  -e "INSTALL_COMMAND=$line" -e "NET_SHA=$net_sha" \
  debian:13-slim bash -euo pipefail <<'TEST'
source /etc/os-release
test "$ID:$VERSION_ID" = debian:13
if command -v curl || command -v systemctl; then
  echo 'Expected a base image without curl or systemd' >&2
  exit 1
fi
if bash -c "$INSTALL_COMMAND 1.1.1.1" >/tmp/installer.log 2>&1; then
  echo 'Deployment should stop without a running service manager' >&2
  exit 1
fi
if ! grep -Fq 'systemd 未作为 PID 1 运行' /tmp/installer.log; then
  tail -n 30 /tmp/installer.log
  exit 1
fi
command -v curl
test -s /etc/ssl/certs/ca-certificates.crt
test -x /usr/lib/systemd/systemd
command -v systemctl
test ! -e /usr/local/sbin/ferry-net

# Exercise the verified standalone download in an unprivileged container.
# Only read kernel values. No real service, API token or network writes.
tcp_settings() {
  cat /proc/sys/net/ipv4/{tcp_congestion_control,tcp_rmem,tcp_wmem}
}
before=$(tcp_settings)
# A corrupted download must be rejected before installation or execution.
curl() {
  while [[ $# -gt 0 && $1 != -o ]]; do shift; done
  [[ $# -ge 2 ]] || return 90
  printf '#!/bin/bash\ntouch /tmp/unverified-net\n' >"$2"
}
export -f curl
if bash /root/ferrylite.sh --net-only >/tmp/net-rejected.log 2>&1; then
  echo 'Unexpected success for a modified network helper' >&2
  exit 1
fi
unset -f curl
grep -Fq 'SHA-256 校验失败' /tmp/net-rejected.log
test ! -e /usr/local/sbin/ferry-net
test ! -e /tmp/unverified-net

bash /root/ferrylite.sh --net-only
test -x /usr/local/sbin/ferry-net
printf '%s  %s\n' "$NET_SHA" /usr/local/sbin/ferry-net | sha256sum -c -
/usr/local/sbin/ferry-net check
/usr/local/sbin/ferry-net plan --mode tcp --mbps 2000 --rtt 30 >/tmp/net-plan
grep -Fq 'BDP 7500000' /tmp/net-plan
test "$(tcp_settings)" = "$before"
test ! -e /var/lib/ferry-net
test ! -e /etc/sysctl.d/90-ferrylite-tcp.conf
test ! -e /etc/sysctl.d/95-ferry-net.conf

test ! -e /etc/student-proxy/config.json
test ! -e /root/student-proxy.yaml
test ! -e /etc/systemd/system/student-proxy.service
TEST
