"""A phone or a network stick is plugged in while the window is open: the relay is kept off it too, and nothing is ever let go.

The functions come out of the shipped file. Adapters and rules are stand-ins. The rules of this PC are neither read nor changed:
before anything runs, the test makes sure that the shipped functions call nothing but the stand-ins."""
import unittest

import test_startup

WORLD = r'''$Root='C:\fixture';$exe='C:\fixture\tools\route-vpn\CVM-Route-vpn.exe'
$names='Set-GuidedRule','Get-GuidedBlockName','Get-GuidedBlocked','Sync-GuidedBlock'
$code=(Take "$($args[0])\GuidedRelay.ps1" $names)-join"`n"
$log=[Collections.Generic.List[string]]::new();$store=@{};$broken=0;$blind=$false;$listing=0
function Get-NetAdapter{[CmdletBinding()]param([switch]$Physical) if(!$Physical){throw 'every adapter'};if($listing -gt 0){$script:listing--;throw 'busy'};foreach($n in $adapters){[pscustomobject]@{Name=$n}}}
function Get-NetFirewallRule{[CmdletBinding()]param($Name,$PolicyStore) if($PolicyStore -eq 'ActiveStore'){$log.Add("read $Name")};if($store.ContainsKey($Name)){$store[$Name]}}
function Get-NetFirewallApplicationFilter{[CmdletBinding()]param([Parameter(ValueFromPipeline)]$Rule)process{[pscustomobject]@{Program=$Rule.Program}}}
function Get-NetFirewallPortFilter{[CmdletBinding()]param([Parameter(ValueFromPipeline)]$Rule)process{[pscustomobject]@{Protocol=$Rule.Protocol;LocalPort='Any'}}}
function Get-NetFirewallAddressFilter{[CmdletBinding()]param([Parameter(ValueFromPipeline)]$Rule)process{[pscustomobject]@{LocalAddress='Any';RemoteAddress='Any'}}}
function Get-NetFirewallInterfaceFilter{[CmdletBinding()]param([Parameter(ValueFromPipeline)]$Rule)process{if($blind -and $Rule.Name -eq 'CVM-Guided-vpn-Out'){throw 'no such adapter'};[pscustomobject]@{InterfaceAlias=$Rule.InterfaceAlias}}}
function New-NetFirewallRule{[CmdletBinding()]param($Name,$DisplayName,$Program,$Direction,$Action,$Protocol,$InterfaceAlias,$PolicyStore,$Group,$Profile)
 if($broken -gt 0){$script:broken--;throw 'not ready'}
 $log.Add("add $Action $Direction $Protocol $Profile $($InterfaceAlias -join '+') $($Program -eq $exe)")
 $store[$Name]=[pscustomobject]@{Name=$Name;Group=$Group;Program=$Program;Enabled='True';Profile=$Profile;Direction=$Direction;Action=$Action;Protocol=$Protocol;InterfaceAlias=$InterfaceAlias}
}
function Remove-NetFirewallRule{[CmdletBinding()]param([Parameter(ValueFromPipeline)]$Rule)process{$log.Add("remove $($Rule.Name)");$store.Remove($Rule.Name)}}
function Start-Sleep($Seconds){$log.Add("wait $Seconds")}
$own=$names+'Get-NetAdapter','Get-NetFirewallRule','Get-NetFirewallApplicationFilter','Get-NetFirewallPortFilter','Get-NetFirewallAddressFilter','Get-NetFirewallInterfaceFilter','New-NetFirewallRule','Remove-NetFirewallRule','Start-Sleep'
foreach($c in [Management.Automation.Language.Parser]::ParseInput($code,[ref]$null,[ref]$null).FindAll({param($n)$n -is [Management.Automation.Language.CommandAst]},$true)){
 if($c.GetCommandName() -notin $own+'ForEach-Object','Where-Object','Sort-Object','Compare-Object','Out-Null'){throw "real command $($c.GetCommandName())"}
}
. ([scriptblock]::Create($code))
$adapters='Wi-Fi','以太网'
$main=[pscustomobject]@{Name='CVM-Guided-vpn-Out';Group='ClaudeVM Guided Network';Program=$exe;Enabled='True';Profile='Any';Direction='Outbound';Action='Block';Protocol='TCP';InterfaceAlias=@('Wi-Fi','以太网')}
$store['CVM-Guided-vpn-Out']=$main
function Go{try{Sync-GuidedBlock;$log.Add('fine')}catch{$log.Add("cut $($_.Exception.Message)")}}
'''
READ = "read CVM-Guided-vpn-Out"


