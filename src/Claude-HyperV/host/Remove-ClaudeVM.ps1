# Takes ClaudeVM off this PC: its two machines, its private network, the rules of its relay and its files.
# Uninstall.exe starts this with the rights of an administrator, after the owner has agreed there.
# Everything is looked at before anything is changed. Only what this installation has registered itself is taken away, so another
# machine, switch, NAT or rule never is. When it is cut off, it can be started again: what is gone already is no reason to stop.
param([switch]$KeepProjects)
. "$PSScriptRoot\Common.ps1"
$Install=[IO.Path]::GetDirectoryName($Root.TrimEnd('\'))
$Group='ClaudeVM Guided Network'
function Set-Removal([int]$Part,[string]$Text){
 try{[IO.File]::WriteAllText("$Root\state\removal.txt","$Part`t$Text",[Text.UTF8Encoding]::new($false))}catch{}
}
function Test-Below([string]$Path,[string]$Folder){
 $Path -and [IO.Path]::GetFullPath($Path).TrimEnd('\').StartsWith("$($Folder.TrimEnd('\'))\",[StringComparison]::OrdinalIgnoreCase)
}
# The registered machine, or nothing when it does not exist. Another machine under its number ends everything.
function Get-OwnMachine([string]$Role,$All){
 $name=if($Role -ceq 'GW'){$GW}else{$WS};$file="$Root\state\$Role.id"
 if(Test-Path -LiteralPath $file){
  $id=[guid]((Get-Content -LiteralPath $file -Raw).Trim())
  if(!@($All|Where-Object Id -eq $id).Count){return}
  return ScopedVM $Role
 }
 # The setup was cut off between making the machine and writing its number down.
 $All|Where-Object {$_.Name -ceq $name -and (Test-Below "$($_.Path)\x" "$Root\vm\$Role")}|Select-Object -First 1
}
function Get-OwnParts{
 $all=@(Get-VM);$machines=[ordered]@{}
 foreach($role in 'WS','GW'){$vm=Get-OwnMachine $role $all;if($vm){$machines[$role]=$vm}}
 $own=@($machines.Values|ForEach-Object {[string]$_.Id})
 $switches=@();$translation=$null
 if(Test-Path -LiteralPath "$Root\state\network.json"){
  $record=Get-Content -LiteralPath "$Root\state\network.json" -Raw|ConvertFrom-Json
  $switches=@(Get-VMSwitch|Where-Object {($_.Name -ceq $Inside -and [string]$_.Id -eq [string]$record.inside) -or ($_.Name -ceq $Outside -and [string]$_.Id -eq [string]$record.outside)})
  # Only a record that says so has no NAT of its own. Records from before 1.4.3 say nothing.
  if(!($record.nat -is [bool] -and !$record.nat)){$translation=@(Get-NetNat|Where-Object {$_.Name -ceq $Nat -and $_.InternalIPInterfaceAddressPrefix -eq '172.29.251.0/30'})|Select-Object -First 1}
 }
 foreach($vm in $all){
  if($own -contains [string]$vm.Id){continue}
  $places=@($vm.Path)+@(Get-VMHardDiskDrive -VM $vm|ForEach-Object Path)
  if(@($places|Where-Object {Test-Below "$_" $Install}).Count){throw "还有别的虚拟机把文件放在 ClaudeVM 的文件夹里：$($vm.Name)。请先在 Hyper-V 管理器里移走它。"}
  if($switches.Count -and @(Get-VMNetworkAdapter -VM $vm|Where-Object {$_.SwitchName -and @($switches|ForEach-Object Name) -contains $_.SwitchName}).Count){throw "还有别的虚拟机连着 ClaudeVM 的专用网络：$($vm.Name)。请先断开它。"}
 }
 $rules=@(Get-NetFirewallRule -Group $Group -PolicyStore PersistentStore -ErrorAction SilentlyContinue|Where-Object {Test-Below ([string]($_|Get-NetFirewallApplicationFilter).Program) $Install})
 @{machines=$machines;switches=$switches;nat=$translation;rules=$rules}
}
# First as if somebody shut it down, so nothing is half written when the removal is cut off. Its disk goes right afterwards.
function Stop-OwnMachine($Vm,[int]$Seconds){
 if([string]$Vm.State -eq 'Off'){return}
 if([string]$Vm.State -eq 'Running'){
  $job=Stop-VM -VM $Vm -Force -Confirm:$false -AsJob
  $null=Wait-Job -Job $job -Timeout $Seconds
  Remove-Job -Job $job -Force -ErrorAction SilentlyContinue
 }
 if([string](Get-VM -Id $Vm.Id).State -ne 'Off'){Stop-VM -VM $Vm -TurnOff -Force -Confirm:$false}
}
# "rd" removes a link itself and never what it leads to. Files that a program still holds get a moment.
function Remove-OwnFolder([string]$Path){
 for($try=0;$try -lt 6;$try++){
  if(![IO.Directory]::Exists($Path)){return}
  if($try){Start-Sleep -Milliseconds 900}
  & "$env:SystemRoot\System32\cmd.exe" /d /c "rd /s /q `"\\?\$Path`" >nul 2>nul"
 }
}
function Remove-OwnFile([string]$Path){
 for($try=0;$try -lt 4 -and [IO.File]::Exists($Path);$try++){
  if($try){Start-Sleep -Milliseconds 500}
  try{[IO.File]::SetAttributes($Path,'Normal');[IO.File]::Delete($Path)}catch{}
 }
}
# The copy of the program source in the project folder goes as well, but not a file the owner has changed.
function Remove-SourceCopy{
 $copy="$Install\Projects\工作台源码";$baseline="$Install\Claude-HostFiles\dev\baseline"
 if(![IO.Directory]::Exists($copy) -or ([IO.File]::GetAttributes($copy) -band [IO.FileAttributes]::ReparsePoint)){return}
 foreach($file in [IO.Directory]::GetFiles($copy)){
  $same="$baseline\$([IO.Path]::GetFileName($file))"
  if(![IO.File]::Exists($same)){continue}
  try{
   $current=(Get-FileHash -LiteralPath $file -ErrorAction Stop).Hash
   $original=(Get-FileHash -LiteralPath $same -ErrorAction Stop).Hash
   if(!$current -or !$original){throw 'Missing file digest'}
  }catch{
   $name=[IO.Path]::GetFileName($file)
   if($name.Length -gt 24){$name='工作台源码'}
   throw "无法核对「$name」。请关闭占用文件的程序，检查读取权限后再试。"
  }
  if($current -eq $original){Remove-OwnFile $file}
 }
 if(![IO.Directory]::GetFileSystemEntries($copy).Length){[IO.Directory]::Delete($copy)}
}
function Remove-OwnFiles{
 # At the top level only what the installer has made. Anything else there was put in by the owner and stays.
 $names='配置工作机.lnk','管理工作台.lnk','接入工作台.lnk','启动 Claude.lnk','还原工作机桌面.lnk','授权与工具.lnk','项目与改动.lnk','文件工作台.lnk','文件审阅.lnk','项目工具授权.lnk','ClaudeVM.lnk','卸载 ClaudeVM.lnk',
  'configure.py','Claude 一键启动.exe','ClaudeVM-install.dat','ClaudeVM-update.dat','安装错误.txt','安装未完成.txt'
 if($KeepProjects){Remove-SourceCopy}else{Remove-OwnFolder "$Install\Projects"}
 foreach($folder in '首次接入','更新备份','Claude-HostFiles','Claude-HyperV'){Remove-OwnFolder "$Install\$folder"}
 foreach($name in $names){Remove-OwnFile "$Install\$name"}
 foreach($folder in "$Install\Projects",$Install){
  if([IO.Directory]::Exists($folder) -and ![IO.Directory]::GetFileSystemEntries($folder).Length){try{[IO.Directory]::Delete($folder)}catch{}}
 }
}
function Remove-ClaudeVM{
 Set-Removal 3 '正在核对要删除的内容。'
 $deployment=[IO.File]::Open("$Root\state\deployment.lock",'OpenOrCreate','ReadWrite','None');$lock=$null
 try{
  # The watch over the line has it for a few seconds now and then, also right after the Claude window was closed.
  for($try=0;!$lock;$try++){try{$lock=LockProject}catch [IO.IOException]{if($try -ge 40){throw};Start-Sleep -Seconds 1}}
  $parts=Get-OwnParts
  Set-Removal 10 '正在关闭两台虚拟机。'
  # The workstation first: nothing in it is on the network any more when the gateway and its rules go.
  foreach($role in @($parts.machines.Keys)){Stop-OwnMachine $parts.machines[$role] $(if($role -eq 'WS'){60}else{25})}
  Set-Removal 45 '正在移除虚拟机。'
  foreach($role in @($parts.machines.Keys)){Remove-VM -VM $parts.machines[$role] -Force -Confirm:$false}
  Set-Removal 55 '正在移除专用网络和防火墙规则。'
  . "$PSScriptRoot\GuidedRelay.ps1"
  foreach($mode in 'vpn','subscription'){Stop-GuidedRelay $mode}
  if($parts.nat){$parts.nat|Remove-NetNat -Confirm:$false}
  foreach($switch in $parts.switches){$switch|Remove-VMSwitch -Force -Confirm:$false}
  foreach($rule in $parts.rules){$rule|Remove-NetFirewallRule -Confirm:$false}
  Set-Removal 70 '正在删除程序文件。虚拟磁盘比较大，请稍候。'
 }finally{if($lock){$lock.Dispose()};$deployment.Dispose()}
 Remove-OwnFiles
}
if($MyInvocation.InvocationName -ne '.'){
 try{Admin;[Environment]::CurrentDirectory=$env:SystemRoot;Set-Location $env:SystemRoot;Remove-ClaudeVM}
 catch{
  $why=$_.Exception.Message
  if($_.Exception -is [IO.IOException] -or $_.Exception.InnerException -is [IO.IOException]){$why='ClaudeVM 正在部署、启动或切换线路。请等它做完，再卸载。'}
  elseif($why -notmatch '[\u4e00-\u9fff]'){$why="没有完成（$why）。"}
  Set-Removal -1 $why
  exit 1
 }
 # What is left was held by a program or was put there by the owner. The window looks at it.
 exit 0
}
