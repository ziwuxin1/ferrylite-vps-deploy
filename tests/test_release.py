"""Exercise the installer's embedded release selector without network access."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


INSTALLER = Path(__file__).resolve().parents[1] / 'scripts/setup-vps-3in1.sh'
SHA256 = 'abcdef01' * 8


def release(version):
    name = f'sing-box-{version}-linux-amd64.tar.gz'
    url = f'https://github.com/SagerNet/sing-box/releases/download/v{version}/{name}'
    asset = dict(name=name, state='uploaded', digest='sha256:' + SHA256, browser_download_url=url)
    arm = dict(asset, name=name.replace('amd64', 'arm64'), digest='sha256:' + '0' * 64,
               browser_download_url=url.replace('amd64', 'arm64'))
    return dict(tag_name='v' + version, draft=False, prerelease=False, assets=[arm, asset])


class ReleaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = INSTALLER.read_text(encoding='utf-8')
        _, start, body = script.partition("<<'PY_RELEASE'\n")
        cls.selector, end, _ = body.partition('\nPY_RELEASE\n')
        if not (start and end):
            raise AssertionError('Missing PY_RELEASE heredoc in installer')

    def select(self, data):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'release.json'
            path.write_text(data, encoding='utf-8')
            return subprocess.run([sys.executable, '-', str(path)], input=self.selector,
                                  text=True, capture_output=True, timeout=10)

    def test_follows_stable_amd64(self):
        for version in ('1.14.10', '12.34.567'):
            with self.subTest(version=version):
                result = self.select(json.dumps(release(version)))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, f'{version} {SHA256}\n')

    def test_rejects_invalid_release(self):
        data = release('1.14.10')
        arm, asset = data['assets']
        no_digest = asset.copy()
        del no_digest['digest']
        for change in (
            dict(draft=True), dict(prerelease=True), dict(tag_name='v1.14.10-rc.1'),
            dict(tag_name='v1.14.10/../bad'), dict(tag_name='v1.14.11'),
            dict(assets=[arm]), dict(assets=[asset, asset]), dict(assets=[no_digest]),
            dict(assets=[dict(asset, digest='sha256:' + 'a' * 63)]),
            dict(assets=[dict(asset, digest='sha256:' + 'z' * 64)]),
            dict(assets=[dict(asset, digest='sha512:' + SHA256)]),
            dict(assets=[dict(asset, state='starter')]),
            dict(assets=[dict(asset, browser_download_url='https://example.org/package')]),
        ):
            with self.subTest(change=change):
                result = self.select(json.dumps(data | change))
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, '')

    def test_rejects_malformed_json(self):
        self.assertNotEqual(self.select('{"tag_name":').returncode, 0)


if __name__ == '__main__':
    unittest.main()
