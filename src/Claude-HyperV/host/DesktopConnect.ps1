function Get-DesktopOwner {
 $vm=ScopedVM WS
 $id=[guid]([IO.File]::ReadAllText("$Root\state\WS.id").Trim())
 $ready=[guid]([IO.File]::ReadAllText("$Root\state\WS.ready").Trim())
 if($id -eq [guid]::Empty -or $id -ne $ready -or $id -ne $vm.Id -or $vm.Name -cne $WS){throw 'Desktop VM identity mismatch'}
 $vm
}

function Write-DesktopConfig($folder,[guid]$id,[string]$mode,[string]$server,[string]$existingFolder,[switch]$ExistingOnly){
 if($id -eq [guid]::Empty -or $mode -cnotin @('auto','1600x900','1920x1080','1366x768','fullscreen')){throw 'Invalid desktop settings'}
 $file=[IO.Path]::Combine($folder,"vmconnect.rdp.$($id.ToString('D')).config")
 [ClaudeVM.Files]::Local($file)
 if(!$ExistingOnly){[void][IO.Directory]::CreateDirectory($folder)}
 $full=$mode -ceq 'fullscreen'
 if($full){
  Add-Type -AssemblyName System.Windows.Forms
  $bounds=[Windows.Forms.Screen]::PrimaryScreen.Bounds
  $size="$($bounds.Width), $($bounds.Height)"
 }else{$size=$mode.Replace('x',', ')}
 $group='Microsoft.Virtualization.Client.RdpOptions'
 $xml=[xml]::new();$xml.XmlResolver=$null
 $exists=[IO.File]::Exists($file)
 $source=$file
 if(!$exists -and $existingFolder){$source=Join-Path $existingFolder ([IO.Path]::GetFileName($file));[ClaudeVM.Files]::Local($source)}
 if([IO.File]::Exists($source)){
  $safe=[Xml.XmlReaderSettings]::new();$safe.DtdProcessing='Prohibit';$safe.MaxCharactersInDocument=262144
  $reader=[Xml.XmlReader]::Create($source,$safe);try{$xml.Load($reader)}finally{$reader.Dispose()}
  if($xml.DocumentElement.Name -cne 'configuration'){throw 'Invalid desktop settings file'}
 }else{[void]$xml.AppendChild($xml.CreateElement('configuration'))}
 $groups=$xml.DocumentElement.SelectNodes($group)
 if($groups.Count -gt 1){throw 'Invalid desktop settings file'}
 $node=if($groups.Count){$groups[0]}else{$xml.DocumentElement.AppendChild($xml.CreateElement($group))}
 $options=[ordered]@{VmName=@('System.String',$WS);VmServerName=@('System.String',$server);SavedConfigExists=@('System.Boolean','True');SaveButtonChecked=@('System.Boolean','True');DesktopSize=@('System.Drawing.Size',$size);FullScreen=@('System.Boolean',[string]$full);UseAllMonitors=@('System.Boolean','False');ClipboardRedirection=@('System.Boolean','True');RedirectedDrives=@('System.String','');RedirectedPnpDevices=@('System.String','');RedirectedUsbDevices=@('System.String','');PrinterRedirection=@('System.Boolean','False');SmartCardsRedirection=@('System.Boolean','False');WebAuthnRedirection=@('System.Boolean','False')}
 foreach($key in $options.Keys){
  foreach($old in @($node.SelectNodes("setting[@name='$key']"))){[void]$node.RemoveChild($old)}
  $setting=$xml.CreateElement('setting');$setting.SetAttribute('name',$key);$setting.SetAttribute('type',$options[$key][0])
  $value=$xml.CreateElement('value');$value.InnerText=$options[$key][1]
  [void]$setting.AppendChild($value);[void]$node.AppendChild($setting)
 }
 foreach($key in 'ConsentedPrinterRedirection','ConsentedSmartCardsRedirection','ConsentedWebAuthnRedirection'){
  foreach($value in $node.SelectNodes("setting[@name='$key']/value")){$value.InnerText='False'}
 }
 $clipboard=$node.SelectSingleNode("setting[@name='ConsentedClipboardRedirection']/value")
 if($clipboard -and $clipboard.InnerText -ine 'True'){
  foreach($value in $node.SelectNodes("setting[@name='RedirectionConsentVersion']/value")){$value.InnerText='0'}
 }
 if($ExistingOnly){
  $updated=[IO.MemoryStream]::new()
  try{
   $xml.Save($updated)
   $stream=[IO.File]::Open($file,'Open','ReadWrite','None')
   try{
    if($stream.Length -gt 1048576){throw 'Invalid desktop settings file'}
    $backup=[IO.MemoryStream]::new()
    try{
     $stream.CopyTo($backup)
     try{$stream.Position=0;$updated.WriteTo($stream);$stream.SetLength($updated.Length);$stream.Flush($true)}
     catch{$stream.Position=0;$backup.WriteTo($stream);$stream.SetLength($backup.Length);$stream.Flush($true);throw}
    }finally{$backup.Dispose()}
   }finally{$stream.Dispose()}
  }finally{$updated.Dispose()}
  return
 }
 $temp=$file+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
 try{$xml.Save($temp);if($exists){[IO.File]::Replace($temp,$file,[System.Management.Automation.Language.NullString]::Value)}else{[IO.File]::Move($temp,$file)}}finally{[IO.File]::Delete($temp)}
}

function Open-ConfiguredDesktop($mode){
 $vm=Get-DesktopOwner
 $suffix='Microsoft\Windows\Hyper-V\Client\1.0'
 $local=Join-Path "$Root\tmp" $suffix
 $native=Join-Path ([Environment]::GetFolderPath('ApplicationData','DoNotVerify')) $suffix
 $leaf="vmconnect.rdp.$($vm.Id.ToString('D')).config"
 try{
  Write-DesktopConfig $local $vm.Id $mode $env:COMPUTERNAME $native
  if($native -ine $local -and [IO.File]::Exists((Join-Path $native $leaf))){Write-DesktopConfig $native $vm.Id $mode $env:COMPUTERNAME -ExistingOnly}
 }catch{throw 'Desktop settings could not be saved'}
 UI -MachineId $vm.Id
}
