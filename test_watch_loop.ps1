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
 if($cmd.GetCommandName() -notin 'LockProject','Update-DesktopNetworkWatch','Wait-NextLook'){throw 'Unmocked command'}
}
function Wait-NextLook($o,$ms){$o.WaitForExit($ms)}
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
 $previous='';$late=$false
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
# What follows a late answer: the next look comes sooner, it knows about the first one, and a good one ends the matter.
$runs=@(
 @{say='waiting','healthy','healthy';late='False True False';waits='5000 12000 12000';log='waiting healthy'},
 @{say='waiting','healthy','waiting','healthy';late='False True False True';waits='5000 12000 5000 12000';log='waiting healthy waiting healthy'},
 @{say='waiting','!Guest operation failed: GW/probe (guest refused: DNS Unbound timeout)';late='False True';waits='5000';log='waiting network-probe manual-check-required'},
 @{say='waiting','!Gate: exit differs from selected profile';late='False True';waits='5000';log='waiting exit-mismatch manual-check-required'},
 @{say='waiting','ended';late='False True';waits='5000';log='waiting ended'})
function LockProject {return $handle}
function Update-DesktopNetworkWatch {
 $asked.Add([string]$args[5]);$x=$answers.Dequeue()
 if($x.StartsWith('!')){throw $x.Substring(1)};return $x
}
foreach($run in $runs){
 $answers=[Collections.Queue]::new($run.say);$asked=[Collections.Generic.List[string]]::new();$waits=[Collections.Generic.List[string]]::new()
 $log=[Collections.Generic.List[string]]::new();$previous='';$late=$false
 $handle=[pscustomobject]@{};$handle|Add-Member ScriptMethod Dispose {}
 $owner=[pscustomobject]@{HasExited=$false};$owner|Add-Member ScriptMethod WaitForExit {$waits.Add([string]$args[0]);return !$answers.Count}
 & $loop
 $words=@($log|ForEach-Object {$_.Trim().Split(' ')[-1]}) -join ' '
 if($answers.Count -or ($asked -join ' ') -ne $run.late -or ($waits -join ' ') -ne $run.waits -or $words -ne $run.log){throw "Late answer: $asked / $waits / $words"}
}
# The pause itself, with the real clock: it lasts as long as it should, ends with the program, and a sleep in between ends it.
$pause=[Management.Automation.Language.Parser]::ParseInput([IO.File]::ReadAllText((Join-Path $SourceRoot 'DesktopNetworkWatch.ps1')),[ref]$null,[ref]$null).Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Wait-NextLook'},$true).Extent.Text
. ([scriptblock]::Create($pause.Replace('[datetime]::UtcNow','(Now)')))
$start=[datetime]'2026-01-01'
function Now {$start.AddMilliseconds($ctx.now)}
foreach($run in @(@{ms=12000;says='8 x 1500 False'},@{ms=5000;says='4 x 500 False'},@{ms=12000;ends=3;says='3 x 1500 True'},@{ms=12000;sleeps=2;says='2 x 1500 False'})){
 $ctx=@{now=0;n=0;last=0}
 $owner=[pscustomobject]@{};$owner|Add-Member ScriptMethod WaitForExit {$ctx.n++;$ctx.last=$args[0];$ctx.now+=$args[0];if($run.sleeps -eq $ctx.n){$ctx.now+=8*3600000};return $run.ends -eq $ctx.n}
 $end=Wait-NextLook $owner $run.ms
 if("$($ctx.n) x $($ctx.last) $end" -ne $run.says){throw "Pause: $($ctx.n) x $($ctx.last) $end, not $($run.says)"}
}
"PowerShell $($PSVersionTable.PSVersion) late answers=$($runs.Count) failed=0"
"PowerShell $($PSVersionTable.PSVersion) monitor transitions=$($cases.Count) failed=0"
