$exchangeFile="$Root\shared\CVMFILES.vhdx"
function GuestDisk { @(Get-VMHardDiskDrive -VM (ScopedVM WS)|Where-Object Path -eq $exchangeFile) }
function CheckDisk {
 [ClaudeVM.Files]::Local($exchangeFile)
 if(![IO.File]::Exists($exchangeFile)){throw 'missing-disk'}
 $v=Get-VHD -Path $exchangeFile
 if($v.Path -ine $exchangeFile -or $v.ParentPath -or $v.Size -ne 4GB -or $v.VhdType -ne 'Dynamic'){throw 'volume-identity'}
}
function HostPath {
 $paths=@(HostVolume);if($paths.Count -ne 1 -or $paths[0] -notmatch '^[A-Z]:\\$'){throw 'volume-identity'}
 $v=Get-VHD -Path $exchangeFile;$part=Get-Partition -DriveLetter $paths[0][0]
 if(!$v.Attached -or $null -eq $v.DiskNumber -or $null -eq $part -or $part.DiskNumber -ne $v.DiskNumber -or $part.IsBoot -or $part.IsSystem){throw 'volume-identity'}
 $paths[0]
}
function VolumeLock($path){[ClaudeVM.Files]::LockVolume($path)}
function ReleaseHost($path,[scriptblock]$Stage){
 if($Stage){& $Stage 'Dismount'};if(@(GuestDisk).Count){throw 'volume-identity'}
 $handle=VolumeLock $path
 try{try{Dismount-VHD -Path $exchangeFile -ErrorAction Stop}catch{throw 'dismount-failed'}}finally{$handle.Dispose()}
 if((Get-VHD -Path $exchangeFile).Attached){throw 'dismount-failed'}
}
function MountDesktop([scriptblock]$Stage) {
 if((ScopedVM WS).State -ne 'Running' -or (Get-VHD -Path $exchangeFile).Attached -or @(GuestDisk).Count){throw 'mount-failed'}
 Add-VMHardDiskDrive -VM (ScopedVM WS) -ControllerType SCSI -Path $exchangeFile -ErrorAction Stop|Out-Null
 if(@(GuestDisk).Count -ne 1){throw 'mount-failed'}
 Confirm-ExchangeMount $Stage
}
function Confirm-ExchangeMount([scriptblock]$Stage){
 if($Stage){& $Stage 'Mounting'};$ack=CallGuest WS mount-exchange
 if($ack.ok -isnot [bool] -or !$ack.ok -or $ack.mounted -isnot [bool] -or !$ack.mounted -or $ack.path -cnotin @('/mnt/CVMFILES','/media/claude/CVMFILES','/run/media/claude/CVMFILES')){throw 'mount-failed'}
 $ack.path
}
function Connect-DesktopTransfer([scriptblock]$Stage){
 if((ScopedVM WS).State -ne 'Running'){throw 'ws-off'}
 if(!('ClaudeVM.Files' -as [type])){[void][Reflection.Assembly]::LoadFrom("$Root\app\Files.dll")}
 CheckDisk
 $workstationDisks=@(GuestDisk);$v=Get-VHD -Path $exchangeFile -ErrorAction Stop
 if($workstationDisks.Count){
  if($workstationDisks.Count -ne 1 -or $null -ne $v.DiskNumber){throw 'volume-identity'}
  return (Confirm-ExchangeMount $Stage)
 }
 if($v.Attached -and $null -eq $v.DiskNumber){throw 'volume-identity'}
 $path=HostPath
 try{
  foreach($dir in 'to-vm','from-vm'){[void][ClaudeVM.Files]::Box($path,$dir)}
 }finally{ReleaseHost $path $Stage}
 MountDesktop $Stage
}
function HostVolume {
 $owned=ScopedVM WS
 if(Get-VMHardDiskDrive -VM $owned|Where-Object Path -eq $exchangeFile){throw 'Exchange volume is attached to the workstation'}
 $new=!(Test-Path -LiteralPath $exchangeFile)
 if($new){New-VHD -Path $exchangeFile -Dynamic -SizeBytes 4GB|Out-Null}
 $v=Get-VHD -Path $exchangeFile
 if(!$v.Attached){Mount-VHD -Path $exchangeFile}
 $until=(Get-Date).AddSeconds(20)
 do{
  $v=Get-VHD -Path $exchangeFile
  $d=if($null -ne $v.DiskNumber){Get-Disk -Number $v.DiskNumber -ErrorAction SilentlyContinue}
  if($d){break}
  Start-Sleep -Milliseconds 300
 }while((Get-Date) -lt $until)
 if(!$d){throw 'Dedicated exchange disk did not appear on host within 20 seconds'}
 if($d.IsBoot -or $d.IsSystem){throw 'Unexpected exchange disk identity'}
 if($new){
  if($d.PartitionStyle -ne 'RAW'){throw 'Fresh exchange disk not RAW'}
  Initialize-Disk -Number $d.Number -PartitionStyle GPT
  $part=New-Partition -DiskNumber $d.Number -UseMaximumSize -AssignDriveLetter
  Format-Volume -Partition $part -FileSystem exFAT -NewFileSystemLabel CVMFILES -Confirm:$false|Out-Null
 }
 $until=(Get-Date).AddSeconds(20)
 do{
  $vol=@(Get-Partition -DiskNumber $d.Number -ErrorAction SilentlyContinue|Get-Volume -ErrorAction SilentlyContinue|Where-Object {$_.FileSystemLabel -eq 'CVMFILES' -and $_.FileSystem -eq 'exFAT'})
  if($vol.Count -eq 1 -and $vol[0].DriveLetter){break}
  Start-Sleep -Milliseconds 300
 }while((Get-Date) -lt $until)
 if($vol.Count -ne 1 -or !$vol[0].DriveLetter){throw 'Dedicated exFAT volume or host drive letter missing'}
 return "$($vol[0].DriveLetter):\"
}
function ToGuest {
 $w=ScopedVM WS
 if(Get-VMHardDiskDrive -VM $w|Where-Object Path -eq $exchangeFile){return}
 if(!(Test-Path -LiteralPath $exchangeFile)){[void](HostVolume)}
 if((Get-VHD -Path $exchangeFile).Attached){[void](HostVolume);Dismount-VHD -Path $exchangeFile}
 Add-VMHardDiskDrive -VM $w -ControllerType SCSI -Path $exchangeFile
}
function ToHost {
 $w=ScopedVM WS
 $disk=Get-VMHardDiskDrive -VM $w|Where-Object Path -eq $exchangeFile
 if($disk){
  if($w.State -eq 'Running'){
   $release=CallGuest WS release-disk
   if($release.safe -isnot [bool] -or !$release.safe){throw 'Exchange release unverified; disk retained on WS'}
  }elseif($w.State -ne 'Off'){throw 'Cannot detach from an unverified guest state'}
  $disk|Remove-VMHardDiskDrive
 }
 HostVolume
}
function TestExchange {
 $path=ToHost
 $ticket=[guid]::NewGuid().ToString('N');$data=New-Object byte[] 16384
 $rng=[Security.Cryptography.RandomNumberGenerator]::Create();try{$rng.GetBytes($data)}finally{$rng.Dispose()}
 $a=Join-Path $path "host-$ticket.bin";[IO.File]::WriteAllBytes($a,$data)
 $fromHost=(Get-FileHash -LiteralPath $a).Hash
 $r=$null;$why='Enhanced sessions are unavailable or the dedicated drive was not redirected'
 try{$r=CallGuest WS transfer-rdp @($ticket);$mode='xrdp-hv_sock'}catch{}
 if(!$r -and (Get-VMHost).EnableEnhancedSessionMode -and (CallGuest WS inspect).xrdp -eq 'active'){
  $profile=ProfileInfo (ActiveName)
  ProbeGate $profile.expectedIPv4|Out-Null
  Write-Host "For the offline xrdp test, log in to the enhanced session and redirect only $path (CVMFILES). Waiting up to 90 seconds."
  UI
  $until=(Get-Date).AddSeconds(90)
  do {
   Start-Sleep 3
   try{$r=CallGuest WS transfer-rdp @($ticket);$mode='xrdp-hv_sock'}catch{}
  }while(!$r -and (Get-Date) -lt $until)
 }
 if(!$r){
  # A redirected write can complete just before its serial acknowledgement is lost.
  # Give the disk challenge its own ticket so it tests a fresh write in either case.
  $ticket=[guid]::NewGuid().ToString('N')
  $a=Join-Path $path "host-$ticket.bin";[IO.File]::WriteAllBytes($a,$data)
  if((Get-FileHash -LiteralPath $a).Hash -ne $fromHost){throw 'Host disk challenge hash mismatch'}
  ToGuest
  $transferFailure=$null
  try{
   Write-Stage 'Testing the offline VHDX transfer on the identified exFAT partition.'
   $r=CallGuest WS transfer-disk @($ticket);$mode='single-writer VHDX'
  }catch{$transferFailure=$_.Exception.Message}
  try{$path=ToHost}catch{throw "$transferFailure Exchange return failed: $($_.Exception.Message)"}
  if($transferFailure){throw $transferFailure}
 }
 $fromGuest=(Get-FileHash -LiteralPath (Join-Path $path "guest-$ticket.bin")).Hash
 if($fromGuest -notmatch '^[0-9a-f]{64}$' -or $fromHost -notmatch '^[0-9a-f]{64}$' -or $fromGuest -ne $r.guestHash -or $fromHost -ne $r.hostHash -or $fromGuest -eq $fromHost){throw 'Two-way file hash check failed'}
 return @{mode=$mode;hostSHA256=$fromHost;guestSHA256=$fromGuest;xrdpResult=$(if($mode -eq 'xrdp-hv_sock'){'verified'}else{$why})}
}
