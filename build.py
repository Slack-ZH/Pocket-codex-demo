"""Build the Windows release from allowlisted files, using a fresh staging directory."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
PAGES = ('.nojekyll', 'index.html', 'app.js', 'palette.js', 'style.css', 'manifest.webmanifest', 'notify.js')
PLUGIN = (
    '.codex-plugin/plugin.json', 'plugin.json', 'mcp.json', '.mcp.json', 'README.md',
    'assets/pocket.svg', 'skills/pocket-codex/SKILL.md', 'ui/pocket-codex.html',
    'server.py', 'startup.py', 'settings_controller.py', 'connection_form.py', 'relay.py',
    'runtime/bridge.py', 'runtime/locator.py', 'runtime/pairing.py', 'runtime/pocket.py',
    'runtime/push_alerts.py', 'runtime/transfers.py',
)
TUNNEL = 'https://github.com/cloudflare/cloudflared/releases/download/2026.12.2/cloudflared-windows-amd64.exe'
SHA256 = '6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264'


def copy(src, dst):
    dst.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(src, dst)


def build():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cloudflared', type=Path, help='Local copy of the pinned official executable')
    args = parser.parse_args()
    if sys.platform != 'win32' or sys.version_info[:2] != (3, 14) or sys.maxsize <= 2**32:
        raise SystemExit('Use CPython 3.14 x64 for Windows.')
    version = json.loads((ROOT/'plugin/.codex-plugin/plugin.json').read_text('utf8'))['version']
    name = f'PocketCodex-{version}-Windows-x64'
    dist = ROOT/'dist'
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dist) as tmp:
        folder = Path(tmp)/name
        plugin = folder/'pocket-codex'
        rt = plugin/'runtime'
        for f in PLUGIN:
            copy(ROOT/'plugin'/f, plugin/f)
        for f in PAGES:
            if (ROOT/f).read_bytes() != (ROOT/'pages'/f).read_bytes():
                raise SystemExit(f'Web copies differ: {f}')
            copy(ROOT/f, folder/'GitHub-Pages'/f)
            copy(ROOT/f, rt/'pages'/f)
        for f in ('README.md', 'LICENSE', 'install.cmd', 'install.py', 'fixed.py', 'docs/部署指南.md',
                  'docs/POCKET-CODEX-TROUBLESHOOTING.zh-CN.md',
                  'docs/images/recent.png', 'docs/images/conversation.png'):
            copy(ROOT/f, folder/f)
        copy(ROOT/'packaging/marketplace.json', folder/'.agents/plugins/marketplace.json')
        copy(ROOT/'packaging/cloudflared-LICENSE.txt', rt/'cloudflared-LICENSE.txt')
        exe = rt/'cloudflared.exe'
        if args.cloudflared:
            copy(args.cloudflared, exe)
        else:
            with urllib.request.urlopen(TUNNEL, timeout=120) as response, exe.open('wb') as fp:
                shutil.copyfileobj(response, fp)
        if hashlib.sha256(exe.read_bytes()).hexdigest() != SHA256:
            raise SystemExit('Unexpected cloudflared checksum')
        subprocess.run([sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check',
                        '--no-compile', '--target', str(rt/'vendor'), '-r', str(ROOT/'requirements.txt')],
                       check=True)
        shutil.rmtree(rt/'vendor/bin', ignore_errors=True)
        subprocess.run([sys.executable, '-I', '-X', 'utf8', '-B', str(folder/'install.py'), '--check'], check=True)
        archive = dist/(name+'.zip')
        with ZipFile(Path(tmp)/archive.name, 'w', ZIP_DEFLATED, compresslevel=6) as z:
            for f in sorted(folder.rglob('*')):
                if not f.is_file() or '__pycache__' in f.parts or f.suffix.lower() == '.pyc':
                    continue
                if 'tests' in f.relative_to(folder).parts:
                    continue
                z.write(f, f.relative_to(folder.parent))
        (Path(tmp)/archive.name).replace(archive)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        (dist/'SHA256SUMS.txt').write_text(f'{digest}  {archive.name}\n', encoding='ascii')
        print(archive, digest)


if __name__ == '__main__':
    build()
