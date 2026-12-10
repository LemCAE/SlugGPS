param([switch]$Lan, [string]$Address, [string]$GameDirectory, [int]$Port, [int]$UdpPort,
      [ValidateSet('room','tour')][string]$Demo)
. "$PSScriptRoot/common.ps1"
$python = Get-SlugPython
& $python -c 'import fastapi, uvicorn, websockets, PIL'
if ($LASTEXITCODE -ne 0) {
    & "$PSScriptRoot/setup.ps1"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $python = Get-SlugPython
}
$serverArgs = @('-m', 'server.app.main')
if ($Lan -or $Address) {
    $serverArgs += '--lan'
    if ($Address) { $serverArgs += $Address }
}
if ($GameDirectory) { $serverArgs += @('--game', $GameDirectory) }
if ($Port) { $serverArgs += @('--port', $Port) }
if ($UdpPort) { $serverArgs += @('--udp-port', $UdpPort) }
if ($Demo) { $serverArgs += @('--demo', $Demo) }
& $python @serverArgs
exit $LASTEXITCODE
