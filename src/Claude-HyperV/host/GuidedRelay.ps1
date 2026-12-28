# Used only for new wizard profiles. The binaries and firewall rules belong to this project.
# Wintun calls its adapters "<name> Tunnel" and gives them a new InterfaceGuid whenever the VPN connects again. So the adapter
# is judged by what it is now, every time it is needed, and never by the number it had when the line was entered.
function Get-GuidedVpn([string]$Address){
 try{
  $all=@([Net.Dns]::GetHostAddresses($Address)|Where-Object AddressFamily -eq InterNetwork)
  if(!$all.Count){throw 'no IPv4'}
  $routes=@(Find-NetRoute -RemoteIPAddress $all[0].IPAddressToString -ErrorAction Stop)
  $ids=@($routes.InterfaceIndex|Where-Object {$_}|Sort-Object -Unique)
  if($ids.Count -ne 1){throw 'ambiguous route'}
  $adapter=Get-NetAdapter -IncludeHidden -InterfaceIndex $ids[0] -ErrorAction Stop
  if($adapter.Status -ne 'Up' -or $adapter.HardwareInterface -ne $false -or
     $adapter.InterfaceDescription -notmatch 'Wintun|WireGuard|TAP-Windows|OpenVPN|TUN (Interface|Adapter)|sing-box|Clash|Mihomo|\S Tunnel( #\d+)?$'){throw 'unverified tunnel adapter'}
  if(([guid]$adapter.InterfaceGuid) -eq [guid]::Empty){throw 'unknown tunnel identity'}
  return $adapter
 }catch{throw 'wizard-vpn-unavailable'}
}
function Assert-GuidedPath($Path){
 $item=[IO.Path]::GetFullPath($Path)
 if(!$item.StartsWith("$Root\",[StringComparison]::OrdinalIgnoreCase)){throw 'wizard-relay-path'}
 while($item -ine $Root){
  if((Test-Path -LiteralPath $item) -and ((Get-Item -Force -LiteralPath $item).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'wizard-relay-path'}
  $item=[IO.Path]::GetDirectoryName($item)
 }
}
function Set-GuidedRule($Spec){
 $existing=Get-NetFirewallRule -Name $Spec.Name -PolicyStore PersistentStore -ErrorAction SilentlyContinue
 if($existing){
  if($existing.Group -cne 'ClaudeVM Guided Network' -or ($existing|Get-NetFirewallApplicationFilter).Program -ine $Spec.Program){throw 'wizard-relay-rule'}
  $existing|Remove-NetFirewallRule -ErrorAction Stop
 }
 New-NetFirewallRule @Spec -PolicyStore PersistentStore -Group 'ClaudeVM Guided Network' -Profile Any -ErrorAction Stop|Out-Null
 $rule=Get-NetFirewallRule -Name $Spec.Name -PolicyStore ActiveStore -ErrorAction Stop
 $ports=$rule|Get-NetFirewallPortFilter
 $addr=$rule|Get-NetFirewallAddressFilter
 if($rule.Enabled -ne 'True' -or $rule.Profile -ne 'Any' -or $rule.Direction -ne $Spec.Direction -or $rule.Action -ne $Spec.Action -or
    ($rule|Get-NetFirewallApplicationFilter).Program -ine $Spec.Program -or $ports.Protocol -ne $Spec.Protocol){throw 'wizard-relay-rule'}
 if($Spec.ContainsKey('InterfaceAlias') -and @(Compare-Object @($Spec.InterfaceAlias|Sort-Object) @(($rule|Get-NetFirewallInterfaceFilter).InterfaceAlias|Sort-Object)).Count){throw 'wizard-relay-rule'}
 if($Spec.ContainsKey('LocalPort') -and [string]$ports.LocalPort -ne [string]$Spec.LocalPort){throw 'wizard-relay-rule'}
 foreach($key in 'LocalAddress','RemoteAddress'){if($Spec.ContainsKey($key) -and [string]$addr.$key -ne $Spec[$key]){throw 'wizard-relay-rule'}}
}
# In vpn mode the relay is bound to the VPN, and besides it may not use any physical adapter. An adapter that appears later, such as
# a phone on USB, gets a block rule of its own. Rules are only added here. The one from the start stays as it is, so there is no
# moment without it, and an added rule stays too: it only ever keeps this relay off a physical adapter.
function Get-GuidedBlockName([string]$Adapter){
 $sha=[Security.Cryptography.SHA256]::Create()
 try{return 'CVM-Guided-vpn-Out-'+[BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($Adapter)),0,8).Replace('-','')}finally{$sha.Dispose()}
}
# The adapters that this rule really blocks now. Throws when there is no such rule in force.
function Get-GuidedBlocked([string]$Name,[string]$Exe){
 $rule=@(Get-NetFirewallRule -Name $Name -PolicyStore ActiveStore -ErrorAction SilentlyContinue)
 if($rule.Count -ne 1 -or $rule[0].Enabled -ne 'True' -or $rule[0].Profile -ne 'Any' -or $rule[0].Direction -ne 'Outbound' -or $rule[0].Action -ne 'Block' -or
    ($rule[0]|Get-NetFirewallApplicationFilter).Program -ine $Exe -or ($rule[0]|Get-NetFirewallPortFilter).Protocol -ne 'TCP'){throw 'wizard-relay-firewall'}
 # An adapter that has been unplugged may no longer have a name. Then the present ones get rules of their own.
 try{return @(($rule[0]|Get-NetFirewallInterfaceFilter -ErrorAction Stop).InterfaceAlias|Where-Object {$_})}catch{return @()}
}
function Sync-GuidedBlock{
 $exe="$Root\tools\route-vpn\CVM-Route-vpn.exe"
 for($try=1;;$try++){
  try{
   $now=@(Get-NetAdapter -Physical -ErrorAction Stop|ForEach-Object Name|Sort-Object -Unique)
   $seen=$now -join "`n"
   # The rules are only read again when the adapters are not the ones of the last look.
   if($script:guidedBlocked -is [string] -and $script:guidedBlocked -ceq $seen){return}
   $covered=@(Get-GuidedBlocked 'CVM-Guided-vpn-Out' $exe)
   foreach($name in $now){
    if($covered -contains $name){continue}
    if([Management.Automation.WildcardPattern]::ContainsWildcardCharacters($name)){throw 'wizard-relay-firewall'}
    $own=Get-GuidedBlockName $name
    try{if(@(Get-GuidedBlocked $own $exe) -contains $name){continue}}catch{}
    Set-GuidedRule @{Name=$own;DisplayName=$own;Program=$exe;Direction='Outbound';Action='Block';Protocol='TCP';InterfaceAlias=@($name)}
   }
   $script:guidedBlocked=$seen
   return
  }catch{
   # A device that has just been plugged in may need a moment. When it cannot be blocked, the line is cut.
   if($try -ge 3){throw 'wizard-relay-firewall'}
   Start-Sleep 1
  }
 }
}
function Stop-GuidedRelay([ValidateSet('vpn','subscription')]$Mode){
 $file="$Root\tools\route-$Mode\CVM-Route-$Mode.exe"
 if(!(Test-Path -LiteralPath $file)){return}
 Assert-GuidedPath $file
 foreach($proc in @(Get-Process -Name "CVM-Route-$Mode" -ErrorAction SilentlyContinue)){
  if($proc.Path -ine $file){throw 'wizard-relay-occupied'}
  $proc.Kill()
  if(!$proc.WaitForExit(5000)){throw 'wizard-relay-occupied'}
 }
}
function Start-GuidedRelay($Name,$Profile){
 $mode=$Profile.mode
 if($mode -notin @('vpn','subscription')){throw 'wizard-relay-mode'}
 $port=if($mode -eq 'vpn'){18444}else{18445}
 if($Profile.firstHopIPv4 -ne '172.29.251.1' -or $Profile.firstHopPort -ne $port){throw 'wizard-relay-endpoint'}
 $all=@(Get-NetFirewallProfile -PolicyStore ActiveStore -ErrorAction Stop)
 if($all.Count -ne 3 -or @($all|Where-Object Enabled -ne True).Count){throw 'wizard-relay-firewall'}
 $interface='unused'
 if($mode -eq 'vpn'){
  $vpn=Get-GuidedVpn $Profile.socksIPv4
  $interface=$vpn.Name
 }
 $folder="$Root\tools\route-$mode";$exe="$folder\CVM-Route-$mode.exe";$source="$Root\tools\relay\mihomo.exe"
 Assert-GuidedPath $source
 Assert-GuidedPath $exe
 $hash='5A0231811A80B27477EBDEE15684B41946D01AFBD2114534E9A4B256125CA147'
 if((Get-FileHash -LiteralPath $source).Hash -cne $hash){throw 'wizard-relay-binary'}
 [void][IO.Directory]::CreateDirectory($folder)
 if(!(Test-Path -LiteralPath $exe)){[IO.File]::Copy($source,$exe,$false)}
 if((Get-FileHash -LiteralPath $exe).Hash -cne $hash){throw 'wizard-relay-binary'}
 # OpenGate has already detached the gateway and stopped guest networking.
 Stop-GuidedRelay $mode
 $in="CVM-Guided-$mode-In";$out="CVM-Guided-$mode-Out"
 Set-GuidedRule @{Name=$in;DisplayName=$in;Program=$exe;Action='Allow';Direction='Inbound';Protocol='UDP';InterfaceAlias='vEthernet (CVM-Claude-Uplink)';LocalAddress='172.29.251.1';RemoteAddress='172.29.251.2';LocalPort=$port}
 $deny=@{Name=$out;DisplayName=$out;Program=$exe;Direction='Outbound';Action='Block';Protocol='TCP'}
 if($mode -eq 'vpn'){
  $other=@(Get-NetAdapter -Physical|ForEach-Object Name|Sort-Object -Unique)
  if($other -contains $interface){throw 'wizard-vpn-unavailable'}
  if(!$other.Count){throw 'wizard-relay-firewall'}
  if(@($other|Where-Object {[Management.Automation.WildcardPattern]::ContainsWildcardCharacters($_)}).Count){throw 'wizard-relay-firewall'}
  $deny.InterfaceAlias=$other
 }else{
  # A subscription relay may contact the selected first hop, never the SOCKS exit directly.
  $deny.RemoteAddress=$Profile.socksIPv4
 }
 Set-GuidedRule $deny
 & $Python -B "$Root\host\simple_route.py" start $Name $interface
 if($LASTEXITCODE -ne 0){throw 'wizard-relay-start'}
}
