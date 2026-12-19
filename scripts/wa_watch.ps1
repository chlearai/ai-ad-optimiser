# Watch one prepared (non-fixed) local bundle for an administrator's schedule.
param([Parameter(Mandatory)][string]$Manifest)
$ErrorActionPreference = 'Stop'
$file = (Resolve-Path -LiteralPath $Manifest).Path
$job = Get-Content -LiteralPath $file -Raw | ConvertFrom-Json
if ($job.fixed -or !$job.endpoint) { throw 'Expected a registered, flexible bundle.' }
$script = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot 'wa_delivery.py')).Path
$python = (python -c 'import sys;print(sys.executable)')
& $python -I -B $script $file --check
if ($LASTEXITCODE -ne 0) { throw 'Preflight failed.' }
$exe = Join-Path (Split-Path $python) 'pythonw.exe'
if (!(Test-Path -LiteralPath $exe)) { throw 'pythonw.exe is required' }
$id = ($job.endpoint -split '/')[-2]
if ($id -notmatch '^[0-9a-f]{64}$') { throw 'Invalid job ID' }
$act = New-ScheduledTaskAction -Execute $exe -Argument ('-I -B "'+$script+'" "'+$file+'"')
$when = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes 1) -RepetitionDuration (New-TimeSpan -Days 32)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 6)
$user = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName "InsightDesk Watch $id" -Action $act -Trigger $when -Principal $user -Settings $settings
