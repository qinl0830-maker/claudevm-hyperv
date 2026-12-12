# Exercise the packaged loop with no real file log, mutex, VM or process.
param([string]$SourceRoot=(Join-Path $PSScriptRoot 'src\Claude-HyperV\host'))
$ErrorActionPreference='Stop'
$code=[IO.File]::ReadAllText((Join-Path $SourceRoot 'Watch-DesktopNetwork.ps1'))
$ast=[Management.Automation.Language.Parser]::ParseInput($code,[ref]$null,[ref]$null)
$loops=@($ast.FindAll({param($n) $n -is [Management.Automation.Language.DoWhileStatementAst]},$true))
if($loops.Count -ne 1){throw 'Expected one loop'}
$step=$loops[0].Extent.Text
$step=$step.Replace('[IO.File]::AppendAllText("$Root\logs\network-watch.log",','$log.Add(')
if($step -match 'IO.File|::AppendAllText'){throw 'Real file call in loop'}
$loop=[scriptblock]::Create($step)
foreach($cmd in $loop.Ast.FindAll({param($c)$c -is [Management.Automation.Language.CommandAst]},$true)){
 if($cmd.GetCommandName() -notin 'LockProject','Update-DesktopNetworkWatch'){throw 'Unmocked command'}
}
function LockProject {
 $ctx.locks++
 if($case -eq 'busy-lock'){throw [IO.IOException]::new('fixture lock held')}
 return $handle
}
function Update-DesktopNetworkWatch {
 $ctx.calls++
 switch($case){
  'healthy' {return 'healthy'}
  'ended' {return 'ended'}
  'busy' {throw 'Guest operation failed: GW/fault-status (COM1 pipe busy)'}
  'silence' {throw 'Guest operation failed: GW/fault-status (COM1 open, no agent reply)'}
  'invalid' {throw 'Invalid forwarding lease status'}
  'topology' {throw 'Unexpected switch type'}
  'disconnect' {throw 'Gateway isolation mismatch'}
  'dns' {throw 'Gate: egress, IPv6, firewall or DNS mismatch'}
  'drift' {throw 'Gate: exit differs from selected profile'}
 }
}
$cases='healthy','ended','busy-lock','busy','silence','invalid','topology','disconnect','dns','drift'
foreach($case in $cases){
 $ctx=@{locks=0;calls=0;disposed=0;waits=0}
 $log=[Collections.Generic.List[string]]::new()
 $previous=''
 $handle=[pscustomobject]@{}
 $handle|Add-Member ScriptMethod Dispose {$ctx.disposed++}
 $owner=[pscustomobject]@{HasExited=$false}
 $owner|Add-Member ScriptMethod WaitForExit {$ctx.waits++;return $true}
 & $loop
 if($case -eq 'busy-lock'){
  if($ctx.calls -or $log.Count -or $ctx.disposed -or $ctx.waits -ne 1){throw 'lock handling'}
  continue
 }
 if($ctx.calls -ne 1 -or $ctx.disposed -ne 1 -or $ctx.locks -ne 1){throw "Lock lifecycle $case"}
 if($case -in 'healthy','ended'){
  if($log.Count -ne 1 -or !$log[0].Trim().EndsWith(' '+$case) -or $ctx.waits -ne [int]($case -eq 'healthy')){throw "Unexpected normal transition $case"}
 }elseif($log.Count -ne 2 -or !$log[1].Trim().EndsWith(' manual-check-required') -or $ctx.waits -ne 0 -or $log[0] -notmatch ' recovery-error '){
  throw "Not stopped $case"
 }
}
"PowerShell $($PSVersionTable.PSVersion) monitor transitions=$($cases.Count) failed=0"
