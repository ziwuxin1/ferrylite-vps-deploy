"""Create the portable Windows entry point from an explicit, verified allowlist."""
import argparse
from hashlib import sha256
from pathlib import Path
import zipfile


ROOT = Path(__file__).resolve().parents[1]
MODULES = ('controller', 'monitor', 'horizon', 'quota', 'win_secret', 'windows_deploy')
ENTRY = b'import sys, windows_deploy\nsys.exit(windows_deploy.run())\n'


def build(target):
    sums = {path: digest for digest, path in
            (line.split() for line in (ROOT / 'SHA256SUMS').read_text('ascii').splitlines())}
    files = {'__main__.py': ENTRY}
    paths = ['install.sh', 'scripts/install-monitor-agent.sh', 'scripts/horizon-meter.html']
    paths.extend(f'scripts/{name}.py' for name in MODULES)
    for name in paths:
        data = (ROOT / name).read_bytes()
        if sha256(data).hexdigest() != sums[name]:
            raise SystemExit('Checksum mismatch: ' + name)
        files[Path(name).name if name.endswith('.py') else name] = data
    with zipfile.ZipFile(target, 'w') as archive:
        for name, data in files.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.output.suffix.lower() != '.pyz':
        parser.error('Expected a .pyz output path')
    build(args.output)
