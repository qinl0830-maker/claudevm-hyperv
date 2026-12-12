$ErrorActionPreference='Stop'
$OutputEncoding=[Text.UTF8Encoding]::new($false)
[Console]::InputEncoding=$OutputEncoding;[Console]::OutputEncoding=$OutputEncoding
try{
 . "$PSScriptRoot\..\host\Common.ps1"
 . "$Root\host\Exchange.ps1"
 . "$Root\host\WorkstationBootstrap.ps1"
 . "$PSScriptRoot\Operations.ps1"
 [void][Reflection.Assembly]::LoadFrom("$PSScriptRoot\Files.dll")
 Admin
 $request=[Console]::ReadLine()|ConvertFrom-Json
 if($request.op -eq 'sync' -and @($request.psobject.Properties.Name|Where-Object {$_ -notin @('op','batch','name')}).Count){throw 'path-refused'}
 $result=InvokeDesk $request
 if($request.op -eq 'open'){
  $brokerId=(Get-CimInstance Win32_Process -Filter "ProcessId=$PID").ParentProcessId
  $broker=Get-CimInstance Win32_Process -Filter "ProcessId=$brokerId"
  $owner=Get-Process -Id $broker.ParentProcessId -ErrorAction Stop
  if($owner.Path -ine "$Root\app\ClaudeVM.exe" -or $broker.Name -ine 'ClaudeVM.exe'){throw 'Unexpected workbench owner'}
  $hash=(Get-FileHash -LiteralPath "$Root\profiles\$($request.name).json").Hash
  $arguments=@('-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',('"' + "$Root\host\Watch-DesktopNetwork.ps1" + '"'),
               '-OwnerId',$owner.Id,'-StartTicks',$owner.StartTime.ToUniversalTime().Ticks,'-MachineId',$result.machine,
               '-ProfileName',$request.name,'-ProfileHash',$hash)
  Start-Process -FilePath "$PSHOME\powershell.exe" -ArgumentList $arguments -WorkingDirectory $Root -WindowStyle Hidden
  if($result.textClipboard -is [bool] -and $result.textClipboard){
   $clipStream=$null
   try{
    $clipExe='@ROOT@\Claude-HostFiles\clipboard\ClipboardRecovery.exe'
    $clipStream=[IO.File]::OpenRead($clipExe)
    if((Get-FileHash -InputStream $clipStream -Algorithm SHA256).Hash -ceq '@CLIP@'){
     Start-Process -FilePath $clipExe -ArgumentList ([string][int]$brokerId) -WorkingDirectory $Root -WindowStyle Hidden
    }
   }catch{}finally{if($clipStream){$clipStream.Dispose()}}
   $pasteStream=$null
   try{
    $pasteScript='@ROOT@\Claude-HostFiles\clipboard\paste_host.py'
    $pasteStream=[IO.File]::OpenRead($pasteScript)
    if((Get-FileHash -InputStream $pasteStream -Algorithm SHA256).Hash -ceq '@PASTE@'){
     Start-Process -FilePath '@PYTHON@' -ArgumentList @('-I','-B','-X','utf8',('"' + $pasteScript + '"'),([string][int]$brokerId)) -WorkingDirectory $Root -WindowStyle Hidden
    }
   }catch{}finally{if($pasteStream){$pasteStream.Dispose()}}
  }
 }
 [Console]::WriteLine((@{ok=$true;data=$result}|ConvertTo-Json -Depth 6 -Compress))
}catch{
 $reason='Failed';if(Get-Command SafeReason -CommandType Function -ErrorAction SilentlyContinue){$reason=SafeReason $_.Exception.Message}
 [Console]::WriteLine((@{ok=$false;code=$reason}|ConvertTo-Json -Compress))
 exit 1
}
