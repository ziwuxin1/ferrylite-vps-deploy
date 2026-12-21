"""Exercise the installer's config validation without root or an agent download."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/install-monitor-agent.sh'
VALIDATE = SCRIPT.read_text(encoding='utf-8').split("<<'PY_AGENT'\n", 1)[1].split('\nPY_AGENT\n', 1)[0]
CONFIG = dict(endpoint='https://monitor.example.invalid', token='sampleCredential012345',
              disable_auto_update=True, disable_web_ssh=True, month_rotate=1, include_nics='ens3')


class AgentTest(unittest.TestCase):
    def validate(self, raw):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / 'state.json'
            state.write_text('{"day":1,"nic":"ens3"}', encoding='utf-8')
            return subprocess.run([sys.executable, '-c', 'import os; os.dup2(0, 3)\n' + VALIDATE,
                                   str(state)], input=raw, text=True, capture_output=True)

    def test_repeatable(self):
        first = self.validate(json.dumps(CONFIG))
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(json.loads(first.stdout), CONFIG)
        self.assertEqual(self.validate(json.dumps(CONFIG, sort_keys=True)).stdout, first.stdout)

    def test_invalid_without_credential_leak(self):
        for change in (dict(month_rotate=True), dict(month_rotate=2), dict(include_nics='eth0'),
                       dict(token=' '), dict(disable_auto_update=False), dict(disable_web_ssh=1),
                       dict(endpoint='http://monitor.example.invalid'), dict(ignore_unsafe_cert=True),
                       dict(endpoint='https://name@other.invalid'), dict(endpoint='https://site.invalid/evil'),
                       dict(endpoint='https://site.invalid:66666')):
            with self.subTest(change=change):
                result = self.validate(json.dumps({**CONFIG, **change}))
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, '')
                self.assertNotIn(CONFIG['token'], result.stderr)


if __name__ == '__main__':
    unittest.main()
