"""Another program on the PC already has a NAT, such as Docker: it stays as it is, and the setup goes on without one of its own.

The lines come out of the shipped Deploy-ClaudeVM.ps1. Switches, addresses and NATs are stand-ins. The network of this PC is neither
read nor changed: before anything runs, the test makes sure that these lines call nothing but the stand-ins."""
import json
import unittest

import test_startup

WORLD = r'''$Root=$args[3];$Inside='CVM-Claude-Private';$Outside='CVM-Claude-Uplink';$Nat='CVM-Claude-NAT'
$log=[Collections.Generic.List[string]]::new();$nats=@();$switches=@();$routes='0.0.0.0/0','192.168.1.0/24';$bad=''
[void][IO.Directory]::CreateDirectory("$Root\state");$stateFile="$Root\state\network.json";[IO.File]::Delete($stateFile)
$tree=[Management.Automation.Language.Parser]::ParseFile((Join-Path (Split-Path $args[0]) 'Deploy-ClaudeVM.ps1'),[ref]$null,[ref]$null)
$overlap=@($tree.FindAll({param($n)$n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'HasOverlap'},$true))
$step=@($tree.FindAll({param($n)$n -is [Management.Automation.Language.IfStatementAst] -and $n.Clauses[0].Item1.Extent.Text -eq '!(Test-Path $stateFile)'},$true))
if($overlap.Count -ne 1 -or $step.Count -ne 1){throw 'other lines'}
function Get-VMSwitch{[CmdletBinding()]param($Name) $switches|Where-Object {!$Name -or $_.Name -eq $Name}}
function New-VMSwitch{[CmdletBinding()]param($Name,$SwitchType) $x=[pscustomobject]@{Name=$Name;Id="id-$SwitchType"};$script:switches+=$x;$log.Add("switch $SwitchType");$x}
function Remove-VMSwitch{[CmdletBinding()]param([Parameter(ValueFromPipeline)]$Switch,[switch]$Force)process{$log.Add("drop switch $($Switch.Name)")}}
function Get-NetAdapter{[CmdletBinding()]param($Name) [pscustomobject]@{ifIndex=7}}
function New-NetIPAddress{[CmdletBinding()]param($InterfaceIndex,$IPAddress,$PrefixLength) if($bad){throw $bad};$log.Add("address $IPAddress/$PrefixLength")}
function Get-NetRoute{[CmdletBinding()]param($AddressFamily) foreach($r in $routes){[pscustomobject]@{DestinationPrefix=$r}}}
function Get-NetNat{[CmdletBinding()]param($Name) $nats|Where-Object {!$Name -or $_.Name -eq $Name}}
function New-NetNat{[CmdletBinding()]param($Name,$InternalIPInterfaceAddressPrefix) $x=[pscustomobject]@{Name=$Name;InternalIPInterfaceAddressPrefix=$InternalIPInterfaceAddressPrefix};$script:nats+=$x;$log.Add("nat $InternalIPInterfaceAddressPrefix");$x}
function Remove-NetNat{[CmdletBinding(SupportsShouldProcess)]param([Parameter(ValueFromPipeline)]$Object)process{$log.Add("drop nat $($Object.Name)")}}
function Write-Stage($text){$log.Add("say $text")}
$known='HasOverlap','Get-VMSwitch','New-VMSwitch','Remove-VMSwitch','Get-NetAdapter','New-NetIPAddress','Get-NetRoute','Get-NetNat','New-NetNat','Remove-NetNat','Write-Stage','Where-Object','Out-Null','Test-Path','ConvertTo-Json','ConvertFrom-Json','Get-Content','Set-Content'
foreach($c in $step[0].FindAll({param($n)$n -is [Management.Automation.Language.CommandAst]},$true)){if($c.GetCommandName() -notin $known){throw "real command $($c.GetCommandName())"}}
. ([scriptblock]::Create($overlap[0].Extent.Text));$deploy=[scriptblock]::Create($step[0].Extent.Text)
function Other($name,$prefix){$script:nats+=[pscustomobject]@{Name=$name;InternalIPInterfaceAddressPrefix=$prefix}}
function Go{try{. $deploy;$log.Add('fine')}catch{$log.Add("end $($_.Exception.Message)")}}
function Saved{if([IO.File]::Exists($stateFile)){$log.Add([IO.File]::ReadAllText($stateFile).Trim([char]0xFEFF).Replace("`r",'').Replace("`n",''))}else{$log.Add('no record')}}
'''
MADE = ["switch Private", "switch Internal", "address 172.29.251.1/30"]


