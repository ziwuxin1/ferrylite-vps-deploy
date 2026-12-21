"""Exercise ferry-net's transactions with a disposable filesystem and fake kernel."""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/ferry-net.sh'
CC = 'net.ipv4.tcp_congestion_control'
AVAILABLE = 'net.ipv4.tcp_available_congestion_control'
QUEUE = 'net.core.default_qdisc'
TCP_R, TCP_W = 'net.ipv4.tcp_rmem', 'net.ipv4.tcp_wmem'
CORE_R, CORE_W = 'net.core.rmem_max', 'net.core.wmem_max'
BASE = {
    CC: 'cubic', AVAILABLE: 'reno cubic bbr', QUEUE: 'fq_codel',
    TCP_R: '4096 131072 6291456', TCP_W: '4096 16384 4194304',
    CORE_R: '212992', CORE_W: '212992',
    'net.ipv4.tcp_moderate_rcvbuf': '1', 'net.ipv4.tcp_window_scaling': '1',
}
STUBS = r'''
sysctl() {
    if [[ $# == 2 && $1 == -n && -f kernel/$2 ]]; then
        [[ $2 != "${FAIL_READ:-}" ]] || return 1
        printf '%s\n' "$(<"kernel/$2")"
        return 0
    fi
    [[ $# == 3 && $1 == -q && $2 == -w && $3 == *=* ]] || return 88
    local key=${3%%=*} value=${3#*=}
    [[ -f kernel/$key && -f ./var/lib/ferry-net/active ]] || return 89
    printf '%s\n' "$3" >> writes
    [[ $3 != "${FAIL_WRITE:-}" ]] || return 1
    if [[ $key != "${IGNORE_WRITE:-}" ]]; then printf '%s\n' "$value" > "kernel/$key"; fi
    if [[ $3 == "${INTERRUPT_AT:-}" ]]; then kill -TERM "$$"; fi
}
modprobe() {
    printf '%s\n' "$1" >> modules
    [[ $1 != "${FAIL_MODULE:-}" ]] || return 1
    if [[ $1 == tcp_bbr ]]; then echo "reno cubic bbr" > kernel/net.ipv4.tcp_available_congestion_control; fi
}
tc() { [[ $* == "qdisc show" ]] || exit 90; }
systemd-detect-virt() { [[ ${CONTAINER:-0} == 1 ]]; }
stat() { echo "${STATE_MODE:-0:700}"; }
flock() { [[ ${LOCKED:-0} == 0 ]]; }
readonly -f sysctl modprobe tc
'''


@unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('bash'), 'Linux and Bash required')
class FerryNetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.kernel = self.root / 'kernel'
        self.state = self.root / 'var/lib/ferry-net'
        self.active = self.state / 'active'
        self.conf = self.root / 'etc/sysctl.d/95-ferry-net.conf'
        self.boot = self.root / 'proc/sys/kernel/random/boot_id'
        self.mem = self.root / 'proc/meminfo'
        self.osfile = self.root / 'etc/os-release'
        for path in (self.kernel, self.conf.parent, self.boot.parent):
            path.mkdir(parents=True)
        self.boot.write_text('1' * 36 + '\n')
        self.mem.write_text('MemTotal: 4194304 kB\n')
        self.osfile.write_text('ID=debian\nVERSION_ID="13"\n')
        for key, value in BASE.items():
            (self.kernel / key).write_text(value)
        for name in ('modules', 'writes'):
            (self.root / name).touch()

        # Rewrite only our test copy. Neither root access nor production test hooks are needed.
        source = SCRIPT.read_text(encoding='utf-8')
        source = re.sub(r'/(etc|var|proc)/', r'./\1/', source)
        source = source.replace('EUID', 'FAKE_UID').replace('/usr/sbin:/usr/bin:/sbin:/bin', '/usr/bin:/bin')
        self.assertIn('STATE=./var/lib/ferry-net', source)
        self.assertIn('CONF=./etc/sysctl.d/95-ferry-net.conf', source)
        self.assertNotRegex(source, r'(?<!\.)/(etc|var|proc)/|/s?bin/(sysctl|modprobe|tc)\b')
        (self.root / 'test.sh').write_text(STUBS + source, encoding='utf-8')

    def call(self, *args, ok=True, **env):
        result = subprocess.run(['bash', 'test.sh', *args], cwd=self.root, timeout=15,
                                stdin=subprocess.DEVNULL, capture_output=True, encoding='utf-8',
                                env={'PATH': '/usr/bin:/bin', 'FAKE_UID': '0', **env})
        self.assertEqual(result.returncode == 0, ok, (args, result.stdout, result.stderr))
        return result.stdout + result.stderr

    def values(self):
        return {p.name: p.read_text().strip() for p in self.kernel.iterdir()}

    def log(self, name='writes'):
        return (self.root / name).read_text().splitlines()

    def test_check_plan_and_invalid_arguments_never_write(self):
        self.assertIn(CC, self.call(FAKE_UID='1000'))
        preview = self.call('plan', '--mode', 'both', '--mbps', '500', '--rtt', '160', '--fq', FAKE_UID='1000')
        for key in (CC, QUEUE, TCP_R, TCP_W, CORE_R, CORE_W):
            self.assertIn(key, preview)
        self.assertIn('10000000', preview)
        for args in (['apply', '--rtt', '0', '--mbps', '500'], ['plan', '--rtt', '501', '--mbps', '500'],
                     ['apply', '--mbps', '10001', '--rtt', '10'], ['apply', '--rtt', '2+1', '--mbps', '500'],
                     ['apply', '--mode', 'bad'], ['save', '--fq'], ['apply', '--mode', 'hy2', '--fq'],
                     ['plan', '--mode', 'hy2', '--rtt', '20', '--mbps', '500']):
            with self.subTest(args=args):
                self.call(*args, ok=False)
        self.assertEqual(self.values(), BASE)
        self.assertEqual(self.log() + self.log('modules'), [])
        self.assertFalse(self.state.exists())
        self.assertEqual(list(self.conf.parent.iterdir()), [])

    def test_tcp_tuning_requires_explicit_bandwidth_and_rtt_together(self):
        for action in ('plan', 'apply'):
            for mode in ('tcp', 'both'):
                for pair in (('--mbps', '500'), ('--rtt', '40')):
                    with self.subTest(action=action, mode=mode, pair=pair):
                        self.call(action, '--mode', mode, *pair, ok=False)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.log() + self.log('modules'), [])
        self.call('apply', '--mode', 'both')
        self.assertEqual(self.values(), {**BASE, CC: 'bbr', CORE_R: '16777216', CORE_W: '16777216'})

    def test_default_tcp_trial_and_save_are_separate(self):
        self.call('apply')
        self.assertEqual(self.values(), {**BASE, CC: 'bbr'})
        self.assertIn(f'{CC}|cubic|bbr', self.active.read_text())
        self.assertFalse(self.conf.exists())
        self.call('apply', '--mode', 'hy2', ok=False)
        self.call('save')
        self.call('save')
        self.assertEqual(self.conf.read_text().splitlines()[1:], [f'{CC} = bbr'])
        self.assertEqual(self.log(), [f'{CC}=bbr'])
        self.call('rollback')
        self.call('rollback')
        self.assertFalse(self.conf.exists())
        self.assertFalse(self.active.exists())
        self.assertEqual(self.values(), BASE)

    def test_hy2_leaves_tcp_and_existing_larger_limits_untouched(self):
        (self.kernel / CORE_W).write_text('67108864')
        self.call('apply', '--mode', 'hy2')
        self.assertEqual(self.values(), {**BASE, CORE_R: '16777216', CORE_W: '67108864'})
        self.assertEqual(self.log('modules'), [])
        self.call('rollback')
        self.assertEqual(self.values(), {**BASE, CORE_W: '67108864'})

    def test_both_preserves_min_default_and_rounds_target_up(self):
        self.call('apply', '--mode', 'both', '--mbps', '2000', '--rtt', '30', '--fq')
        self.assertEqual(self.values(), {**BASE, CC: 'bbr', QUEUE: 'fq',
                                        TCP_R: '4096 131072 16777216', TCP_W: '4096 16384 16777216',
                                        CORE_R: '16777216', CORE_W: '16777216'})
        self.assertEqual(self.log('modules'), ['sch_fq'])
        self.call('rollback')
        self.assertEqual(self.values(), BASE)

    def test_memory_caps_never_lower_a_preexisting_tcp_limit(self):
        (self.kernel / TCP_R).write_text('4096 131072 134217728')
        for mib, limit in ((512, 8), (1024, 16), (2048, 32), (3072, 64), (6144, 128)):
            with self.subTest(mib=mib):
                self.mem.write_text(f'MemTotal: {mib * 1024} kB\n')
                self.call('apply', '--rtt', '500', '--mbps', '10000')
                self.assertEqual(self.values()[TCP_W], f'4096 16384 {limit * 1048576}')
                self.assertEqual(self.values()[TCP_R], '4096 131072 134217728')
                self.call('rollback')

    def test_noop_creates_no_snapshot(self):
        (self.kernel / CC).write_text('bbr')
        self.call('apply')
        self.assertFalse(self.active.exists())
        self.assertEqual(self.log(), [])
        self.call('save', ok=False)

    def test_trial_expires_across_boot_and_rollback_only_archives(self):
        self.call('apply')
        self.boot.write_text('2' * 36)
        # The new boot independently selected the same value. Do not undo it.
        self.call('save', ok=False)
        self.call('rollback')
        self.assertEqual(self.log(), [f'{CC}=bbr'])
        self.assertFalse(self.active.exists())
        self.assertTrue((self.state / 'last').is_file())

    def test_saved_rollback_after_boot_can_retry_partial_failure(self):
        self.call('apply', '--mode', 'hy2')
        self.call('save')
        self.boot.write_text('2' * 36)
        self.call('rollback', ok=False, FAIL_WRITE=f'{CORE_R}={BASE[CORE_R]}')
        self.assertTrue(self.conf.is_file() and self.active.is_file())
        self.assertEqual(self.values(), {**BASE, CORE_R: '16777216'})
        self.call('rollback')
        self.assertEqual(self.values(), BASE)
        self.assertFalse(self.conf.exists())
        self.assertFalse(self.active.exists())

    def test_drift_blocks_save_and_rollback_preserves_external_change(self):
        self.call('apply', '--mode', 'both')
        (self.kernel / CC).write_text('reno')
        self.call('save', ok=False)
        self.assertFalse(self.conf.exists())
        self.assertIn('reno', self.call('check'))
        self.call('rollback')
        self.assertEqual(self.values(), {**BASE, CC: 'reno'})

    def test_user_edited_config_is_never_removed_or_overwritten(self):
        self.conf.write_text('# unrelated\n')
        self.call('apply', ok=False)
        self.assertEqual(self.conf.read_text(), '# unrelated\n')
        self.conf.unlink()
        self.call('apply')
        self.call('save')
        self.conf.write_text('# edited\n')
        self.call('rollback', ok=False)
        self.call('save', ok=False)
        self.assertEqual(self.conf.read_text(), '# edited\n')
        self.assertTrue(self.active.is_file())
        self.assertEqual(self.log(), [f'{CC}=bbr'])

    def test_write_readback_mismatch_unwinds_previous_writes(self):
        output = self.call('apply', '--mode', 'both', ok=False, IGNORE_WRITE=CORE_W)
        self.assertIn(f'{CORE_W}=16777216', self.log())
        self.assertEqual(self.values(), BASE, output)
        self.assertFalse(self.active.exists())

    def test_interrupted_transaction_restores_partial_write(self):
        output = self.call('apply', '--mode', 'both', ok=False, INTERRUPT_AT=f'{CORE_R}=16777216')
        self.assertIn(f'{CORE_R}=16777216', self.log())
        self.assertEqual(self.values(), BASE, output)
        self.assertFalse(self.active.exists())

    def test_failed_unwind_preserves_recoverable_snapshot(self):
        self.call('apply', '--mode', 'both', ok=False, IGNORE_WRITE=CORE_W, FAIL_WRITE=f'{CC}=cubic')
        self.assertTrue(self.active.is_file())
        self.assertEqual(self.values(), {**BASE, CC: 'bbr'})
        self.call('rollback')
        self.assertEqual(self.values(), BASE)

    def test_preflight_failures_do_not_touch_kernel(self):
        for env in ({'FAKE_UID': '1000'}, {'CONTAINER': '1'}, {'STATE_MODE': '0:755'},
                    {'LOCKED': '1'}, {'FAIL_READ': CC}, {'FAIL_MODULE': 'sch_fq'}):
            with self.subTest(env=env):
                self.call('apply', '--fq', ok=False, **env)
                self.assertFalse(self.active.exists())
                self.assertEqual(self.log(), [])
        self.osfile.write_text('ID=debian\nVERSION_ID=12\n')
        self.call('apply', ok=False)
        self.assertEqual(self.values(), BASE)

    def test_bbr_module_load_is_checked_before_writing(self):
        (self.kernel / AVAILABLE).write_text('reno cubic')
        self.call('plan')
        self.assertEqual(self.log('modules'), [])
        self.call('apply', ok=False, FAIL_MODULE='tcp_bbr')
        self.assertEqual(self.log(), [])
        self.call('apply')
        self.assertEqual(self.log('modules'), ['tcp_bbr', 'tcp_bbr'])
        self.assertEqual(self.log(), [f'{CC}=bbr'])


if __name__ == '__main__':
    unittest.main()
