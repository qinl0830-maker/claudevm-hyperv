function Assert-EmptyMintDisk($Path) {
 $result=& $Python -B "$Root\host\ws_media.py" --verify-blank $Path
 if($LASTEXITCODE){throw 'WS system.vhdx could not be verified empty. Migration stopped.'}
 $facts=$result|ConvertFrom-Json
 if($facts.allocatedPayloadBlocks -ne 0 -or $facts.virtualBytes -ne 48GB){throw 'Unexpected Mint disk allocation'}
}
function New-NobleDisk($Target) {
 $build="$Root\vm\WS\ubuntu-noble.building.vhdx"
 # This exact temporary filename belongs to the registered migration.
 if(Test-Path -LiteralPath $build){Remove-Item -LiteralPath $build}
 Write-Stage 'Converting the verified Ubuntu system disk to a dynamic 48 GiB WS disk.'
 Convert-VHD -Path "$Root\media\ws-noble-base.vhd" -DestinationPath $build -VHDType Dynamic
 Resize-VHD -Path $build -SizeBytes 48GB
 $info=Get-VHD -Path $build
 if($info.VhdType -ne 'Dynamic' -or $info.Size -ne 48GB -or $info.ParentPath){throw 'Ubuntu VHDX verification failed'}
 [IO.File]::Move($build,$Target)
}
function Ensure-WorkstationBootstrap {
 $w=ScopedVM WS
 $dir="$Root\vm\WS";$old="$dir\system.vhdx";$new="$dir\ubuntu-noble.vhdx"
 $image="$Root\media\ws-noble-seed.iso";$mint="$Root\media\mint-unattended.iso";$extra="$Root\media\work-seed.iso"
 $journal="$Root\state\WS.noble-migration";$scratch="$dir\ubuntu-noble.building.vhdx"
 foreach($path in @($Root,"$Root\vm",$dir,"$Root\media","$Root\state",$old,$new,$image,$journal,$scratch)){
  if((Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw "Redirected WS path: $path"}
 }
 $all=@(Get-VMHardDiskDrive -VM $w)
 $os=@($all|Where-Object Path -in @($old,$new))
 $dvd=@(Get-VMDvdDrive -VM $w)
 if($w.Generation -ne 2 -or $os.Count -ne 1 -or $os[0].ControllerType -ne 'SCSI' -or $os[0].ControllerNumber -ne 0 -or $os[0].ControllerLocation -ne 0){throw 'Unexpected WS boot disk or generation'}
 if(@($all|Where-Object Path -notin @($old,$new,"$Root\shared\CVMFILES.vhdx")).Count -or @(Get-VMSnapshot -VM $w).Count){throw 'Unknown WS storage or checkpoint'}
 $pending=Test-Path -LiteralPath $journal
 if($pending -and (Get-Content -Raw -LiteralPath $journal).Trim() -ne [string]$w.Id){throw 'WS migration record belongs to another VM'}
 if(!$pending -and $os[0].Path -eq $new -and $dvd.Count -eq 1 -and $dvd[0].Path -in @($image,"$Root\media\ws-session-v2.iso","$Root\media\ws-session-v3.iso","$Root\media\ws-session-v4.iso","$Root\media\ws-theme-v1.iso","$Root\media\ws-theme-v2.iso","$Root\media\ws-transfer-v1.iso")){
  if($dvd[0].Path -eq "$Root\media\ws-theme-v1.iso"){Assert-DesktopThemeMedia -Legacy}
  if($dvd[0].Path -eq "$Root\media\ws-theme-v2.iso"){Assert-DesktopThemeMedia}
  if($dvd[0].Path -eq "$Root\media\ws-transfer-v1.iso"){Assert-DesktopThemeMedia -Transfer}
  if($dvd[0].Path -eq "$Root\media\ws-session-v4.iso"){Assert-SessionMedia}
  if($dvd[0].Path -in @("$Root\media\ws-session-v2.iso","$Root\media\ws-session-v3.iso")){Assert-LegacySessionMedia $dvd[0].Path}
  $boot=(Get-VMFirmware -VM $w).BootOrder[0]
  if($boot.Device.Path -ne $new -and $boot.FirmwarePath -notmatch '(?i)HD\(.+File\(\\EFI\\(?:ubuntu|BOOT)\\(?:shimx64|grubx64|bootx64)\.efi\)'){throw 'WS firmware does not select the Ubuntu system disk'}
  Write-Stage 'Reusing the installed WS disk and Ubuntu NoCloud seed.';return
 }
 $primary=@($dvd|Where-Object Path -in @($mint,$image));$legacySeed=@($dvd|Where-Object Path -eq $extra)
 if($all.Count -ne 1 -or $primary.Count -ne 1 -or $legacySeed.Count -gt 1 -or $dvd.Count -ne ($primary.Count+$legacySeed.Count)){throw 'Unexpected WS media; migration stopped'}
 if(!$pending){
  if($os[0].Path -ne $old -or $primary[0].Path -ne $mint -or $legacySeed.Count -ne 1 -or (Test-Path -LiteralPath $new) -or (Test-Path -LiteralPath $scratch)){throw 'Unregistered WS migration state'}
  Assert-EmptyMintDisk $old
  $bytes=[Text.Encoding]::ASCII.GetBytes([string]$w.Id)
  $stream=[IO.File]::Open($journal,'CreateNew','Write','None')
  try{$stream.Write($bytes,0,$bytes.Length);$stream.Flush($true)}finally{$stream.Dispose()}
 }
 if(!(Test-Path -LiteralPath $new)){New-NobleDisk $new}
 $info=Get-VHD -Path $new
 if($info.VhdType -ne 'Dynamic' -or $info.Size -ne 48GB -or $info.ParentPath){throw 'Unexpected staged WS disk size or type'}
 if($os[0].Path -eq $old){
  Assert-EmptyMintDisk $old
  if($w.State -eq 'Running'){Suspend-VM -VM $w -Confirm:$false;$w=ScopedVM WS}
  if($w.State -eq 'Paused'){
   try{Assert-EmptyMintDisk $old}catch{Resume-VM -VM $w -Confirm:$false;throw}
   Write-Stage 'Stopping only the verified empty Mint live WS. Its original disk is retained.'
   Stop-VM -VM $w -TurnOff -Force -Confirm:$false
  }
 }
 $w=ScopedVM WS
 if($w.State -ne 'Off'){throw 'WS must be Off to finish its disk migration'}
 if($os[0].Path -eq $old){Assert-EmptyMintDisk $old;Set-VMHardDiskDrive -VMHardDiskDrive $os[0] -Path $new}
 if($primary[0].Path -ne $image){Set-VMDvdDrive -VMDvdDrive $primary[0] -Path $image}
 if($legacySeed.Count){Remove-VMDvdDrive -VMDvdDrive $legacySeed[0]}
 $disk=Get-VMHardDiskDrive -VM $w;$seed=Get-VMDvdDrive -VM $w
 if($disk.Path -ne $new -or $seed.Path -ne $image){throw 'WS boot media readback failed'}
 Set-VMFirmware -VM $w -EnableSecureBoot Off -BootOrder @($disk,$seed)
 if((Get-VMFirmware -VM $w).BootOrder[0].Device.Path -ne $new){throw 'WS boot order readback failed'}
 Remove-Item -LiteralPath $journal
 Write-Stage 'WS will boot its Ubuntu EFI system disk. The attached DVD contains NoCloud data only.'
}
function Assert-SessionMedia {
 & $Python -B "$Root\host\session_media.py" --verify
 if($LASTEXITCODE){throw 'WS session repair DVD integrity check failed'}
}
function Assert-LegacySessionMedia($Path) {
 $digests=@{'ws-session-v2.iso'='03D875C215D60E1EE0BED90405ABCF8C69A050917184F15D85475F0F8EF39899';'ws-session-v3.iso'='FCC8F64AE25E2BD88385C5FD3BA2B3475DD097992A5744125B46DF336C4F9317'}
 $expected=$digests[[IO.Path]::GetFileName($Path)]
 if(!$expected -or (Get-FileHash -LiteralPath $Path).Hash -ne $expected){throw 'Previous WS session DVD checksum mismatch'}
}
function Install-SessionMedia {
 $vm=ScopedVM WS
 $disk=@(Get-VMHardDiskDrive -VM $vm)
 $dvd=@(Get-VMDvdDrive -VM $vm)
 if($dvd.Count -eq 1 -and $dvd[0].Path -in @("$Root\media\ws-theme-v1.iso","$Root\media\ws-theme-v2.iso","$Root\media\ws-transfer-v1.iso")){Install-DesktopThemeMedia;return}
 $image="$Root\media\ws-session-v4.iso"
 $os=@($disk|Where-Object {$_.Path -eq "$Root\vm\WS\ubuntu-noble.vhdx" -and $_.ControllerType -eq 'SCSI' -and $_.ControllerNumber -eq 0 -and $_.ControllerLocation -eq 0})
 if($vm.State -ne 'Off' -or $vm.Generation -ne 2 -or $os.Count -ne 1 -or
    @($disk|Where-Object Path -notin @("$Root\vm\WS\ubuntu-noble.vhdx","$Root\shared\CVMFILES.vhdx")).Count -or
    $dvd.Count -ne 1 -or $dvd[0].Path -notin @("$Root\media\ws-noble-seed.iso","$Root\media\ws-session-v2.iso","$Root\media\ws-session-v3.iso",$image) -or
    [guid](Get-Content -LiteralPath "$Root\state\WS.ready" -Raw) -ne $vm.Id){throw 'Registered installed WS or DVD identity mismatch'}
 Assert-SessionMedia
 if($dvd[0].Path -ne $image){Set-VMDvdDrive -VMDvdDrive $dvd[0] -Path $image}
 if($vm.EnhancedSessionTransportType -ne 'HvSocket'){Set-VM -VM $vm -EnhancedSessionTransportType HvSocket}
 if((Get-VMDvdDrive -VM $vm).Path -ne $image -or (ScopedVM WS).EnhancedSessionTransportType -ne 'HvSocket'){throw 'WS DVD or HvSocket readback failed'}
 Write-Stage 'Offline session repair DVD attached to the installed Ubuntu workstation.'
}
function Assert-DesktopThemeMedia([switch]$Legacy,[switch]$Transfer) {
 $tool=if($Legacy){"theme_media.py"}else{"bloom_media.py"}
 $verify=if($Transfer){'--verify-transfer'}else{'--verify'}
 & $Python -B "$Root\host\$tool" $verify
 if($LASTEXITCODE){throw 'Desktop update media verification failed'}
}
function Install-DesktopThemeMedia {
 . "$Root\host\DesktopConnect.ps1"
 $vm=Get-DesktopOwner
 $disk=@(Get-VMHardDiskDrive -VM $vm);$dvd=@(Get-VMDvdDrive -VM $vm)
 $image="$Root\media\ws-transfer-v1.iso";$old="$Root\media\ws-session-v4.iso";$prior="$Root\media\ws-theme-v1.iso";$bloom="$Root\media\ws-theme-v2.iso"
 $os=@($disk|Where-Object {$_.Path -eq "$Root\vm\WS\ubuntu-noble.vhdx" -and $_.ControllerType -eq 'SCSI' -and $_.ControllerNumber -eq 0 -and $_.ControllerLocation -eq 0})
 if($vm.State -ne 'Off' -or $vm.Generation -ne 2 -or $vm.EnhancedSessionTransportType -ne 'HvSocket' -or $os.Count -ne 1 -or @($disk|Where-Object Path -notin @("$Root\vm\WS\ubuntu-noble.vhdx","$Root\shared\CVMFILES.vhdx")).Count -or $dvd.Count -ne 1 -or $dvd[0].Path -notin @($old,$prior,$bloom,$image)){throw 'Desktop update media or VM identity mismatch'}
 Assert-DesktopThemeMedia -Transfer | Out-Null
 if($dvd[0].Path -ne $image){
  if($dvd[0].Path -eq $prior){Assert-DesktopThemeMedia -Legacy | Out-Null}
  elseif($dvd[0].Path -eq $bloom){Assert-DesktopThemeMedia | Out-Null}
  else{Assert-SessionMedia | Out-Null}
  Set-VMDvdDrive -VMDvdDrive $dvd[0] -Path $image -ErrorAction Stop
 }
 if((Get-VMDvdDrive -VM $vm).Path -ne $image){throw 'Desktop update media readback failed'}
}
function Disconnect-DesktopUplink {
 $wan=Get-VMNetworkAdapter -VM (ScopedVM GW) -Name WAN -ErrorAction Stop
 if(!$wan){throw 'Gateway topology mismatch'}
 if($wan.SwitchName){Disconnect-VMNetworkAdapter -VMNetworkAdapter $wan -ErrorAction Stop}
 $wan=Get-VMNetworkAdapter -VM (ScopedVM GW) -Name WAN -ErrorAction Stop
 if(!$wan -or $wan.SwitchName){throw 'Gateway isolation mismatch'}
}
function Test-DesktopLease {
 $snapshot=CallGuest GW fault-status
 if($snapshot.ok -isnot [bool] -or !$snapshot.ok){throw 'Invalid forwarding lease status'}
 foreach($key in 'guard','proxy'){
  if($snapshot.$key -isnot [string] -or $snapshot.$key -cnotin @('active','inactive','failed','activating','deactivating')){throw 'Invalid forwarding lease status'}
 }
 foreach($key in 'carrier','lease','tun'){if($snapshot.$key -isnot [bool]){throw 'Invalid forwarding lease status'}}
 return ($snapshot.lease -and $snapshot.carrier -and $snapshot.tun -and $snapshot.guard -eq 'active' -and $snapshot.proxy -eq 'active')
}
function Confirm-DesktopNetwork($Expected){
 try{
  $reply=CallGuest WS public
  if($reply.ok -isnot [bool] -or !$reply.ok -or !$reply.ipv4){throw 'HTTPS exit observation unavailable from WS'}
  if($reply.ipv4 -isnot [string] -or !$Expected -or $reply.ipv4 -cne $Expected){throw 'Workstation IPv4 differs from selected profile'}
  if(!(Test-DesktopLease)){throw 'forwarding lease closed; rearm required'}
 }catch{Disconnect-DesktopUplink;throw}
}
function Start-WorkstationDeployment($Profile,[switch]$DesktopRecheck) {
 AssertTopology
 $w=ScopedVM WS;$g=ScopedVM GW
 $wsState=[string]$w.State;$dormant=$wsState -in @('Saved','Paused')
 if($dormant){Assert-WorkstationRestoreDisk}elseif($wsState -notin @('Running','Off')){throw 'vm-state unsupported'}
 $wan=Get-VMNetworkAdapter -VM $g -Name WAN
 if(($g.State -eq 'Running' -or ($dormant -and $g.State -in @('Saved','Paused'))) -and $wan.SwitchName -eq $Outside){
  $rules=@(Get-VMNetworkAdapterExtendedAcl -VMNetworkAdapter $wan)
  $out=@($rules|Where-Object Direction -eq Outbound)
  $a=@($out|Where-Object { $_.Action -eq 'Allow' -and $_.Weight -eq 100 -and $_.RemoteIPAddress -in @($Profile.firstHopIPv4,"$($Profile.firstHopIPv4)/32") -and $_.RemotePort -eq [string]$Profile.firstHopPort -and $_.Protocol -in @('UDP','17') })
  $v4=@($out|Where-Object {$_.Weight -eq 10 -and $_.Action -eq 'Deny' -and $_.RemoteIPAddress -eq '0.0.0.0/0'})
  $v6=@($out|Where-Object {$_.Weight -eq 11 -and $_.Action -eq 'Deny' -and $_.RemoteIPAddress -eq '::/0'})
  if($rules.Count -ne 3 -or !$a.Count -or !$v4.Count -or !$v6.Count){
   if($DesktopRecheck){Disconnect-DesktopUplink}
   throw 'Running GW uplink ACL differs from the selected profile; WS admission refused'
  }
  if($g.State -in @('Saved','Paused')){Set-ProjectVMPower GW ([string]$g.State)}
  $rearm=$false
  try{
   if($Profile.mode -eq 'vpn'){
    . "$PSScriptRoot\GuidedRelay.ps1"
    $adapter=Get-GuidedVpn $Profile.socksIPv4
    if(([guid]$adapter.InterfaceGuid) -ne ([guid]$Profile.vpnGuid)){throw 'wizard-vpn-unavailable'}
   }
   if($DesktopRecheck -and $wsState -eq 'Running'){$rearm=!(Test-DesktopLease)}
   if(!$rearm){ProbeGate $Profile.expectedIPv4|Out-Null}
  }catch{
   if(!$DesktopRecheck){throw}
   Disconnect-DesktopUplink
   if($wsState -ne 'Running' -or $_.Exception.Message -notlike '*forwarding lease closed; rearm required*'){throw}
   $rearm=$true
  }
  if($rearm){Disconnect-DesktopUplink;Restore-RunningDesktopNetwork $Profile;return}
  Write-Stage 'Running GW passed the current exit, DNS, IPv6 and firewall checks.'
  if($wsState -eq 'Off'){Start-VM -VM $w|Out-Null}
 }elseif($dormant){OpenGate (ActiveName) -DormantState $wsState|Out-Null}
 elseif($w.State -eq 'Off'){LaunchChecked (ActiveName)|Out-Null}
 elseif(!$wan.SwitchName -and $g.State -in @('Off','Running')){Restore-RunningDesktopNetwork $Profile}
 else{throw 'Running WS has no verified gateway'}
 if($dormant){Assert-WorkstationRestoreDisk;Set-ProjectVMPower WS $wsState}
}
function Restore-RunningDesktopNetwork($Profile){
  $lan=Get-VMNetworkAdapter -VM (ScopedVM WS) -Name LAN
  Disconnect-VMNetworkAdapter -VMNetworkAdapter $lan
  try{
   AssertTopology -DetachedWorkstation
   Write-Stage 'WS is isolated while the project gateway repeats the full admission checks.'
   OpenGate (ActiveName) -DetachedWorkstation|Out-Null
   AssertTopology -DetachedWorkstation
   Connect-VMNetworkAdapter -VMNetworkAdapter $lan -SwitchName $Inside
   AssertTopology
   ProbeGate $Profile.expectedIPv4|Out-Null
  }catch{
   $failed=$_
   Disconnect-DesktopUplink
   if(!(Get-VMNetworkAdapter -VM (ScopedVM WS) -Name LAN).SwitchName){
    Connect-VMNetworkAdapter -VMNetworkAdapter $lan -SwitchName $Inside
   }
   throw $failed
  }
}
