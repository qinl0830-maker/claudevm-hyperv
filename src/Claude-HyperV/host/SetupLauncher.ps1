# With -Window the setup has no console anybody sees. The window with this handle shows what happens and asks what to do next.
param([switch]$Elevated,[switch]$CheckOnly,[string]$CallerSid,[int]$Launcher,[long]$Window,[ValidateSet('','retry','change')][string]$Answer='')
$ErrorActionPreference='Stop'
$Root=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
if($Root -ine '@ROOT@\Claude-HyperV'){throw '请从 @ROOT@\Claude-HyperV 运行部署入口。'}
$env:TEMP="$Root\tmp";$env:TMP=$env:TEMP;$env:PSModuleAnalysisCachePath="$Root\tmp\setup-module-cache"
$env:PYTHONNOUSERSITE='1';$env:PYTHONUTF8='1'
$OutputEncoding=[Text.UTF8Encoding]::new($false)
[Console]::InputEncoding=$OutputEncoding;[Console]::OutputEncoding=$OutputEncoding
function Assert-SetupHost {
 if(![Environment]::Is64BitProcess){throw '需要 64 位 Windows 和 64 位 Windows PowerShell。'}
 if(!(Get-Module -ListAvailable -Name Hyper-V) -or !(Get-Service vmms -ErrorAction SilentlyContinue)){
  throw '需要 Hyper-V 平台及管理工具。请在支持 Hyper-V 的 Windows 版本中启用该功能，按 Windows 提示重启后再次双击。'
 }
 if((Get-Service vmms).Status -ne 'Running'){throw 'Hyper-V 虚拟机管理服务未运行，请先检查 Hyper-V 状态。'}
 foreach($path in 'app\ClaudeVM.exe','app\Files.dll','state\media.json','media\ws-session-v4.iso','media\ws-transfer-v1.iso','Deploy-ClaudeVM.ps1'){
  if(![IO.File]::Exists("$Root\$path")){throw "缺少部署文件 $path。"}
 }
}
# The windows of the setup are part of the management program.
function Get-SetupPart([string]$Class,[string]$Method){
 $found=[Reflection.Assembly]::LoadFrom("$Root\app\ClaudeVM.exe").GetType("ClaudeVM.$Class",$true).GetMethod($Method,[Reflection.BindingFlags]'Static,NonPublic')
 if(!$found){throw '安装文件的版本不一致，请重新运行安装程序。'}
 return $found
}
# What the form may show of the line that is saved already. The account and the password stay where they are.
function Get-KnownRoute {
 try{
  if(![IO.File]::Exists("$Root\state\active.txt")){return ''}
  $p=ProfileInfo (ActiveName)
  return [ordered]@{mode=[string]$p.mode;address=[string]$p.socksIPv4;port=[string]$p.socksPort;expected=[string]$p.expectedIPv4}|ConvertTo-Json -Compress
 }catch{return ''}
}
function Request-SetupRoute {
 $prompt=Get-SetupPart NetworkForm SetupRequest;$forget=Get-SetupPart NetworkForm Forget
 . "$Root\app\Operations.ps1"
 $problem='';$known=Get-KnownRoute
 while($true){
  $json=$prompt.Invoke($null,[object[]]@([string]$problem,[string]$known))
  if(!$json){return $false}
  $request=$json|ConvertFrom-Json;$json=$null
  try{
   if($request.op -cne 'create' -or $request.profile.mode -notin @('vpn','subscription') -or !(ValidName $request.name)){throw 'wizard-fields'}
   $null=InvokeDesk $request
  }catch{
   # The form comes back with everything that was typed and says why.
   $problem=if($_.Exception.Message -eq 'wizard-vpn-unavailable'){'线路还没有保存：未检测到通往独立代理的 VPN 网卡。请打开 TUN 模式再保存，或选择导入订阅。'}
    elseif($_.Exception.Message -eq 'lock-busy'){'线路还没有保存：另一个 ClaudeVM 窗口正在操作。等它做完，再保存一次。'}
    else{'线路还没有保存。请检查服务器地址、固定出口和认证资料。'}
   continue
  }
  $name=[string]$request.name;$request=$null;[void]$forget.Invoke($null,[object[]]@($false))
  Write-SetupRecord 'setup.candidate' $name
  return $true
 }
}
function Request-SetupChoice([string]$Problem){return [string](Get-SetupPart NetworkForm SetupChoice).Invoke($null,[object[]]@([string]$Problem))}
function Start-ElevatedSetup([string]$Sid){
 try{[void](Get-SetupPart SetupConsole Front).Invoke($null,[object[]]@())}catch{}
 $start=[Diagnostics.ProcessStartInfo]::new("$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe")
 $start.Arguments='-NoProfile -STA -ExecutionPolicy Bypass -File "{0}" -Elevated -CallerSid {1} -Launcher {2}' -f "$Root\host\SetupLauncher.ps1",$Sid,$PID
 $start.WorkingDirectory=$Root;$start.UseShellExecute=$true;$start.Verb='runas'
 # The question of Windows belongs to the window above it, so it comes up in front of it.
 if($Window){$start.Arguments+=" -Window $Window";$start.WindowStyle='Hidden';$start.ErrorDialog=$true;$start.ErrorDialogParentHandle=[IntPtr]$Window}
 return (Get-SetupPart SetupConsole Ask).Invoke($null,[object[]]@($start.psobject.BaseObject,180,15,30))
}
# 0: everything is done. 2: the user goes on later. A failed check of the line leads to a question, every other fault ends here.
# For a window also 4: no rights were given. 1: it failed, the reason is in setup-status.txt, and the window asks what to do.
function Invoke-FirstSetup([string]$Sid,[bool]$Managed,[string]$Wish=''){
 while($true){
  if($Managed -and ($Wish -ceq 'change' -or ![IO.File]::Exists("$Root\state\setup.candidate"))){
   $change=$Wish -ceq 'change' -or ![IO.File]::Exists("$Root\state\active.txt")
   $problem=if($change -or $Window){''}else{Get-SetupProblem}
   if($problem){
    Set-SetupStep 'choice'
    $answer=Request-SetupChoice $problem
    if(!$answer){Write-Host '线路资料已经保存，可再次双击继续。';return 2}
    $change=$answer -ceq 'change'
   }
   if($change){
    Set-SetupStep 'form'
    Write-Host '请在弹出的窗口填写本人的网络线路。'
    if(!(Request-SetupRoute)){Write-Host '已取消，可再次双击继续。';return 2}
   }
  }
  Set-SetupStep 'uac'
  Write-Host '请在 Windows 的权限提示里点「是」。没看到时，点任务栏上闪烁的盾牌图标。'
  $child=Start-ElevatedSetup $Sid
  if(!$child){Write-Host '一直没有等到确认，先停在这里。再次双击会从这一步继续。';return $(if($Window){4}else{2})}
  Set-SetupStep 'work'
  Write-Host '已经开始，实时进度在新打开的部署窗口里。'
  $child.WaitForExit()
  if(!$child.ExitCode){return 0}
  if($Window){return 1}
  if([IO.File]::Exists("$Root\logs\setup-status.txt")){Write-Host ([IO.File]::ReadAllText("$Root\logs\setup-status.txt").Trim()) -ForegroundColor Red}
  if(!$Managed -or ![IO.File]::Exists("$Root\state\active.txt") -or !(Get-SetupProblem)){throw "部署尚未完成。请查看 $Root\logs\setup-status.txt 或部署进度日志。"}
 }
}
function Open-SetupWorkbench {
 $exe="$Root\app\ClaudeVM.exe"
 $main=Get-Process -Name ClaudeVM -ErrorAction SilentlyContinue|Where-Object {$_.Path -ieq $exe -and $_.MainWindowHandle -ne 0}|Select-Object -First 1
 if($main){[void](New-Object -ComObject WScript.Shell).AppActivate($main.Id)}
 else{Start-Process -FilePath $exe -ArgumentList "--quick" -WorkingDirectory "$Root\app"}
}
try{
 if($Window){
  $env:CVM_SETUP_WINDOW='1'
  if(!$Elevated){
   foreach($folder in 'state','logs'){[void][IO.Directory]::CreateDirectory("$Root\$folder")}
   [IO.File]::Delete("$Root\logs\setup-status.txt") # what is in there belongs to an earlier try
   # A window that is opened again finds the setup that is still going on.
   [IO.File]::WriteAllText("$Root\state\setup.run","$PID $((Get-Process -Id $PID).StartTime.ToUniversalTime().Ticks)")
  }
 }
 Assert-SetupHost
 foreach($folder in 'state','logs','profiles','shared','app\runtime','vm','tmp'){
  if(!$CheckOnly){[void][IO.Directory]::CreateDirectory("$Root\$folder")}
 }
 . "$Root\host\Common.ps1"
 . "$Root\host\LauncherDeployment.ps1"
 if(![IO.File]::Exists($Python)){throw '未找到此工作台需要的 Python 运行环境。请使用完整部署包。'}
 $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
 $records=@(Get-SetupRegistrations)
 $managed=Test-SetupRecord 'setup.owner' (Get-SetupOwner)
 if($CheckOnly){Write-Host '部署组件预检通过。未启动部署。';exit 0}
 # One click into the window would otherwise stop everything without a word.
 try{[void](Get-SetupPart SetupConsole Calm).Invoke($null,[object[]]@());$Host.UI.RawUI.WindowTitle=if($Elevated){'ClaudeVM 部署进度'}else{'ClaudeVM 首次部署'}}catch{}
 if($Elevated){
  Admin
  # The question of Windows may be answered after the launcher has given up. Then nobody waits for this any more.
  if($Launcher -and (Get-Process -Id $Launcher -ErrorAction SilentlyContinue).ProcessName -ne 'powershell'){exit 2}
  if($sid -cne $CallerSid){throw '请使用启动器所在的同一 Windows 账户确认管理员权限。'}
  if(!$managed){
   if(!$records.Count){throw '缺少首次部署登记。'}
   Confirm-ExistingSetup
   Write-Host '已识别现有环境，正在返回工作台。'
  }elseif([IO.File]::Exists("$Root\state\setup.complete")){
   Confirm-ExistingSetup
   [void](Test-SetupRecord 'setup.complete' "$((ScopedVM GW).Id)/$((ScopedVM WS).Id)")
  }else{
   Set-SetupProgress 0 '正在核对这台电脑和上次的进度。'
   $lock=LockProject
   try{
    Use-SetupCandidate
    Clear-SetupProblem
   }finally{$lock.Dispose()}
   $profile=ProfileInfo (ActiveName)
   if($profile.mode -notin @('vpn','subscription')){throw '首次部署需要使用本人的网络线路。'}
   Write-Host '开始部署。此窗口显示实时进度，安装期间请保持网络连接。'
   try{& "$Root\Deploy-ClaudeVM.ps1" -FromLauncher}catch{
    $problem=$_;$kind=Get-RouteProblem $problem.Exception.Message
    if($kind){Write-SetupRecord 'setup.route-problem' "$kind $(ActiveName)"}
    throw $problem
   }
   if(!(Test-SetupRecord 'setup.complete' "$((ScopedVM GW).Id)/$((ScopedVM WS).Id)")){throw '未确认部署完成。'}
   Write-Host '部署完成，固定出口、桌面连接服务和文件交换盘已通过检查。'
  }
  exit 0
 }
 if(!$records.Count -and !$managed){
  $lock=LockProject
  try{
   if([IO.File]::Exists("$Root\state\active.txt") -or [IO.Directory]::GetFiles("$Root\profiles",'*.json').Length){throw '目录已有线路资料但缺少本机虚拟机登记，请检查现有部署。'}
   Write-SetupRecord 'setup.owner' (Get-SetupOwner)
   $managed=$true
  }finally{$lock.Dispose()}
 }
 $code=Invoke-FirstSetup $sid ([bool]$managed) $Answer
 if($code){exit $code}
 if(!$Window){Open-SetupWorkbench}
 exit 0
}catch{
 $message=$_.Exception.Message
 $cause=$_.Exception;while($cause.InnerException){$cause=$cause.InnerException}
 if($cause -is [ComponentModel.Win32Exception] -and $cause.NativeErrorCode -eq 1223){Write-Host '管理员授权已取消，可再次双击继续。';exit $(if($Window){4}else{2})}
 Write-Host $message -ForegroundColor Red
 if(($Elevated -or $Window) -and [IO.Directory]::Exists("$Root\logs")){
  [IO.File]::WriteAllText("$Root\logs\setup-status.txt","$([datetimeoffset]::Now.ToString('s'))  $message",[Text.Encoding]::UTF8)
 }
 exit 1
}finally{
 if(!$Elevated -and !$CheckOnly){
  foreach($name in @('setup.step';if($Window){'setup.run','setup.progress','setup.stop'})){try{[IO.File]::Delete("$Root\state\$name")}catch{}}
 }
}
