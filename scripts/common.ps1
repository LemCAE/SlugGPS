$ErrorActionPreference = 'Stop'
Import-Module Microsoft.PowerShell.Utility
$Project = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Project

function Get-SlugPython {
    $envPython = Join-Path $Project '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $envPython -PathType Leaf) { return $envPython }
    return (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
}

function Find-SlugGame([string]$GameDirectory) {
    $python = Get-SlugPython
    $discoveryArgs = @('-m', 'tools.discovery')
    if ($GameDirectory) { $discoveryArgs += @('--game', $GameDirectory) }
    elseif (Test-Path -LiteralPath 'runtime/config.json') {
        $configured = (Get-Content -Raw -LiteralPath 'runtime/config.json' | ConvertFrom-Json).game_directory
        if ($configured) { $discoveryArgs += @('--game', $configured) }
    }
    $found = & $python @discoveryArgs
    if ($LASTEXITCODE -ne 0) { throw 'Rain World not found. Specify -GameDirectory.' }
    return $found
}

function Assert-GameClosed {
    if (Get-Process -Name RainWorld -ErrorAction SilentlyContinue) {
        throw 'Close Rain World before changing the SlugGPS Remix package.'
    }
}
