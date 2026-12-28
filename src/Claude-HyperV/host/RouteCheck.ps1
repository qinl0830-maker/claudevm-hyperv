# Tries a typed line before it is saved. One request comes in on the input, one short answer goes out. Nothing is written down.
# The adapter is judged by the same function that judges it for the gateway, and the connection is tied to it.
$ErrorActionPreference='Stop'
$Root=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$OutputEncoding=[Text.UTF8Encoding]::new($false)
[Console]::InputEncoding=$OutputEncoding;[Console]::OutputEncoding=$OutputEncoding
$env:PYTHONPATH="$Root\tools\py";$env:PYTHONNOUSERSITE='1';$env:PYTHONUTF8='1'
$why='failed'
try{
 $line=[Console]::In.ReadLine()
 $server=[string]($line|ConvertFrom-Json).address
 if($server -cnotmatch '^[a-zA-Z0-9.-]{1,253}$'){throw 'address'}
 $python=[IO.File]::ReadAllText("$Root\state\python.txt").Trim()
 $why='name'
 $address=@([Net.Dns]::GetHostAddresses($server)|Where-Object AddressFamily -eq InterNetwork)[0].IPAddressToString
 if(!$address){throw 'no IPv4'}
 $why='vpn'
 . "$PSScriptRoot\GuidedRelay.ps1"
 $adapter=(Get-GuidedVpn $address).ifIndex
 $why='failed'
 $said=$line|& $python -B "$PSScriptRoot\route_check.py" $address $adapter
 if($LASTEXITCODE -or !$said){throw 'no answer'}
 $said
}catch{@{why=$why}|ConvertTo-Json -Compress}
