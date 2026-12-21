"""Manage only Pocket Codex's own Windows login entry."""
from pathlib import Path
import sys,winreg
from pocket import Friendly

RUN=r'Software\Microsoft\Windows\CurrentVersion\Run'
NAME='PocketCodex'
HERE=Path(__file__).resolve().parent
PYTHON=Path(sys.executable).resolve().with_name('pythonw.exe')
def command(folder=HERE):
    return f'"{PYTHON}" "{folder / "server.py"}" --background'
def current():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN) as key:
            return winreg.QueryValueEx(key,NAME)[0]
    except FileNotFoundError:return None
def owned(value):
    if value==command():return True
    cache=Path.home()/'.codex/plugins/cache/pocket-codex-local/pocket-codex'
    return cache.is_dir() and any(value==command(d) for d in cache.iterdir() if d.is_dir())
def status():
    try:
        value=current()
        return 'off' if value is None else 'on' if owned(value) else 'other'
    except OSError:return 'other'
def change(enabled,*,legacy=None):
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,RUN,0,winreg.KEY_SET_VALUE|winreg.KEY_QUERY_VALUE) as key:
            try:value=winreg.QueryValueEx(key,NAME)[0]
            except FileNotFoundError:value=None
            if legacy is not None:
                if value!=f'"{legacy}"' or not legacy.is_file():
                    raise Friendly('启动项已变化，未迁移。')
            elif value is not None and not owned(value):
                raise Friendly('存在其他同名启动项，未覆盖。')
            if enabled:
                if not PYTHON.is_file() or not (HERE/'server.py').is_file() or len(command())>=260:
                    raise Friendly('请检查 Python 和插件安装路径。')
                winreg.SetValueEx(key,NAME,0,winreg.REG_SZ,command())
            elif value is not None:
                winreg.DeleteValue(key,NAME)
    except OSError:
        raise Friendly('无法修改当前账户的启动项。') from None
