# Called only with the project operation lock held.
function Update-DesktopNetworkWatch($ProfileName,$ProfileHash,$MachineId,$Owner,$Guided=$null){
 if($Owner.HasExited -or (ActiveName) -cne $ProfileName){return 'ended'}
 if((Get-FileHash -LiteralPath "$Root\profiles\$ProfileName.json").Hash -cne $ProfileHash){return 'ended'}
 $w=ScopedVM WS;$g=ScopedVM GW
 # Never let a stale watch disconnect a different session.
 if($w.Id -ne $MachineId -or $w.State -ne 'Running'){return 'ended'}
 try{
  if($g.State -ne 'Running'){throw 'Gateway not running'}
  AssertTopology
  $wan=Get-VMNetworkAdapter -VM $g -Name WAN -ErrorAction Stop
  if(!$wan -or $wan.SwitchName -ne $Outside){throw 'Unexpected gateway uplink'}
  if(!(Test-DesktopLease)){throw 'forwarding lease closed; rearm required'}
  if($Guided.mode -isnot [string] -or $Guided.mode -cnotin @('vpn','subscription')){throw 'Invalid guided mode'}
  if($Guided.mode -ceq 'vpn'){
   . "$PSScriptRoot\GuidedRelay.ps1"
   $adapter=Get-GuidedVpn $Guided.socksIPv4
   if(([guid]$adapter.InterfaceGuid) -ne ([guid]$Guided.vpnGuid)){throw 'wizard-vpn-unavailable'}
  }
  ProbeGate $Guided.expectedIPv4|Out-Null
  return 'healthy'
 }catch{
  # Revalidate the project GW and verify detachment. Never resume on an unknown result.
  Disconnect-DesktopUplink
  throw
 }
}