class Adapter(test_startup.Script):
    def world(self, body, reads=False):
        rows = self.shell(WORLD + body + "\n$log\n\"rules $($store.Count) $([object]::ReferenceEquals($store['CVM-Guided-vpn-Out'],$main))\"\n")
        return [row for row in rows if reads or not row.startswith("read ")]

    def test_nothing_new(self):
        """The rules are read once. After that only the list of adapters is looked at."""
        self.assertEqual([READ, "fine", "fine", "fine", "rules 1 True"], self.world("Go;Go;Go", reads=True))
        self.assertEqual(["fine", "fine", "rules 1 True"], self.world("Go;$adapters='Wi-Fi';Go"))

    def test_a_phone_is_plugged_in(self):
        phone = "$adapters='Wi-Fi','以太网','以太网 3';"
        self.assertEqual(["fine", "add Block Outbound TCP Any 以太网 3 True", "fine", "fine", "rules 2 True"], self.world("Go;" + phone + "Go;Go"))
        # Unplugged and plugged in again: its rule is still there. The first rule was never touched.
        self.assertEqual(["add Block Outbound TCP Any 以太网 3 True", "fine", "fine", "fine", "rules 2 True"],
                         self.world(phone + "Go;$adapters='Wi-Fi','以太网';Go;" + phone + "Go"))
        # A new window: it finds the rule and adds nothing.
        self.assertEqual(["add Block Outbound TCP Any 以太网 3 True", "fine", "fine", "rules 2 True"], self.world(phone + "Go;$script:guidedBlocked=$null;Go"))

    def test_two_at_once(self):
        rows = self.world("$adapters='Wi-Fi','以太网','USB 1','USB 2';Go")
        self.assertEqual(["add Block Outbound TCP Any USB 1 True", "add Block Outbound TCP Any USB 2 True", "fine", "rules 3 True"], rows)

    def test_the_added_rule_was_changed(self):
        rows = self.world("$adapters='Wi-Fi','以太网','USB';Go;$x=@($store.Keys|Where-Object {$_ -ne $main.Name})[0];$store[$x].Action='Allow';$script:guidedBlocked=$null;Go")
        self.assertEqual("add Block Outbound TCP Any USB True", rows[0])
        self.assertRegex(rows[2], r"\Aremove CVM-Guided-vpn-Out-[0-9A-F]{16}\Z")
        self.assertEqual([rows[0], "fine", "rules 2 True"], rows[3:])

    def test_an_old_adapter_without_a_name(self):
        """Windows may not name an adapter any more that has gone. Then every present one gets a rule. That is no reason to cut."""
        self.assertEqual(["add Block Outbound TCP Any Wi-Fi True", "fine", "rules 2 True"], self.world("$blind=$true;$adapters='Wi-Fi';Go"))

    def test_without_the_first_rule_the_line_is_cut(self):
        cut = "cut wizard-relay-firewall"
        for change in ("$store.Clear()", "$main.Enabled='False'", "$main.Action='Allow'", "$main.Direction='Inbound'", "$main.Program='C:\\other.exe'", "$main.Protocol='UDP'", "$main.Profile='Private'"):
            rows = self.world(change + ";Go")
            self.assertEqual(["wait 1", "wait 1", cut], rows[:-1], change)

    def test_what_cannot_be_blocked_is_cut(self):
        usb = "$adapters='Wi-Fi','以太网','USB';"
        self.assertEqual(["wait 1", "wait 1", "add Block Outbound TCP Any USB True", "fine", "rules 2 True"], self.world(usb + "$broken=2;Go"))
        self.assertEqual(["wait 1", "wait 1", "cut wizard-relay-firewall", "rules 1 True"], self.world(usb + "$broken=3;Go"))
        self.assertEqual(["wait 1", "fine", "rules 1 True"], self.world("$listing=1;Go"))
        self.assertEqual(["wait 1", "wait 1", "cut wizard-relay-firewall", "rules 1 True"], self.world("$listing=3;Go"))
        for name in ("USB*", "USB [2]", "USB?"):  # such a name would mean other adapters to the rule
            self.assertEqual(["wait 1", "wait 1", "cut wizard-relay-firewall", "rules 1 True"], self.world("$adapters='Wi-Fi','以太网','%s';Go" % name), name)


for _name in [n for n in dir(test_startup.Script) if n.startswith("test_")]:
    setattr(Adapter, _name, None)  # they run in test_startup.py


if __name__ == "__main__":
    unittest.main()
