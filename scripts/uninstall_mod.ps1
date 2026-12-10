param([string]$GameDirectory)
. "$PSScriptRoot/common.ps1"
Assert-GameClosed
$target = Join-Path (Find-SlugGame $GameDirectory) 'RainWorld_Data/StreamingAssets/mods/sluggps'
$stamp = Join-Path $target '.sluggps-installed.json'
if (!(Test-Path -LiteralPath $target)) { Write-Host 'SlugGPS is not installed.'; exit 0 }
if (!(Test-Path -LiteralPath $stamp -PathType Leaf)) { throw "Folder is not managed by this script: $target" }
$old = Get-Content -LiteralPath $stamp -Raw | ConvertFrom-Json
$files = @('modinfo.json', 'plugins/SlugGPS.dll')
foreach ($file in $files) {
    $path = Join-Path $target $file
    if ((Test-Path -LiteralPath $path) -and (Get-FileHash -LiteralPath $path).Hash -ne $old.$file) {
        throw "Modified file was preserved: $path"
    }
}
foreach ($file in $files) {
    $path = Join-Path $target $file
    if (Test-Path -LiteralPath $path -PathType Leaf) { Remove-Item -LiteralPath $path }
}
Remove-Item -LiteralPath $stamp
foreach ($directory in @((Join-Path $target 'plugins'), $target)) {
    if ((Test-Path -LiteralPath $directory) -and !(Get-ChildItem -LiteralPath $directory -Force | Select-Object -First 1)) {
        Remove-Item -LiteralPath $directory
    }
}
Write-Host 'SlugGPS package files removed.'
