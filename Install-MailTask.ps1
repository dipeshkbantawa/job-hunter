# Creates the JobHunterMail scheduled task: runs `hunter mail` every 10 minutes while you're logged in, with no window.
# The dashboard does the same while it runs, so this is for when it is closed.
# Connect Gmail on the dashboard's Mail tab first. If Windows says access is denied, run it as administrator.
# To remove the task: Unregister-ScheduledTask -TaskName JobHunterMail
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $python)) { throw "Not found: $python. Follow Setup in README.md first." }
$action = New-ScheduledTaskAction -Execute $python -WorkingDirectory $PSScriptRoot -Argument '-m hunter mail --quiet'
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 10)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -RunOnlyIfNetworkAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 8)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName 'JobHunterMail' -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description 'job-hunter: read-only check of Gmail for job mail' -Force | Out-Null
"Task created. First check: $((Get-ScheduledTaskInfo -TaskName 'JobHunterMail').NextRunTime)"
