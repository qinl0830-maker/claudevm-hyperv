$ErrorActionPreference='Stop'
. "$PSScriptRoot\Focus.ps1"
function AssertTopology {if($case -eq 'topology'){throw 'unsafe'}}
function ScopedVM($role){@{State=if($case -eq 'offline'){'Off'}else{'Running'}}}
function ActiveName {'default'}
function ProfileInfo($name){@{expectedIPv4='192.0.2.4'}}
function CallGuest($role,$op,$params){
 if($role -eq 'GW'){return @{ok=$true;ready=$true;dns=($case -ne 'dns');firewall=($case -ne 'firewall');ipv6Blocked=($case -ne 'ipv6');forwardingLease=($case -ne 'forwarding');ipv4=if($case -eq 'gateway'){'192.0.2.5'}else{'192.0.2.4'}}}
 return @{ok=$true;ipv4=if($case -eq 'workstation'){'192.0.2.5'}else{'192.0.2.4'}}
}
function Test-DesktopLease {$case -ne 'lease'}
$body=[IO.File]::ReadAllText('@ROOT@\Claude-HyperV\host\Common.ps1')
$ast=[Management.Automation.Language.Parser]::ParseInput($body,[ref]$null,[ref]$null)
$fn=$ast.Find({param($n)$n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'ProbeGate'},$true)
. ([scriptblock]::Create($fn.Extent.Text))
foreach($case in 'pass','topology','offline','dns','ipv6','firewall','gateway','workstation','lease','forwarding'){
 $accepted=$true
 try{Confirm-ViewNetwork}catch{$accepted=$false}
 if($accepted -ne ($case -eq 'pass')){throw "unexpected result $case"}
}
'PASS: 1 healthy fixture and 9 denied fixtures'
