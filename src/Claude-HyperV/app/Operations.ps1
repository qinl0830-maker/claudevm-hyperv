function SafeReason([string]$text){
 switch -Regex ($text){
  'wizard-vpn-unavailable' {return 'WizardVpn'}
  'wizard-relay-' {return 'WizardRelay'}
  'wizard-fields' {return 'WizardFields'}
  'handoff-policy' {return 'HandoffPolicy'}
  'Desktop HvSocket' {return 'DesktopTransport'}
  'desktop settings' {return 'DesktopConfig'}
  'desktop update media' {return 'DesktopMedia'}
  'volume-busy' {return 'VolumeBusy'}
  'volume-identity|Unexpected exchange|exFAT|disk identity|Dedicated exchange|partition|missing-disk' {return 'VolumeIdentity'}
  'release-disk|release unverified|release-failed' {return 'GuestBusy'}
  'detach-failed|dismount-failed' {return 'Detach'}
  'mount-exchange|mount-failed' {return 'Mount'}
  'name-conflict|already exists' {return 'Conflict'}
  'hash-failed' {return 'Hash'}
  'different|differs from selected profile' {return 'IPv4'}
  'IPv6 route|IPv6 unexpectedly' {return 'IPv6'}
  'DNS Unbound|DNS system resolver|unbound' {return 'DNS'}
  'firewall not loaded|nftables|uplink ACL' {return 'Firewall'}
  'Gate: egress' {return 'Gate'}
  'gate denied|HTTPS exit observation' {return 'Probe'}
  'forwarding lease|outside tunnel|not armed|mihomo|verified gateway' {return 'Tunnel'}
  'COM1|serial|bootstrap failed' {return 'Serial'}
  'isolation|topology|switch type|VM identity|owned VM' {return 'Identity'}
  'operation.lock|lock-busy' {return 'Busy'}
  'Shut down both|vm-state|shutdown' {return 'Power'}
  'profile|configuration' {return 'Profile'}
  'ws-off' {return 'WSOff'}
  'vm-state|shut down|shutdown' {return 'Power'}
  'path-refused|link-refused|no-files' {return 'Path'}
  'denied|Unauthorized|elevated Windows PowerShell' {return 'Access'}
  default {return 'Failed'}
 }
}
function SendStage($code){[Console]::WriteLine((@{stage=$code}|ConvertTo-Json -Compress))}
function GateStage($message){
 switch -Regex ($message){
  'Starting the project GW' {SendStage 'GWStart';break}
  'waiting for gateway|elapsed=' {SendStage 'SerialWait';break}
  'Sealing guest|isolated while' {SendStage 'Seal';break}
  'checking IPv4' {SendStage 'Probing';break}
  'checks passed|GW passed' {SendStage 'Admitted';break}
 }
}
function ValidName($name){return ($name -is [string] -and $name -cmatch '^[A-Za-z0-9_-]{1,42}$' -and $name -notmatch '^(template|CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$')}
function GetStatus([switch]$CheckLease) {
 $active=ActiveName;if(!(ValidName $active)){throw 'invalid profile'}
 $list=@(foreach($item in [IO.Directory]::GetFiles("$Root\profiles",'*.json')){
  $name=[IO.Path]::GetFileNameWithoutExtension($item);if(!(ValidName $name)){continue}
  [ClaudeVM.Files]::Local($item)
  $ip='';try{$value=([IO.File]::ReadAllText($item)|ConvertFrom-Json).expectedIPv4;if($value -is [string] -and $value -cmatch '^\d{1,3}(\.\d{1,3}){3}$' -and [ipaddress]::Parse($value).ToString() -ceq $value){$ip=$value}}catch{}
  @{name=$name;ip=$ip}
 })
 $result=@{active=$active;profiles=$list};foreach($role in 'WS','GW'){try{$result[$role]=[string](ScopedVM $role).State}catch{$result[$role]='Unknown'}}
 if($CheckLease -and $result.WS -eq 'Running' -and $result.GW -eq 'Running'){
  $leaseLock=$null
  try{$leaseLock=LockProject;AssertTopology;$result.leaseState=if(Test-DesktopLease){'active'}else{'closed'}}
  catch{$result.leaseState='unknown'}finally{if($leaseLock){$leaseLock.Dispose()}}
 }
 return $result
}
function ReleaseGuest {
 $disks=@(GuestDisk);$w=ScopedVM WS
 if($disks.Count -gt 1 -or $w.State -notin @('Off','Running')){throw 'vm-state'}
 if($disks.Count){
  if($w.State -eq 'Running'){
   SendStage 'Release';$ack=CallGuest WS release-disk
   if($ack.safe -isnot [bool] -or !$ack.safe -or $ack.ok -isnot [bool] -or !$ack.ok){throw 'release-failed'}
  }
  $disks[0]|Remove-VMHardDiskDrive -ErrorAction Stop
  if(@(GuestDisk).Count -or (Get-VHD -Path $exchangeFile).Attached){throw 'detach-failed'}
 }
}
function CopyBatch($mode,$path,$request){
 $review=($request.op -eq 'sync' -or $request.review -eq $true)
 if($mode -eq 'send'){
  if($request.batch -cnotmatch '^[a-f0-9]{32}$'){throw 'path-refused'}
  $source="$Root\app\runtime\send-$($request.batch)";[ClaudeVM.Files]::Local($source)
  return [ClaudeVM.Files]::Send($path,[IO.Directory]::GetFiles($source),$review)
 }
 if($mode -eq 'receive'){return [ClaudeVM.Files]::Receive($path,"$Root\shared\from-vm",$review)}
 [void][ClaudeVM.Files]::Box($path,'to-vm');[void][ClaudeVM.Files]::Box($path,'from-vm');return 0,0
}
function ExchangeBatch($mode,$request){
 if((ScopedVM WS).State -ne 'Running'){throw 'ws-off'}
 CheckDisk;ReleaseGuest;SendStage 'HostMount';$path=HostPath
 try{
  SendStage 'Verifying'
  if($mode -eq 'sync'){
   $sent=@(0,0);if($request.batch){$sent=@(CopyBatch send $path $request)}
   $received=@(CopyBatch receive $path $request)
  }else{$count=@(CopyBatch $mode $path $request)}
 }finally{ReleaseHost $path ${function:SendStage};$mount=MountDesktop ${function:SendStage}}
 if($mode -eq 'sync'){return @{sent=$sent[0];received=$received[0];sentAdded=$sent[1];receivedAdded=$received[1];mount=$mount}}
 return @{count=$count[0];added=$count[1];mount=$mount}
}
function PowerDown {
 $w=ScopedVM WS;$g=ScopedVM GW
 $stable=@('Off','Running','Saved','Paused')
 if($w.State -notin $stable -or $g.State -notin $stable){throw 'vm-state'}
 CheckDisk
 if($w.State -in @('Saved','Paused')){
  $disk=Get-VHD -Path $exchangeFile -ErrorAction Stop
  if($disk.Attached -and $null -ne $disk.DiskNumber -and !@(GuestDisk).Count){$path=HostPath;ReleaseHost $path}
  Assert-WorkstationRestoreDisk
  AssertTopology
  $g=ScopedVM GW
  if($g.State -eq 'Running'){
   $wan=Get-VMNetworkAdapter -VM $g -Name WAN -ErrorAction Stop
   if($wan.SwitchName){Disconnect-VMNetworkAdapter -VMNetworkAdapter $wan -ErrorAction Stop}
   $wan=Get-VMNetworkAdapter -VM $g -Name WAN -ErrorAction Stop
   if(!$wan -or $wan.SwitchName){throw 'Gateway isolation mismatch'}
  }elseif($g.State -notin @('Off','Saved','Paused')){throw 'vm-state'}
  Set-ProjectVMPower WS ([string]$w.State)
 }
 ReleaseGuest
 if((Get-VHD -Path $exchangeFile).Attached){$path=HostPath;ReleaseHost $path}
 foreach($role in 'WS','GW'){
  $vm=ScopedVM $role
  if($role -eq 'GW' -and (ScopedVM WS).State -ne 'Off'){throw 'shutdown incomplete'}
  if($vm.State -eq 'Off'){continue}
  SendStage ('Stop'+$role)
  if($role -eq 'GW' -and $vm.State -in @('Saved','Paused')){Set-ProjectVMPower GW ([string]$vm.State)}
  Set-ProjectVMPower $role Running
 }
 if((ScopedVM WS).State -ne 'Off' -or (ScopedVM GW).State -ne 'Off'){throw 'shutdown incomplete'}
 foreach($mode in 'vpn','subscription'){
  if(Test-Path -LiteralPath "$Root\tools\route-$mode\CVM-Route-$mode.exe"){
   . "$Root\host\GuidedRelay.ps1"
   Stop-GuidedRelay $mode
  }
 }
 @{}
}
function InvokeDesk($request){
 if($request.op -eq 'status'){return GetStatus -CheckLease:($request.checkLease -is [bool] -and $request.checkLease)}
 if($request.op -eq 'open'){
  if(!(ValidName $request.name)){throw 'invalid profile'}
  $mode=$request.resolution
  if(!$mode){$mode='1600x900'}
  if($mode -cnotin @('1600x900','1920x1080','1366x768','fullscreen')){throw 'Invalid desktop settings'}
  $ticket=@(& "$Root\Start-ClaudeVM.ps1" -DesktopTicket -NoWindow -ExpectedProfile $request.name -DesktopResolution $mode -StageSink {param($text) GateStage $text})
  $id=[guid]::Empty;if(!$ticket.Count -or ![guid]::TryParseExact([string]$ticket[-1].machine,'D',[ref]$id) -or $id -eq [guid]::Empty){throw 'Desktop VM identity mismatch'}
  return @{machine=$id.ToString('D');mode=$mode;textClipboard=($ticket[-1].textClipboard -eq $true);mount=$ticket[-1].mount}
 }
 if($request.op -eq 'select'){
  if(!(ValidName $request.name)){throw 'invalid profile'}
  & "$Root\Select-ClaudeIP.ps1" -Name $request.name *> $null;return @{}
 }
 try{$lock=LockProject}catch{throw 'lock-busy'}
 try{
  switch -Exact ($request.op){
   'create' {
    if($request.profile.mode -eq 'vpn'){
     . "$Root\host\GuidedRelay.ps1"
     $hostName=[string]$request.profile.address
     if($hostName -notmatch '^[a-zA-Z0-9.-]{1,253}$'){throw 'wizard-fields'}
     $vpn=Get-GuidedVpn $hostName
     $request.profile|Add-Member -NotePropertyName vpnGuid -NotePropertyValue ([guid]$vpn.InterfaceGuid).ToString('D') -Force
    }
    $request|ConvertTo-Json -Compress -Depth 5| & $Python -B "$Root\app\profile_form.py" 2>$null
    if($LASTEXITCODE -ne 0){if($request.profile.mode){throw 'wizard-fields'};throw 'invalid profile'}
    return @{}
   }
   'send' {return ExchangeBatch send $request}
   'sync' {if($null -ne $request.batch -and ($request.batch -isnot [string] -or $request.batch -cnotmatch '^[a-f0-9]{32}$')){throw 'path-refused'};return ExchangeBatch sync $request}
   'receive' {return ExchangeBatch receive $request}
   'prepare' {return @{mount=(Connect-DesktopTransfer ${function:SendStage})}}
   'stop' {return PowerDown}
   default {throw 'path-refused'}
  }
 }finally{$lock.Dispose()}
}
