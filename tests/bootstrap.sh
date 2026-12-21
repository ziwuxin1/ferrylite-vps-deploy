#!/usr/bin/env bash
# Run from the repository root on the corresponding GitHub-hosted Ubuntu VM.
set -euo pipefail
python3 tests/test_release.py
source /etc/os-release
line=$(grep -F 'raw.githubusercontent.com/ziwuxin1/ferrylite-vps-deploy/main/install.sh' README.md)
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
docker run --rm -i -e "INSTALL_COMMAND=$line" "ubuntu:$VERSION_ID" bash -eu <<'TEST'
if command -v curl || command -v systemctl; then
  echo 'Expected an Ubuntu base image without curl or systemd' >&2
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
test ! -e /etc/student-proxy/config.json
test ! -e /root/student-proxy.yaml
test ! -e /etc/systemd/system/student-proxy.service
TEST
