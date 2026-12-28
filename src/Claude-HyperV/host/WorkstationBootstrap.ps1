function Assert-EmptyMintDisk($Path) {
 $result=& $Python -B "$Root\host\ws_media.py" --verify-blank $Path
 if($LASTEXITCODE){throw 'WS system.vhdx could not be verified empty. Migration stopped.'}
 $facts=$result|ConvertFrom-Json
 if($facts.allocatedPayloadBlocks -ne 0 -or $facts.virtualBytes -ne 48GB){throw 'Unexpected Mint disk allocation'}
}
# A file of the installation is compared with the list once per run, and always before a disk is made from it.
function Assert-SetupMedia([string]$Name){
 if(@($script:checkedMedia) -ccontains $Name){return}
 $wanted=([IO.File]::ReadAllText("$Root\state\media.json")|ConvertFrom-Json).$Name
 if($wanted -isnot [string] -or (Get-FileHash -LiteralPath "$Root\media\$Name").Hash -ne $wanted){throw "Media integrity failed: $Name"}
 $script:checkedMedia=@($script:checkedMedia)+$Name
}
# True only for a machine that is registered as complete and runs from its own disk. Its base image is not used any more.
function Test-BuiltMachine([ValidateSet('GW','WS')][string]$Role){
 foreach($mark in 'id','ready'){if(![IO.File]::Exists("$Root\state\$Role.$mark")){return $false}}
 if($Role -eq 'WS' -and [IO.File]::Exists("$Root\state\WS.noble-migration")){return $false}
 $vm=ScopedVM $Role
 if([IO.File]::ReadAllText("$Root\state\$Role.ready").Trim() -cne [string]$vm.Id){return $false}
 $own=if($Role -eq 'GW'){@('system.vhdx','system-bootstrap-v2.vhdx')}else{@('ubuntu-noble.vhdx')}
 $disks=@(Get-VMHardDiskDrive -VM $vm|Where-Object {$_.ControllerNumber -eq 0 -and $_.ControllerLocation -eq 0})
 return ($disks.Count -eq 1 -and $disks[0].Path -in @($own|ForEach-Object {"$Root\vm\$Role\$_"}) -and [IO.File]::Exists($disks[0].Path))
}
# Unpacking the desktop keeps several processors busy. At most half of those of the PC, and never more than four.
function Get-WorkstationProcessors([int]$Logical=[Environment]::ProcessorCount){if($Logical -ge 8){4}else{2}}
# Hyper-V gives and takes the memory while the machine runs. Linux takes more of it only in steps of 128 MB, so every number is such a step.
# On a PC with 16 GB or less, or when Windows does not say how much there is, the workstation stops at 3 GB.
function Get-MachineMemory([ValidateSet('GW','WS')][string]$Role,[long]$Installed=(Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue).TotalPhysicalMemory){
 if($Role -eq 'GW'){return @{Startup=512MB;Minimum=256MB;Maximum=1GB;Priority=80}}
 return @{Startup=2GB;Minimum=1536MB;Maximum=$(if($Installed -gt 16GB){4GB}else{3GB});Priority=50}
}
function New-NobleDisk($Target) {
 Assert-SetupMedia 'ws-noble-base.vhd'
 $build="$Root\vm\WS\ubuntu-noble.building.vhdx"
 # This exact temporary filename belongs to the registered migration.
 if(Test-Path -LiteralPath $build){Remove-Item -LiteralPath $build}
 Write-Stage 'Converting the verified Ubuntu system disk to a dynamic 48 GiB WS disk.'
 Set-SetupProgress 1 '正在给安全工作机准备系统盘。' '接着启动网关。'
 Convert-VHD -Path "$Root\media\ws-noble-base.vhd" -DestinationPath $build -VHDType Dynamic
 Resize-VHD -Path $build -SizeBytes 48GB
 $info=Get-VHD -Path $build
 if($info.VhdType -ne 'Dynamic' -or $info.Size -ne 48GB -or $info.ParentPath){throw 'Ubuntu VHDX verification failed'}
 [IO.File]::Move($build,$Target)
}
# The path of a boot entry as Hyper-V tells it: HD(...)/\EFI\ubuntu\shimx64.efi, on other versions with File(...) around the file.
function Test-UbuntuBoot([string]$FirmwarePath) {
 return $FirmwarePath -match '(?i)(?:^|[/\\])HD\([^()\\]+\)[/\\]*(?:File\(\\EFI\\(?:ubuntu|BOOT)\\(?:shimx64|grubx64|bootx64)\.efi\)|\\EFI\\(?:ubuntu|BOOT)\\(?:shimx64|grubx64|bootx64)\.efi)$'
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
  if($boot.Device.Path -ne $new -and !(Test-UbuntuBoot $boot.FirmwarePath)){throw 'WS firmware does not select the Ubuntu system disk'}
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
function Restore-PickerMedia {
 $vm=Get-DesktopOwner
 $dvd=@(Get-VMDvdDrive -VM $vm)
 if($dvd.Count -ne 1 -or $dvd[0].Path -ne "$Root\media\ws-picker-v1.iso"){throw 'Unexpected picker drive'}
 Assert-DesktopThemeMedia -Transfer | Out-Null
 Set-VMDvdDrive -VMDvdDrive $dvd[0] -Path "$Root\media\ws-transfer-v1.iso" -ErrorAction Stop
 if((Get-VMDvdDrive -VM $vm).Path -ne "$Root\media\ws-transfer-v1.iso"){throw 'Desktop media restore failed'}
}
function Mount-PickerMedia($VM) {
 $digest=(Get-FileHash -LiteralPath "$Root\workstation\picker_portal.py" -Algorithm SHA256).Hash.ToLowerInvariant()
 $done="$Root\state\picker-v1-$($VM.Id.ToString('D'))-$digest.ready"
 if([IO.File]::Exists($done)){return $false}
 $dvd=@(Get-VMDvdDrive -VM $VM)
 if($vm.State -ne 'Off' -or $dvd.Count -ne 1 -or $dvd[0].Path -ne "$Root\media\ws-transfer-v1.iso"){throw 'Unexpected picker media baseline'}
 & $Python -B "$Root\host\bloom_media.py" --build-picker | Out-Null
 if($LASTEXITCODE){throw 'Picker media verification failed'}
 Set-VMDvdDrive -VMDvdDrive $dvd[0] -Path "$Root\media\ws-picker-v1.iso" -ErrorAction Stop
 if((Get-VMDvdDrive -VM $VM).Path -ne "$Root\media\ws-picker-v1.iso"){throw 'Picker media readback failed'}
 return $true
}
function Install-DesktopThemeMedia([switch]$Picker) {
 . "$Root\host\DesktopConnect.ps1"
 $vm=Get-DesktopOwner
 $disk=@(Get-VMHardDiskDrive -VM $vm);$dvd=@(Get-VMDvdDrive -VM $vm)
 if($vm.State -eq 'Off' -and $dvd.Count -eq 1 -and $dvd[0].Path -eq "$Root\media\ws-picker-v1.iso"){
  # A host shutdown can interrupt the temporary swap. Never boot stale media.
  Restore-PickerMedia
  $dvd=@(Get-VMDvdDrive -VM $vm)
 }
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
 if($Picker){return Mount-PickerMedia $vm}
}
# The first installation has set up login, clipboard rule and folders by itself. What remains is the disc that belongs to this state.
# It is changed while the workstation runs, after the same checks as with the workstation shut down.
function Switch-DesktopMedia {
 . "$Root\host\DesktopConnect.ps1"
 $vm=Get-DesktopOwner
 $disk=@(Get-VMHardDiskDrive -VM $vm);$dvd=@(Get-VMDvdDrive -VM $vm)
 $image="$Root\media\ws-transfer-v1.iso"
 $os=@($disk|Where-Object {$_.Path -eq "$Root\vm\WS\ubuntu-noble.vhdx" -and $_.ControllerType -eq 'SCSI' -and $_.ControllerNumber -eq 0 -and $_.ControllerLocation -eq 0})
 if($vm.State -ne 'Running' -or $vm.Generation -ne 2 -or $vm.EnhancedSessionTransportType -ne 'HvSocket' -or $os.Count -ne 1 -or @($disk|Where-Object Path -notin @("$Root\vm\WS\ubuntu-noble.vhdx","$Root\shared\CVMFILES.vhdx")).Count -or $dvd.Count -ne 1 -or $dvd[0].Path -ne "$Root\media\ws-noble-seed.iso"){throw 'Desktop update media or VM identity mismatch'}
 Assert-DesktopThemeMedia -Transfer | Out-Null
 Set-VMDvdDrive -VMDvdDrive $dvd[0] -Path $image -ErrorAction Stop
 if((Get-VMDvdDrive -VM (ScopedVM WS)).Path -ne $image){throw 'Desktop update media readback failed'}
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
# Gives the workstation the password that waits, encrypted, for this Windows user. When none waits, a random one is made.
# It passes through private pipes of this process only: no window, log, readable file or command line ever holds it.
# The saved login changes after the workstation has said yes, so a failure in between never leaves a wrong one behind.
function Set-WorkstationLogin {
 $inner=[Reflection.BindingFlags]'Static,Instance,NonPublic'
 $machine=[guid](ScopedVM WS).Id
 try{
  $type=[Reflection.Assembly]::LoadFrom("$Root\app\ClaudeVM.exe").GetType('ClaudeVM.Login',$true)
  if([guid][IO.File]::ReadAllText("$Root\state\WS.ready").Trim() -ne $machine){throw 'machine'}
  $login=$type.GetConstructor($inner,$null,[type[]]@([string],[guid]),$null).Invoke([object[]]@("$Root\state",$machine))
  $before=$type.GetMethod('Staged',$inner).Invoke($login,$null)
  if(!$before){[void]$type.GetMethod('Stage',$inner).Invoke($login,[object[]]@($null))}
  $secret=$type.GetMethod('Waiting',$inner).Invoke($login,$null)
  if(!$secret){throw 'empty'}
 }catch{throw 'login-file'}
 $pointer=[IntPtr]::Zero
 try{
  # Nothing has been sent when this question stays without an answer. A password from an earlier, unclear try is kept.
  try{$null=CallGuest WS ping}catch{if(!$before){[void]$type.GetMethod('Drop',$inner).Invoke($login,$null)};throw}
  $OutputEncoding=[Text.UTF8Encoding]::new($false)
  $pointer=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
  $reply=[Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)|& $Python -B "$Root\host\pipe.py" WS password
  $done=$LASTEXITCODE -eq 0
  try{$reply=@($reply)[-1]|ConvertFrom-Json}catch{$reply=$null} # the lines before it say that the line was opened again
  if(!$done -and $reply.reason -is [string] -and $reply.reason.StartsWith('guest refused: ')){
   [void]$type.GetMethod('Drop',$inner).Invoke($login,$null);throw 'login-refused'
  }
  if(!$done -or $reply.updated -isnot [bool] -or !$reply.updated){throw 'login-unsure'}
  try{[void]$type.GetMethod('Adopt',$inner).Invoke($login,$null)}catch{throw 'login-unsure'}
 }finally{if($pointer -ne [IntPtr]::Zero){[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)};$secret.Dispose()}
}
# What a new, whole admission can repair: the lease ended, or the line was too slow or silent. Never a wrong exit or rule.
function Test-RearmReason([string]$Message){
 return $Message -notmatch 'differs from selected profile|egress, IPv6, firewall or DNS mismatch' -and
  $Message -match 'forwarding lease closed; rearm required|forwarding guard could not verify|HTTPS exit observation|DNS (Unbound|system resolver)|COM1 '
}
function Start-WorkstationDeployment($Profile,[switch]$DesktopRecheck,[switch]$Setup) {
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
   if($DesktopRecheck -or $Setup){Disconnect-DesktopUplink}
   throw 'Running GW uplink ACL differs from the selected profile; WS admission refused'
  }
  if($g.State -in @('Saved','Paused')){Set-ProjectVMPower GW ([string]$g.State)}
  $rearm=$false
  try{
   if($Profile.mode -eq 'vpn'){
    . "$PSScriptRoot\GuidedRelay.ps1"
    $null=Get-GuidedVpn $Profile.socksIPv4
   }
   if($DesktopRecheck -and $wsState -eq 'Running'){Write-Stage 'Rechecking IPv4 and DNS on the running desktop.'}
   if(($DesktopRecheck -or $Setup) -and $wsState -eq 'Running'){$rearm=!(Test-DesktopLease)}
   if(!$rearm){ProbeGate $Profile.expectedIPv4|Out-Null}
  }catch{
   if(!$DesktopRecheck -and !$Setup){throw}
   # Whatever comes next, nothing passes the gateway any more.
   $reason=$_.Exception.Message
   Disconnect-DesktopUplink
   $again=if($Setup){Test-RearmReason $reason}else{$reason -like '*forwarding lease closed; rearm required*'}
   if($wsState -notin @('Running','Off') -or !$again){throw}
   $rearm=$true
  }
  if($rearm){
   Disconnect-DesktopUplink
   if($wsState -eq 'Off'){LaunchChecked (ActiveName)|Out-Null}else{Restore-RunningDesktopNetwork $Profile}
   return
  }
  Write-Stage 'Running GW passed the current exit, DNS, IPv6 and firewall checks.'
  if($wsState -eq 'Off'){Start-VM -VM $w|Out-Null}
 }elseif($dormant){OpenGate (ActiveName) -DormantState $wsState|Out-Null}
 elseif($w.State -eq 'Off'){LaunchChecked (ActiveName)|Out-Null}
 elseif(!$wan.SwitchName -and $g.State -in @('Off','Running')){Restore-RunningDesktopNetwork $Profile}
 else{throw 'Running WS has no verified gateway'}
 if($dormant){Assert-WorkstationRestoreDisk;Set-ProjectVMPower WS $wsState}
}
# Only the first setup waits for the line like this. Between two tries the uplink is cut, so nothing leaves the workstation.
function Open-SetupNetwork($Profile,[int]$Tries=4){
 for($try=1;;$try++){
  Test-SetupStop
  try{Start-WorkstationDeployment $Profile -Setup;return}
  catch{
   $reason=$_.Exception.Message;$vpn=$reason -eq 'wizard-vpn-unavailable'
   if($try -ge $Tries -or !($vpn -or (Test-RearmReason $reason))){throw}
   Write-Stage "$(if($vpn){'没有检测到 VPN，请确认它已连接。'}else{'线路暂时没有通过校验。'})工作机保持断网，$(15*$try) 秒后重新校验（第 $($try+1) 次，共 $Tries 次）。"
   Set-SetupProgress 2 "$(if($vpn){'没有检测到 VPN，请确认它已经连接。'}else{'线路暂时没有通过核对，稍后自动再试。'})" "安全工作机保持断网。$(15*$try) 秒后再试，第 $($try+1) 次，共 $Tries 次。"
   Start-Sleep -Seconds (15*$try)
  }
 }
}
function Confirm-SetupNetwork($Profile,[int]$Tries=3){
 for($try=1;;$try++){
  try{Confirm-DesktopNetwork $Profile.expectedIPv4;return} # cuts the uplink whenever it is not satisfied
  catch{
   if($try -ge $Tries -or !(Test-RearmReason $_.Exception.Message)){throw}
   Write-Stage "出口没有确认，工作机已断网，正在重新校验（第 $($try+1) 次，共 $Tries 次）。"
   Open-SetupNetwork $Profile
  }
 }
}
# What the workstation is doing with its packages, in words, and how far the whole step is. Its numbers are checked before they
# are shown. Each group has its share of the step: where it begins, where its files are loaded, where they are installed.
function Get-StockText($State){
 $k=$State.stock
 if($k.ready -isnot [int] -or $k.of -isnot [int] -or $k.ready -lt 0 -or $k.of -lt 1 -or $k.ready -gt $k.of -or $k.of -gt 99999){return ''}
 if($k.ready -eq $k.of){return "安装包自带的 $($k.of) 个软件包都已核对，直接使用。"}
 return "自带的 $($k.of) 个软件包有 $($k.ready) 个可直接使用，其余经过你的固定出口下载。"
}
function Get-AppsProgress($State){
 $row=switch -Regex ([string]$State.stage){
  'ws-apt' {'','软件清单','',.0,.03,.03;break}
  'ws-desktop' {'正在下载','桌面组件','正在安装',.03,.42,.7;break}
  'ws-input' {'正在下载','中文输入法和浏览器','正在安装并配置',.7,.82,.9;break}
  'ws-claude' {'正在下载',' Claude 需要的组件','正在安装 Claude 和',.9,.93,.97;break}
  'ws-session' {return @{text='正在配置桌面登录和文件夹。';detail='软件已经全部装好。';part=.97}}
  'ws-ready' {return @{text='软件已经全部装好。';detail='';part=1}}
  default {return @{text='正在准备安装桌面和 Claude。';detail='全部经过你的固定出口下载，快慢取决于线路。';part=-1}}
 }
 $online=Get-StockText $State
 if(!$online){$online='全部经过你的固定出口下载，快慢取决于线路。'}
 $q=$State.progress;$n=$q.percent
 if($n -isnot [int] -or $n -lt 0 -or $n -gt 100 -or $q.kind -cnotin @('download','install')){
  return @{text=$(if($row[0]){"正在准备$($row[1])。"}else{"正在读取$($row[1])。"});detail=$online;part=$row[3]}
 }
 if($q.kind -ceq 'install' -and $row[2]){
  $name=if($row[2].EndsWith('和')){'它的组件'}else{$row[1]}
  return @{text="$($row[2])$name $n%";detail='文件已经下载好，正在解压和配置。';part=$row[4]+($row[5]-$row[4])*$n/100}
 }
 $count=if($q.item -is [int] -and $q.total -is [int] -and $q.item -ge 1 -and $q.item -le $q.total -and $q.total -le 99999){"（第 $($q.item) 个，共 $($q.total) 个）"}
 return @{text="$(if($row[0]){$row[0]}else{'正在读取'})$($row[1]) $n%$count";detail=$online;part=$row[3]+($row[4]-$row[3])*$n/100}
}
# Waits for the packages. The workstation may be silent for five minutes, the installer may be started three times more, and with
# -Resign the way out may be admitted again five times. The checks of the lease only read, so they do not disturb a download.
function Wait-WorkstationApps($Profile,[switch]$Resign,[int]$Minutes=90){
 $began=Get-Date;$end=$began.AddMinutes($Minutes);$say=$began;$look=$began;$last='';$quiet=$null;$restarts=0;$signs=0;$missed=0;$stock=''
 do{
  Test-SetupStop
  $s=$null
  try{$s=CallGuest WS inspect;$quiet=$null}
  catch{
   if(!$quiet){$quiet=Get-Date;Write-Stage "工作机暂时没有回答，继续等它。（$($_.Exception.Message)）"}
   elseif((Get-Date) -gt $quiet.AddMinutes(5)){throw}
  }
  if($s){
   $now=Get-AppsProgress $s
   Set-SetupProgress 4 $now.text $now.detail $now.part
   if(!$stock){$stock=Get-StockText $s;if($stock){Write-Stage $stock}}
   if($s.stage -ne $last -or (Get-Date) -ge $say){
    Write-Stage "$($now.text.TrimEnd('。'))，已用 $([int]((Get-Date)-$began).TotalMinutes) 分钟（$($s.stage)）"
    $last=$s.stage;$say=(Get-Date).AddSeconds(30)
   }
   if($s.ready){return}
  }
  $failed=$s -and $s.state -eq 'failed'
  if($Resign -and ($failed -or (Get-Date) -ge $look)){
   # A gateway that does not answer may only be busy. The guard inside it closes the way without anybody's help.
   $open=$false
   try{$open=Test-DesktopLease;$missed=if($open){0}else{3}}catch{$missed++}
   if(!$open -and $missed -ge 3){
    if($signs -ge 5){throw 'Gate denied. forwarding lease closed; rearm required'}
    $signs++;$missed=0
    Write-Stage "安装途中线路断开，工作机已断网，正在重新校验（第 $signs 次，最多 5 次）。已下载的内容会保留。"
    Disconnect-DesktopUplink
    Open-SetupNetwork $Profile
   }
   $look=(Get-Date).AddSeconds(20)
  }
  if($failed){
   if($restarts -ge 3){throw "WS $($s.unit) failed at $($s.stage). See the WS journal and /var/log/cvm-ws-install.log."}
   $restarts++
   Write-Stage "安装停在 $($s.stage)，正在从这一步继续（第 $restarts 次，最多 3 次）。"
   try{CallGuest WS resume-apps|Out-Null}catch{Write-Stage "工作机没有确认，稍后再试。（$($_.Exception.Message)）"}
  }
  Start-Sleep 5
 }while((Get-Date) -lt $end)
 throw "WS installer timeout at $last. See /var/log/cvm-ws-install.log in WS."
}
# Only called under the existing project lock. The marker records a pending
# cable change, never a successful check. Its contents cannot grant admission.
function Get-DesktopBootMarker {
 $wid=[guid](ScopedVM WS).Id;$gid=[guid](ScopedVM GW).Id
 $sid=[guid](Get-VMSwitch -Name $Inside -ErrorAction Stop).Id
 if([guid]::Empty -in @($wid,$gid,$sid)){throw 'Desktop VM identity mismatch'}
 return "$Root\state\boot-$wid-$gid-$sid.pending"
}
function Start-IsolatedDesktop {
 AssertTopology
 $w=ScopedVM WS;$g=ScopedVM GW
 if($w.State -ne 'Off' -or $g.State -ne 'Running' -or $w.EnhancedSessionTransportType -ne 'HvSocket'){throw 'vm-state changed'}
 $wan=Get-VMNetworkAdapter -VM $g -Name WAN -ErrorAction Stop
 if(!$wan -or $wan.SwitchName){throw 'Gateway isolation mismatch'}
 $lan=Get-VMNetworkAdapter -VM $w -Name LAN -ErrorAction Stop
 if(!$lan -or $lan.SwitchName -cne $Inside){throw 'Workstation isolation mismatch'}
 $marker=Get-DesktopBootMarker
 [IO.File]::Open($marker,'CreateNew','Write','None').Dispose()
 Disconnect-VMNetworkAdapter -VMNetworkAdapter $lan -ErrorAction Stop
 AssertTopology -DetachedWorkstation
 $w=ScopedVM WS
 if($w.State -ne 'Off' -or $marker -cne (Get-DesktopBootMarker)){throw 'Desktop VM identity mismatch'}
 Write-Stage 'Booting WS offline during gateway checks.'
 Start-VM -VM $w -ErrorAction Stop|Out-Null
 AssertTopology -DetachedWorkstation
 if((ScopedVM WS).State -ne 'Running'){throw 'vm-state transition incomplete'}
}
function Repair-InterruptedDesktopBoot {
 $marker=Get-DesktopBootMarker
 if(![IO.File]::Exists($marker)){return}
 # A cancelled start must never turn into a connection on an unchecked route.
 # Put the original topology back only after reading back a detached WAN.
 Disconnect-DesktopUplink
 $w=ScopedVM WS
 $lan=Get-VMNetworkAdapter -VM $w -Name LAN -ErrorAction Stop
 if(!$lan){throw 'Workstation isolation mismatch'}
 if(!$lan.SwitchName){
  AssertTopology -DetachedWorkstation
  if((Get-DesktopBootMarker) -cne $marker){throw 'Desktop VM identity mismatch'}
  Connect-VMNetworkAdapter -VMNetworkAdapter $lan -SwitchName $Inside -ErrorAction Stop
 }
 AssertTopology
 [IO.File]::Delete($marker)
}
function Open-ColdDesktop($Name){
 $marker=Get-DesktopBootMarker
 try{
  $gate=OpenGate $Name -PrebootDesktop
  AssertTopology -DetachedWorkstation
  $w=ScopedVM WS
  if($w.State -ne 'Running' -or (ScopedVM GW).State -ne 'Running' -or
     !(Test-Path -LiteralPath $marker -PathType Leaf) -or $marker -cne (Get-DesktopBootMarker)){throw 'Desktop VM identity mismatch'}
  if((ActiveName) -cne $Name -or $gate.ipv4 -cne (ProfileInfo $Name).expectedIPv4){throw 'Selected profile changed'}
  $lan=Get-VMNetworkAdapter -VM $w -Name LAN -ErrorAction Stop
  if(!$lan -or $lan.SwitchName){throw 'Workstation isolation mismatch'}
  if(!(Test-DesktopLease)){throw 'forwarding lease closed; rearm required'}
  Connect-VMNetworkAdapter -VMNetworkAdapter $lan -SwitchName $Inside -ErrorAction Stop
  AssertTopology
  [IO.File]::Delete($marker)
  Write-Stage 'Gateway checks passed. Workstation private link restored.'
  return $gate
 }catch{
  $failure=$_
  if([IO.File]::Exists($marker)){Repair-InterruptedDesktopBoot}
  throw $failure
 }
}
# Networkd needs carrier before it installs the static route. Do not retry
# failed egress checks or send a public probe until that route exists.
function Wait-DesktopPrivateRoute {
 $timer=[Diagnostics.Stopwatch]::StartNew()
 do{
  $info=CallGuest WS inspect
  if($info.ok -isnot [bool] -or !$info.ok -or $info.ready -isnot [bool] -or !$info.ready -or $info.route -isnot [string]){throw 'Workstation isolation mismatch'}
  $routes=@($info.route -split '\r?\n'|Where-Object {$_ -match '^default\s'})
  if($routes.Count){
   if($routes.Count -ne 1 -or $routes[0] -cnotmatch '^default via 172\.29\.252\.1 dev cvmws0(?:\s|$)'){throw 'Workstation isolation mismatch'}
   if($routes[0] -notmatch '\blinkdown\b'){return}
  }
  Start-Sleep -Milliseconds 250
 }while($timer.Elapsed.TotalSeconds -lt 8)
 throw 'Workstation private link not ready'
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
