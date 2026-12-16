# Registers the two NBA Edge logger tasks for the current user (Phase 1).
# Run only with the owner's OK. Remove with: Unregister-ScheduledTask -TaskName "NBA Edge pick","NBA Edge settle"
$root = Split-Path -Parent $PSScriptRoot
$cmd  = Join-Path $root "scripts\run_logger.cmd"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -DontStopIfGoingOnBatteries `
            -AllowStartIfOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 25) -MultipleInstances IgnoreNew

# Pick: every 30 minutes, all day (no credits are spent unless a game tips off within 90 minutes).
$pickTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddMinutes(30 * [math]::Ceiling(((Get-Date) - (Get-Date).Date).TotalMinutes / 30)) `
               -RepetitionInterval (New-TimeSpan -Minutes 30)
Register-ScheduledTask -TaskName "NBA Edge pick" -Trigger $pickTrigger -Settings $settings `
    -Action (New-ScheduledTaskAction -Execute $cmd -Argument "pick" -WorkingDirectory $root) `
    -Description "NBA Edge Phase 1: injury reports and pick-time odds" | Out-Null

# Settle: daily at 13:00 and 20:00 local time (IST): schedule, results, closing lines, pick-price backfill,
# missed injury reports, name re-matching. The 20:00 run is the fallback if the PC was off at 13:00.
$settleTriggers = @((New-ScheduledTaskTrigger -Daily -At "13:00"), (New-ScheduledTaskTrigger -Daily -At "20:00"))
Register-ScheduledTask -TaskName "NBA Edge settle" -Trigger $settleTriggers -Settings $settings `
    -Action (New-ScheduledTaskAction -Execute $cmd -Argument "settle" -WorkingDirectory $root) `
    -Description "NBA Edge Phase 1: results, closing lines, schedule" | Out-Null

Get-ScheduledTask -TaskName "NBA Edge pick","NBA Edge settle" | Get-ScheduledTaskInfo |
    Select-Object TaskName, NextRunTime, LastTaskResult
