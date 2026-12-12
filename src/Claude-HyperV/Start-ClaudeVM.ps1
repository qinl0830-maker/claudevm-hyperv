param([switch]$NoWindow,[switch]$DesktopTicket,[ValidatePattern('^[A-Za-z0-9_-]{1,42}$')][string]$ExpectedProfile,[scriptblock]$StageSink,[ValidateSet('1600x900','1920x1080','1366x768','fullscreen')][string]$DesktopResolution)
. "$PSScriptRoot\host\Common.ps1"
. "$PSScriptRoot\host\WorkstationBootstrap.ps1"
Admin
if($StageSink){function Write-Stage([string]$Message){ & $StageSink $Message }}
$lock=LockProject
try{
 if($ExpectedProfile -and (ActiveName) -cne $ExpectedProfile){throw 'Selected profile changed'}
 $wsState=[string](ScopedVM WS).State
 if($wsState -in @('Running','Saved','Paused')){
  $profileData=ProfileInfo (ActiveName)
  Start-WorkstationDeployment $profileData -DesktopRecheck:$DesktopTicket
  $desktopIPv4=$profileData.expectedIPv4
 }else{
  if($wsState -ne 'Off'){throw 'vm-state unsupported'}
  if($DesktopResolution){Install-DesktopThemeMedia}
  $result=LaunchChecked (ActiveName)
  $desktopIPv4=$result.ipv4
  $result|Select-Object ipv4,dns,ipv6Blocked,firewall
 }
 if($DesktopTicket){
  . "$PSScriptRoot\host\DesktopConnect.ps1"
  $desktop=Get-DesktopOwner
  if($desktop.State -ne 'Running' -or $desktop.EnhancedSessionTransportType -ne 'HvSocket'){throw 'Desktop VM identity mismatch'}
  WaitGuest WS 120
  Confirm-DesktopNetwork $desktopIPv4
  $status=CallGuest WS session-status
  if($status.vsock3389 -isnot [bool] -or !$status.vsock3389 -or $status.tcp3389 -isnot [bool] -or $status.tcp3389 -or $status.xrdp -isnot [bool] -or !$status.xrdp -or $status.sesman -isnot [bool] -or !$status.sesman){throw 'Desktop HvSocket unavailable'}
 }
 if($DesktopTicket -or !$NoWindow){
  if(!$DesktopTicket){WaitGuest WS 120;Confirm-DesktopNetwork $desktopIPv4}
  . "$PSScriptRoot\host\Exchange.ps1"
  $mount=$null
  try{$mount=Connect-DesktopTransfer}catch{
   Write-Stage 'Desktop admitted; transfer disk not confirmed. Retry the transfer disk connection from the workbench.'
  }
  # A disk handoff can wait for the host or guest. Recheck egress before issuing the desktop ticket.
  Confirm-DesktopNetwork $desktopIPv4
  if($DesktopTicket){return @{machine=$desktop.Id.ToString('D');textClipboard=($status.clipboardFilesBlocked -is [bool] -and $status.clipboardFilesBlocked);mount=$mount}}
 }
 if(!$NoWindow){
  if($DesktopResolution){. "$PSScriptRoot\host\DesktopConnect.ps1";Open-ConfiguredDesktop $DesktopResolution}else{UI}
 }
}finally{$lock.Dispose()}
