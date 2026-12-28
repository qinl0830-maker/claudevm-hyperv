# Between two looks. The time goes by the clock of the PC: when it has slept meanwhile, the next look comes at once, because what
# was right before says nothing about now. True when the program that asked for the watch has ended.
function Wait-NextLook($Owner,[int]$Milliseconds){
 $until=[datetime]::UtcNow.AddMilliseconds($Milliseconds)
 while(($left=($until-[datetime]::UtcNow).TotalMilliseconds) -gt 0){
  if($Owner.WaitForExit([int][Math]::Ceiling([Math]::Min($left,1500)))){return $true}
 }
 return $false
}
# Called only with the project operation lock held.
# What can be looked at without asking the public network: the gateway, its switches, its forwarding lease, the VPN and its route.
function Assert-DesktopLine($Gateway,$Guided){
 if($Gateway.State -ne 'Running'){throw 'Gateway not running'}
 AssertTopology
 $wan=Get-VMNetworkAdapter -VM $Gateway -Name WAN -ErrorAction Stop
 if(!$wan -or $wan.SwitchName -ne $Outside){throw 'Unexpected gateway uplink'}
 if(!(Test-DesktopLease)){throw 'forwarding lease closed; rearm required'}
 if($Guided.mode -isnot [string] -or $Guided.mode -cnotin @('vpn','subscription')){throw 'Invalid guided mode'}
 if($Guided.mode -ceq 'vpn'){
  . "$PSScriptRoot\GuidedRelay.ps1"
  $null=Get-GuidedVpn $Guided.socksIPv4
  Sync-GuidedBlock
 }
}
# The gateway asked, and no answer came in time. That is what a full line looks like. The gateway asks last, after its firewall,
# routes and IPv6 were right. An answer that is wrong, refused or missing for any other reason is never meant here.
function Test-LateAnswer([string]$Message){
 return $Message -cmatch '\AGuest operation failed: GW/probe \(guest refused: (DNS Unbound timeout|HTTPS exit observation failed at (api\.ipify\.org|checkip\.amazonaws\.com) \(curl 28\))\)\z'
}
# $Late: the look before this one ended with a late answer. A second one in a row cuts.
function Update-DesktopNetworkWatch($ProfileName,$ProfileHash,$MachineId,$Owner,$Guided=$null,[bool]$Late=$false){
 if($Owner.HasExited -or (ActiveName) -cne $ProfileName){return 'ended'}
 if((Get-FileHash -LiteralPath "$Root\profiles\$ProfileName.json").Hash -cne $ProfileHash){return 'ended'}
 $w=ScopedVM WS;$g=ScopedVM GW
 # Never let a stale watch disconnect a different session.
 if($w.Id -ne $MachineId -or $w.State -ne 'Running'){return 'ended'}
 try{
  Assert-DesktopLine $g $Guided
  try{ProbeGate $Guided.expectedIPv4|Out-Null}catch{
   if($Late -or !(Test-LateAnswer $_.Exception.Message)){throw}
   # Only when all the rest is right at this very moment. The gateway keeps watching the line itself meanwhile, every few seconds.
   Assert-DesktopLine (ScopedVM GW) $Guided
   return 'waiting'
  }
  return 'healthy'
 }catch{
  # Revalidate the project GW and verify detachment. Never resume on an unknown result.
  Disconnect-DesktopUplink
  throw
 }
}
