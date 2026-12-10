param([string]$GameDirectory)
. "$PSScriptRoot/common.ps1"
$game = Find-SlugGame $GameDirectory
$env:DOTNET_CLI_HOME = Join-Path $Project 'runtime/dotnet'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = 'true'
$env:DOTNET_NOLOGO = 'true'
$env:DOTNET_GENERATE_ASPNET_CERTIFICATE = 'false'
$env:NUGET_PACKAGES = Join-Path $Project 'runtime/nuget'
$env:NUGET_HTTP_CACHE_PATH = Join-Path $Project 'runtime/nuget-http'
$env:NUGET_SCRATCH = Join-Path $Project 'runtime/nuget-scratch'
$env:MSBuildEnableWorkloadResolver = 'false'
& dotnet build mod/SlugGPS.csproj -c Release --nologo "-p:RainWorldDir=$game"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$metadata = Get-Content -Raw -LiteralPath 'mod/package/modinfo.json' | ConvertFrom-Json
$package = 'runtime/dist/sluggps'
New-Item -ItemType Directory -Path "$package/plugins" -Force | Out-Null
Copy-Item -LiteralPath 'mod/package/modinfo.json' -Destination "$package/modinfo.json" -Force
Copy-Item -LiteralPath 'mod/bin/Release/netstandard2.0/SlugGPS.dll' -Destination "$package/plugins/SlugGPS.dll" -Force
$zip = "runtime/dist/SlugGPS-Remix-$($metadata.version).zip"
Compress-Archive -LiteralPath $package -DestinationPath $zip -Force
Write-Host "Remix package: $(Resolve-Path -LiteralPath $zip)"
