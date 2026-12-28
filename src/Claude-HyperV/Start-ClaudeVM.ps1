param([switch]$NoWindow,[switch]$DesktopTicket,[ValidatePattern('^[A-Za-z0-9_-]{1,42}$')][string]$ExpectedProfile,[scriptblock]$StageSink,[ValidateSet('auto','1600x900','1920x1080','1366x768','fullscreen')][string]$DesktopResolution)
. "$PSScriptRoot\host\Common.ps1"
. "$PSScriptRoot\host\WorkstationBootstrap.ps1"
Admin
if($StageSink){function Write-Stage([string]$Message){ & $StageSink $Message }}
function Lock-DesktopLaunch {
 if(!$DesktopTicket -or !$StageSink -or $env:CVM_VIEW_OPEN_PID -cne [string]$PID){return LockProject}
 # A check in progress owns the same file. Wait only for a sharing violation
 # before dispatch; never retry a command whose side effects are uncertain.
 $timer=[Diagnostics.Stopwatch]::StartNew();$announced=$false
 do{
  try{return LockProject}
  catch [IO.IOException]{
   if(($_.Exception.GetBaseException().HResult -band 65535) -notin 32,33){throw}
   if(!$announced){Write-Stage 'Waiting for previous desktop check.';$announced=$true}
   Start-Sleep -Milliseconds 200
  }
 }while($timer.Elapsed.TotalSeconds -lt 15)
 throw 'lock-busy'
}
$pickerMounted=$false
$lock=Lock-DesktopLaunch
try{
 if($ExpectedProfile -and (ActiveName) -cne $ExpectedProfile){throw 'Selected profile changed'}
 $dailyOpen=($DesktopTicket -and $DesktopResolution -and $ExpectedProfile -and $StageSink -and $env:CVM_VIEW_OPEN_PID -ceq [string]$PID)
 $early=$false;$coldAdmitted=$false
 if($dailyOpen -and [IO.Directory]::GetFiles("$Root\state",'boot-*.pending').Length){Repair-InterruptedDesktopBoot}
 $wsState=[string](ScopedVM WS).State
 if($wsState -in @('Running','Saved','Paused')){
  $profileData=ProfileInfo (ActiveName)
  Start-WorkstationDeployment $profileData -DesktopRecheck:$DesktopTicket
  $desktopIPv4=$profileData.expectedIPv4
 }else{
  if($wsState -ne 'Off'){throw 'vm-state unsupported'}
  if($DesktopResolution){$pickerMounted=Install-DesktopThemeMedia -Picker:$dailyOpen}
  $early=($dailyOpen -and (ScopedVM GW).State -eq 'Off')
  if($early){$result=Open-ColdDesktop $ExpectedProfile;$coldAdmitted=$true}
  else{$result=LaunchChecked (ActiveName)}
  $desktopIPv4=$result.ipv4
  $result|Select-Object ipv4,dns,ipv6Blocked,firewall
 }
 if($DesktopTicket){
  . "$PSScriptRoot\host\DesktopConnect.ps1"
  $desktop=Get-DesktopOwner
  if($desktop.State -ne 'Running' -or $desktop.EnhancedSessionTransportType -ne 'HvSocket'){throw 'Desktop VM identity mismatch'}
  $runningLongEnough=($desktop.Uptime -is [timespan] -and (($wsState -eq 'Running' -and $desktop.Uptime.TotalSeconds -ge 30) -or ($early -and $desktop.Uptime.TotalSeconds -ge 10)))
  WaitGuest WS 120 -AlreadyUp:$runningLongEnough
  if($early){Wait-DesktopPrivateRoute}
  if($dailyOpen){Write-Stage 'Verifying workstation egress.'}
  Confirm-DesktopNetwork $desktopIPv4
  if($pickerMounted){Restore-PickerMedia;$pickerMounted=$false}
  $status=CallGuest WS session-status
  if($status.vsock3389 -isnot [bool] -or !$status.vsock3389 -or $status.tcp3389 -isnot [bool] -or $status.tcp3389 -or $status.xrdp -isnot [bool] -or !$status.xrdp -or $status.sesman -isnot [bool] -or !$status.sesman){throw 'Desktop HvSocket unavailable'}
 }
 if($DesktopTicket -or !$NoWindow){
  if(!$DesktopTicket){WaitGuest WS 120;Confirm-DesktopNetwork $desktopIPv4}
  . "$PSScriptRoot\host\Exchange.ps1"
  $mount=$null
  if($dailyOpen){Write-Stage 'Checking transfer disk handoff.'}
  try{$mount=Connect-DesktopTransfer}catch{
   Write-Stage 'Desktop admitted; transfer disk not confirmed. Retry the transfer disk connection from the workbench.'
  }
  # A disk handoff can wait for the host or guest. Recheck egress before issuing the desktop ticket.
  if($dailyOpen){Write-Stage 'Verifying egress after disk handoff.'}
  Confirm-DesktopNetwork $desktopIPv4
  if($coldAdmitted -and (ActiveName) -cne $ExpectedProfile){throw 'Selected profile changed'}
  if($DesktopTicket){return @{machine=$desktop.Id.ToString('D');textClipboard=($status.clipboardFilesBlocked -is [bool] -and $status.clipboardFilesBlocked);mount=$mount}}
 }
 if(!$NoWindow){
  if($DesktopResolution){. "$PSScriptRoot\host\DesktopConnect.ps1";Open-ConfiguredDesktop $DesktopResolution}else{UI}
 }
}catch{
 if($coldAdmitted){Disconnect-DesktopUplink}
 throw
}finally{
 try{
  if($pickerMounted){
   . "$Root\host\DesktopConnect.ps1"
   Restore-PickerMedia
  }
 }finally{$lock.Dispose()}
}
