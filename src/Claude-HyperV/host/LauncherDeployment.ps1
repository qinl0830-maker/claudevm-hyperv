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
# What helps after a failed check. 'vpn' and 'network' may pass later with the same line, 'exit' needs a look at the address.
# Everything else is no question of the line, so nobody is asked about it.
function Get-RouteProblem([string]$Message){
 if($Message -match '(IPv4|exit) differs from selected profile'){return 'exit'}
 if($Message -match 'wizard-vpn-unavailable'){return 'vpn'}
 if($Message -match 'Gate denied|HTTPS exit observation|wizard-relay-start|DNS (Unbound|system resolver)|forwarding lease closed|forwarding guard could not verify'){return 'network'}
 return ''
}
function Get-SetupProblem {
 $path="$Root\state\setup.route-problem"
 if([IO.File]::Exists($path)){
  $row=[IO.File]::ReadAllText($path).Trim().Split(' ')
  if($row.Count -eq 2 -and $row[0] -cin @('vpn','network','exit') -and $row[1] -ceq (ActiveName)){return $row[0]}
 }
 if([IO.File]::Exists("$Root\state\setup.route-retry")){return 'network'} # from 1.4.1 and before
 return ''
}
function Clear-SetupProblem {foreach($name in 'setup.route-problem','setup.route-retry'){[IO.File]::Delete("$Root\state\$name")}}
# A new line is taken over with both machines off. What is already installed in the workstation stays.
function Use-SetupCandidate {
 $candidate="$Root\state\setup.candidate"
 if(![IO.File]::Exists($candidate)){return}
 $newName=[IO.File]::ReadAllText($candidate).Trim()
 $newProfile=ProfileInfo $newName
 if($newProfile.mode -notin @('vpn','subscription')){throw '部署线路无效。'}
 foreach($role in 'WS','GW'){
  if(![IO.File]::Exists("$Root\state\$role.id")){continue}
  $state=[string](ScopedVM $role).State;$name=if($role -eq 'WS'){'工作机'}else{'网关'}
  if($state -eq 'Off'){continue}
  if($state -ne 'Running'){throw '请先安全关闭本项目的虚拟机，再更换部署线路。'}
  Write-Stage "正在关闭$name，好换用新的线路。已经安装的内容会保留。"
  Set-SetupProgress 0 '正在关闭虚拟机，好换用新的线路。' '已经装好的内容会保留。'
  try{Set-ProjectVMPower $role Running}catch{throw "$name没有按时关机，线路还没有更换。请稍后再次双击启动器。"}
 }
 Write-SetupRecord 'active.txt' $newName
 Clear-SetupProblem
 [IO.File]::Delete($candidate)
}
# One word for the start window, so that it can say what is being waited for.
function Set-SetupStep([string]$Word){try{[IO.File]::WriteAllText("$Root\state\setup.step",$Word)}catch{}}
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
  Test-SetupStop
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
# Connects Claude in the workstation with this installation, over the private line of the machine. The owner used to do it by
# hand in the desktop, and still can: a workstation that does not know this step, or a failure, never stops the setup.
function Connect-SetupClaude {
 try{
  $id=[string](ScopedVM WS).Id
  if(Test-SetupRecord 'setup.paired' $id){return}
  Write-Stage '正在把虚拟机里的 Claude 和这台电脑连起来。'
  Set-SetupProgress 5 '正在把 Claude 和这台电脑连起来。' '以后 Claude 能读写安装目录里的 Projects 文件夹，其他文件夹要你自己添加。' .08
  $reply=CallGuest WS pair
  if($reply.paired -isnot [bool] -or !$reply.paired){throw 'pairing-unsure'}
  Write-SetupRecord 'setup.paired' $id
 }catch{
  [IO.File]::Delete("$Root\state\setup.paired")
  Write-Stage "没有自动连上，部署照常继续，最后会打开后台管理，带你手动连一次。（$($_.Exception.Message)）"
 }
}
# Said by the workstation itself, and only after the last step of its first installation.
function Test-FirstDesktop {
 try{$r=CallGuest WS inspect;return ($r.ok -is [bool] -and $r.ok -and $r.ready -is [bool] -and $r.ready -and $r.desktop -is [bool] -and $r.desktop)}catch{return $false}
}
function Complete-LauncherDesktop($Profile){
 . "$Root\host\Exchange.ps1"
 $w=ScopedVM WS
 $dvd=@(Get-VMDvdDrive -VM $w)
 if($dvd.Count -ne 1){throw '工作机安装介质数量异常。'}
 if($dvd[0].Path -eq "$Root\media\ws-noble-seed.iso" -and (Test-FirstDesktop)){
  Write-Stage '图形登录和传输目录已经随安装一起配置好，不用重新启动工作机。'
  Set-SetupProgress 5 '正在检查桌面和文件夹。' '' .45
  try{Switch-DesktopMedia}catch{Write-Stage "没有换上桌面光盘，改用重新启动的方式配置。（$($_.Exception.Message)）"}
  $dvd=@(Get-VMDvdDrive -VM (ScopedVM WS))
  if($dvd.Count -ne 1){throw '工作机安装介质数量异常。'}
 }
 if($dvd[0].Path -eq "$Root\media\ws-noble-seed.iso"){
  Write-Stage '正在配置工作机图形登录。'
  Set-SetupProgress 5 '正在配置桌面窗口。' '安全工作机会重新启动一次。' .1
  Set-ProjectVMPower WS Running
  Install-SessionMedia
  Open-SetupNetwork $Profile
 }elseif($dvd[0].Path -notin @("$Root\media\ws-session-v4.iso","$Root\media\ws-transfer-v1.iso")){throw '未知的工作机部署阶段。'}
 if((Get-VMDvdDrive -VM (ScopedVM WS)).Path -eq "$Root\media\ws-session-v4.iso"){
  Wait-SetupDesktop 4
  Write-Stage '正在安装桌面传输目录。'
  Set-SetupProgress 5 '正在准备文件夹和桌面。' '安全工作机会重新启动一次。' .45
  Set-ProjectVMPower WS Running
  Install-DesktopThemeMedia
  Open-SetupNetwork $Profile
 }
 Wait-SetupDesktop 5
 Test-SetupStop
 Write-Stage '正在检查固定出口并连接独立文件交换盘。'
 Set-SetupProgress 5 '正在最后核对一次固定出口。' '' .8
 Confirm-SetupNetwork $Profile
 if(![IO.File]::Exists($exchangeFile)){[void](HostVolume)}
 $null=Connect-DesktopTransfer
 Confirm-SetupNetwork $Profile
 Write-SetupRecord 'setup.complete' "$((ScopedVM GW).Id)/$((ScopedVM WS).Id)"
 Set-SetupProgress 5 '全部完成。' '' 1
}
