param([switch]$Elevated,[switch]$CheckOnly,[string]$CallerSid)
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
function Request-SetupRoute {
 Add-Type -AssemblyName PresentationFramework
 $a=[Reflection.Assembly]::LoadFrom("$Root\app\ClaudeVM.exe")
 $prompt=$a.GetType('ClaudeVM.NetworkForm',$true).GetMethod('SetupRequest',[Reflection.BindingFlags]'Static,NonPublic')
 . "$Root\app\Operations.ps1"
 do{
  $json=$prompt.Invoke($null,@())
  if(!$json){return $false}
  $request=$json|ConvertFrom-Json;$json=$null
  try{
   if($request.op -cne 'create' -or $request.profile.mode -notin @('vpn','subscription') -or !(ValidName $request.name)){throw 'wizard-fields'}
   $null=InvokeDesk $request
  }catch{
   $message=if($_.Exception.Message -eq 'wizard-vpn-unavailable'){'未检测到通往独立代理的 VPN 网卡。请打开 TUN 模式，或选择导入订阅。'}else{'线路未保存。请检查服务器地址、固定出口和认证资料。'}
   [void][Windows.MessageBox]::Show($message,'配置网络线路','OK','Warning')
   continue
  }
  Write-SetupRecord 'setup.candidate' $request.name
  return $true
 }while($true)
}
function Open-SetupWorkbench {
 $exe="$Root\app\ClaudeVM.exe"
 $main=Get-Process -Name ClaudeVM -ErrorAction SilentlyContinue|Where-Object {$_.Path -ieq $exe -and $_.MainWindowHandle -ne 0}|Select-Object -First 1
 if($main){[void](New-Object -ComObject WScript.Shell).AppActivate($main.Id)}
 else{Start-Process -FilePath $exe -ArgumentList "--quick" -WorkingDirectory "$Root\app"}
}
try{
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
 if(!$Elevated -and ![IO.File]::Exists("$Root\ClaudeVM.lnk")){
  $shortcut=(New-Object -ComObject WScript.Shell).CreateShortcut("$Root\ClaudeVM.lnk")
  $shortcut.TargetPath="$Root\app\ClaudeVM.exe";$shortcut.WorkingDirectory="$Root\app";$shortcut.Save()
 }
 if($Elevated){
  Admin
  if($sid -cne $CallerSid){throw '请使用启动器所在的同一 Windows 账户确认管理员权限。'}
  if(!$managed){
   if(!$records.Count){throw '缺少首次部署登记。'}
   Confirm-ExistingSetup
   Write-Host '已识别现有环境，正在返回工作台。'
  }elseif([IO.File]::Exists("$Root\state\setup.complete")){
   Confirm-ExistingSetup
   [void](Test-SetupRecord 'setup.complete' "$((ScopedVM GW).Id)/$((ScopedVM WS).Id)")
  }else{
   $lock=LockProject
   try{
    $candidate="$Root\state\setup.candidate"
    if([IO.File]::Exists($candidate)){
     foreach($role in 'WS','GW'){
      if([IO.File]::Exists("$Root\state\$role.id") -and (ScopedVM $role).State -ne 'Off'){throw '请先安全关闭本项目的虚拟机，再更换部署线路。'}
     }
     $newName=[IO.File]::ReadAllText($candidate).Trim()
     $newProfile=ProfileInfo $newName
     if($newProfile.mode -notin @('vpn','subscription')){throw '部署线路无效。'}
     Write-SetupRecord 'active.txt' $newName
     [IO.File]::Delete("$Root\state\setup.route-retry")
     [IO.File]::Delete($candidate)
    }
   }finally{$lock.Dispose()}
   $profile=ProfileInfo (ActiveName)
   if($profile.mode -notin @('vpn','subscription')){throw '首次部署需要使用本人的网络线路。'}
   Write-Host '开始部署。此窗口显示实时进度，安装期间请保持网络连接。'
   try{& "$Root\Deploy-ClaudeVM.ps1" -FromLauncher}catch{
    $problem=$_
    if($problem.Exception.Message -match 'Gate denied|observed IPv4|HTTPS exit observation|wizard-vpn-unavailable|wizard-relay-start'){
     $lock=LockProject
     try{
      if((ScopedVM WS).State -eq 'Off'){
       $g=ScopedVM GW
       if($g.State -eq 'Running' -and !(Get-VMNetworkAdapter -VM $g -Name WAN).SwitchName){Set-ProjectVMPower GW Running}
       if((ScopedVM GW).State -eq 'Off'){Write-SetupRecord 'setup.route-retry' (ActiveName)}
      }
     }finally{$lock.Dispose()}
    }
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
 $needsRoute=![IO.File]::Exists("$Root\state\active.txt") -or [IO.File]::Exists("$Root\state\setup.route-retry")
 if($managed -and $needsRoute -and ![IO.File]::Exists("$Root\state\setup.candidate")){
  Write-Host '请在弹出的窗口填写本人的网络线路。'
  if(!(Request-SetupRoute)){Write-Host '已取消，可再次双击继续。';exit 2}
 }
 $shell="$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
 Write-Host '请在 Windows 权限提示中确认。'
 $child=Start-Process -FilePath $shell -Verb RunAs -WorkingDirectory $Root -PassThru -Wait -ArgumentList @('-NoProfile','-STA','-ExecutionPolicy','Bypass','-File',('"' + "$Root\host\SetupLauncher.ps1" + '"'),'-Elevated','-CallerSid',$sid)
 if($child.ExitCode){throw "部署尚未完成。请查看 $Root\logs\setup-status.txt 或部署进度日志。"}
 Open-SetupWorkbench
 exit 0
}catch{
 $message=$_.Exception.Message
 if($_.Exception -is [ComponentModel.Win32Exception] -and $_.Exception.NativeErrorCode -eq 1223){Write-Host '管理员授权已取消。';exit 2}
 Write-Host $message -ForegroundColor Red
 if($Elevated -and [IO.Directory]::Exists("$Root\logs")){
  [IO.File]::WriteAllText("$Root\logs\setup-status.txt","$([datetimeoffset]::Now.ToString('s'))  $message")
 }
 exit 1
}
