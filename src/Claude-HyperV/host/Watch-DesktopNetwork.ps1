param([Parameter(Mandatory)][int]$OwnerId,[Parameter(Mandatory)][long]$StartTicks,
 [Parameter(Mandatory)][ValidatePattern('^[A-Za-z0-9_-]{1,42}$')][string]$ProfileName,
 [Parameter(Mandatory)][guid]$MachineId,[Parameter(Mandatory)][ValidatePattern('^[A-Fa-f0-9]{64}$')][string]$ProfileHash)
. "$PSScriptRoot\Common.ps1"
. "$PSScriptRoot\WorkstationBootstrap.ps1"
. "$PSScriptRoot\DesktopNetworkWatch.ps1"
Admin
$owner=Get-Process -Id $OwnerId -ErrorAction Stop
if($owner.Path -ine "$Root\app\ClaudeVM.exe" -or $owner.StartTime.ToUniversalTime().Ticks -ne $StartTicks){throw 'Unexpected workbench owner'}
# Duplicate opens in one workbench session must not start competing recoveries.
$single=[Threading.Mutex]::new($false,"Local\ClaudeHyperVNetworkWatch-$OwnerId")
try{
 try{$owns=$single.WaitOne(0)}catch [Threading.AbandonedMutexException]{$owns=$true}
 if(!$owns){return}
 $file="$Root\profiles\$ProfileName.json"
 if((Get-FileHash -LiteralPath $file).Hash -cne $ProfileHash){return}
 $metadata=[IO.File]::ReadAllText($file)|ConvertFrom-Json
 $guided=if($metadata.transport -ceq 'guided-route-v1'){$metadata|Select-Object mode,socksIPv4,expectedIPv4}
 $previous='';$late=$false
 do{
  if($owner.HasExited){break}
  $lock=$null
  try{
   try{$lock=LockProject}catch [IO.IOException]{continue}
   $state=Update-DesktopNetworkWatch $ProfileName $ProfileHash $MachineId $owner $guided $late
   # A line that only answered late is asked again soon.
   $late=$state -ceq 'waiting'
  }catch{
   $state='manual-check-required'
   $m=$_.Exception.Message
   $category=if($m -like '*differs from selected profile*'){'exit-mismatch'}elseif($m -like '*lease*'){'lease'}elseif($m -match 'DNS|HTTPS exit observation'){'network-probe'}elseif($m -like '*COM1*'){'serial'}else{'validation'}
   [IO.File]::AppendAllText("$Root\logs\network-watch.log","$([datetimeoffset]::Now.ToString('o')) recovery-error $category"+[Environment]::NewLine)
  }finally{if($lock){$lock.Dispose()}}
  if($previous -ne $state){
   [IO.File]::AppendAllText("$Root\logs\network-watch.log","$([datetimeoffset]::Now.ToString('o')) $state"+[Environment]::NewLine)
   $previous=$state
  }
  if($state -in @('ended','manual-check-required')){break}
 }while(!(Wait-NextLook $owner $(if($late){5000}else{12000})))
}finally{if($owns){$single.ReleaseMutex()};$single.Dispose();$owner.Dispose()}
