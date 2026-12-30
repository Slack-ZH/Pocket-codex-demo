# Windows PowerShell 5.1 / PowerShell 7. This file deliberately uses ASCII.
[CmdletBinding()]
param(
    [switch]$InstallPrerequisites,
    [switch]$CheckOnly,
    [switch]$Health,
    [switch]$Fixed,
    [string]$SiteName = 'pocket-codex-home',
    [string]$Package
)
$ErrorActionPreference = 'Stop'
if (-not [Environment]::Is64BitOperatingSystem -or $env:OS -ne 'Windows_NT') { throw 'Windows x64 is required.' }
if (($Health -and $CheckOnly) -or (($Health -or $CheckOnly) -and $InstallPrerequisites)) { throw 'Use one mode: install, -CheckOnly, or -Health.' }
function Install-PocketPrerequisite([string]$Id) {
    if (-not $InstallPrerequisites) { throw "Missing $Id. Install it or use -InstallPrerequisites." }
    if (-not (Get-Command winget.exe -ErrorAction SilentlyContinue)) { throw "WinGet unavailable. Install $Id manually." }
    & winget.exe install --source winget --exact --id $Id --architecture x64
    if ($LASTEXITCODE -ne 0) { throw "WinGet could not install $Id. Check the installer output." }
    # Respect the new PATH order after installation (especially WindowsApps aliases).
    $machinePath = [Environment]::GetEnvironmentVariable('Path','Machine')
    $userPath = [Environment]::GetEnvironmentVariable('Path','User')
    $env:Path = "$machinePath;$userPath;$env:Path"
}
function Test-PocketPython {
    $cmd = Get-Command python.exe -ErrorAction SilentlyContinue
    if (-not $cmd -or $cmd.Source -like '*\Microsoft\WindowsApps\python.exe') { return $false }
    & $cmd.Source -I -B -c "import sys,sysconfig,tkinter;sys.exit(0 if sys.version_info[:2]==(3,14) and sysconfig.get_platform()=='win-amd64' else 1)"
    return ($LASTEXITCODE -eq 0)
}
if (-not (Test-PocketPython)) {
    Install-PocketPrerequisite 'Python.Python.3.14'
    if (-not (Test-PocketPython)) { throw 'The plugin runs python from PATH. Make Python 3.14 x64 with Tk the active python, then restart the terminal.' }
}
if (-not (Get-Command codex.exe -ErrorAction SilentlyContinue)) { Install-PocketPrerequisite 'OpenAI.Codex' }
if ($Fixed -and -not ($Health -or $CheckOnly) -and -not (Get-Command gh.exe -ErrorAction SilentlyContinue)) { Install-PocketPrerequisite 'GitHub.cli' }
$arguments = @('-I','-B','-X','utf8',(Join-Path $PSScriptRoot 'deploy.py'))
if ($Fixed) { $arguments += @('--fixed','--site-name',$SiteName) }
if ($Health) { $arguments += '--health' }
if ($CheckOnly) { $arguments += '--check-only' }
if ($Package) { $arguments += @('--package',(Resolve-Path -LiteralPath $Package).Path) }
& python.exe @arguments
if ($LASTEXITCODE -ne 0) { throw "Pocket Codex deployment failed ($LASTEXITCODE). See the message above." }