class Nat(test_startup.Script):
    def world(self, body):
        return self.shell(WORLD + body + "\n$log\n")

    def test_a_pc_without_another_nat_is_as_before(self):
        rows = self.world("Go;Saved;Go")
        self.assertEqual(MADE + ["nat 172.29.251.0/30", "fine"], rows[:5])
        self.assertEqual({"inside": "id-Private", "outside": "id-Internal", "nat": True}, json.loads(rows[5]))
        self.assertEqual(["say 正在核对专用网络。", "fine"], rows[6:])

    def test_the_nat_of_docker_stays(self):
        rows = self.world("Other 'nat' '172.17.0.0/16';Go;Saved;Go;$log.Add(\"left $($nats.Name)\")")
        self.assertEqual("say 电脑上已有别的 NAT：nat（172.17.0.0/16）。和 ClaudeVM 的网段不重叠，保留不动，ClaudeVM 不再另建。", rows[0])
        self.assertEqual(MADE + ["fine"], rows[1:5])
        self.assertIs(False, json.loads(rows[5])["nat"])
        self.assertEqual(["say 正在核对专用网络。", "fine", "left nat"], rows[6:])
        for prefix in ("10.0.75.0/24", "172.28.0.0/16", "172.29.250.0/24", "172.29.253.0/24", "192.168.100.0/24", "172.29.0.0/17"):
            self.assertIn("fine", self.world("Other 'x' '%s';Go" % prefix), prefix)

    def test_a_nat_on_our_addresses_still_ends_it(self):
        for prefix in ("172.29.251.0/30", "172.29.251.0/24", "172.29.252.0/30", "172.29.252.128/25", "172.16.0.0/12", "172.29.128.0/17", "0.0.0.0/0", "0.0.0.0/1x", "", "fd00::/64", "172.29.999.0/24", "172.17.0.0", "172.17.0.0/33"):
            end = "end WinNAT conflict with x (%s). No existing NAT will be changed." % prefix
            overlaps = prefix != "172.29.252.128/25"  # the upper half of that network is not ours
            rows = self.world("Other 'x' '%s';Go;Saved" % prefix)
            self.assertEqual([end, "no record"] if overlaps else "fine", rows if overlaps else rows[-2], prefix)
        # A good one beside a bad one, and the name of our own without a record.
        self.assertEqual("end WinNAT conflict with y (172.29.251.0/28). No existing NAT will be changed.", self.world("Other 'x' '172.17.0.0/16';Other 'y' '172.29.251.0/28';Go")[-1])
        self.assertEqual("end WinNAT conflict with CVM-Claude-NAT (10.9.0.0/24). No existing NAT will be changed.", self.world("Other 'CVM-Claude-NAT' '10.9.0.0/24';Go")[-1])

    def test_switches_and_routes_are_checked_as_before(self):
        self.assertEqual(["end Existing switch name conflict. No existing switch will be changed."], self.world("$switches=@([pscustomobject]@{Name='CVM-Claude-Uplink';Id='x'});Go"))
        self.assertEqual("end New subnet overlaps an existing host route: 172.29.0.0/16", self.world("Other 'nat' '172.17.0.0/16';$routes+='172.29.0.0/16';Go")[-1])

    def test_a_failure_takes_back_only_its_own(self):
        rows = self.world("Other 'nat' '172.17.0.0/16';$bad='no address';Go;Saved;$log.Add(\"left $($nats.Name)\")")
        self.assertEqual(["drop switch CVM-Claude-Uplink", "drop switch CVM-Claude-Private", "end no address", "no record", "left nat"], rows[3:])

    def test_the_record_is_checked(self):
        own = "Go;$log.Clear();"
        put = "[IO.File]::WriteAllText($stateFile,'%s');"
        end = "end Owned network identity mismatch"
        self.assertEqual("fine", self.world(own + put % '{"inside":"id-Private","outside":"id-Internal"}' + "Go")[-1])  # from before 1.4.3
        for record in ('{"inside":"id-Private","outside":"id-Internal"}', '{"inside":"id-Private","outside":"id-Internal","nat":"false"}', '{"inside":"id-Private","outside":"id-Internal","nat":null}',
                       '{"inside":"id-Private","outside":"id-Internal","nat":true}', '{"inside":"other","outside":"id-Internal","nat":false}', '{"inside":"id-Private","outside":"other","nat":false}'):
            self.assertEqual(end, self.world(own + "$nats=@();" + put % record + "Go")[-1], record)


for _name in [n for n in dir(test_startup.Script) if n.startswith("test_")]:
    setattr(Nat, _name, None)  # they run in test_startup.py


if __name__ == "__main__":
    unittest.main()
