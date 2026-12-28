# Run only against a disposable, approved guest with the XRDP test colour.
[CmdletBinding()]
param([Parameter(Mandatory=$true)][guid]$VMId,
      [Parameter(Mandatory=$true)][string]$Probe,
      [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$SHA256)
$ErrorActionPreference = 'Stop'
$me = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if ($me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Requires an ordinary token' }
if ($VMId -eq [guid]::Empty) { throw 'Missing test machine identity' }
if ([IO.Path]::GetFileName($Probe) -cne 'EnhancedProbe.exe' -or
    (Get-FileHash -LiteralPath $Probe -Algorithm SHA256).Hash -ine $SHA256) { throw 'Unexpected probe' }
& $Probe $VMId.ToString('D')
exit $LASTEXITCODE
