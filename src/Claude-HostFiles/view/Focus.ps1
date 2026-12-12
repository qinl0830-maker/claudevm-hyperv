function Test-ViewTarget($request){
 if($request.mode -ceq 'check'){return}
 if($request.mode -cnotin @('open','desktop')){throw 'Invalid mode'}
 $target=Get-Process -Id ([int]$request.target) -ErrorAction Stop
 if($target.SessionId -ne (Get-Process -Id $PID).SessionId -or !$target.MainWindowHandle){throw 'Missing session'}
 if($target.Path -ieq "$Root\app\ClaudeVM.exe" -and $target.MainWindowTitle.StartsWith('Claude VM · 工作机桌面')){return}
 if($target.Path -ieq '@ROOT@\Claude-HostFiles\view\ClaudeView.exe' -and $target.MainWindowTitle -cmatch '^Claude($| · )'){return}
 throw 'Unexpected window'
}
function Confirm-ViewNetwork {
 AssertTopology
 if((ScopedVM WS).State -ne 'Running' -or (ScopedVM GW).State -ne 'Running'){throw 'Unexpected VM state'}
 $selected=ActiveName
 $expected=(ProfileInfo $selected).expectedIPv4
 if(!$expected){throw 'No fixed profile'}
 $null=ProbeGate $expected
 $reply=CallGuest WS public
 if($reply.ok -isnot [bool] -or !$reply.ok -or $reply.ipv4 -isnot [string] -or $reply.ipv4 -cne $expected -or !(Test-DesktopLease) -or (ActiveName) -cne $selected){throw 'Gate denied'}
}
function Invoke-ViewFocus($request){
 Test-ViewTarget $request
 $lock=$null
 try{
  for($i=0;$i -lt 12;$i++){
   try{$lock=LockProject;break}catch [IO.IOException]{Start-Sleep -Milliseconds 250}
  }
  if(!$lock){throw 'Busy'}
  Confirm-ViewNetwork
  Test-ViewTarget $request
  $path='@ROOT@\Claude-HostFiles\view\window_host.py'
  $stream=[IO.File]::OpenRead($path)
  try{
   if((Get-FileHash -InputStream $stream).Hash -cne 'HOST_DIGEST'){throw 'Invalid helper'}
   & '@PYTHON@' -I -B -X utf8 $path $request.mode
   return @{result=$LASTEXITCODE}
  }finally{$stream.Dispose()}
 }finally{if($lock){$lock.Dispose()}}
}
