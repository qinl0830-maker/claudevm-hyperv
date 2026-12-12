$ErrorActionPreference='Stop'
$Root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
if ($Root.TrimEnd('\') -ine '@ROOT@\Claude-HyperV') {throw 'Unexpected project root'}
$GW='CVM-Claude-Gateway';$WS='CVM-Claude-Workstation'
$Inside='CVM-Claude-Private';$Outside='CVM-Claude-Uplink';$Nat='CVM-Claude-NAT'
$env:TEMP="$Root\tmp";$env:TMP=$env:TEMP;$env:PYTHONDONTWRITEBYTECODE='1';$env:PYTHONPATH="$Root\tools\py"
$Python=(Get-Content -LiteralPath "$Root\state\python.txt" -Raw).Trim()
function Admin {
 $principal=[Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
 if(-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {throw 'Run this entry point from elevated Windows PowerShell'}
}
function ScopedVM($Role){
 $name=if($Role -eq 'GW'){$GW}elseif($Role -eq 'WS'){$WS}else{throw 'Unknown VM role'}
 $idFile="$Root\state\$Role.id"
 if(!(Test-Path -LiteralPath $idFile)){throw "No owned VM registration for $Role"}
 $id=[guid]((Get-Content -LiteralPath $idFile -Raw).Trim());$vm=Get-VM -Id $id
 $dir=[IO.Path]::GetFullPath($vm.Path).TrimEnd('\')
 $ownerDir="$Root\vm\$Role"
 if($vm.Name -cne $name -or $vm.Notes -cne "Claude-HyperV:$Role" -or ($dir -ine $ownerDir -and !$dir.StartsWith("$ownerDir\",[StringComparison]::OrdinalIgnoreCase))){throw 'VM identity or storage mismatch'}
 $vm
}
function ActiveName { (Get-Content -LiteralPath "$Root\state\active.txt" -Raw).Trim() }
function ProfileInfo($Name){
 $v=& $Python -B "$Root\host\profile.py" validate $Name
 if($LASTEXITCODE -ne 0){throw 'Invalid selected profile'}
 $v|ConvertFrom-Json
}
function CallGuest($Role,$Op,[string[]]$ArgList=@()){
 $v=& $Python -B "$Root\host\pipe.py" $Role $Op @ArgList
 if($LASTEXITCODE -ne 0){$reason=($v|ConvertFrom-Json).reason;throw "Guest operation failed: $Role/$Op ($reason)"}
 $v|ConvertFrom-Json
}
function Write-Stage([string]$Message){
 $line="[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $Message"
 Write-Host $line
 [IO.File]::AppendAllText("$Root\logs\deployment-progress.log",$line+[Environment]::NewLine)
}
function Show-GatewayDiagnostics {
 $g=ScopedVM GW
 $firmware=Get-VMFirmware -VM $g
 $com=Get-VMComPort -VM $g -Number 1
 $disk=@(Get-VMHardDiskDrive -VM $g)
 $dvd=@(Get-VMDvdDrive -VM $g)
 Write-Stage "GW state=$($g.State) gen=$($g.Generation) SecureBoot=$($firmware.SecureBoot) template=$($firmware.SecureBootTemplate) bootOrder=$($firmware.BootOrder.BootType -join ',') COM1=$($com.Path) disk=$($disk.Path -join ',') seed=$($dvd.Path -join ',')"
 if($disk.Count -eq 1){
  $diag=& $Python -B "$Root\host\bootstrap_diagnose.py" $disk[0].Path --record gw-bootstrap-latest.json
  if($LASTEXITCODE -eq 0){Write-Stage "GW disk evidence: $diag"}else{Write-Stage 'GW disk evidence unavailable; inspect the new GW console.'}
 }
}
function WaitGuest($Role,[int]$Seconds){
 $expected=if($Role -eq 'GW'){'gateway'}else{'workstation'}
 $timer=[Diagnostics.Stopwatch]::StartNew();$next=0;$lastStage=''
 Write-Stage "$Role waiting for $expected via COM1 (limit $Seconds seconds)."
 do {
  try {
   $r=CallGuest $Role ping
   if($r.ok -and $r.role -ceq $expected -and (($Role -eq 'GW' -and $r.workerRevision -eq 7) -or ($Role -eq 'WS' -and $r.wsRevision -eq 1))){
    if($Role -eq 'GW' -and (Test-Path -LiteralPath "$Root\state\GW.bootstrap-timeout")){Remove-Item -LiteralPath "$Root\state\GW.bootstrap-timeout"}
    if($Role -eq 'WS'){foreach($phase in @($r.bootStages)){if($phase -in @('ws-cloud-init','ws-media','ws-agent')){Write-Stage "WS CVMBOOT stage=$phase"}}}
    Write-Stage "$Role serial agent ready.";return
   }
   if($r.ok -and $Role -eq 'GW' -and $r.role -ceq $expected){$reason='previous GW agent answered; waiting for v7 gateway'}
   else{$reason='wrong agent identity'}
  } catch {$reason=$_.Exception.Message}
  $failed=$false;$previous=$lastStage
  if($reason -match 'stage=([a-zA-Z0-9-]+)'){ $lastStage=$Matches[1];$failed=$lastStage.StartsWith('FAILED-') }
  if($timer.Elapsed.TotalSeconds -ge $next -or $lastStage -ne $previous -or $failed){
   Write-Stage "$Role elapsed=$([int]$timer.Elapsed.TotalSeconds)s lastStage=$lastStage status=$reason"
   $next=$timer.Elapsed.TotalSeconds+15
  }
  if($failed -or $reason -like '*access denied*' -or $reason -eq 'wrong agent identity'){break}
  if($timer.Elapsed.TotalSeconds -lt $Seconds){Start-Sleep 2}
 }while($timer.Elapsed.TotalSeconds -lt $Seconds)
 if($Role -eq 'GW'){
  try {
   [IO.File]::WriteAllText("$Root\state\GW.bootstrap-timeout",[string](ScopedVM GW).Id)
   Show-GatewayDiagnostics
  } catch {Write-Stage "GW diagnostic collection incomplete: $($_.Exception.GetType().Name)"}
 }
 if($Role -eq 'WS'){
  $w=ScopedVM WS;$fw=Get-VMFirmware -VM $w;$serial=Get-VMComPort -VM $w -Number 1
  Write-Stage "WS state=$($w.State) boot=$($fw.BootOrder[0].BootType) secureBoot=$($fw.SecureBoot) COM1=$($serial.Path) disks=$((Get-VMHardDiskDrive -VM $w).Path -join ',') seed=$((Get-VMDvdDrive -VM $w).Path -join ',')"
 }
 throw "$Role bootstrap failed after $([int]$timer.Elapsed.TotalSeconds)s. Last status: $reason. See $Root\logs\deployment-progress.log"
}
function AssertTopology([switch]$DetachedWorkstation) {
 $work=ScopedVM WS;$gate=ScopedVM GW
 $priv=Get-VMSwitch -Name $Inside;$uplink=Get-VMSwitch -Name $Outside
 if($priv.SwitchType -ne 'Private' -or $uplink.SwitchType -ne 'Internal'){throw 'Unexpected switch type'}
 $wa=@(Get-VMNetworkAdapter -VM $work);$ga=@(Get-VMNetworkAdapter -VM $gate)
 if($wa.Count -ne 1 -or $wa[0].Name -ne 'LAN' -or $wa[0].MacAddress -ne '02CA1D000003'){throw 'Workstation isolation mismatch'}
 if($DetachedWorkstation){if($wa[0].SwitchName){throw 'Workstation must be disconnected during gateway recovery'}}
 elseif($wa[0].SwitchName -ne $Inside){throw 'Workstation isolation mismatch'}
 if($ga.Count -ne 2 -or !($ga|Where-Object {$_.Name -eq 'LAN' -and $_.MacAddress -eq '02CA1D000002' -and $_.SwitchName -eq $Inside}) -or !($ga|Where-Object {$_.Name -eq 'WAN' -and $_.MacAddress -eq '02CA1D000001' -and (!$_.SwitchName -or $_.SwitchName -eq $Outside)})){throw 'Gateway isolation mismatch'}
 foreach($v in @($work,$gate)){if($v.AutomaticStartAction -ne 'Nothing' -or $v.CheckpointType -ne 'Disabled'){throw 'Unsafe automatic start or checkpoint setting'}}
}
function Set-ProjectVMPower($Role,[ValidateSet('Saved','Paused','Running')]$From){
 $vm=ScopedVM $Role
 if($vm.State -ne $From){throw 'vm-state changed'}
 $target=if($From -eq 'Running'){'Off'}else{'Running'}
 $job=switch($From){
  'Saved' {Start-VM -VM $vm -AsJob -Confirm:$false -ErrorAction Stop}
  'Paused' {Resume-VM -VM $vm -AsJob -Confirm:$false -ErrorAction Stop}
  'Running' {Stop-VM -VM $vm -AsJob -Confirm:$false -ErrorAction Stop}
 }
 try{
  if(!(Wait-Job -Job $job -Timeout 120) -or $job.State -ne 'Completed'){throw 'vm-state transition incomplete'}
  Receive-Job -Job $job -ErrorAction Stop|Out-Null
  if((ScopedVM $Role).State -ne $target){throw 'vm-state transition incomplete'}
 }finally{if($job.State -in @('Completed','Failed','Stopped')){Remove-Job -Job $job -ErrorAction SilentlyContinue}}
}
function Assert-WorkstationRestoreDisk {
 $path="$Root\shared\CVMFILES.vhdx"
 $drives=@(Get-VMHardDiskDrive -VM (ScopedVM WS) -ErrorAction Stop|Where-Object Path -eq $path)
 if(!$drives.Count -and !(Test-Path -LiteralPath $path -ErrorAction Stop)){return}
 $disk=Get-VHD -Path $path -ErrorAction Stop
 if($disk.Path -ine $path -or $disk.ParentPath -or $disk.Size -ne 4GB -or $disk.VhdType -ne 'Dynamic' -or $disk.Attached -isnot [bool] -or !$disk.PSObject.Properties['DiskNumber'] -or $drives.Count -gt 1 -or ($drives.Count -and $drives[0].SupportPersistentReservations)){throw 'volume-identity'}
 if($null -ne $disk.DiskNumber -or (!$drives.Count -and $disk.Attached)){throw 'volume-busy'}
}
function ProbeGate($Expected){
 if($Expected -isnot [string] -or [string]::IsNullOrWhiteSpace($Expected)){throw 'Gate: missing expected IPv4'}
 $r=CallGuest GW probe @($Expected)
 # JSON flags must be literal true. Non-empty strings and arrays are truthy in PowerShell.
 foreach($key in 'ok','ready','firewall','forwardingLease','dns','ipv6Blocked'){
  if($r.$key -isnot [bool] -or !$r.$key){throw 'Gate: egress, IPv6, firewall or DNS mismatch'}
 }
 if($r.ipv4 -isnot [string] -or $r.ipv4 -cne $Expected){throw 'Gate: exit differs from selected profile'}
 $r
}
function OpenGate($Name,[switch]$DetachedWorkstation,[ValidateSet('Saved','Paused')]$DormantState) {
 $p=ProfileInfo $Name
 AssertTopology -DetachedWorkstation:$DetachedWorkstation
 $w=ScopedVM WS
 if($DetachedWorkstation){if($w.State -ne 'Running'){throw 'Detached workstation state changed during recovery'}}
 elseif($DormantState){if($w.State -ne $DormantState){throw 'vm-state changed before gate'}}
 elseif($w.State -ne 'Off'){throw 'Workstation must be fully shut down before a fresh launch'}
 $g=ScopedVM GW
 $wan=Get-VMNetworkAdapter -VM $g -Name WAN
 if($wan.SwitchName){Disconnect-VMNetworkAdapter -VMNetworkAdapter $wan}
 if($g.State -eq 'Off'){Write-Stage 'Starting the project GW with its WAN disconnected.';Start-VM -VM $g|Out-Null}
 elseif($DormantState -and $g.State -in @('Saved','Paused')){
  $isolatedWan=Get-VMNetworkAdapter -VM $g -Name WAN -ErrorAction Stop
  if(!$isolatedWan -or $isolatedWan.SwitchName){throw 'Gateway isolation mismatch'}
  Set-ProjectVMPower GW ([string]$g.State)
 }elseif($g.State -ne 'Running'){throw 'Gateway state unsupported'}
 $agentReady=$false
 try {
  WaitGuest GW 720
  $agentReady=$true
  Write-Stage 'Sealing guest networking and installing the single-entry uplink ACL.'
  CallGuest GW seal|Out-Null
  if($p.firstHopIPv4 -ne '172.29.251.1' -or $p.mode -notin @('vpn','subscription')){throw 'Invalid network profile'}
  . "$PSScriptRoot\GuidedRelay.ps1"
  Start-GuidedRelay $Name $p
  $wan=Get-VMNetworkAdapter -VM $g -Name WAN
  Get-VMNetworkAdapterExtendedAcl -VMNetworkAdapter $wan|Remove-VMNetworkAdapterExtendedAcl
  Add-VMNetworkAdapterExtendedAcl -VMNetworkAdapter $wan -Direction Outbound -Action Deny -RemoteIPAddress '0.0.0.0/0' -Weight 10
  Add-VMNetworkAdapterExtendedAcl -VMNetworkAdapter $wan -Direction Outbound -Action Deny -RemoteIPAddress '::/0' -Weight 11
  Add-VMNetworkAdapterExtendedAcl -VMNetworkAdapter $wan -Direction Outbound -Action Allow -RemoteIPAddress "$($p.firstHopIPv4)/32" -RemotePort $p.firstHopPort -Protocol UDP -Weight 100
  Connect-VMNetworkAdapter -VMNetworkAdapter $wan -SwitchName $Outside
  Write-Stage 'Starting the gateway tunnel, then checking IPv4, IPv6, firewall and DNS.'
  CallGuest GW arm @($Name)|Out-Null
  $until=(Get-Date).AddSeconds(65)
  $previousReason=''
  do{
   try{return (ProbeGate $p.expectedIPv4)}catch{
    $lastReason=$_.Exception.Message
    if($lastReason -ne $previousReason){Write-Stage $lastReason;$previousReason=$lastReason}
    if($lastReason -like '*differs from selected profile*' -or $lastReason -match '(mihomo|unbound) (failed|inactive|unavailable) result='){throw}
    Start-Sleep 2
   }
  }while((Get-Date) -lt $until)
  throw "Gate denied. $lastReason"
 }catch{
  $failure=$_
  try {
   if(!$StageSink -and $agentReady -and $failure.Exception.Message -match 'guest refused: (DNS (?:Unbound|system resolver) [a-zA-Z0-9 =_-]+)\)'){
    $dnsReason=$Matches[1]
    $detail=CallGuest GW dns-diagnostics
    $detail=$detail|Select-Object entryViaWAN,upstreamViaTUN,resolverLocal,upstreamVerifiedTLS,before,after
    $sessions=$null
    try {
     $filter="NatName='$Nat' AND InternalSourceAddress='172.29.251.2' AND ExternalDestinationAddress='$($p.firstHopIPv4)' AND ExternalDestinationPort=$($p.firstHopPort) AND Protocol=17"
     $sessions=@(Get-CimInstance -Namespace root/StandardCimv2 -ClassName MSFT_NetNatSession -Filter $filter -OperationTimeoutSec 2 -ErrorAction Stop).Count
    }catch{}
    $report=[ordered]@{utc=[datetime]::UtcNow.ToString('o');reason=$dnsReason;guest=$detail;matchingWinNatUdpSessions=$sessions}
    $report|ConvertTo-Json -Depth 6|Set-Content -Encoding utf8 -LiteralPath "$Root\logs\gw-dns-runtime.json"
    Write-Stage "DNS gate denied: $dnsReason. Upstream TLS=$($detail.upstreamVerifiedTLS). See logs\gw-dns-runtime.json."
   }
  }catch{Write-Stage 'Pre-seal DNS diagnostics unavailable.'}
  finally{
   Disconnect-VMNetworkAdapter -VMNetworkAdapter $wan -ErrorAction SilentlyContinue
  }
  if($agentReady){try{CallGuest GW seal|Out-Null}catch{Write-Stage 'GW WAN disconnected. Guest seal acknowledgement unavailable.'}}
  if($p.mode -in @('vpn','subscription')){
   . "$PSScriptRoot\GuidedRelay.ps1"
   try{Stop-GuidedRelay $p.mode}catch{Write-Stage 'Dedicated relay cleanup could not be confirmed.'}
  }
  if($failure.Exception.Message -match '(mihomo|unbound) (failed|activating|inactive|unavailable|unknown|deactivating) result=[a-z-]+ status=(unknown|\d{1,3})'){
   Write-Stage "GW gate denied: $($Matches[0]). WAN disconnected."
  }
  throw $failure
 }
}
function LockProject {
 $l=[IO.File]::Open("$Root\state\operation.lock",'OpenOrCreate','ReadWrite','None')
 return $l
}
function LaunchChecked($Name){
 $result=OpenGate $Name
 $vm=ScopedVM WS
 if($vm.State -ne 'Off'){throw 'Workstation state changed'}
 Write-Stage 'Gateway checks passed. Starting the project workstation.'
 Start-VM -VM $vm|Out-Null
 $result
}
function UI([guid]$MachineId=[guid]::Empty) {
 $start=[Diagnostics.ProcessStartInfo]::new()
 $start.FileName="$env:SystemRoot\System32\vmconnect.exe";$start.Arguments="localhost $WS";$start.UseShellExecute=$false
 if($MachineId -ne [guid]::Empty){$start.Arguments="localhost /g $($MachineId.ToString('D'))"}
 foreach($k in 'APPDATA','LOCALAPPDATA','TEMP','TMP'){$start.EnvironmentVariables[$k]="$Root\tmp"}
 $script:desktopWindow=[Diagnostics.Process]::Start($start)
}
