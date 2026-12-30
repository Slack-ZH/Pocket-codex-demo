"""Verified release installer. Run with Python 3.14 x64, -I -B -X utf8."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
VERSION = '0.5.8'
NAME = f'PocketCodex-{VERSION}-Windows-x64'
BASE = f'https://github.com/Slack-ZH/Pocket-codex-demo/releases/download/v{VERSION}/'
MARKET = 'pocket-codex-local'
PLUGIN = 'pocket-codex@' + MARKET


def cli(*args):
    result = subprocess.run(['codex.exe', 'plugin', *args, '--json'], capture_output=True,
                            encoding='utf8', timeout=90)
    if result.returncode:
        raise RuntimeError('Codex CLI 插件检查失败，请检查 codex plugin --help 和登录状态。')
    return json.loads(result.stdout)


def installed_root():
    matches = [m for m in cli('marketplace', 'list')['marketplaces'] if m['name'] == MARKET]
    if len(matches) > 1:
        raise RuntimeError('有多个同名市场，请先核对来源。')
    return Path(matches[0]['root']).resolve() if matches else None


def checksum():
    fields = (ROOT/'release.sha256').read_text('ascii').split()
    if len(fields) != 2 or fields[1] != NAME+'.zip' or not re.fullmatch('[a-f0-9]{64}', fields[0]):
        raise RuntimeError('当前代码中的版本与 SHA-256 清单不一致。')
    return fields[0]


def verify(path):
    with path.open('rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != checksum():
            raise RuntimeError('安装包校验失败，未运行。请确认官方 Release 版本。')


def unpack(archive, parent):
    verify(archive)
    dest = parent/NAME
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            parts = info.filename.split('/')
            if parts[0] != NAME or len(parts) < 2 or any(x in ('','.','..') or ':' in x or '\\' in x for x in parts):
                raise RuntimeError('安装包包含异常路径。')
        if dest.exists():
            for info in z.infolist():
                f = parent/info.filename
                if not f.is_file() or f.resolve() != f or f.read_bytes() != z.read(info):
                    raise RuntimeError('目标目录已有不同文件，保留现有目录，请核对后重试。')
        else:
            with tempfile.TemporaryDirectory(dir=parent) as tmp:
                z.extractall(tmp)
                (Path(tmp)/NAME).rename(dest)
    return dest


def run(script, *args):
    subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(script), *args], check=True)


def health(folder, fixed):
    if installed_root() != folder:
        raise RuntimeError('当前市场路径与安装目录不一致。')
    items = cli('list','-m',MARKET)['installed']
    if not any(m['pluginId']==PLUGIN and m['version']==VERSION and m['enabled'] for m in items):
        raise RuntimeError('插件未启用或版本不匹配，请按 README 检查旧安装。')
    run(folder/'install.py','--check')
    run(folder/'fixed.py','--health' if fixed else '--local')
    print(f'已核对插件 {VERSION}，请重启 Codex 并在手机上验证扫码和对话同步。')


def main():
    ap=argparse.ArgumentParser()
    modes=ap.add_mutually_exclusive_group()
    modes.add_argument('--check-only',action='store_true')
    modes.add_argument('--health',action='store_true')
    ap.add_argument('--fixed',action='store_true')
    ap.add_argument('--site-name',default='pocket-codex-home')
    ap.add_argument('--package',type=Path)
    args=ap.parse_args()
    if sys.version_info[:2]!=(3,14) or sysconfig.get_platform()!='win-amd64':
        raise RuntimeError('需要 Python 3.14 x64。')
    import tkinter
    if not Path(sys.executable).with_name('pythonw.exe').exists() or not shutil.which('codex.exe'):
        raise RuntimeError('缺少 pythonw.exe 或 Codex CLI。')
    checksum()
    root=installed_root()
    parent=(Path(os.environ['LOCALAPPDATA'])/'Programs'/'PocketCodex').resolve()
    dest=parent/NAME
    if args.fixed and not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,79}',args.site_name):
        raise RuntimeError('站点名仅使用字母、数字、下划线或连字符。')
    if args.check_only:
        if args.package:verify(args.package)
        print('环境与版本清单检查通过。', '已有市场 '+str(root) if root else '未注册市场。')
        if args.fixed and not shutil.which('gh.exe'):raise RuntimeError('固定入口需要 GitHub CLI。')
        return
    if root is not None and root!=dest:
        raise RuntimeError(f'已注册市场 {root}，未覆盖。升级请先核对 README。')
    if args.health:
        if not root:raise RuntimeError('未找到已注册的 Pocket Codex 市场。')
        if not dest.is_dir():raise RuntimeError('安装目录不存在，请重新安装。')
        unpack(parent/(NAME+'.zip'),parent)
        health(dest,args.fixed)
        return
    parent.mkdir(parents=True,exist_ok=True)
    archive=parent/(NAME+'.zip')
    if args.package or not archive.exists():
        with tempfile.TemporaryDirectory(dir=parent) as tmp:
            candidate=Path(tmp)/archive.name
            if args.package:
                shutil.copyfile(args.package,candidate)
            else:
                with urllib.request.urlopen(BASE+archive.name,timeout=120) as r, candidate.open('wb') as f:
                    shutil.copyfileobj(r,f)
            verify(candidate)
            candidate.replace(archive)
    folder=unpack(archive,parent)
    run(folder/'install.py')
    if args.fixed:run(folder/'fixed.py','--create',args.site_name)
    health(folder,args.fixed)


if __name__=='__main__':
    try:main()
    except (RuntimeError,OSError,ValueError,KeyError,subprocess.SubprocessError,zipfile.BadZipFile) as exc:
        sys.exit('部署未完成：'+str(exc))
