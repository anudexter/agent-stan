# One-time setup for Agent Stan on Windows.
# Double-click "Setup (run once).cmd", or:  powershell -ExecutionPolicy Bypass -File .\setup.ps1
$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
Set-Location $Root
function Step($m) { Write-Host "`n=== $m ===" -ForegroundColor Cyan }
function RefreshPath { $env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User") + ";$env:USERPROFILE\.local\bin" }

Step "1/5 Python and Git"
RefreshPath
if (-not (Get-Command python -ErrorAction SilentlyContinue) -or ((python --version 2>&1) -notmatch "Python 3")) {
  winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
} else { Write-Host "Python found: $(python --version)" }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
  winget install -e --id Git.Git --accept-package-agreements --accept-source-agreements
} else { Write-Host "Git found" }
RefreshPath
python -c "import sys; sys.exit(sys.version_info < (3, 11))"
if ($LASTEXITCODE -ne 0) { throw "Agent Stan needs Python 3.11 or newer. Install it, then run setup again." }

Step "2/5 Claude Code"
if (-not (Get-Command claude -ErrorAction SilentlyContinue)) {
  Invoke-RestMethod https://claude.ai/install.ps1 | Invoke-Expression
  RefreshPath
}
claude --version

Step "3/5 Python packages"
python -m pip install --upgrade playwright tzdata --quiet
python -m playwright install chromium

Step "4/5 Settings and start-up"
python -m stan init
$user = "$env:USERDOMAIN\$env:USERNAME"
# earlier versions used three tasks; two schedulers would do everything twice
foreach ($old in "SDR John (prospecting)", "SDR Ryan (outreach drafts)", "SDR Ryan dashboard") {
  if (Get-ScheduledTask -TaskName $old -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $old -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $old -Confirm:$false
    Write-Host "Removed the old task: $old"
  }
}
$pyw = Join-Path (Split-Path (python -c "import sys; print(sys.executable)")) "pythonw.exe"
if (-not (Test-Path $pyw)) { $pyw = (Get-Command python).Source }
$act = New-ScheduledTaskAction -Execute $pyw -Argument "-m stan start" -WorkingDirectory $Root
$set = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
$me = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName "Agent Stan" -Action $act -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $user) -Settings $set -Principal $me -Force | Out-Null
Write-Host "Agent Stan starts by itself whenever you sign in to Windows."

Step "5/5 Sign in to Claude Code"
Write-Host "A Claude window opens next. Sign in with your Claude account, then type /exit." -ForegroundColor Yellow
Write-Host "Already signed in? Just type /exit."
Start-Process -FilePath (Get-Command claude).Source -WorkingDirectory $Root -Wait

Stop-ScheduledTask -TaskName "Agent Stan" -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskName "Agent Stan"
Write-Host "`nDone. Next: fill in config\icp.md, config\sender.md and .env." -ForegroundColor Green
$ErrorActionPreference = "Continue"
python -m stan doctor
Start-Sleep -Seconds 2
Start-Process "http://localhost:8765"
