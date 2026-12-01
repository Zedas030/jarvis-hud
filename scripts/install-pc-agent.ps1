# Start the Jarvis PC agent automatically at logon (without a window).
#
#   powershell -ExecutionPolicy Bypass -File scripts\install-pc-agent.ps1            # set up and start
#   powershell -ExecutionPolicy Bypass -File scripts\install-pc-agent.ps1 -Remove    # remove again
#   powershell -ExecutionPolicy Bypass -File scripts\install-pc-agent.ps1 -DuckOnly  # only the duck-only agent
#
# -DuckOnly (since 2026-11-26): only the tunnel + the PC's programs quieter while a living-room satellite listens,
# and the report "the PC plays sound". No HUD, no browser, no graphics card. Shortcut "Jarvis duck-only agent".
#
# Creates a shortcut in this user's startup folder (no admin rights). The agent builds the SSH tunnel to the
# Jarvis server and provides volume, windows, screen and the graphics card (agent\pc_agent.py). An old autostart
# entry "Jarvis.lnk" (start-jarvis.bat) is moved to "Jarvis.lnk.old" in the project folder: Jarvis himself runs
# on the server now.
param([switch]$Remove, [switch]$DuckOnly)

$root = Split-Path -Parent $PSScriptRoot
$startup = [Environment]::GetFolderPath("Startup")
$link = Join-Path $startup "Jarvis PC agent.lnk"
$duckLink = Join-Path $startup "Jarvis duck-only agent.lnk"

if ($Remove) {
    Remove-Item $link -ErrorAction SilentlyContinue
    Remove-Item $duckLink -ErrorAction SilentlyContinue
    Get-CimInstance Win32_Process |
        Where-Object { $_.CommandLine -match "pc_agent\.py" -or ($_.Name -eq "ssh.exe" -and $_.CommandLine -match ":8740:") } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
    Write-Host "PC agent removed."
    return
}

$pyw = Join-Path $root ".venv\Scripts\pythonw.exe"
$agent = Join-Path $root "agent\pc_agent.py"
if (-not (Test-Path $pyw)) { throw "pythonw.exe not found: $pyw" }
if (-not (Test-Path $agent)) { throw "agent\pc_agent.py not found: $agent" }

$old = Join-Path $startup "Jarvis.lnk"
if (Test-Path $old) { Move-Item $old (Join-Path $root "Jarvis.lnk.old") -Force }

$agentArgs = "`"$agent`""
$target = $link
$what = "Jarvis PC agent: tunnel to the Jarvis server, PC functions, graphics card"
if ($DuckOnly) {
    $agentArgs = "`"$agent`" --duck-only"
    $target = $duckLink
    $what = "Jarvis duck-only agent: the PC's programs quieter while Jarvis listens in the living room"
    Remove-Item $link -ErrorAction SilentlyContinue      # never both: one agent per PC
} else {
    Remove-Item $duckLink -ErrorAction SilentlyContinue
}
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($target)
$s.TargetPath = $pyw
$s.Arguments = $agentArgs
$s.WorkingDirectory = $root
$s.Description = $what
$s.Save()

$running = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "pc_agent\.py" }
if (-not $running) { Start-Process -FilePath $pyw -ArgumentList $agentArgs -WorkingDirectory $root }
Write-Host "$what - starts at logon. Log: logs\pc-agent.log"
