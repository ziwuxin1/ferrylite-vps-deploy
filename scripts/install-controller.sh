#!/usr/bin/env bash
# Install the trusted, on-demand CLI. No listener or background service.
set -euo pipefail
umask 077
[[ $EUID == 0 ]] || { echo '请用 root 安装管理工具。' >&2; exit 1; }
cd "$(dirname "$0")/.."
command -v ssh >/dev/null
/usr/bin/python3 -c 'import sys; assert sys.version_info >= (3,10)'
sha256sum -c SHA256SUMS
dir=/opt/ferrylite-controller
entry=/usr/local/sbin/ferry-deploy
if [[ -e $dir || -L $dir || -e $entry || -L $entry ]]; then
  echo '管理程序路径已存在，未覆盖。' >&2
  exit 1
fi
install -d -m 0700 "$dir" "$dir/scripts"
install -m 0600 install.sh "$dir/"
install -m 0600 scripts/{quota.py,monitor.py,horizon.py,horizon-meter.html,install-monitor-agent.sh} "$dir/scripts/"
install -m 0700 scripts/controller.py "$dir/scripts/"
ln -s "$dir/scripts/controller.py" "$entry"
"$entry" --help >/dev/null
echo '已安装管理工具。下一步在管理机执行 ferry-deploy --setup，按提示输入 Komari API 密钥。'
