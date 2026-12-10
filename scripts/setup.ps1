param([switch]$Development, [switch]$MapSymbols)
. "$PSScriptRoot/common.ps1"

if (!(Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
    & (Get-SlugPython) -m venv .venv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
$list = if ($Development) { 'requirements-dev.txt' } else { 'requirements.txt' }
& (Get-SlugPython) -m pip install --disable-pip-version-check -r $list
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
New-Item -ItemType Directory -Path runtime -Force | Out-Null
if (!(Test-Path -LiteralPath 'runtime/config.json')) {
    @'
{
  "game_directory": null,
  "http_port": 8765,
  "udp_port": 8766,
  "access_token": null
}
'@ | Set-Content -LiteralPath 'runtime/config.json' -Encoding Ascii
}
if ($MapSymbols) {
    & (Get-SlugPython) -m tools.import_map_symbols
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
Write-Host 'Setup complete. Run start_demo.cmd or start.cmd.'
