@echo off
setlocal
pushd "%~dp0" || exit /b 1
set PYTHONUTF8=1
chcp 65001 >nul
where python >nul 2>&1
if errorlevel 1 (
  echo Install Python 3.14 x64 with Tk and add it to PATH first.
  pause
  exit /b 1
)
python -I -B -X utf8 install.py %*
set "result=%errorlevel%"
popd
if "%~1"=="" pause
exit /b %result%
