# Offline only. Load named functions, never the startup or management scripts.
param([string]$SourceRoot = (Join-Path $PSScriptRoot 'src\Claude-HyperV\host'))
$ErrorActionPreference='Stop'
$wanted=@('ProbeGate','Update-DesktopNetworkWatch','Test-DesktopLease','Confirm-DesktopNetwork','Disconnect-DesktopUplink')
$defs=@()
foreach($file in 'Common.ps1','DesktopNetworkWatch.ps1','WorkstationBootstrap.ps1','Watch-DesktopNetwork.ps1'){
 $source=[IO.File]::ReadAllText((Join-Path $SourceRoot $file))
 $err=$null
 $ast=[Management.Automation.Language.Parser]::ParseInput($source,[ref]$null,[ref]$err)
 if($err){throw "Parse error in $file $err"}
 foreach($fn in $ast.EndBlock.Statements){
  if($fn -isnot [Management.Automation.Language.FunctionDefinitionAst] -or $fn.Name -notin $wanted){continue}
  $code=$fn.Extent.Text.Replace('. "$PSScriptRoot\GuidedRelay.ps1"','$null=$null')
  foreach($name in 'ScopedVM','AssertTopology','ActiveName','CallGuest','Get-FileHash','Get-VMNetworkAdapter','Disconnect-VMNetworkAdapter','Get-GuidedVpn'){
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
function Fake-AssertTopology {if($kind -eq 'topology'){throw 'invalid topology'}}
function Fake-Get-GuidedVpn {@{InterfaceGuid='00000000-0000-0000-0000-000000000011'}}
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
  return $snap
 }
 if($op -eq 'probe' -and $values[0] -ceq $expected){
  $ctx.probes++
  if($kind -eq 'probe-failure'){throw 'DNS failure'}
  return $probe
 }
 throw 'unexpected operation'
}
$Root='fixture'
$Outside='uplink'
$expected='192.0.2.12'
$checks=0
$failed=0
function Run-Case($kind,$checkType='reject',$field='',$bad=$null){
 $ctx=@{requests=0;probes=0;rechecked=$false}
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
  else{$result=Update-DesktopNetworkWatch $active $digest $id $owner $route}
 }catch{$reason=$_.Exception.Message}
 $ok=switch($checkType){
  'healthy' {$result -eq 'healthy' -and !$ctx.requests -and $wan.SwitchName -eq $Outside -and ($kind -like 'ws-*' -or $ctx.probes -eq 1)}
  'stale' {$result -eq 'ended' -and !$ctx.requests -and !$ctx.probes}
  'reject' {$result -eq 'error' -and $ctx.requests -eq 1 -and $ctx.rechecked -and !$wan.SwitchName}
  'failed-cut' {$result -eq 'error' -and $ctx.requests -ge 1 -and $wan.SwitchName -and $reason -match 'adapter error|isolation mismatch|isolation unconfirmed'}
 }
 [pscustomobject]@{ok=$ok;label="$kind $field";result=$result;calls=$ctx.requests}
}
$results=@(
 foreach($n in 'healthy','vpn','ws-ok'){Run-Case $n healthy}
 foreach($n in 'owner-ended','other-ws','other-profile','other-hash'){Run-Case $n stale}
 foreach($n in 'pipe','busy','topology','probe-failure','wrong-exit','missing-dns','vpn-changed','bad-mode','bad-switch','ws-exit','ws-lease','ws-invalid','ws-unavailable'){Run-Case $n}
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
