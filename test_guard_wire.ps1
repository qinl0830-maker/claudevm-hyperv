# Verify real JSON parsing and the packaged check with a simulated serial response.
param([string]$SourceRoot=(Join-Path $PSScriptRoot 'src\Claude-HyperV\host'))
$ErrorActionPreference='Stop'
$ast=[Management.Automation.Language.Parser]::ParseFile((Join-Path $SourceRoot 'Common.ps1'),[ref]$null,[ref]$null)
$fn=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'ProbeGate'},$true)
$stub=[scriptblock]::Create($fn.Extent.Text.Replace('CallGuest','Fake-CallGuest'))
foreach($cmd in $stub.Ast.FindAll({param($n) $n -is [Management.Automation.Language.CommandAst]},$true)){
 if($cmd.GetCommandName() -ne 'Fake-CallGuest'){throw 'unexpected operation'}
}
. $stub
function Fake-CallGuest {$wire|ConvertFrom-Json}
$cases='true','false','"false"','"true"','null','0','1','[true]','{"value":true}','""','{}','missing'
foreach($value in $cases){
 $wire='{"ok":true,"ipv4":"192.0.2.12","ipv6Blocked":true,"ready":true,"firewall":true,"forwardingLease":true'
 if($value -ne 'missing'){$wire+=',"dns":'+$value}
 $wire+='}'
 $accepted=$false
 try{$res=ProbeGate '192.0.2.12';$accepted=$true}catch{if($_.Exception.Message -notlike 'Gate:*'){throw}}
 if($accepted -ne ($value -ceq 'true')){throw "Unexpected DNS decision $value"}
}
"PowerShell $($PSVersionTable.PSVersion) JSON DNS cases=$($cases.Count) accepted=1 rejected=11 failed=0"
