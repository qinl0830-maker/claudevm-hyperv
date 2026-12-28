# Offline only. Load just the update controller and substitute Hyper-V and serial endpoints.
$ErrorActionPreference='Stop'
$path=Join-Path $PSScriptRoot 'src\Claude-HyperV\app\Operations.ps1'
$errors=$null
$parsed=[System.Management.Automation.Language.Parser]::ParseFile($path,[ref]$null,[ref]$errors)
if($errors){throw $errors[0]}
$fn=$parsed.EndBlock.Statements | Where-Object {$_ -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $_.Name -eq 'Invoke-ClientMaintenance'}
if(!$fn){throw 'Missing check/install entry'}
$body=$fn.Extent.Text
foreach($name in 'CallGuest','ScopedVM','AssertTopology','Test-DesktopLease','Confirm-DesktopNetwork','ProbeGate','ProfileInfo','ActiveName','ValidName'){
  $body=$body.Replace($name,('Fixture-'+$name))
}
. ([scriptblock]::Create($body))
$token='f'*32
$events=[Collections.Generic.List[string]]::new()
function Fixture-ScopedVM($name){return @{State='Running'}}
function Fixture-AssertTopology {$events.Add('topology')}
function Fixture-Test-DesktopLease {$events.Add('lease');return $lease}
function Fixture-Confirm-DesktopNetwork($expected){$events.Add('worker-verified');if(!$dns){throw 'dns'}}
function Fixture-ProbeGate($expected){$events.Add('gateway-verified');if(!$good){throw 'gateway'}}
function Fixture-ProfileInfo($name){return @{expectedIPv4='192.0.2.1'}}
function Fixture-ActiveName {return 'offline'}
function Fixture-ValidName($name){return $true}
function Fixture-CallGuest($role,$op){
 if($role -cne 'WS'){throw 'unexpected target'}
 $events.Add($op)
 if($op -eq 'inspect'){return @{ok=$true;ready=$true;packages="claude-desktop=$installed"}}
 return @{ok=$true;ticket=$token;state=$state;phase='complete';installed='19.1.0';target='19.1.0'}
}
function Check-ClientStop($request){
 $events.Clear()
 try{Invoke-ClientMaintenance $request|Out-Null;$blocked=$false}catch{$blocked=$true}
 if(!$blocked -or @($events|Where-Object {$_ -like 'desktop-install-*' -or $_ -eq 'desktop-check'}).Count){throw "Bad stop $events"}
}
$lease=$good=$dns=$true
$installed='19.1.0'
$state='checking'
$request=[pscustomobject]@{op='desktop-check'}
$a=Invoke-ClientMaintenance $request
if(($events -join ' ') -notmatch 'gateway-verified.*worker-verified.*desktop-check'){throw "bad gate $events"}
$request=[pscustomobject]@{op='desktop-install';ticket=$token}
$lease=$false;Check-ClientStop $request
$lease=$true;$dns=$false;Check-ClientStop $request
$dns=$true;$good=$false;Check-ClientStop $request
$good=$true
Check-ClientStop ([pscustomobject]@{op='desktop-install';ticket='bad'})
Check-ClientStop ([pscustomobject]@{op='desktop-install';ticket=$token;command='do-not-run'})
$state='installing'
$r=Invoke-ClientMaintenance $request
if($events[-1] -cne ('desktop-install-'+$token)){throw 'no approval binding'}
$state='updated';$request=[pscustomobject]@{op='desktop-state'}
$r=Invoke-ClientMaintenance $request
if($r.state -ne 'updated' -or $r.installed -ne '19.1.0'){throw 'missing readback'}
$installed='18.1.0';Check-ClientStop $request
'PASS signed update controller. Topology, lease, exit, DNS, request and package readback'
