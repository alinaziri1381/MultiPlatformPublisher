# MultiPlatformPublisher v3 — Native Windows Task Scheduler Registration
# Registers the logon engine task + the pre-window 09:30 encrypted backup task.
#
# IMPORTANT: both tasks MUST run as the same Windows user that owns
# data/keys/master.key (DPAPI is per-user). Never register them as SYSTEM.
#
# Validate without changing the machine:
#   powershell -ExecutionPolicy Bypass -File scripts\windows\register_tasks.ps1 -WhatIf
param(
    [switch]$WhatIf
)

$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path "$PSScriptRoot\..\..").Path
$VenvPy = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
    throw "Virtual environment not found at $VenvPy. Run install.ps1 first."
}
if (-not (Test-Path (Join-Path $ProjectRoot "data\keys\master.key"))) {
    throw "Master key not found. Run 'python -m mpp init' as this Windows user first."
}

$UserId = "$env:USERDOMAIN\$env:USERNAME"
$Principal = New-ScheduledTaskPrincipal `
    -UserId $UserId `
    -LogonType Interactive `
    -RunLevel Limited

$EngineAction = New-ScheduledTaskAction `
    -Execute $VenvPy `
    -Argument "-m mpp run" `
    -WorkingDirectory $ProjectRoot
$EngineTrigger = New-ScheduledTaskTrigger -AtLogOn
$EngineSettings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -RestartCount 5 `
    -RestartInterval (New-TimeSpan -Minutes 2) `
    -ExecutionTimeLimit ([TimeSpan]::Zero)

$BackupAction = New-ScheduledTaskAction `
    -Execute $VenvPy `
    -Argument "-m mpp backup --kind scheduled" `
    -WorkingDirectory $ProjectRoot
$BackupTrigger = New-ScheduledTaskTrigger -Daily -At "09:30"
$BackupSettings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30)

if ($WhatIf) {
    Write-Host "WhatIf: would register MultiPlatformPublisher-Engine" -ForegroundColor Yellow
    Write-Host "  user      : $UserId (interactive, limited)"
    Write-Host "  action    : $VenvPy -m mpp run"
    Write-Host "  trigger   : AtLogOn"
    Write-Host "  duplicates: IgnoreNew"
    Write-Host "WhatIf: would register MultiPlatformPublisher-DailyBackup" -ForegroundColor Yellow
    Write-Host "  action    : $VenvPy -m mpp backup --kind scheduled"
    Write-Host "  trigger   : daily 09:30"
    Write-Host "No scheduled task was created." -ForegroundColor Yellow
    exit 0
}

Register-ScheduledTask `
    -TaskName "MultiPlatformPublisher-Engine" `
    -Action $EngineAction `
    -Trigger $EngineTrigger `
    -Settings $EngineSettings `
    -Principal $Principal `
    -Description "MultiPlatformPublisher v3 scheduler and admin bot (same DPAPI user)" `
    -Force | Out-Null

Register-ScheduledTask `
    -TaskName "MultiPlatformPublisher-DailyBackup" `
    -Action $BackupAction `
    -Trigger $BackupTrigger `
    -Settings $BackupSettings `
    -Principal $Principal `
    -Description "Encrypted AES-256-GCM backup at 09:30 (same DPAPI user)" `
    -Force | Out-Null

Write-Host "Registered: MultiPlatformPublisher-Engine and MultiPlatformPublisher-DailyBackup" -ForegroundColor Green
Write-Host "Verify with: Get-ScheduledTask -TaskName 'MultiPlatformPublisher-*'" -ForegroundColor Cyan
