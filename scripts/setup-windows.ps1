#Requires -RunAsAdministrator
<#
RootTrace demo-PC setup, Windows side (SK, Nov 30).

Installs:  WSL2 + Ubuntu 24.04, Docker Desktop (WSL2 backend), Git for Windows.
Writes:    %USERPROFILE%\.wslconfig  (WSL2 memory cap, roadmap: memory=16GB on the 24 GB PC)

Everything else (kind, kubectl, helm, Python, Node, gh, gitleaks, pre-commit, make)
is installed INSIDE Ubuntu by scripts/bootstrap-wsl.sh, so the Makefile and
shell scripts run the same way on every machine.

Run from an elevated PowerShell:
    Set-ExecutionPolicy -Scope Process Bypass -Force
    .\scripts\setup-windows.ps1
Re-running is safe: each step checks before it installs.
#>

# 'Continue' on purpose: in Windows PowerShell 5.1, 'Stop' turns any stderr text from
# native tools (wsl, winget) into a terminating error. Real failures throw explicitly.
$ErrorActionPreference = 'Continue'

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Ok($msg)   { Write-Host "    ok: $msg" -ForegroundColor Green }
function Warn($msg) { Write-Host "    warn: $msg" -ForegroundColor Yellow }

# ---------------------------------------------------------------- 0. machine check
Step "Checking this machine"
$ramGB = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
$cpus  = (Get-CimInstance Win32_ComputerSystem).NumberOfLogicalProcessors
$build = [int](Get-CimInstance Win32_OperatingSystem).BuildNumber
Write-Host "    RAM: $ramGB GB   logical CPUs: $cpus   Windows build: $build"

if ($ramGB -lt 16) {
    Warn "Less than 16 GB RAM. The roadmap puts the full cluster on the 24 GB demo PC only."
    Warn "If this is MS's or SU's laptop, stop here and use replay mode instead (no Docker needed)."
    $ans = Read-Host "    Continue anyway? (y/N)"
    if ($ans -notmatch '^[yY]') { exit 1 }
}
if ($build -lt 19041) { throw "WSL2 needs Windows 10 build 19041 or later (this is $build)." }

$virt = (Get-CimInstance Win32_Processor | Select-Object -First 1).VirtualizationFirmwareEnabled
if ($virt -eq $false) {
    Warn "Virtualization looks DISABLED in firmware (BIOS/UEFI). Docker will not start until it is on."
}

if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    throw "winget not found. Install 'App Installer' from the Microsoft Store, then re-run."
}

# ---------------------------------------------------------------- 1. .wslconfig
Step "Writing $env:USERPROFILE\.wslconfig"
# Give WSL2 (which hosts Docker + kind) most of the RAM, leaving ~6-8 GB for Windows.
$wslMem  = [math]::Max(8, [math]::Min(16, $ramGB - 6))
$wslCpus = [math]::Max(2, $cpus - 2)
$wslconfig = @"
[wsl2]
memory=${wslMem}GB
processors=$wslCpus
swap=4GB
"@
$path = Join-Path $env:USERPROFILE '.wslconfig'
if (Test-Path $path) {
    Copy-Item $path "$path.bak" -Force
    Warn "Existing .wslconfig backed up to .wslconfig.bak"
}
Set-Content -Path $path -Value $wslconfig -Encoding ascii
Ok "memory=${wslMem}GB processors=$wslCpus"

# ---------------------------------------------------------------- 2. WSL2 + Ubuntu
Step "WSL2 and Ubuntu 24.04"
$needReboot = $false
$wslStatus = ((& wsl.exe --status 2>&1) -join "`n") -replace "`0", ''
if ($LASTEXITCODE -ne 0 -or $wslStatus -match 'not installed|--install') {
    & wsl.exe --install --no-distribution
    $needReboot = $true
    Ok "WSL platform installed (reboot required)"
} else {
    & wsl.exe --update
    Ok "WSL already present, updated"
}
& wsl.exe --set-default-version 2 | Out-Null

$distros = (& wsl.exe --list --quiet 2>$null) -replace "`0", '' | Where-Object { $_ -ne '' }
if ($distros -notcontains 'Ubuntu-24.04') {
    if ($needReboot) {
        Warn "Ubuntu will be installed after the reboot: re-run this script, it continues from here."
    } else {
        & wsl.exe --install -d Ubuntu-24.04 --no-launch
        Ok "Ubuntu-24.04 installed. First launch asks for a Linux username/password."
    }
} else { Ok "Ubuntu-24.04 already installed" }

# ---------------------------------------------------------------- 3. winget packages
function Install-Winget($id, $name) {
    $listed = (& winget list --id $id --exact --accept-source-agreements 2>$null) -join "`n"
    if ($listed -match [regex]::Escape($id)) { Ok "$name already installed"; return }
    Write-Host "    installing $name ..."
    & winget install --id $id --exact --silent --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { Warn "$name install returned $LASTEXITCODE - check the output above" }
    else { Ok "$name installed" }
}

Step "Docker Desktop and Git"
Install-Winget 'Docker.DockerDesktop' 'Docker Desktop'
Install-Winget 'Git.Git'              'Git for Windows'

# Docker Desktop: use the WSL2 engine and integrate with Ubuntu-24.04.
$dockerSettings = Join-Path $env:APPDATA 'Docker\settings-store.json'
if (Test-Path $dockerSettings) {
    try {
        $s = Get-Content $dockerSettings -Raw | ConvertFrom-Json
        $s | Add-Member -NotePropertyName WslEngineEnabled -NotePropertyValue $true -Force
        $s | Add-Member -NotePropertyName IntegratedWslDistros -NotePropertyValue @('Ubuntu-24.04') -Force
        $s | ConvertTo-Json -Depth 10 | Set-Content $dockerSettings -Encoding utf8
        Ok "Docker Desktop set to WSL2 engine with Ubuntu-24.04 integration"
    } catch { Warn "Could not edit Docker settings; enable them by hand (see below)." }
} else {
    Warn "Docker settings file appears after Docker Desktop's first start; set them by hand (see below)."
}

# Docker Desktop adds this group; make sure the current user is in it.
try { Add-LocalGroupMember -Group 'docker-users' -Member "$env:USERDOMAIN\$env:USERNAME" -ErrorAction Stop; Ok "added you to docker-users" }
catch { if ($_.Exception.Message -match 'already a member') { Ok "already in docker-users" } else { Warn "docker-users: $($_.Exception.Message)" } }

# ---------------------------------------------------------------- 4. next steps
Step "Done on the Windows side"
if ($needReboot) {
    Write-Host @"
    1. REBOOT now, then run this script again (it installs Ubuntu after the reboot).
"@ -ForegroundColor Yellow
}
Write-Host @"
    Next:
    a. Start Docker Desktop once. In Settings check:
         General   > 'Use the WSL 2 based engine'            ON
         Resources > WSL integration > Ubuntu-24.04          ON
    b. Open 'Ubuntu 24.04' from the Start menu (create your Linux user on first launch).
    c. Inside Ubuntu, put the repo in the Linux filesystem (NOT /mnt/c, it is ~10x slower):
         mkdir -p ~/code && cd ~/code
         unzip /mnt/c/Users/$env:USERNAME/Downloads/roottrace-scaffold.zip
         cd roottrace && bash scripts/bootstrap-wsl.sh
    d. Pause Windows Update Dec 10-12 and set Power > Sleep to 'Never' while plugged in.
"@
