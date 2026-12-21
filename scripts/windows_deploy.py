"""One Komari key per Windows user. One SSH session per new VPS."""
import argparse
import getpass
import ipaddress
import json
import os
from pathlib import Path
import queue
import re
import shlex
import subprocess
import sys
import threading
import zipfile

import controller
import horizon
import monitor
import quota


def asset(name):
    # The standalone archive contains only the installer, agent and Python modules.
    if getattr(sys.modules.get(__name__), '__loader__', None) and hasattr(__loader__, 'archive'):
        with zipfile.ZipFile(__loader__.archive) as bundle:
            return bundle.read(name)
    return (Path(__file__).resolve().parents[1] / name).read_bytes()


def save_key(home, key):
    controller.authenticate(key)
    with monitor._private_directory(home):
        monitor._save(home / 'komari.dpapi', {'key': key, 'host': monitor.validated_host(monitor.HOST)})


def setup_window(home):
    """Prompt locally. Never obtain a key from a URL, clipboard API or argv."""
    import tkinter as tk
    from tkinter import ttk
    import webbrowser

    root = tk.Tk()
    root.title('FerryLite  ·  Komari 首次设置')
    root.resizable(False, False)
    panel = ttk.Frame(root, padding=(26, 22))
    panel.pack()
    ttk.Label(panel, text='连接你的 Komari', font=('Microsoft YaHei UI', 15, 'bold')).pack(anchor='w')
    ttk.Label(panel, text='请输入自己的 Komari HTTPS 域名。请确认地址后再提交密钥。').pack(anchor='w', pady=(6, 8))
    address = ttk.Entry(panel, width=64, exportselection=False)
    address.pack(fill='x', pady=(0, 8))
    address.focus_set()

    def settings():
        try:
            host = monitor.validated_host(address.get())
        except monitor.MonitorError as error:
            status.configure(text=str(error), foreground='#B2391C')
            return
        webbrowser.open('https://' + host + '/admin/settings/sign-on')

    ttk.Button(panel, text='打开 Komari 登录认证设置', command=settings).pack(anchor='w')
    ttk.Label(panel, text='在页面底部复制 API 密钥。若为空，请生成并保存，再粘贴到下方。').pack(anchor='w', pady=(14, 6))
    entry = ttk.Entry(panel, width=64, show='●', exportselection=False)
    entry.pack(fill='x')
    ttk.Label(panel, text='密钥仅用当前 Windows 账户加密保存，不会发给新 VPS。').pack(anchor='w', pady=(6, 15))
    status = ttk.Label(panel, text='仅验证连接，不创建或修改任何节点。')
    status.pack(anchor='w')
    result = queue.Queue()

    def verify(value):
        try:
            save_key(home, value)
        except monitor.MonitorError:
            result.put('验证失败。请核对 API 密钥、网络和后台保存状态。')
        except (OSError, ValueError):
            result.put('本地保存失败。请检查 Windows 账户权限。')
        else:
            result.put(None)

    def poll():
        try:
            error = result.get_nowait()
        except queue.Empty:
            root.after(100, poll)
            return
        if error:
            status.configure(text=error, foreground='#B2391C')
            address.configure(state='normal')
            entry.configure(state='normal')
            submit.configure(state='normal')
            entry.focus_set()
        else:
            status.configure(text='连接成功。以后打开 FerryLite-Komari.cmd 就可以部署新 VPS。', foreground='#087253')
            submit.configure(text='完成', state='normal', command=root.destroy)

    def start():
        try:
            monitor.configure_host(address.get())
        except monitor.MonitorError as error:
            status.configure(text=str(error), foreground='#B2391C')
            return
        key = entry.get().strip()
        entry.delete(0, 'end')
        address.configure(state='disabled')
        entry.configure(state='disabled')
        submit.configure(state='disabled')
        status.configure(text='正在验证 Komari 连接…', foreground='#245986')
        threading.Thread(target=verify, args=(key,), daemon=True).start()
        root.after(100, poll)

    submit = ttk.Button(panel, text='验证并保存', command=start)
    submit.pack(anchor='e', pady=(14, 0))
    root.bind('<Return>', lambda _event: submit.invoke())
    root.mainloop()


def credentials(home, setup=False):
    path = home / 'komari.dpapi'
    if setup or not path.exists():
        if not sys.stdin.isatty():
            raise monitor.MonitorError('请从 Windows 终端运行以输入密钥。')
        monitor.configure_host(input('你的 Komari HTTPS 域名: '))
        print('请核对域名，打开后台「登录认证」页底部，复制 API 密钥。')
        key = getpass.getpass('粘贴密钥后回车（不显示输入）: ').strip()
        save_key(home, key)
        print('Komari 已验证。密钥已用当前 Windows 账户加密保存。')
    else:
        with monitor._private_directory(home):
            saved = monitor._load(path)
            if 'host' not in saved:
                raise monitor.MonitorError('请先运行 --setup 重新绑定域名和密钥。')
            monitor.configure_host(saved['host'])
            key = saved['key']
        controller.authenticate(key)
    return key


