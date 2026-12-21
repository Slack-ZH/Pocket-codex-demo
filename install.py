"""Check or install a local Pocket Codex release. No pairing or account changes."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import sysconfig

ROOT = Path(__file__).resolve().parent
PLUGIN = ROOT/'pocket-codex'
MARKET = 'pocket-codex-local'
IDENT = 'pocket-codex@' + MARKET


def cli(*args):
    result = subprocess.run(['codex', 'plugin', *args], cwd=ROOT, text=True,
                            capture_output=True, encoding='utf8', errors='replace', timeout=90)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or 'Codex CLI 调用失败')
    return result.stdout


def check():
    if sys.version_info[:2] != (3, 14) or sysconfig.get_platform() != 'win-amd64':
        raise RuntimeError('请安装标准版 Python 3.14 x64，勾选 Tk 和加入 PATH。')
    if not Path(sys.executable).with_name('pythonw.exe').is_file():
        raise RuntimeError('缺少 pythonw.exe，请修复 Python 安装。')
    import tkinter
    if not shutil.which('codex'):
        raise RuntimeError('找不到 Codex CLI。请先安装并登录，再重新打开终端。')
    if not (ROOT/'.agents/plugins/marketplace.json').is_file():
        raise RuntimeError('请从 Releases 下载并完整解压 Windows x64 整合包，或先运行 python build.py 构建。')
    version = json.loads((PLUGIN/'.codex-plugin/plugin.json').read_text('utf8'))['version']
    rt = PLUGIN/'runtime'
    digest = hashlib.sha256((rt/'cloudflared.exe').read_bytes()).hexdigest()
    if digest != '6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264':
        raise RuntimeError('cloudflared 文件校验失败，请重新下载完整包。')
    subprocess.run([sys.executable, '-B', '-E', '-S', '-c',
                    'import server, relay, connection_form, startup, pywebpush, tkinter; '
                    'assert server.UI_PATH.is_file() and len(server.TOOLS)==12'], cwd=PLUGIN, check=True)
    print(f'Pocket Codex {version} · 环境和整合包检查通过。')
    return version


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true', help='只检查环境和文件')
    args = parser.parse_args()
    version = check()
    if args.check:
        return
    existing = json.loads(cli('marketplace', 'list', '--json'))['marketplaces']
    old = next((m for m in existing if m['name'] == MARKET), None)
    if old and Path(old['root']).resolve() != ROOT:
        raise RuntimeError(f"已有同名市场，未覆盖。请先核对原路径 {old['root']}，参见 README 的升级步骤。")
    if not old:
        cli('marketplace', 'add', '.')
    def installed():
        items = json.loads(cli('list', '-m', MARKET, '--json'))['installed']
        return any(i['pluginId'] == IDENT and i.get('enabled') and i['version'] == version for i in items)
    if not installed():
        cli('add', IDENT)
    if not installed():
        raise RuntimeError('未确认插件已启用，请按 README 核对版本和启用状态。')
    print('已安装并启用。请保留此目录，重启 Codex 后打开 Pocket Codex → 仅本次扫码。')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ImportError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        print('检查或安装失败：', exc, file=sys.stderr)
        sys.exit(1)
