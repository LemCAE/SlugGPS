param([ValidateSet('Arm', 'Stop', 'Status')][string]$Action = 'Status')
$ErrorActionPreference = 'Stop'
$folder = Join-Path $env:LOCALAPPDATA 'SlugGPS/movement'
$marker = Join-Path $folder 'record.on'
switch ($Action) {
    'Arm' {
        New-Item -ItemType Directory -Path $folder -Force | Out-Null
        if (Test-Path -LiteralPath $marker) { throw 'Already armed. Stop first, wait one second, then arm again.' }
        Set-Content -LiteralPath $marker -Value 'SlugGPS local movement capture' -Encoding Ascii
        Write-Host 'Armed for one solo Survivor (white slugcat) capture. Expires in 15 minutes.'
    }
    'Stop' {
        if (Test-Path -LiteralPath $marker -PathType Leaf) { Remove-Item -LiteralPath $marker }
        Write-Host 'Disarmed. Wait one second for the game to flush.'
    }
    'Status' {
        if (Test-Path -LiteralPath $marker -PathType Leaf) {
            $age = [DateTime]::UtcNow - [IO.File]::GetLastWriteTimeUtc($marker)
            if ($age.TotalMinutes -lt 15) { Write-Host 'Marker present; recording may be armed or already finished' }
            else { Write-Host 'Marker expired; stop before re-arming' }
        } else { Write-Host 'Disarmed' }
        if (Test-Path -LiteralPath $folder -PathType Container) {
            Get-ChildItem -LiteralPath $folder -Filter '*.jsonl' -File |
                Sort-Object LastWriteTime -Descending | Select-Object -First 3 Name, Length, LastWriteTime
        }
    }
}