def server_request(ip, prefix, limit, day, mode, sync_only, used='0', timezone='local'):
    """Send trusted scripts, followed only after registration by the node JSON."""
    agent = asset('scripts/install-monitor-agent.sh')
    launcher = b'' if sync_only else asset('install.sh')
    install = ''
    if not sync_only:
        quota.calibration(limit, day, mode, used, timezone)
        environment = shlex.join(['env', 'FERRY_USED=' + used, 'FERRY_QUOTA_TZ=' + timezone])
        arguments = shlex.join([ip, prefix, limit, day, mode])
        install = f'''if [[ -e /etc/student-proxy || -e /root/student-proxy.yaml || -e /etc/ferrylite-monitor ]]; then
  echo '已有部署，未覆盖原配置。请先核对，必要时只同步。' >&2
  exit 1
fi
{environment} bash "$tmp/install.sh" --local-only {arguments} </dev/null >&2'''
    # Bash reads the scripts by exact byte count. No privileged token in argv.
    script = rf'''set -euo pipefail
umask 077
tmp=$(mktemp -d /tmp/ferry-deploy.XXXXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
head -c {len(launcher)} >"$tmp/install.sh"
head -c {len(agent)} >"$tmp/agent.sh"
test "$(wc -c <"$tmp/install.sh")" -eq {len(launcher)}
test "$(wc -c <"$tmp/agent.sh")" -eq {len(agent)}
units=$(systemctl list-unit-files --type=service --no-legend)
if grep -Eiq '^[[:space:]]*komari[^[:space:]]*\.service' <<< "$units" || [[ -e /opt/komari ]]; then
  echo '已有其他 Komari 探针，未注册或覆盖节点。' >&2
  exit 1
fi
{install}
test -x /usr/local/sbin/ferry-quota
systemctl is-active --quiet ferrylite-quota.timer
cd /var/lib/ferrylite-quota
/usr/bin/python3 - <<'PY_STATE'
import json,pathlib
state = json.loads(pathlib.Path('state.json').read_bytes())
fields = ('limit','day','mode','nic','timezone','initial_used')
data = dict(values={{k:state[k] for k in fields if k in state}},
            identity=pathlib.Path('installation-id').read_text().strip(),
            installed=pathlib.Path('/etc/ferrylite-monitor/agent.json').exists())
print('FERRY-STATE ' + json.dumps(data))
PY_STATE
bash "$tmp/agent.sh" >&2
if grep -q '"timezone"' state.json; then
  /usr/local/sbin/ferry-quota report || echo 'null'
fi
'''
    return 'bash -c ' + shlex.quote(script), launcher + agent


def register(line, home, ip, port, prefix, expected, key):
    if len(line) > 4096 or not line.startswith(b'FERRY-STATE '):
        raise monitor.MonitorError('没有读到本机流量状态。检查安装结果与 SSH 输出。')
    record = json.loads(line[len(b'FERRY-STATE '):])
    identity, state = record['identity'], record['values']
    if not re.fullmatch(r'[a-f0-9]{48}', identity) or type(record['installed']) is not bool:
        raise monitor.MonitorError('无法验证部署编号。')
    if expected and any(state.get(k) != v for k, v in expected.items()):
        raise monitor.MonitorError('新机生效的流量配置与输入不符，未写入 Komari。')
    folder = home / f'{ip}-{port}-{identity}'
    if record['installed'] and not (folder / 'registration.json').exists():
        raise monitor.MonitorError('这台机已有探针，请回到原部署账户同步，避免重复注册。')
    node = monitor.sync(state, folder, key, prefix)
    return node, monitor.agent_payload(folder), folder, state


