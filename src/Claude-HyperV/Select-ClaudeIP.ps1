param([Parameter(Mandatory)][ValidatePattern('^[A-Za-z0-9_-]{1,42}$')][string]$Name)
. "$PSScriptRoot\host\Common.ps1"
if((Test-Path "$Root\state\GW.id") -or (Test-Path "$Root\state\WS.id")){Admin}
$lock=LockProject
try{
 $p=ProfileInfo $Name
 foreach($role in 'GW','WS'){if((Test-Path "$Root\state\$role.id") -and (ScopedVM $role).State -ne 'Off'){throw 'Shut down both new VMs before switching profiles'}}
 $target="$Root\state\active.txt";$tmp="$Root\state\active.next"
 [IO.File]::WriteAllText($tmp,$Name)
 [IO.File]::Replace($tmp,$target,"$Root\state\previous-profile.txt")
 $p|Select-Object expectedIPv4,firstHopIPv4,firstHopPort
}finally{$lock.Dispose()}
