# Remove the two MultiPlatformPublisher scheduled tasks.
# Validate without changing the machine:
#   powershell -ExecutionPolicy Bypass -File scripts\windows\unregister_tasks.ps1 -WhatIf
param(
    [switch]$WhatIf
)

$ErrorActionPreference = "Stop"
$Names = @("MultiPlatformPublisher-Engine", "MultiPlatformPublisher-DailyBackup")

foreach ($Name in $Names) {
    if ($WhatIf) {
        Write-Host "WhatIf: would unregister $Name" -ForegroundColor Yellow
        continue
    }
    $Task = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
    if ($null -eq $Task) {
        Write-Host "Not registered: $Name" -ForegroundColor DarkGray
        continue
    }
    Unregister-ScheduledTask -TaskName $Name -Confirm:$false
    Write-Host "Unregistered: $Name" -ForegroundColor Green
}
