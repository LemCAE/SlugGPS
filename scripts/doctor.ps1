param([string]$GameDirectory, [string]$Address = '127.0.0.1', [int]$Port)
. "$PSScriptRoot/common.ps1"
$doctorArgs = @('-m', 'tools.doctor', '--address', $Address)
if ($GameDirectory) { $doctorArgs += @('--game', $GameDirectory) }
if ($Port) { $doctorArgs += @('--port', $Port) }
& (Get-SlugPython) @doctorArgs
exit $LASTEXITCODE
