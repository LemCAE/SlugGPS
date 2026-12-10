param([string]$Package = "$PSScriptRoot/../runtime/dist/sluggps/plugins/SlugGPS.dll")
$ErrorActionPreference = 'Stop'
$assembly = [Reflection.Assembly]::LoadFrom((Resolve-Path -LiteralPath $Package))
$udp = [Net.Sockets.UdpClient]::new([Net.IPEndPoint]::new([Net.IPAddress]::Loopback, 0))
$udp.Client.ReceiveTimeout = 3000
$publicInstance = [Reflection.BindingFlags]'Instance, Public'
$internalInstance = [Reflection.BindingFlags]'Instance, NonPublic'
$snapshotType = $assembly.GetType('SlugGPS.Snapshot', $true)
$playerType = $assembly.GetType('SlugGPS.PlayerSample', $true)
$creatureSnapshotType = $assembly.GetType('SlugGPS.CreatureSnapshot', $true)
$creatureSampleType = $assembly.GetType('SlugGPS.CreatureSample', $true)
$senderType = $assembly.GetType('SlugGPS.Sender', $true)
$sender = $senderType.GetConstructors($internalInstance)[0].Invoke([object[]]@($udp.Client.LocalEndPoint.Port))
try {
    $packet = [Activator]::CreateInstance($snapshotType, $true)
    $snapshotType.GetField('session_id', $publicInstance).SetValue($packet, 'wire-smoke-test')
    $snapshotType.GetField('sequence', $publicInstance).SetValue($packet, [long]1)
    $snapshotType.GetField('status', $publicInstance).SetValue($packet, 'playing')
    $player = [Activator]::CreateInstance($playerType, $true)
    $playerType.GetField('id', $publicInstance).SetValue($player, 'wire-player')
    $playerType.GetField('in_shortcut', $publicInstance).SetValue($player, $true)
    $playerType.GetField('shortcut_tile_x', $publicInstance).SetValue($player, 3)
    $playerType.GetField('shortcut_tile_y', $publicInstance).SetValue($player, 2)
    $players = [Array]::CreateInstance($playerType, 1)
    $players.SetValue($player, 0)
    $snapshotType.GetField('players', $publicInstance).SetValue($packet, $players)
    $senderType.GetMethod('Publish', $internalInstance).Invoke($sender, [object[]]@($packet))
    $endpoint = [Net.IPEndPoint]::new([Net.IPAddress]::Loopback, 0)
    foreach ($type in 'hello', 'snapshot') {
        $bytes = $udp.Receive([ref]$endpoint)
        $json = [Text.Encoding]::UTF8.GetString($bytes)
        $message = $json | ConvertFrom-Json
        if ($message.type -ne $type -or $message.source -ne 'game' -or $message.game_version -ne 'v1.11.8') {
            throw "Unexpected message: $json"
        }
        if ($type -eq 'snapshot' -and ($message.players[0].shortcut_tile_x -ne 3 -or $message.players[0].shortcut_tile_y -ne 2)) {
            throw "Missing shortcut tile: $json"
        }
        $json
    }
    $cTemplate = [Activator]::CreateInstance($creatureSnapshotType, $true)
    $creatureSnapshotType.GetField('session_id', $publicInstance).SetValue($cTemplate, 'wire-smoke-test')
    $creatureSnapshotType.GetField('sequence', $publicInstance).SetValue($cTemplate, [long]1)
    $creatureSnapshotType.GetField('frame_id', $publicInstance).SetValue($cTemplate, [long]1)
    $creatureSnapshotType.GetField('scope', $publicInstance).SetValue($cTemplate, 'realized')
    $creatureSnapshotType.GetField('region', $publicInstance).SetValue($cTemplate, 'SU')
    $cItemType = [System.Collections.Generic.List`1].MakeGenericType($creatureSampleType)
    $cTypedList = [Activator]::CreateInstance($cItemType)
    for ($i = 0; $i -lt 40; $i++) {
        $c = [Activator]::CreateInstance($creatureSampleType, $true)
        $creatureSampleType.GetField('id', $publicInstance).SetValue($c, "creature-1-$i")
        $creatureSampleType.GetField('species', $publicInstance).SetValue($c, 'PinkLizard')
        $creatureSampleType.GetField('room', $publicInstance).SetValue($c, 'SU_A20')
        $creatureSampleType.GetField('region', $publicInstance).SetValue($c, 'SU')
        $creatureSampleType.GetField('precision', $publicInstance).SetValue($c, 'precise')
        $creatureSampleType.GetField('x', $publicInstance).SetValue($c, [float](100 + $i))
        $creatureSampleType.GetField('y', $publicInstance).SetValue($c, [float]200)
        $creatureSampleType.GetField('alive', $publicInstance).SetValue($c, $true)
        $creatureSampleType.GetField('realized', $publicInstance).SetValue($c, $true)
        $cTypedList.Add($c)
    }
    $chunkMethod = $senderType.GetMethod('ChunkCreatures', [Reflection.BindingFlags]'Static, NonPublic')
    $batches = $chunkMethod.Invoke($null, [object[]]@($cTemplate, $cTypedList, 2000, 32))
    if ($batches.Length -lt 2) { throw "Expected multi-part creature chunking, got $($batches.Length)" }
    $senderType.GetMethod('PublishCreatures', $internalInstance).Invoke($sender, [object[]]@($batches, 'realized'))
    $receivedCreatures = 0
    for ($p = 0; $p -lt $batches.Length; $p++) {
        $bytes = $udp.Receive([ref]$endpoint)
        if ($bytes.Length -gt 8192) { throw "Exceeded UDP max size: $($bytes.Length)" }
        $cmsg = ([Text.Encoding]::UTF8.GetString($bytes)) | ConvertFrom-Json
        if ($cmsg.type -ne 'creatures_snapshot' -or $cmsg.part_index -ne $p -or $cmsg.part_count -ne $batches.Length) {
            throw "Unexpected creature packet: $($cmsg | ConvertTo-Json -Compress)"
        }
        $receivedCreatures += $cmsg.creatures.Count
    }
    if ($receivedCreatures -ne 40) { throw "Expected 40 creatures across chunks, got $receivedCreatures" }
    $fin = [Activator]::CreateInstance($snapshotType, $true)
    $snapshotType.GetField('session_id', $publicInstance).SetValue($fin, 'wire-smoke-test')
    $snapshotType.GetField('sequence', $publicInstance).SetValue($fin, [long]2)
    $snapshotType.GetField('type', $publicInstance).SetValue($fin, 'session_end')
    $snapshotType.GetField('status', $publicInstance).SetValue($fin, 'ended')
    $senderType.GetMethod('Publish', $internalInstance).Invoke($sender, [object[]]@($fin))
    $json = [Text.Encoding]::UTF8.GetString($udp.Receive([ref]$endpoint))
    if (($json | ConvertFrom-Json).type -ne 'session_end') { throw "Unexpected message: $json" }
    $json
}
finally {
    $sender.Dispose()
    $udp.Dispose()
}
