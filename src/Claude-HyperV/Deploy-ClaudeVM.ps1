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
# As when a window opens: a serial line on which nobody answers the greeting is closed and opened again (pipe.py).
if($FromLauncher){$env:CVM_VIEW_OPEN_PID=[string]$PID}
$lock=LockProject
try {
 $manifest=Get-Content "$Root\state\media.json" -Raw|ConvertFrom-Json
 Write-Stage '正在核对系统文件，确认下载完整。'
 $required=@('gateway-base.vhd','gateway-seed-v7.iso','ws-noble-base.vhd','ws-noble-seed.iso')
 $currentNames=@($manifest.PSObject.Properties.Name|Where-Object {$_ -notin @('gateway-seed-v5.iso','gateway-seed-v6.iso')})
 if(Compare-Object $required $currentNames){throw 'Media manifest does not match the required deployment images'}
 # The two large images are only needed to make a disk. For a machine that has its disk they would be read for nothing.
 $used=@($manifest.PSObject.Properties.Name|Where-Object {!(($_ -ceq 'gateway-base.vhd' -and (Test-BuiltMachine GW)) -or ($_ -ceq 'ws-noble-base.vhd' -and (Test-BuiltMachine WS)))})
 $large=@($used|Where-Object {$_ -like '*.vhd'}).Count
 Set-SetupProgress 0 '正在核对安装文件是否完整。' $(if($large){'文件比较大，可能需要一两分钟。'}else{'虚拟机已经建好，这次只核对小文件。'})
 if(!$large){Write-Stage '两台虚拟机都已建好，不再重复核对原始系统镜像。'}
 foreach($name in $used){Assert-SetupMedia $name}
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
 Test-SetupStop
 Set-SetupProgress 1 '正在建立独立的网络和网关。'
 $stateFile="$Root\state\network.json"
 if(!(Test-Path $stateFile)){
  if(Get-VMSwitch|Where-Object Name -in @($Inside,$Outside)){throw 'Existing switch name conflict. No existing switch will be changed.'}
  # Windows supports one NAT. The gateway does not need it: its only way out is the relay on this PC, its rules deny all the rest.
  # So the NAT of another program stays as it is and no second one is made, unless its addresses are ours or cannot be read.
  $others=@(Get-NetNat)
  foreach($other in $others){
   $prefix=[string]$other.InternalIPInterfaceAddressPrefix;$address=$null
   $clear=$prefix -match '\A(\d{1,3}(\.\d{1,3}){3})/([1-9]|[12]\d|3[0-2])\z' -and [Net.IPAddress]::TryParse($Matches[1],[ref]$address)
   if($other.Name -eq $Nat -or !$clear -or (HasOverlap $prefix '172.29.251.0') -or (HasOverlap $prefix '172.29.252.0')){throw "WinNAT conflict with $($other.Name) ($prefix). No existing NAT will be changed."}
   Write-Stage "电脑上已有别的 NAT：$($other.Name)（$prefix）。和 ClaudeVM 的网段不重叠，保留不动，ClaudeVM 不再另建。"
  }
  foreach($r in Get-NetRoute -AddressFamily IPv4){foreach($net in '172.29.251.0','172.29.252.0'){if(HasOverlap $r.DestinationPrefix $net){throw "New subnet overlaps an existing host route: $($r.DestinationPrefix)"}}}
  $priv=$null;$up=$null;$natObject=$null
  try {
   $priv=New-VMSwitch -Name $Inside -SwitchType Private
   $up=New-VMSwitch -Name $Outside -SwitchType Internal
   $adapter=Get-NetAdapter -Name "vEthernet ($Outside)"
   New-NetIPAddress -InterfaceIndex $adapter.ifIndex -IPAddress '172.29.251.1' -PrefixLength 30|Out-Null
   if(!$others.Count){$natObject=New-NetNat -Name $Nat -InternalIPInterfaceAddressPrefix '172.29.251.0/30'}
   @{inside="$($priv.Id)";outside="$($up.Id)";nat=[bool]$natObject}|ConvertTo-Json|Set-Content "$stateFile.new"
   [IO.File]::Move("$stateFile.new",$stateFile)
  }catch{
   if($natObject){$natObject|Remove-NetNat -Confirm:$false}
   if($up){$up|Remove-VMSwitch -Force}
   if($priv){$priv|Remove-VMSwitch -Force}
   throw
  }
 }else{
  Write-Stage '正在核对专用网络。'
  $n=Get-Content $stateFile -Raw|ConvertFrom-Json
  if((Get-VMSwitch -Name $Inside).Id -ne $n.inside -or (Get-VMSwitch -Name $Outside).Id -ne $n.outside -or
     # Only a record that says so has no NAT of its own. Records from before 1.4.3 say nothing.
     (!($n.nat -is [bool] -and !$n.nat) -and (Get-NetNat -Name $Nat).InternalIPInterfaceAddressPrefix -ne '172.29.251.0/30')){throw 'Owned network identity mismatch'}
 }
 foreach($role in 'GW','WS'){
  $name=if($role -eq 'GW'){$GW}else{$WS}
  if(Test-Path "$Root\state\$role.id"){
   $v=ScopedVM $role
   if(Test-Path "$Root\state\$role.ready"){
    if((Get-Content "$Root\state\$role.ready" -Raw).Trim() -ne [string]$v.Id){throw "Inconsistent $role topology marker"}
    Write-Stage "$(if($role -eq 'GW'){'网关'}else{'工作机'})已经建好，继续下一步。";continue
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
  if($role -eq 'GW'){Assert-SetupMedia 'gateway-base.vhd';Convert-VHD -Path "$Root\media\gateway-base.vhd" -DestinationPath $disk -VHDType Dynamic;Resize-VHD -Path $disk -SizeBytes 10GB}
  else{if(Test-Path -LiteralPath "$folder\ubuntu-noble.building.vhdx"){throw 'Unregistered WS staging disk exists'};New-NobleDisk $disk}
  $memory=Get-MachineMemory $role
  $v=New-VM -Name $name -Generation 2 -Path $folder -MemoryStartupBytes $memory.Startup -VHDPath $disk
  Set-VMMemory -VM $v -DynamicMemoryEnabled $true -MinimumBytes $memory.Minimum -StartupBytes $memory.Startup -MaximumBytes $memory.Maximum -Priority $memory.Priority
  Set-VM -VM $v -Notes "Claude-HyperV:$role" -AutomaticStartAction Nothing -AutomaticStopAction ShutDown -AutomaticCheckpointsEnabled $false -CheckpointType Disabled -SnapshotFileLocation $folder -SmartPagingFilePath $folder -ProcessorCount $(if($role -eq 'GW'){2}else{Get-WorkstationProcessors})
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
 Write-Stage '网关检查通过，正在准备工作机。'
 Ensure-WorkstationBootstrap
 if(!$TopologyOnly){if($FromLauncher){Open-SetupNetwork $p}else{Start-WorkstationDeployment $p}}
}finally{if(!$FromLauncher){$lock.Dispose()}}
if(!$TopologyOnly){
 WaitGuest WS 480
 CallGuest WS resume-apps|Out-Null
 Wait-WorkstationApps $p -Resign:$FromLauncher # only the launcher keeps the project lock until the end
 if($FromLauncher){
  # Nobody is asked for a password. Whoever wants one of their own sets it later in the settings of the window.
  if(!(Test-SetupRecord 'setup.password' ([string](ScopedVM WS).Id))){
   Write-Stage '正在给工作机设置登录密码。密码随机生成，加密保存在你的 Windows 账户里，不用记。'
   Set-SetupProgress 5 '正在设置安全工作机的登录密码。' '密码随机生成，加密保存在你的 Windows 账户里，不用记。' .02
   try{Set-WorkstationLogin}catch{throw "工作机的登录密码还没有设好（$($_.Exception.Message)）。再次双击启动器，会从这一步继续。"}
   Write-SetupRecord 'setup.password' ([string](ScopedVM WS).Id)
  }
  Connect-SetupClaude
  Complete-LauncherDesktop $p;return
 }
 do{
  $pwdInput=Read-Host 'Set local Ubuntu password for claude (8+ characters)' -AsSecureString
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
 if($RunAcceptance){& "$Root\Test-ClaudeVM.ps1"}
 ProbeGate $p.expectedIPv4|Out-Null
 UI
}
}catch{
 # Asked to stop: what is installed stays, and nothing leaves the workstation until the next start has checked the line again.
 if($FromLauncher -and $_.Exception.Message -ceq 'setup-stopped' -and [IO.File]::Exists("$Root\state\GW.id")){Disconnect-DesktopUplink}
 throw
}finally{if($FromLauncher){Remove-Item Env:CVM_VIEW_OPEN_PID -ErrorAction SilentlyContinue;if($lock){$lock.Dispose()}};$deployment.Dispose()}
