#!/usr/bin/env bash
# Destructive fixture test. Only run after the isolated GitHub Actions install.
set -euo pipefail
[[ $EUID == 0 && (${GITHUB_ACTIONS:-} == true || ${RUNNER_ENVIRONMENT:-} == github-hosted) ]] || exit 2
dropin=/run/systemd/system/student-proxy.service.d/test.conf
[[ -f $dropin && ! -L $dropin ]] && grep -Fxq 'PrivateNetwork=yes' "$dropin" || exit 2
[[ $(systemctl show -p DropInPaths --value student-proxy) == *"$dropin"* ]] || exit 2
[[ $(systemctl show -p PrivateNetwork --value student-proxy) == yes ]] || exit 2
[[ $(systemctl show -p ActiveState --value student-proxy) == inactive ]] || exit 2
systemctl is-active --quiet ferrylite-quota.timer
systemctl is-active --quiet ferrylite-usage.service

fixture() {
  /usr/bin/python3 -IB - "$1" <<'PY'
import fcntl
import os
from pathlib import Path
import sys
import time
from urllib import error, request
import yaml

sys.path.insert(0, '/usr/local/lib/student-proxy')
import quota

profile = yaml.safe_load(Path('/root/student-proxy.yaml').read_text())
assert len(profile['proxies']) == 3 and all(p['server'] == '1.1.1.1' for p in profile['proxies'])
provider, = profile['proxy-providers'].values()
assert provider['proxy'] == profile['proxies'][0]['name'] == 'VPS-Reality-XUDP'
url = provider['url']
assert url == 'http://127.0.0.1:39119/quota'
fd = os.open(quota.STATE.parent, os.O_RDONLY | os.O_DIRECTORY)
fcntl.flock(fd, fcntl.LOCK_EX)
state = quota.read_state()
assert (state['limit'], state['day'], state['mode']) == (2 * 10**12, 15, 'up')
if sys.argv[1] == 'check':
    opener = request.build_opener(request.ProxyHandler({}))
    try:
        opener.open(url, timeout=3)
    except error.HTTPError as denied:
        assert denied.code == 404
    else:
        raise AssertionError('Usage endpoint accepted an anonymous request')
    auth, = provider['header']['Authorization']
    with opener.open(request.Request(url, headers={'Authorization': auth}), timeout=3) as response:
        expected = f"upload=0; download={state['tx']}; total={state['limit']}"
        assert response.headers['Subscription-Userinfo'] == expected
        assert yaml.safe_load(response.read()) == {'proxies': [{'name': 'Quota info only', 'type': 'reject'}]}
    assert quota.read_state() == state and not state['blocked']
elif sys.argv[1] == 'cap':
    # Force the next real timer sample to observe at least one more TX byte.
    assert state['last_tx'] > 0 and not state['blocked']
    state.update(tx=state['limit'] - 1, last_tx=state['last_tx'] - 1, next_reset=int(time.time()) + 600)
    quota.persist(state)
elif sys.argv[1] == 'reset':
    assert state['blocked']
    quota.persist({**state, 'next_reset': int(time.time()) - 1})
os.close(fd)
PY
}

wait_for() {
  for _ in {1..40}; do
    if [[ $(systemctl show -p ActiveState --value student-proxy) == "$1" ]]; then return; fi
    sleep 0.5
  done
  echo "Timed out waiting for isolated student-proxy to become $1" >&2
  return 1
}

fixture check
trap 'systemctl stop student-proxy' EXIT
systemctl start student-proxy
wait_for active
fixture cap
wait_for inactive
if /usr/local/sbin/ferry-quota allow; then exit 1; fi
# ExecCondition=1 can skip startup without returning a systemctl error.
systemctl start student-proxy || true
[[ $(systemctl show -p ActiveState --value student-proxy) == inactive ]]
[[ $(systemctl show -p ExecCondition --value student-proxy) == *status=1* ]]
fixture reset
wait_for active
# Acknowledge the queued start before the EXIT trap stops the proxy.
/usr/local/sbin/ferry-quota tick
/usr/local/sbin/ferry-quota allow
fixture check
echo 'Usage header, quota stop, restart gate and timer recovery passed.'
