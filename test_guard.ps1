# Offline only. Load named functions, never the startup or management scripts.
param([string]$SourceRoot = (Join-Path $PSScriptRoot 'src\Claude-HyperV\host'))
$ErrorActionPreference='Stop'
$wanted=@('ProbeGate','Assert-DesktopLine','Test-LateAnswer','Update-DesktopNetworkWatch','Test-DesktopLease','Confirm-DesktopNetwork','Disconnect-DesktopUplink')
$defs=@()
foreach($file in 'Common.ps1','DesktopNetworkWatch.ps1','WorkstationBootstrap.ps1','Watch-DesktopNetwork.ps1'){
 $source=[IO.File]::ReadAllText((Join-Path $SourceRoot $file))
 $err=$null
 $ast=[Management.Automation.Language.Parser]::ParseInput($source,[ref]$null,[ref]$err)
 if($err){throw "Parse error in $file $err"}
 foreach($fn in $ast.EndBlock.Statements){
  if($fn -isnot [Management.Automation.Language.FunctionDefinitionAst] -or $fn.Name -notin $wanted){continue}
  $code=$fn.Extent.Text.Replace('. "$PSScriptRoot\GuidedRelay.ps1"','$null=$null')
  foreach($name in 'ScopedVM','AssertTopology','ActiveName','CallGuest','Get-FileHash','Get-VMNetworkAdapter','Disconnect-VMNetworkAdapter','Get-GuidedVpn','Sync-GuidedBlock'){
   $code=$code.Replace($name,'Fake-'+$name)
  }
  $defs+=$code
 }
}
if($defs.Count -ne $wanted.Count){throw 'Missing guard functions'}
$stub=[scriptblock]::Create(($defs -join [Environment]::NewLine))
foreach($command in $stub.Ast.FindAll({param($x)$x -is [Management.Automation.Language.CommandAst]},$true)){
 $n=$command.GetCommandName()
 if(!$n -or ($n -notlike 'Fake-*' -and $n -notin $wanted -and $n -ne 'Out-Null')){throw "Unexpected command $n"}
}
. $stub
function Fake-ScopedVM($role){@{Id=$role;State='Running'}}
function Fake-ActiveName {'sample'}
function Fake-Get-FileHash {@{Hash='digest'}}
function Fake-AssertTopology {if($kind -eq 'topology' -or ($kind -eq 'then-topology' -and $ctx.probes)){throw 'invalid topology'}}
function Fake-Sync-GuidedBlock {$ctx.blocks++;if($kind -eq 'vpn-unblocked'){throw 'wizard-relay-firewall'}}
function Fake-Get-GuidedVpn {if($kind -eq 'vpn-gone' -or ($kind -eq 'then-vpn' -and $ctx.probes)){throw 'wizard-vpn-unavailable'};@{InterfaceGuid='00000000-0000-0000-0000-000000000011'}}
function Fake-Get-VMNetworkAdapter($VM,$Name){
 if($VM.Id -ne 'GW' -or $Name -ne 'WAN'){throw 'unexpected adapter'}
 if($ctx.requests){$ctx.rechecked=$true}
 return $wan
}
function Fake-Disconnect-VMNetworkAdapter($VMNetworkAdapter){
 if(![object]::ReferenceEquals($VMNetworkAdapter,$wan)){throw 'other adapter'}
 $ctx.requests++
 if($kind -eq 'disconnect-error'){throw 'adapter error'}
 if($kind -ne 'disconnect-stuck'){$wan.SwitchName=''}
}
function Fake-CallGuest($role,$op,$values){
 if($role -eq 'WS' -and $op -eq 'public'){return $ws}
 if($role -ne 'GW'){throw 'unexpected target'}
 if($op -eq 'fault-status'){
  if($kind -eq 'pipe'){throw 'Guest operation failed: GW/fault-status (COM1 open, no agent reply)'}
  if($kind -eq 'busy'){throw 'Guest operation failed: GW/fault-status (COM1 pipe busy)'}
  if($kind -eq 'then-lease' -and $ctx.probes){$snap.lease=$false}
  if($kind -eq 'then-silence' -and $ctx.probes){throw 'Guest operation failed: GW/fault-status (COM1 open, no agent reply)'}
  return $snap
 }
 if($op -eq 'probe' -and $values[0] -ceq $expected){
  $ctx.probes++
  if($kind -eq 'probe-failure'){throw 'DNS failure'}
  if($said){throw $said}
  return $probe
 }
 throw 'unexpected operation'
}
$Root='fixture'
$Outside='uplink'
$expected='192.0.2.12'
$checks=0
$failed=0
function Run-Case($kind,$checkType='reject',$field='',$bad=$null,$said='',[bool]$late=$false){
 $ctx=@{requests=0;probes=0;rechecked=$false;blocks=0}
 $wan=@{SwitchName=$Outside}
 $snap=[pscustomobject]@{ok=$true;guard='active';proxy='active';tun=$true;lease=$true;carrier=$true}
 $probe=[pscustomobject]@{ok=$true;ipv4=$expected;dns=$true;ready=$true;firewall=$true;forwardingLease=$true;ipv6Blocked=$true}
 $ws=@{ok=$true;ipv4=$expected}
 $owner=@{HasExited=$false};$id='WS';$active='sample';$digest='digest'
 $route=@{expectedIPv4=$expected;mode='subscription';vpnGuid='00000000-0000-0000-0000-000000000011'}
 switch($kind){
  'owner-ended' {$owner.HasExited=$true}
  'other-ws' {$id='stale'}
  'other-profile' {$active='other'}
  'other-hash' {$digest='different'}
  'vpn' {$route.mode='vpn'}
  'vpn-gone' {$route.mode='vpn'}
  'vpn-unblocked' {$route.mode='vpn'}
  'then-vpn' {$route.mode='vpn'}
  'late-vpn' {$route.mode='vpn'}
  # Connected again: the same tunnel under a new number. Get-GuidedVpn has checked all the rest (test_first_setup.py).
  'vpn-changed' {$route.mode='vpn';$route.vpnGuid='00000000-0000-0000-0000-000000000012'}
  'bad-mode' {$route.mode='unknown'}
  'wrong-exit' {$probe.ipv4='192.0.2.13'}
  'ws-exit' {$ws.ipv4='192.0.2.13'}
  'ws-lease' {$snap.lease=$false}
  'ws-invalid' {$snap.tun=$null}
  'ws-unavailable' {$ws.ok=$false}
  'disconnect-error' {$snap.lease=$false}
  'disconnect-stuck' {$snap.lease=$false}
  'bad-switch' {$wan.SwitchName='wrong'}
  'missing-dns' {$probe.PSObject.Properties.Remove('dns')}
 }
 if($kind -like 'response-*'){$probe.$field=$bad}
 if($kind -like 'snapshot-*'){$snap.$field=$bad}
 $result='error';$reason=''
 try{
  if($kind -like 'ws-*'){Confirm-DesktopNetwork $expected;$result='healthy'}
  else{$result=Update-DesktopNetworkWatch $active $digest $id $owner $route $late}
 }catch{$reason=$_.Exception.Message}
 $ok=switch($checkType){
  'healthy' {$result -eq 'healthy' -and !$ctx.requests -and $wan.SwitchName -eq $Outside -and ($kind -like 'ws-*' -or $ctx.probes -eq 1)}
  'late' {$result -eq 'waiting' -and !$ctx.requests -and $wan.SwitchName -eq $Outside -and $ctx.probes -eq 1 -and $ctx.blocks -eq $(if($route.mode -eq 'vpn'){2}else{0})}
  'stale' {$result -eq 'ended' -and !$ctx.requests -and !$ctx.probes}
  'reject' {$result -eq 'error' -and $ctx.requests -eq 1 -and $ctx.rechecked -and !$wan.SwitchName}
  'failed-cut' {$result -eq 'error' -and $ctx.requests -ge 1 -and $wan.SwitchName -and $reason -match 'adapter error|isolation mismatch|isolation unconfirmed'}
 }
 [pscustomobject]@{ok=$ok;label="$kind $field";result=$result;calls=$ctx.requests}
}
$results=@(
 foreach($n in 'healthy','vpn','vpn-changed','ws-ok'){Run-Case $n healthy}
 foreach($n in 'owner-ended','other-ws','other-profile','other-hash'){Run-Case $n stale}
 foreach($n in 'pipe','busy','topology','probe-failure','wrong-exit','missing-dns','vpn-gone','bad-mode','bad-switch','ws-exit','ws-lease','ws-invalid','ws-unavailable'){Run-Case $n}
 foreach($n in 'disconnect-error','disconnect-stuck'){Run-Case $n failed-cut}
 foreach($field in 'ok','dns','ready','firewall','forwardingLease','ipv6Blocked'){
  Run-Case response-false reject $field $false
  Run-Case response-stringFalse reject $field 'false'
  Run-Case response-stringTrue reject $field 'true'
  Run-Case response-one reject $field 1
  Run-Case response-null reject $field $null
  Run-Case response-list reject $field (,$true)
 }
 Run-Case response-ipList reject ipv4 (,$expected)
 foreach($field in 'ok','lease','tun','carrier'){
  Run-Case snapshot-false reject $field $false
  Run-Case snapshot-string reject $field 'false'
  Run-Case snapshot-null reject $field $null
 }
 # A late answer: once it is let pass, if everything else is right before and after. The second one in a row cuts.
 $slow='DNS Unbound timeout','HTTPS exit observation failed at api.ipify.org (curl 28)','HTTPS exit observation failed at checkip.amazonaws.com (curl 28)'
 foreach($text in $slow){
  $text="Guest operation failed: GW/probe (guest refused: $text)"
  foreach($n in 'late-line','late-vpn'){Run-Case $n late '' $null $text $false;Run-Case $n reject '' $null $text $true}
  foreach($n in 'then-topology','then-lease','then-silence','then-vpn'){Run-Case $n reject '' $null $text $false}
 }
 # Everything else that a probe can say cuts the first time.
 foreach($text in 'DNS Unbound SERVFAIL','DNS Unbound REFUSED','DNS Unbound connection refused','DNS Unbound unexpected A answer','DNS Unbound query failed exit=1','DNS system resolver EAI_AGAIN',
  'DNS system resolver unexpected A answer','HTTPS exit observation failed at api.ipify.org (curl 6)','HTTPS exit observation failed at api.ipify.org (curl 7)','HTTPS exit observation failed at api.ipify.org (curl 35)',
  'HTTPS exit observation failed at checkip.amazonaws.com (curl 60)','HTTPS exit observation failed at example.org (curl 28)','observed IPv4 differs from selected profile','IPv6 unexpectedly reachable',
  'IPv6 route or stack enabled','firewall not loaded','default route outside tunnel','gateway WAN changed during verification','gateway WAN has no carrier','forwarding lease closed; rearm required','TimeoutExpired'){
  Run-Case 'other-answer' reject '' $null "Guest operation failed: GW/probe (guest refused: $text)"
 }
 foreach($text in 'Guest operation failed: GW/probe (COM1 open, no agent reply)','Guest operation failed: GW/probe (COM1 pipe absent)','DNS Unbound timeout','Guest operation failed: WS/probe (guest refused: DNS Unbound timeout)',
  'Guest operation failed: GW/probe (guest refused: DNS Unbound timeout); firewall not loaded','Gate: egress, IPv6, firewall or DNS mismatch','Gate: exit differs from selected profile'){
  Run-Case 'other-answer' reject '' $null $text
 }
 Run-Case 'vpn-unblocked'
 foreach($field in 'proxy','guard'){
  Run-Case snapshot-inactive reject $field 'inactive'
  Run-Case snapshot-missing reject $field $null
  Run-Case snapshot-array reject $field (,'active')
 }
)
foreach($case in $results){
 $checks++
 if(!$case.ok){$failed++; "FAIL $($case.label) $($case.result) disconnects=$($case.calls)"}
}
if($source -match "state='waiting'" -or $source -notmatch 'manual-check-required'){$failed++;'FAIL watch exception response'}
$checks++
"PowerShell $($PSVersionTable.PSVersion) checks=$checks failed=$failed"
if($failed){throw 'Offline guard expectations not met'}
