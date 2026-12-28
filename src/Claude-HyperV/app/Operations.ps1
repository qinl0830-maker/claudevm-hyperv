function SafeReason([string]$text,[switch]$ViewOpen){
 # Only exact, known channel errors from an open may ask for a new full
 # admission. Never infer readiness or replay a business command on this pipe.
 if($ViewOpen){
  if($text -cmatch '^Guest operation failed: GW/(probe|fault-status) \(COM1 startup (?:handshake timeout|\1 no reply)\)$'){return 'GatewayCheckSilent'}
  if($text -cmatch '^Guest operation failed: WS/public \(COM1 startup (?:handshake timeout|public no reply)\)$'){return 'DesktopCheckSilent'}
  if($text -match 'operation failed: (GW|WS)/(arm|seal|password|mount-exchange|release-disk) \(COM1 (startup [a-z-]+ no reply|pipe disconnected|startup short write)\)'){return 'Interrupted'}
 }
 switch -Regex ($text){
  '^Selected profile changed$' {return 'ProfileChanged'}
  '^Workstation private link not ready$' {return 'LinkWait'}
  'COM1 pipe access denied' {return 'Access'}
  'unexpected serial peer|wrong agent identity|workstation handshake failed|control handshake failed' {return 'Identity'}
  'login-file' {return 'LoginFile'}
  'login-refused' {return 'LoginRefused'}
  'login-unsure' {return 'LoginUnsure'}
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
  'operation failed: WS/[a-z0-9-]+ \(COM1 |WS bootstrap failed' {return 'WSSerial'} # the exit has passed, only the workstation is silent
  '\(COM1 ' {return 'Serial'} # nobody answered, so nothing is known about the exit
  'Gate: egress' {return 'Gate'}
  'gate denied|HTTPS exit observation' {return 'Probe'}
  'forwarding lease|outside tunnel|not armed|mihomo|verified gateway' {return 'Tunnel'}
  'COM1|serial|bootstrap failed' {return 'Serial'}
  'isolation|topology|switch type|VM identity|owned VM' {return 'Identity'}
  'operation.lock|lock-busy' {return 'Busy'}
  'gateway-ws-on' {return 'WSOn'}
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
  '^Booting WS offline during gateway checks\.$' {SendStage 'WSOffline';break}
  '^Verifying workstation egress\.$' {SendStage 'WSExit';break}
  '^Checking transfer disk handoff\.$' {SendStage 'TransferCheck';break}
  '^Verifying egress after disk handoff\.$' {SendStage 'FinalExit';break}
  'Waiting for previous desktop check' {SendStage 'OpenWait';break}
  'WS waiting for workstation|WS elapsed=' {SendStage 'WSStart';break} # the exit has passed by then, only the workstation is still booting
  'waiting for gateway|elapsed=' {SendStage 'SerialWait';break}
  'Sealing guest|isolated while' {SendStage 'Seal';break}
  'checking IPv4' {SendStage 'Probing';break}
  'checks passed|GW passed' {SendStage 'Admitted';break}
  'Opening the line again' {SendStage 'Again';break}
  'answers again' {SendStage 'Answers';break}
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
# Windows asks the gateway to shut down. One that hears neither that nor its serial line would stay on for ever, so it is switched off:
# the workstation is off by then, and the gateway holds no data of the user. The workstation itself is never switched off like that.
function Stop-ProjectGateway([int]$Seconds){
 try{Set-ProjectVMPower GW Running -Seconds $Seconds;return}catch{$slow=$_}
 $g=ScopedVM GW
 if($g.State -eq 'Off'){return}
 if((ScopedVM WS).State -ne 'Off'){throw 'gateway-ws-on'}
 $deaf=$false
 try{$null=CallGuest GW ping}catch{$deaf=$_.Exception.Message -match '\(COM1 '}
 if(!$deaf){throw $slow}
 Stop-VM -VM $g -TurnOff -Force -Confirm:$false -ErrorAction Stop
 for($i=0;$i -lt 20 -and (ScopedVM GW).State -ne 'Off';$i++){Start-Sleep -Milliseconds 500}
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
  if($role -eq 'GW'){Stop-ProjectGateway 120}else{Set-ProjectVMPower $role Running}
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
# A gateway that is on but silent, usually after days without a pause. The owner asked for a fresh start of it.
# Only while the workstation is off, so nothing can be on its way, and only when it really does not answer.
# Nothing is admitted here: the way out is cut first, and the start that follows runs every check of the exit again.
function Restart-SilentGateway {
 AssertTopology
 if((ScopedVM WS).State -ne 'Off'){throw 'gateway-ws-on'}
 $g=ScopedVM GW
 if($g.State -eq 'Off'){return @{restarted=$false}}
 if($g.State -ne 'Running'){throw 'vm-state'}
 Disconnect-DesktopUplink
 try{$null=CallGuest GW ping;return @{restarted=$false}}catch{if($_.Exception.Message -notmatch '\(COM1 '){throw}}
 SendStage 'GWRestart'
 Stop-ProjectGateway 40
 if((ScopedVM GW).State -ne 'Off'){throw 'shutdown incomplete'}
 return @{restarted=$true}
}
function Invoke-ClientMaintenance($request) {
 $op=$request.op
 if($op -isnot [string] -or $op -cnotin @('desktop-check','desktop-install','desktop-state')){throw 'path-refused'}
 $fields=if($op -ceq 'desktop-install'){@('op','ticket')}else{@('op')}
 if(@($request.psobject.Properties.Name | Where-Object {$_ -cnotin $fields}).Count){throw 'path-refused'}
 if($op -ceq 'desktop-install' -and ($request.ticket -isnot [string] -or $request.ticket -cnotmatch '\A[0-9a-f]{32}\z')){throw 'path-refused'}
 AssertTopology
 if((ScopedVM WS).State -ne 'Running' -or (ScopedVM GW).State -ne 'Running'){throw 'ws-off'}
 if($op -cne 'desktop-state'){
  $selected=ActiveName
  if(!(ValidName $selected) -or !(Test-DesktopLease)){throw 'forwarding lease closed'}
  $expected=(ProfileInfo $selected).expectedIPv4
  ProbeGate $expected | Out-Null
  Confirm-DesktopNetwork $expected
  if((ActiveName) -cne $selected -or !(Test-DesktopLease)){throw 'forwarding lease closed'}
 }
 $call=if($op -ceq 'desktop-install'){'desktop-install-'+$request.ticket}else{$op}
 $row=CallGuest WS $call
 if($row.ok -isnot [bool] -or !$row.ok -or $row.state -cnotin @('idle','checking','installing','available','updated','current','failed') -or
    $row.phase -isnot [string] -or $row.phase -cnotmatch '\A[a-z-]{2,36}\z'){throw 'desktop-state-invalid'}
 $pattern='\A[0-9]+(?:\.[0-9]+){1,4}(?:[-+~][a-zA-Z0-9.+~\-]+)?\z'
 foreach($v in @($row.installed,$row.target)){if($v -isnot [string] -or $v.Length -gt 60 -or ($v -and $v -cnotmatch $pattern)){throw 'desktop-version-invalid'}}
 if($row.state -ne 'idle' -and ($row.ticket -isnot [string] -or $row.ticket -cnotmatch '\A[0-9a-f]{32}\z')){throw 'desktop-ticket-invalid'}
 if($row.state -in @('available','updated','current')){
  $actual=CallGuest WS inspect
  if($actual.ok -isnot [bool] -or !$actual.ok -or $actual.ready -isnot [bool] -or !$actual.ready -or
     ([string]$actual.packages) -cnotmatch '(?m)^claude-desktop(?::amd64)?=([0-9a-zA-Z.:\-+~]{1,60})\r?$'){throw 'desktop-package-missing'}
  if($Matches[1] -cne $row.installed -or !$row.target -or ($row.state -ne 'available' -and $row.target -cne $row.installed)){
    throw 'desktop-version-mismatch'
  }
  if(!(Test-DesktopLease)){throw 'forwarding lease closed'}
 }
 return @{state=$row.state;phase=$row.phase;ticket=[string]$row.ticket;installed=$row.installed;target=$row.target}
}
function InvokeDesk($request){
 if($request.op -eq 'status'){return GetStatus -CheckLease:($request.checkLease -is [bool] -and $request.checkLease)}
 if($request.op -eq 'open'){
  if(!(ValidName $request.name)){throw 'invalid profile'}
  [ClaudeVM.Files]::Local("$Root\profiles\$($request.name).json")
  $mode=$request.resolution
  if(!$mode){$mode='auto'}
  if($mode -cnotin @('auto','1600x900','1920x1080','1366x768','fullscreen')){throw 'Invalid desktop settings'}
  $ticket=@(& "$Root\Start-ClaudeVM.ps1" -DesktopTicket -NoWindow -ExpectedProfile $request.name -DesktopResolution $mode -StageSink {param($text) GateStage $text})
  $id=[guid]::Empty;if(!$ticket.Count -or ![guid]::TryParseExact([string]$ticket[-1].machine,'D',[ref]$id) -or $id -eq [guid]::Empty){throw 'Desktop VM identity mismatch'}
  return @{machine=$id.ToString('D');mode=$mode;textClipboard=($ticket[-1].textClipboard -eq $true);mount=$ticket[-1].mount}
 }
 if($request.op -eq 'select'){
  if(!(ValidName $request.name)){throw 'invalid profile'}
  & "$Root\Select-ClaudeIP.ps1" -Name $request.name *> $null;return @{}
 }
 # A status refresh or network check holds the same exclusive lock as a transfer.
 # Only wait for acquisition, before dispatching stop. Never replay PowerDown.
 $lock=$null
 if($request.op -ceq 'stop'){
  $waiting=[Diagnostics.Stopwatch]::StartNew()
  $announced=$false
  do{
   try{$lock=LockProject}
   catch [IO.IOException]{
    $native=$_.Exception.GetBaseException().HResult -band 65535
    if($native -notin 32,33){throw 'stop-lock-io'}
    if(!$announced){SendStage 'StopWait';$announced=$true}
    Start-Sleep -Milliseconds 200
   }
   catch [UnauthorizedAccessException]{throw 'denied'}
   catch{throw 'stop-lock-io'}
  }while(!$lock -and $waiting.Elapsed.TotalSeconds -lt 20)
  if(!$lock){throw 'lock-busy'}
 }else{
  try{$lock=LockProject}catch{throw 'lock-busy'}
 }
 try{
  if($request.op -cin @('desktop-check','desktop-install','desktop-state')){return Invoke-ClientMaintenance $request}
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
   'login' {
    if(@($request.psobject.Properties.Name|Where-Object {$_ -cne 'op'}).Count){throw 'path-refused'} # a password never travels in a request
    if((ScopedVM WS).State -ne 'Running'){throw 'ws-off'}
    SendStage 'LoginSet';Set-WorkstationLogin;return @{}
   }
   'stop' {return PowerDown}
   'gateway-restart' {
    if(@($request.psobject.Properties.Name|Where-Object {$_ -cne 'op'}).Count){throw 'path-refused'}
    return Restart-SilentGateway
   }
   default {throw 'path-refused'}
  }
 }finally{$lock.Dispose()}
}
