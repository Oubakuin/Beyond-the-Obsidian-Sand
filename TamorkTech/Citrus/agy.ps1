#requires -Version 7.0
$ErrorActionPreference = 'Stop'

$startInfo = [System.Diagnostics.ProcessStartInfo]::new()
$startInfo.FileName = Join-Path $PSScriptRoot 'agy.exe'
$startInfo.WorkingDirectory = $PWD.ProviderPath
$startInfo.UseShellExecute = $false
$startInfo.Environment['USERPROFILE'] = (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
# Only consume the launcher flag in first position. Forward all CLI arguments verbatim.
$first = 0
if ($args.Count -gt 0 -and $args[0] -ceq '-NoConsoleWindow') {
    $startInfo.CreateNoWindow = $true
    $first = 1
}
for ($i = $first; $i -lt $args.Count; $i++) {
    $argument = $args[$i]
    $startInfo.ArgumentList.Add([string]$argument)
}

$agyProcess = [System.Diagnostics.Process]::Start($startInfo)
try {
    $agyProcess.WaitForExit()
    $agyExitCode = $agyProcess.ExitCode
} finally {
    $agyProcess.Dispose()
}
exit $agyExitCode