def deploy(home, key, ip, port, prefix, limit, day, mode, sync_only, used='0', timezone='local'):
    address = ipaddress.IPv4Address(ip)
    if not address.is_global or address.is_multicast or address.is_reserved:
        raise monitor.MonitorError('请输入新 VPS 的独立公网 IPv4。')
    if not (1 <= port <= 65535 and re.fullmatch(r'[\w. -]{1,48}', prefix) and prefix.strip()):
        raise monitor.MonitorError('请检查端口和名称前缀。')
    expected = None if sync_only else quota.calibration(limit, day, mode, used, timezone)
    command, scripts = server_request(ip, prefix, limit, day, mode, sync_only, used, timezone)
    ssh = Path(os.environ['SystemRoot']) / 'System32/OpenSSH/ssh.exe'
    if not ssh.is_file():
        raise monitor.MonitorError('需要 Windows OpenSSH 客户端。')
    args = [str(ssh), '-T', '-o', 'ForwardAgent=no', '-o', 'StrictHostKeyChecking=ask',
            '-o', 'ConnectTimeout=15', '-o', 'ServerAliveInterval=30',
            '-p', str(port), 'root@' + ip, command]
    print('请核对新 VPS 的 SSH 主机指纹并登录。SSH 密码由系统客户端处理。', flush=True)
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        timer = threading.Timer(1800, child.kill)
        timer.daemon = True
        timer.start()
        try:
            child.stdin.write(scripts)
            child.stdin.flush()
            line = child.stdout.readline(4097)
            node, payload, folder, state = register(line, home, ip, port, prefix, expected, key)
            child.stdin.write(payload)
            child.stdin.close()
            sample = child.stdout.readline(4097) if 'timezone' in state else b''
            if child.wait(timeout=600) != 0:
                raise monitor.MonitorError('额度已同步，探针安装未完成。请检查后仅重试同步。')
        finally:
            timer.cancel()
            if child.poll() is None:
                child.kill()
    controller.verify_agent(key, node)
    horizon.sync(key, node, folder, state, lambda: json.loads(sample))
    print('已同步。客户端配置位于新 VPS 的 /root/student-proxy.yaml。')


def main():
    parser = argparse.ArgumentParser(description='FerryLite · 新 VPS 部署与 Komari 流量同步')
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--setup', action='store_true', help='一次性验证并加密保存 API 密钥')
    actions.add_argument('--setup-window', action='store_true', help='用本机窗口设置 API 密钥')
    actions.add_argument('--check', action='store_true', help='仅检查已保存的密钥')
    actions.add_argument('--deploy', action='store_true', help='直接部署新 VPS 并同步额度')
    actions.add_argument('--sync-only', action='store_true', help='仅重试同步，不重装代理')
    parser.add_argument('--mode', choices=('up','sum'), default='up')
    parser.add_argument('--used', help='官网本期已用计费流量，如 18.5GB')
    parser.add_argument('--utc', action='store_true', help='按 UTC 零点重置')
    args = parser.parse_args()
    if os.name != 'nt':
        parser.error('此入口仅支持 Windows。')
    home = Path(os.environ['LOCALAPPDATA']) / 'FerryLite' / 'Komari'
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.setup_window:
        setup_window(home)
        return
    print('FerryLite   ·   Komari')
    if args.check and not (home / 'komari.dpapi').is_file():
        raise monitor.MonitorError('尚未保存密钥，请先运行 --setup。')
    key = credentials(home, args.setup)
    if args.setup or args.check:
        print('Komari API 连接正常。')
        return
    if not (args.sync_only or args.deploy):
        choice = input('1  部署新机并同步    2  只同步    回车退出  > ').strip()
        if choice not in ('1', '2'):
            return
        args.sync_only = choice == '2'
    ip = input('新 VPS 公网 IPv4: ').strip()
    port = int(input('SSH 端口 [22]: ').strip() or '22')
    prefix = input('节点前缀 [VPS]: ').strip() or 'VPS'
    limit = day = ''
    used, zone = '0', 'local'
    if args.sync_only and (args.used is not None or args.utc):
        parser.error('只同步不会修改本机计量，请移除 --used 和 --utc。')
    if not args.sync_only:
        print('按公网网卡' + ('出站' if args.mode == 'up' else '收发合计') + '计量。')
        limit = input('月额度（如 500GB 或 1.5TB）: ').strip()
        day = input('每月重置日（1–31）: ').strip()
        used, zone = controller.calibration_inputs(args)
    deploy(home, key, ip, port, prefix, limit, day, args.mode, args.sync_only, used, zone)


def run():
    code = 0
    try:
        main()
    except monitor.MonitorError as error:
        print(error, file=sys.stderr)
        code = 1
    except (OSError, EOFError, ValueError, KeyError, TypeError, subprocess.SubprocessError, KeyboardInterrupt):
        print('未完成。请核对输入、SSH、Windows 账户和安装输出。已部署的机器可选「只同步」。',file=sys.stderr)
        code = 1
    if len(sys.argv) == 1 and sys.stdin.isatty():
        try:
            input('按回车关闭。')
        except (EOFError, KeyboardInterrupt):
            pass
    return code


if __name__ == '__main__':
    sys.exit(run())
