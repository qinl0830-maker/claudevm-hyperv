[CmdletBinding()]
param(
 [Parameter(Mandatory)][ValidateSet('Push','Pull')][string]$Action,
 [string]$ProjectPath,[string]$Task,[string]$Notes,[string]$HandoffFile,
 [switch]$NoSend,[switch]$NoReceive,[switch]$Json
)
$ErrorActionPreference='Stop'
$summary=$null;$exitCode=0
try{
 . "$PSScriptRoot\host\Common.ps1"
 $env:PSModuleAnalysisCachePath="$Root\tmp\desktop-module-cache"
 $OutputEncoding=[Text.UTF8Encoding]::new($false)
 $push=$Action -eq 'Push'
 if(($push -and (!$ProjectPath -or $NoReceive)) -or (!$push -and ($NoSend -or $Task -or $Notes -or $HandoffFile))){throw 'arguments'}
 foreach($key in 'ProjectPath','HandoffFile'){
  $value=Get-Variable $key -ValueOnly
  if($value -and ![IO.Path]::IsPathRooted($value)){Set-Variable $key ([IO.Path]::Combine($PWD.Path,$value))}
 }
 function Package($mode) {
  $info=@{action=$mode;projectPath=$ProjectPath;task=$Task;notes=$Notes;handoffFile=$HandoffFile}
  $raw=$info|ConvertTo-Json -Compress| & $Python -I -B -X utf8 "$Root\host\handoff.py" 2>$null
  if($LASTEXITCODE -ne 0 -or !$raw){throw 'package'}
  $raw|ConvertFrom-Json
 }
 if($push){$summary=Package Push}elseif($ProjectPath -and !$NoReceive){$null=Package Validate}
 if(($push -and !$NoSend) -or (!$push -and !$NoReceive)){
  . "$Root\host\Exchange.ps1"
  . "$Root\app\Operations.ps1"
  function SendStage($code){}
  [void][Reflection.Assembly]::LoadFrom("$Root\app\Files.dll")
  Admin
  if($push){
   $batch=[guid]::NewGuid().ToString('N')
   $folder=[ClaudeVM.Files]::Box("$Root\app\runtime","send-$batch")
   $staged=Join-Path $folder ([IO.Path]::GetFileName($summary.archivePath))
   try{
    [ClaudeVM.Files]::Local($summary.archivePath)
    [IO.File]::Copy($summary.archivePath,$staged,$false)
    if((Get-FileHash -LiteralPath $staged).Hash -ine $summary.sha256){throw 'hash-failed'}
    $result=InvokeDesk @{op='send';batch=$batch}
    if($result.count -ne 1){throw 'transfer'}
    $summary.sent=$true
   }finally{[IO.File]::Delete($staged);[IO.Directory]::Delete($folder)}
  }else{$null=InvokeDesk @{op='receive';review=$true}}
 }
 if(!$push){$summary=Package Pull}
}catch{
 $exitCode=1
 if(!$summary){$summary=[pscustomobject]@{}}
 $message=switch -Regex ($_.Exception.Message){
  'elevated Windows PowerShell' {'Run from an elevated PowerShell, or use the ClaudeVM file exchange card.';break}
  'ws-off' {'Open the workstation through the IP gate before transferring.';break}
  'lock-busy' {'Another operation owns the exchange lock. Retry after it finishes.';break}
  default {'Handoff refused. Check local paths, input policy, Git metadata or exchange ownership.'}
 }
 $summary|Add-Member NoteProperty error $message
}
if($Json){$summary|ConvertTo-Json -Depth 8 -Compress}else{$summary|Format-List}
exit $exitCode
