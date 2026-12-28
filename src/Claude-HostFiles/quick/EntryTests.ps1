$ErrorActionPreference='Stop'
$Project="@ROOT@\Claude-HyperV"
$temp=Join-Path "$Project\tmp" ('desk-entry-'+[guid]::NewGuid().ToString('N'))
$journal=[Collections.Generic.List[string]]::new();$fixtureActive='default';$fixtureWS='Off';$fixtureDeny=$false;$fixtureId=[guid]::NewGuid()
$listener=@{vsock3389=$true;tcp3389=$false;xrdp=$true;sesman=$true}
try {
 [void][IO.Directory]::CreateDirectory("$temp\host")
 Copy-Item -LiteralPath "$Project\Start-ClaudeVM.ps1" -Destination "$temp\Start-ClaudeVM.ps1"
 $mock=@'
function Admin { $journal.Add('admin') }
function LockProject {$journal.Add('lock');return [IO.MemoryStream]::new()}
function ActiveName {$fixtureActive}
function ProfileInfo($name){@{expectedIPv4='1.1.1.1'}}
function ScopedVM($role){[pscustomobject]@{State=$fixtureWS}}
function WaitGuest($role,$seconds){}
function Confirm-DesktopNetwork($expected){if($expected -ne '1.1.1.1'){throw 'Missing admitted IP'};if($lostDuringMount -and $journal.Contains('transfer')){throw 'workstation exit changed'};$journal.Add('ws-exit')}
function CallGuest($role,$op){$listener}
function LaunchChecked($name){$journal.Add('cold');Write-Stage 'checking IPv4 token=DUMMY-NOT-A-SECRET';if($fixtureDeny){throw 'observed IPv4 differs from selected profile'};@{ipv4='1.1.1.1'}}
function Write-Stage($message){throw 'raw logging sink used'}
function UI {$journal.Add('vmconnect')}
'@
 [IO.File]::WriteAllText("$temp\host\Common.ps1",$mock)
 [IO.File]::WriteAllText("$temp\host\Exchange.ps1",'function Connect-DesktopTransfer {$journal.Add("transfer");if($diskBusy){throw "volume-busy"};"/mnt/CVMFILES"}')
 $diskBusy=$false;$lostDuringMount=$false
 [IO.File]::WriteAllText("$temp\host\WorkstationBootstrap.ps1",'function Start-WorkstationDeployment($profile){$journal.Add("warm");if($fixtureDeny){throw "DNS Unbound SERVFAIL"}}')
 . "$Project\app\Operations.ps1";$Root=$temp
 [IO.File]::AppendAllText("$temp\host\WorkstationBootstrap.ps1",[Environment]::NewLine+'function Install-DesktopThemeMedia {$journal.Add("theme")}')
 [IO.File]::WriteAllText("$temp\host\DesktopConnect.ps1",'function Get-DesktopOwner {$journal.Add("ticket");[pscustomobject]@{Id=$fixtureId;State="Running";EnhancedSessionTransportType="HvSocket"}};function Open-ConfiguredDesktop($mode){if($mode -cne "1600x900"){throw "Invalid test resolution"};UI}')
 foreach($fixtureWS in 'Off','Running','Saved','Paused'){foreach($fixtureDeny in $true,$false){$journal.Clear();$denied=$false;$saved=[Console]::Out;$capture=[IO.StringWriter]::new();[Console]::SetOut($capture);try{$reply=InvokeDesk @{op='open';name='default'};if($reply.machine -ne [string]$fixtureId){throw 'wrong desktop ticket'}}catch{$denied=$true}finally{[Console]::SetOut($saved)}
  $branch=if($fixtureWS -eq 'Off'){'cold'}else{'warm'};if(($fixtureWS -ne 'Off' -and $journal.Contains('theme')) -or !$journal.Contains($branch) -or $denied -ne $fixtureDeny -or $journal.Contains('vmconnect') -or $journal.Contains('ticket') -eq $denied -or $capture.ToString() -match 'DUMMY'){throw 'Invalid gate dispatch or raw stage leak'}
  if($denied){if($journal.Contains('transfer')){throw 'Disk touched before admission'}}
  elseif($reply.mount -cne '/mnt/CVMFILES' -or $journal.IndexOf('transfer') -le $journal.IndexOf('ws-exit') -or $journal.LastIndexOf('ws-exit') -le $journal.IndexOf('transfer')){throw 'Missing auto-connect between network checks'}
 }}
 $journal.Clear();$denied=$false;try{InvokeDesk @{op='open';name='different'}|Out-Null}catch{$denied=$true};if(!$denied -or $journal -contains 'vmconnect' -or $journal -contains 'cold' -or $journal -contains 'warm'){throw 'Changed profile accepted'}
 $fixtureDeny=$false;$fixtureWS='Running'
 $journal.Clear();$lostDuringMount=$true;$denied=$false;try{$null=InvokeDesk @{op='open';name='default'}}catch{$denied=$_.Exception.Message -eq 'workstation exit changed'};if(!$denied){throw 'A network fault during disk handoff opened the desktop'};$lostDuringMount=$false
 $diskBusy=$true;$reply=InvokeDesk @{op='open';name='default'};if($reply.machine -ne [string]$fixtureId -or $reply.mount){throw 'Transfer failure blocked desktop or claimed readiness'};$diskBusy=$false
 $journal.Clear();& "$temp\Start-ClaudeVM.ps1" -NoWindow -StageSink {}|Out-Null;if($journal.Contains('transfer')){throw 'Headless check touched the disk'}
 $journal.Clear();& "$temp\Start-ClaudeVM.ps1" -StageSink {}|Out-Null;if($journal.IndexOf('transfer') -lt 0 -or $journal.IndexOf('vmconnect') -le $journal.IndexOf('transfer')){throw 'Direct desktop launcher did not auto-connect'}
 foreach($unsafe in @(@{vsock3389=$true;tcp3389=$true;xrdp=$true;sesman=$true},@{vsock3389='true';tcp3389=$false;xrdp=$true;sesman=$true},@{vsock3389=$true;xrdp=$true;sesman=$true})){
  $journal.Clear();$listener=$unsafe;$denied=$false;try{$null=InvokeDesk @{op='open';name='default'}}catch{$denied=$_.Exception.Message -eq 'Desktop HvSocket unavailable'};if(!$denied -or $journal.Contains('transfer')){throw 'Unsafe listener admitted or transfer attempted'}
 }
 'PASS: actual Start-ClaudeVM entry, cold/warm admission and denial, profile race, fixed stage projection'
 $asm=[Reflection.Assembly]::LoadFrom("$PSScriptRoot\ClaudeVM.exe");$kind=$asm.GetType('ClaudeVM.Bridge');$flags=[Reflection.BindingFlags]'Static,NonPublic';$peer=$kind.GetMethod('ValidatePeer',$flags)
 $name='ClaudeVM-test-'+[guid]::NewGuid().ToString('N');$server=[IO.Pipes.NamedPipeServerStream]::new($name,[IO.Pipes.PipeDirection]::InOut,1,[IO.Pipes.PipeTransmissionMode]::Byte,[IO.Pipes.PipeOptions]::Asynchronous);$client=[IO.Pipes.NamedPipeClientStream]::new('.',$name,[IO.Pipes.PipeDirection]::InOut)
 try{$wait=$server.BeginWaitForConnection($null,$null);$client.Connect(2000);$server.EndWaitForConnection($wait);$null=$peer.Invoke($null,@($client.SafePipeHandle,[int]$PID,$false));$null=$peer.Invoke($null,@($server.SafePipeHandle,[int]$PID,$true));$denied=$false;try{$null=$peer.Invoke($null,@($server.SafePipeHandle,0,$true))}catch{$denied=$true};if(!$denied){throw 'Wrong PID admitted'}}finally{$client.Dispose();$server.Dispose()}
 $capture=[IO.StringWriter]::new();$worker=$kind.GetMethod('Worker',$flags);$worker.Invoke($null,@('{"op":"status"}',$capture));$result=$capture.ToString()|ConvertFrom-Json
 if(!([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){if($result.ok -or $result.code -ne 'Access'){throw 'Non-admin bridge did not fail closed'}}elseif(!$result.ok){throw 'Admin status failed'}
 $shortcut=(New-Object -ComObject WScript.Shell).CreateShortcut("$Project\..\ClaudeVM.lnk");if($shortcut.TargetPath -inotlike "*\view\ClaudeView.exe"){throw 'Wrong shortcut'}
 'PASS: real local pipe/process identity, packaged hidden worker, admin access barrier, shortcut target'
}finally{
 $resolved=(Resolve-Path -LiteralPath $temp).Path;if((Split-Path -Parent $resolved) -eq "$Project\tmp" -and (Split-Path -Leaf $resolved) -cmatch '^desk-entry-[a-f0-9]{32}$'){Remove-Item -LiteralPath $resolved -Recurse -Force}
}
