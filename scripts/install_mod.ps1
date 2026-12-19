param([string]$GameDirectory)
. "$PSScriptRoot/common.ps1"
Assert-GameClosed
$game = Find-SlugGame $GameDirectory
$source = Join-Path $Project 'runtime/dist/sluggps'
$target = Join-Path $game 'RainWorld_Data/StreamingAssets/mods/sluggps'
$targetExisted = Test-Path -LiteralPath $target
$stamp = Join-Path $target '.sluggps-installed.json'
$files = @('modinfo.json', 'plugins/SlugGPS.dll')

foreach ($file in $files) {
    if (!(Test-Path -LiteralPath (Join-Path $source $file) -PathType Leaf)) { throw 'Run scripts/build_mod.ps1 first.' }
}
if ($targetExisted) {
    if (!(Test-Path -LiteralPath $stamp -PathType Leaf)) { throw "Existing folder is not managed by this script: $target" }
    $old = Get-Content -LiteralPath $stamp -Raw | ConvertFrom-Json
    foreach ($file in $files) {
        $path = Join-Path $target $file
        if ((Test-Path -LiteralPath $path) -and (Get-FileHash -LiteralPath $path).Hash -ne $old.$file) {
            throw "Modified file was preserved: $path"
        }
    }
}
$previous = @{}
foreach ($path in (@($files | ForEach-Object { Join-Path $target $_ }) + $stamp)) {
    $previous[$path] = if (Test-Path -LiteralPath $path -PathType Leaf) { [IO.File]::ReadAllBytes($path) } else { $null }
}
$hashes = @{}
try {
    New-Item -ItemType Directory -Path (Join-Path $target 'plugins') -Force | Out-Null
    foreach ($file in $files) {
        $inputFile = Join-Path $source $file
        Copy-Item -LiteralPath $inputFile -Destination (Join-Path $target $file) -Force
        $hashes[$file] = (Get-FileHash -LiteralPath $inputFile).Hash
    }
    $hashes["project"] = $Project
    $hashes | ConvertTo-Json | Set-Content -LiteralPath $stamp -Encoding utf8
}
catch {
    foreach ($entry in $previous.GetEnumerator()) {
        if ($null -ne $entry.Value) { [IO.File]::WriteAllBytes($entry.Key, [byte[]]$entry.Value) }
        elseif (Test-Path -LiteralPath $entry.Key -PathType Leaf) { Remove-Item -LiteralPath $entry.Key }
    }
    if (!$targetExisted) {
        foreach ($directory in @((Join-Path $target 'plugins'), $target)) {
            if ((Test-Path -LiteralPath $directory) -and !(Get-ChildItem -LiteralPath $directory -Force | Select-Object -First 1)) {
                Remove-Item -LiteralPath $directory
            }
        }
    }
    throw
}
Write-Host "Installed: $target"
if (!(Test-Path -LiteralPath 'runtime/map-symbols/manifest.json')) {
    & (Get-SlugPython) -m tools.import_map_symbols
    if ($LASTEXITCODE -ne 0) { Write-Warning 'Icons unavailable. Retry install when online.' }
}
Write-Host 'Open Remix, enable SlugGPS Telemetry, and apply. Existing Remix settings were preserved.'
