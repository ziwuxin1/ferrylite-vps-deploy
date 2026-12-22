"""Run the embedded installer against disposable procfs and sysctl.d files."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/setup-vps-3in1.sh'
BASE = {
    'net.core.rmem_max': '16777216',
    'net.core.wmem_max': '16777216',
    'net.ipv4.tcp_rmem': '4096 131072 6291456',
    'net.ipv4.tcp_wmem': '4096 16384 4194304',
}
EXPECTED = {
    'net.core.rmem_max': '67108864',
    'net.core.wmem_max': '67108864',
    'net.ipv4.tcp_rmem': '4096 131072 67108864',
    'net.ipv4.tcp_wmem': '4096 16384 67108864',
}


class BufferTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.conf = root / 'etc/sysctl.d/90-ferrylite-tcp.conf'
        self.conf.parent.mkdir(parents=True)
        self.active = root / 'var/lib/ferry-net/active'
        self.active.parent.mkdir(parents=True)
        self.paths = {k: root.joinpath('proc/sys', *k.split('.')) for k in BASE}
        for key, path in self.paths.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(BASE[key].replace(' ', '\t') + '\n')
        script = SCRIPT.read_text(encoding='utf-8')
        code = script.split("<<'PY_BUFFERS'\n", 1)[1].split('\nPY_BUFFERS\n', 1)[0]
        self.code = code.replace("'/", "'./")
        for name in ('proc/sys', 'etc/sysctl.d', 'var/lib/ferry-net'):
            self.assertIn("'./" + name, self.code)
        self.root = root

    def apply(self, success=True):
        result = subprocess.run([sys.executable, '-I', '-'], cwd=self.root,
                                input=self.code.encode(), capture_output=True, timeout=10)
        self.assertEqual(result.returncode == 0, success, result.stderr)

    def values(self):
        return {k: ' '.join(p.read_text().split()) for k, p in self.paths.items()}

    def test_live_and_saved_values_match_even_if_already_tuned(self):
        self.apply()
        self.assertEqual(self.values(), EXPECTED)
        self.conf.unlink()
        self.apply()
        self.apply()
        lines = self.conf.read_text().splitlines()
        self.assertEqual([s for s in lines if not s.startswith('#')],
                         [f'{k} = {v}' for k, v in EXPECTED.items()])
        self.assertEqual(self.values(), EXPECTED)

    def test_preserves_higher_caps_and_custom_initial_sizes(self):
        self.paths['net.core.rmem_max'].write_text('134217728')
        self.paths['net.ipv4.tcp_rmem'].write_text('4096 262144 4194304')
        self.apply()
        self.assertEqual(self.values(), EXPECTED | {
            'net.core.rmem_max': '134217728', 'net.ipv4.tcp_rmem': '4096 262144 67108864'})
        self.assertIn('net.core.rmem_max = 134217728', self.conf.read_text())

    def test_conflicts_leave_files_and_running_values_untouched(self):
        for path in (self.conf, self.active, self.conf.with_name('95-ferry-net.conf')):
            path.write_text('existing')
            self.apply(success=False)
            self.assertEqual(self.values(), BASE)
            self.assertEqual(path.read_text(), 'existing')
            path.unlink()

    def test_failure_to_publish_rolls_back_live_changes(self):
        self.conf.parent.rmdir()
        self.apply(success=False)
        self.assertEqual(self.values(), BASE)
        self.assertFalse(self.conf.exists())
