param([Parameter(Mandatory)][ValidateSet('Host','Guest')][string]$Side)
. "$PSScriptRoot\host\Common.ps1"
. "$PSScriptRoot\host\Exchange.ps1"
Admin
$lock=LockProject
try {if($Side -eq 'Host'){ToHost}else{
 if((ScopedVM WS).State -ne 'Running'){throw 'Start the workstation before opening the exchange volume.'}
 ToGuest
 (CallGuest WS mount-exchange).path
}}finally{$lock.Dispose()}
