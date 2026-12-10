[CmdletBinding(SupportsShouldProcess, ConfirmImpact = 'High')]
param([Parameter(Mandatory)][string]$Address, [ValidateRange(1,65535)][int]$Port = 8765)
$ErrorActionPreference = 'Stop'
[IPAddress]$addressObject = $null
if ($Address -notmatch '^(192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.)' -or
    !([IPAddress]::TryParse($Address, [ref]$addressObject))) {
    throw 'Specify the game PC private IPv4 address printed by start_lan.cmd.'
}
$rule = "SlugGPS-HTTP-$Port-$Address"
if (Get-NetFirewallRule -Name $rule -ErrorAction SilentlyContinue) { Write-Host 'Rule already exists.'; return }
if ($PSCmdlet.ShouldProcess("$Address TCP $Port", 'Allow SlugGPS on Private networks from the local subnet')) {
    New-NetFirewallRule -Name $rule -DisplayName $rule -Direction Inbound -Action Allow -Profile Private `
        -Protocol TCP -LocalAddress $Address -LocalPort $Port -RemoteAddress LocalSubnet
}
