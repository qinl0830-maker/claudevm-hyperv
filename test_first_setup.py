"""What a real second PC showed on 2026-12-25: which adapter counts as a VPN, a VPN that connects again, the boot entry of Ubuntu.

The functions come out of the shipped files. Adapters and routes are stand-ins, the network of this PC is not looked at."""
import unittest

import test_startup
from test_startup import HOST

ROUTE = r'''. ([scriptblock]::Create((Take "$($args[0])\GuidedRelay.ps1" 'Get-GuidedVpn')-join"`n"))
$a=[pscustomobject]@{Name='vpn';Status='Up';HardwareInterface=$false;InterfaceDescription='iKuuuVPN Tunnel';InterfaceGuid='{6EC49856-0BD6-4FC8-891C-2AB8F712B077}'};$ways=@(17)
function Find-NetRoute($RemoteIPAddress){foreach($i in $ways){[pscustomobject]@{InterfaceIndex=$i};[pscustomobject]@{InterfaceIndex=$i}}}
function Get-NetAdapter([switch]$IncludeHidden,$InterfaceIndex){if($InterfaceIndex -ne 17){throw 'another adapter'};$a}
function Ask{try{(Get-GuidedVpn '203.0.113.9').Name}catch{$_.Exception.Message}}
'''
REFUSED = "wizard-vpn-unavailable"


class First(test_startup.Script):
    def vpn(self, change):
        rows = self.shell(ROUTE + change + ";Ask\n")
        self.assertEqual(1, len(rows), rows)
        return rows[0]

    def test_tunnels_are_recognised(self):
        for text in ("iKuuuVPN Tunnel", "iKuuuVPN Tunnel #2", "Meta Tunnel", "Wintun Userspace Tunnel", "WireGuard Tunnel", "TAP-Windows Adapter V9", "sing-box", "Clash"):
            self.assertEqual("vpn", self.vpn("$a.InterfaceDescription='%s'" % text), text)

    def test_nothing_else_became_a_tunnel(self):
        for text in ("Realtek PCIe GbE Family Controller", "Hyper-V Virtual Ethernet Adapter", "Microsoft Teredo Tunneling Adapter", "Microsoft ISATAP Adapter", "Tunnel", " Tunnel", "Tunnel Vision Ethernet", "Some Tunnel Bridge", ""):
            self.assertEqual(REFUSED, self.vpn("$a.InterfaceDescription='%s'" % text), text)

    def test_the_other_conditions_are_as_strict_as_before(self):
        for change in ("$a.HardwareInterface=$true", "$a.HardwareInterface=$null", "$a.Status='Down'", "$a.Status='Disconnected'", "$ways=@(17,4)", "$ways=@()", "$ways=@(4)",
                       "$a.InterfaceGuid=[guid]::Empty", "$a.InterfaceGuid=$null", "function Find-NetRoute{throw 'no route'}"):
            self.assertEqual(REFUSED, self.vpn(change), change)

    def test_a_new_number_after_connecting_again(self):
        """Wintun makes a new InterfaceGuid each time. Everything that asks for the tunnel must judge what is there now."""
        for number in ("{6EC49856-0BD6-4FC8-891C-2AB8F712B077}", "{00000000-0000-0000-0000-000000000012}"):
            self.assertEqual("vpn", self.vpn("$a.InterfaceGuid='%s'" % number))
        for name in ("GuidedRelay.ps1", "WorkstationBootstrap.ps1", "DesktopNetworkWatch.ps1", "Watch-DesktopNetwork.ps1"):
            text = (HOST/name).read_text("utf-8-sig")
            self.assertNotIn("vpnGuid", text, name)
        for name, count in (("GuidedRelay.ps1", 2), ("WorkstationBootstrap.ps1", 1), ("DesktopNetworkWatch.ps1", 1)):  # the live check stays everywhere
            self.assertEqual(count, (HOST/name).read_text("utf-8-sig").count("Get-GuidedVpn"), name)

    def test_the_boot_entry_of_ubuntu(self):
        """The first line is what Hyper-V on Windows 11 really answered."""
        disk = "HD(15,GPT,6EC49856-0BD6-4FC8-891C-2AB8F712B077,0x2800,0x35000)"
        good = (disk + r"/\EFI\ubuntu\shimx64.efi", disk + r"/File(\EFI\ubuntu\shimx64.efi)", r"AcpiEx(VMBus,,)/VenHw(9B17E5A2)/Scsi(0x0,0x0)/" + disk + r"/File(\EFI\ubuntu\grubx64.efi)",
                r"\VenHw(9B17E5A2)\Scsi(0,0)\HD(1,GPT,x,0x800,0x100)\EFI\BOOT\bootx64.efi", disk.lower() + r"/\efi\UBUNTU\SHIMX64.EFI")
        bad = ("", disk, disk + r"/\EFI\Microsoft\Boot\bootmgfw.efi", disk + r"/\EFI\ubuntu\other.efi", disk + r"/\EFI\ubuntu\shimx64.efi.bak", disk + r"/\EFI\other\ubuntu\shimx64.efi",
               r"/\EFI\ubuntu\shimx64.efi", r"MAC(00155D010203,0x0)/IPv4(0.0.0.0)", r"CDROM(0x1)/\EFI\BOOT\bootx64.efi", disk + r"/File(\EFI\ubuntu\shimx64.efi", disk + r"/\EFI\ubuntu\..\Microsoft\shimx64.efi")
        body = '. ([scriptblock]::Create((Take "$($args[0])\\WorkstationBootstrap.ps1" \'Test-UbuntuBoot\')-join"`n"))\n' + "".join("Test-UbuntuBoot '%s'\n" % text for text in good + bad)
        rows = self.shell(body)
        for text, row in zip(good + bad, rows):
            self.assertEqual(str(text in good), row, text)
        self.assertEqual(len(good + bad), len(rows))


for _name in [n for n in dir(test_startup.Script) if n.startswith("test_")]:
    setattr(First, _name, None)  # they run in test_startup.py


if __name__ == "__main__":
    unittest.main()
