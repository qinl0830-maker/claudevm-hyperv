# Called only for a setup recorded for this Windows user and machine, with the project lock held.
function Get-SetupOwner {
 $machine=(Get-ItemProperty -LiteralPath 'HKLM:\SOFTWARE\Microsoft\Cryptography' -Name MachineGuid).MachineGuid
 return "$([guid]$machine)/$([Security.Principal.WindowsIdentity]::GetCurrent().User.Value)"
}
function Write-SetupRecord($name,[string]$value){
 $path="$Root\state\$name";$temp="$path.$([guid]::NewGuid().ToString('N')).part"
 try{
  [IO.File]::WriteAllText($temp,$value)
  if([IO.File]::Exists($path)){[IO.File]::Replace($temp,$path,"$path.previous")}else{[IO.File]::Move($temp,$path)}
 }finally{if([IO.File]::Exists($temp)){[IO.File]::Delete($temp)}}
}
function Test-SetupRecord($name,[string]$expected){
 $path="$Root\state\$name"
 if(![IO.File]::Exists($path)){return $false}
 if([IO.File]::ReadAllText($path).Trim() -cne $expected){throw "部署登记与当前环境不符（$name）。"}
 return $true
}
function Get-SetupRegistrations {
 return @('GW.id','WS.id','GW.ready','WS.ready','network.json'|Where-Object {[IO.File]::Exists("$Root\state\$_")})
}
function Confirm-ExistingSetup {
 foreach($role in 'GW','WS'){
  $vm=ScopedVM $role
  if(!(Test-SetupRecord "$role.ready" ([string]$vm.Id))){throw '已有虚拟机缺少就绪登记。'}
 }
 AssertTopology
 $vm=ScopedVM WS
 $os=@(Get-VMHardDiskDrive -VM $vm|Where-Object {$_.ControllerNumber -eq 0 -and $_.ControllerLocation -eq 0})
 $dvd=@(Get-VMDvdDrive -VM $vm)
 if($os.Count -ne 1 -or $os[0].Path -ine "$Root\vm\WS\ubuntu-noble.vhdx" -or $dvd.Count -ne 1 -or $dvd[0].Path -notin @("$Root\media\ws-transfer-v1.iso","$Root\media\ws-theme-v2.iso","$Root\media\ws-theme-v1.iso","$Root\media\ws-session-v4.iso")){
  throw '检测到旧部署，但无法确认桌面安装阶段。请保留现有系统盘并检查原部署日志。'
 }
}
function Wait-SetupDesktop($revision){
 $end=[DateTime]::UtcNow.AddMinutes(5)
 do {
  try{
   if($revision -eq 4){$r=CallGuest WS ping;if($r.ok -eq $true -and $r.role -eq 'workstation' -and $r.sessionRevision -eq 4){return}}
   else{
    $r=CallGuest WS session-status
    if($r.ok -eq $true -and $r.clipboardFilesBlocked -eq $true -and $r.xrdp -eq $true -and $r.sesman -eq $true -and $r.vsock3389 -eq $true -and $r.tcp3389 -is [bool] -and !$r.tcp3389){return}
   }
  }catch{}
  Start-Sleep -Seconds 3
 }while([DateTime]::UtcNow -lt $end)
 throw '桌面会话更新超时。再次双击启动器可从已登记的阶段继续。'
}
function Complete-LauncherDesktop($Profile){
 . "$Root\host\Exchange.ps1"
 $w=ScopedVM WS
 $dvd=@(Get-VMDvdDrive -VM $w)
 if($dvd.Count -ne 1){throw '工作机安装介质数量异常。'}
 if($dvd[0].Path -eq "$Root\media\ws-noble-seed.iso"){
  Write-Stage '正在配置工作机图形登录。'
  Set-ProjectVMPower WS Running
  Install-SessionMedia
  Start-WorkstationDeployment $Profile
 }elseif($dvd[0].Path -notin @("$Root\media\ws-session-v4.iso","$Root\media\ws-transfer-v1.iso")){throw '未知的工作机部署阶段。'}
 if((Get-VMDvdDrive -VM (ScopedVM WS)).Path -eq "$Root\media\ws-session-v4.iso"){
  Wait-SetupDesktop 4
  Write-Stage '正在安装桌面传输目录。'
  Set-ProjectVMPower WS Running
  Install-DesktopThemeMedia
  Start-WorkstationDeployment $Profile
 }
 Wait-SetupDesktop 5
 Write-Stage '正在检查固定出口并连接独立文件交换盘。'
 Confirm-DesktopNetwork $Profile.expectedIPv4
 if(![IO.File]::Exists($exchangeFile)){[void](HostVolume)}
 $null=Connect-DesktopTransfer
 Confirm-DesktopNetwork $Profile.expectedIPv4
 Write-SetupRecord 'setup.complete' "$((ScopedVM GW).Id)/$((ScopedVM WS).Id)"
}
