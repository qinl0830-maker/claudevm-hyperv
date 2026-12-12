param([switch]$TopologyOnly,[switch]$RunAcceptance,[switch]$FromLauncher)
. "$PSScriptRoot\host\Common.ps1"
. "$PSScriptRoot\host\WorkstationBootstrap.ps1"
Admin
if($FromLauncher){
 . "$Root\host\LauncherDeployment.ps1"
 if($TopologyOnly -or $RunAcceptance -or !(Test-SetupRecord 'setup.owner' (Get-SetupOwner))){throw 'Invalid launcher deployment context'}
}
$deployment=[IO.File]::Open("$Root\state\deployment.lock",'OpenOrCreate','ReadWrite','None')
try {
$lock=LockProject
try {
 $manifest=Get-Content "$Root\state\media.json" -Raw|ConvertFrom-Json
 Write-Stage 'Verifying checksums for the Debian and Ubuntu system disks and their NoCloud seeds.'
 $required=@('gateway-base.vhd','gateway-seed-v7.iso','ws-noble-base.vhd','ws-noble-seed.iso')
 $currentNames=@($manifest.PSObject.Properties.Name|Where-Object {$_ -notin @('gateway-seed-v5.iso','gateway-seed-v6.iso')})
 if(Compare-Object $required $currentNames){throw 'Media manifest does not match the required deployment images'}
 foreach($x in $manifest.PSObject.Properties){if((Get-FileHash -LiteralPath "$Root\media\$($x.Name)").Hash -ne $x.Value){throw "Media integrity failed: $($x.Name)"}}
 $selected=& $Python -B "$Root\host\profile.py" selected (ActiveName)
 if($LASTEXITCODE){throw 'Invalid profile selection'}
 $p=$selected|ConvertFrom-Json
 # New networks must not capture routes in use by another guest or VPN.
 function HasOverlap([string]$prefix,[string]$target){
  $pair=$prefix.Split('/');if($pair.Count -ne 2 -or [int]$pair[1] -eq 0){return $false}
  $a=[Net.IPAddress]::Parse($pair[0]).GetAddressBytes();$b=[Net.IPAddress]::Parse($target).GetAddressBytes()
  $bits=[Math]::Min(30,[int]$pair[1])
  for($i=0;$i -lt $bits;$i++){ $ix=[int][Math]::Floor($i/8);$mask=128 -shr ($i%8);if(($a[$ix] -band $mask) -ne ($b[$ix] -band $mask)){return $false} };return $true
 }
 $stateFile="$Root\state\network.json"
 if(!(Test-Path $stateFile)){
  if((Get-VMSwitch|Where-Object Name -in @($Inside,$Outside)) -or @(Get-NetNat).Count){throw 'Existing name or WinNAT conflict. No existing switch/NAT will be changed.'}
  foreach($r in Get-NetRoute -AddressFamily IPv4){foreach($net in '172.29.251.0','172.29.252.0'){if(HasOverlap $r.DestinationPrefix $net){throw "New subnet overlaps an existing host route: $($r.DestinationPrefix)"}}}
  $priv=$null;$up=$null;$natObject=$null
  try {
   $priv=New-VMSwitch -Name $Inside -SwitchType Private
   $up=New-VMSwitch -Name $Outside -SwitchType Internal
   $adapter=Get-NetAdapter -Name "vEthernet ($Outside)"
   New-NetIPAddress -InterfaceIndex $adapter.ifIndex -IPAddress '172.29.251.1' -PrefixLength 30|Out-Null
   $natObject=New-NetNat -Name $Nat -InternalIPInterfaceAddressPrefix '172.29.251.0/30'
   @{inside="$($priv.Id)";outside="$($up.Id)"}|ConvertTo-Json|Set-Content "$stateFile.new"
   [IO.File]::Move("$stateFile.new",$stateFile)
  }catch{
   if($natObject){$natObject|Remove-NetNat -Confirm:$false}
   if($up){$up|Remove-VMSwitch -Force}
   if($priv){$priv|Remove-VMSwitch -Force}
   throw
  }
 }else{
  Write-Stage 'Verifying the registered project switches and NAT.'
  $n=Get-Content $stateFile -Raw|ConvertFrom-Json
  if((Get-VMSwitch -Name $Inside).Id -ne $n.inside -or (Get-VMSwitch -Name $Outside).Id -ne $n.outside -or (Get-NetNat -Name $Nat).InternalIPInterfaceAddressPrefix -ne '172.29.251.0/30'){throw 'Owned network identity mismatch'}
 }
 foreach($role in 'GW','WS'){
  $name=if($role -eq 'GW'){$GW}else{$WS}
  if(Test-Path "$Root\state\$role.id"){
   $v=ScopedVM $role
   if(Test-Path "$Root\state\$role.ready"){
    if((Get-Content "$Root\state\$role.ready" -Raw).Trim() -ne [string]$v.Id){throw "Inconsistent $role topology marker"}
    Write-Stage "Reusing registered $role topology (VM ID $($v.Id)).";continue
   }
   if($role -eq 'GW' -and !$FromLauncher){throw 'Incomplete GW registration; WS deployment requires the verified gateway'}
   if($FromLauncher){
    $diskName=if($role -eq 'GW'){'system.vhdx'}else{'ubuntu-noble.vhdx'}
    $registeredDisks=@(Get-VMHardDiskDrive -VM $v)
    if($registeredDisks.Count -ne 1 -or $registeredDisks[0].Path -ine "$Root\vm\$role\$diskName" -or @(Get-VMSnapshot -VM $v).Count){throw 'Unrecognized partial launcher deployment'}
   }
   if($v.State -ne 'Off'){throw 'Incomplete VM registration is not powered off'}
   Get-VMDvdDrive -VM $v|Remove-VMDvdDrive
  }else{
  if(Get-VM -Name $name -ErrorAction SilentlyContinue){throw 'Existing VM name conflict'}
  $folder="$Root\vm\$role";New-Item -ItemType Directory -Force $folder|Out-Null
  $disk=if($role -eq 'GW'){"$folder\system.vhdx"}else{"$folder\ubuntu-noble.vhdx"}
  if(Test-Path $disk){throw "Unregistered disk exists in $folder; inspect it first"}
  if($role -eq 'GW'){Convert-VHD -Path "$Root\media\gateway-base.vhd" -DestinationPath $disk -VHDType Dynamic;Resize-VHD -Path $disk -SizeBytes 10GB;$mem=1GB}
  else{if(Test-Path -LiteralPath "$folder\ubuntu-noble.building.vhdx"){throw 'Unregistered WS staging disk exists'};New-NobleDisk $disk;$mem=4GB}
  $v=New-VM -Name $name -Generation 2 -Path $folder -MemoryStartupBytes $mem -VHDPath $disk
  Set-VM -VM $v -Notes "Claude-HyperV:$role" -AutomaticStartAction Nothing -AutomaticStopAction ShutDown -AutomaticCheckpointsEnabled $false -CheckpointType Disabled -SnapshotFileLocation $folder -SmartPagingFilePath $folder -ProcessorCount 2
  [IO.File]::WriteAllText("$Root\state\$role.id",[string]$v.Id)
  }
  Get-VMNetworkAdapter -VM $v|Remove-VMNetworkAdapter
  Set-VMFirmware -VM $v -EnableSecureBoot Off
  Set-VMComPort -VM $v -Number 1 -Path "\\.\pipe\ClaudeHyperV-$role"
  if($role -eq 'GW'){
   Add-VMNetworkAdapter -VM $v -Name WAN -StaticMacAddress 02CA1D000001
   Add-VMNetworkAdapter -VM $v -Name LAN -SwitchName $Inside -StaticMacAddress 02CA1D000002
   $dvd=Add-VMDvdDrive -VM $v -Path "$Root\media\gateway-seed-v7.iso" -Passthru
   $hd=Get-VMHardDiskDrive -VM $v
   Set-VMFirmware -VM $v -BootOrder @($hd,$dvd)
  }else{
   Add-VMNetworkAdapter -VM $v -Name LAN -SwitchName $Inside -StaticMacAddress 02CA1D000003
   Set-VM -VM $v -EnhancedSessionTransportType HvSocket
   $install=Add-VMDvdDrive -VM $v -Path "$Root\media\ws-noble-seed.iso" -Passthru
   $hd=Get-VMHardDiskDrive -VM $v
   Set-VMFirmware -VM $v -BootOrder @($hd,$install)
  }
  [IO.File]::WriteAllText("$Root\state\$role.ready",[string]$v.Id)
 }
 AssertTopology
 $g=ScopedVM GW
 $gDisk=@(Get-VMHardDiskDrive -VM $g);$gSeed=@(Get-VMDvdDrive -VM $g)
 if($gDisk.Count -ne 1 -or $gDisk[0].Path -notin @("$Root\vm\GW\system.vhdx","$Root\vm\GW\system-bootstrap-v2.vhdx") -or $gSeed.Count -ne 1 -or $gSeed[0].Path -ne "$Root\media\gateway-seed-v7.iso"){throw 'GW current disk or seed mismatch; deployment stopped'}
 Write-Stage "Reusing GW disk $($gDisk[0].Path)."
 Ensure-WorkstationBootstrap
 if(!$TopologyOnly){Start-WorkstationDeployment $p}
}finally{if(!$FromLauncher){$lock.Dispose()}}
if(!$TopologyOnly){
 WaitGuest WS 480
 CallGuest WS resume-apps|Out-Null
 $end=(Get-Date).AddMinutes(90);$last='';$heartbeat=Get-Date
 do{
  $s=CallGuest WS inspect
  if($s.stage -ne $last -or (Get-Date) -ge $heartbeat){
   Write-Stage "WS CVMBOOT stage=$($s.stage) unit=$($s.unit) state=$($s.state)"
   $last=$s.stage;$heartbeat=(Get-Date).AddSeconds(30)
  }
  if($s.state -eq 'failed'){throw "WS $($s.unit) failed at $($s.stage). See the WS journal and /var/log/cvm-ws-install.log."}
  if($s.ready){break}
  Start-Sleep 5
 }while((Get-Date) -lt $end)
 if(!$s.ready){throw "WS installer timeout at $last. See /var/log/cvm-ws-install.log in WS."}
 if(!$FromLauncher -or !(Test-SetupRecord 'setup.password' ([string](ScopedVM WS).Id))){
 $prompt=if($FromLauncher){'设置工作机 claude 本地登录密码（至少 8 个字符，输入时隐藏）'}else{'Set local Ubuntu password for claude (8+ characters)'}
 do{
  $pwdInput=Read-Host $prompt -AsSecureString
  if($pwdInput.Length -ge 8){break}
  $pwdInput.Dispose()
  Write-Host '密码至少需要 8 个字符。'
 }while($true)
 $ptr=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($pwdInput)
 try{
  $OutputEncoding=[Text.UTF8Encoding]::new($false)
  $passwordAck=[Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)|& $Python -B "$Root\host\pipe.py" WS password
  if($LASTEXITCODE -ne 0 -or ($passwordAck|ConvertFrom-Json).updated -ne $true){throw 'Local password configuration failed'}
 }finally{[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr);$pwdInput.Dispose()}
  if($FromLauncher){Write-SetupRecord 'setup.password' ([string](ScopedVM WS).Id)}
 }
 if($FromLauncher){Complete-LauncherDesktop $p;return}
 if($RunAcceptance){& "$Root\Test-ClaudeVM.ps1"}
 ProbeGate $p.expectedIPv4|Out-Null
 UI
}
}finally{if($FromLauncher -and $lock){$lock.Dispose()};$deployment.Dispose()}
