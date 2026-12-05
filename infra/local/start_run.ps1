<#
Starts the supervisor (python -m negmt.supervise) for an experiment in the background, with no window. It does not
depend on this PowerShell window or on the Claude app: closing either leaves it running. Run it from your own
PowerShell window (not from inside the Claude app, whose processes end with its session). Where the execution policy
refuses unsigned scripts (AllSigned on this laptop), start it as  powershell -ExecutionPolicy Bypass -File <script> ...

    .\infra\local\start_run.ps1 main                  # start the main grid, or resume it where it stopped
    .\infra\local\start_run.ps1 main -ResumeAtLogon   # also start it again at every logon, so a reboot only pauses it
    .\infra\local\start_run.ps1 main -Remove          # remove that logon task once the grid is done

Where it stands:  .venv\Scripts\python.exe -m negmt.supervise configs\experiments\main.yaml --status
Stop it:          .venv\Scripts\python.exe -m negmt.supervise configs\experiments\main.yaml --stop
Starting it again while it runs is harmless: the second supervisor sees the first and exits.

-ResumeAtLogon registers a task in the Windows Task Scheduler (named negmt-<experiment>) that starts the supervisor
when you log on, on battery too and with no time limit; it changes nothing else. A supervisor that finds every run
logged exits at once, so the task is harmless after the grid is done, but -Remove deletes it.
#>
param(
    [Parameter(Position = 0)][string]$Experiment = "main",
    [switch]$ResumeAtLogon,
    [switch]$Remove
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$config = "configs\experiments\$Experiment.yaml"
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
$python = Join-Path $root ".venv\Scripts\python.exe"
$task = "negmt-$Experiment"
if (-not (Test-Path (Join-Path $root $config))) { throw "No such experiment: $config" }
if (-not (Test-Path $pythonw)) { throw "No virtual environment at $root\.venv (see infra\local\README.md)" }

if ($Remove) {
    Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed the logon task $task (a supervisor that is running keeps running)."
    return
}

$started = $false
if ($ResumeAtLogon) {
    try {
        $action = New-ScheduledTaskAction -Execute $pythonw -Argument "-m negmt.supervise $config" -WorkingDirectory $root
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
            -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -Priority 5
        Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
        Start-ScheduledTask -TaskName $task
        Write-Host "Registered the logon task $task and started it."
        $started = $true
    } catch {  # e.g. a policy that forbids tasks: run anyway, only without the restart at logon
        Write-Warning "Could not set up the logon task ($($_.Exception.Message)). Starting without it: after a reboot, run this script again."
    }
}
if (-not $started) {
    Start-Process -FilePath $pythonw -ArgumentList @("-m", "negmt.supervise", $config) -WorkingDirectory $root
    Write-Host "Started the supervisor for $Experiment."
}
Start-Sleep -Seconds 10
& $python -m negmt.supervise $config --status
