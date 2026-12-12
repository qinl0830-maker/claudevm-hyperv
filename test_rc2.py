"""Offline RC2 checks. Never open a browser, enable Windows components, or connect a VM."""
from pathlib import Path
import runpy
import tempfile
from unittest import TestCase
from unittest.mock import patch
import re

BASE = Path(__file__).resolve().parent
SRC = BASE / "src"
APP = SRC / "Claude-HyperV/app"
FILES = SRC / "Claude-HostFiles"


class CandidateUI(TestCase):
    def test_offer_is_optional_and_literal(self):
        src = (APP / "NetworkForm.cs").read_text("utf8")
        self.assertEqual(1, src.count("https://m.novproxy.com/add/invite/"))
        self.assertEqual(1, src.count("OfferInvite(dialog)"))
        self.assertIn("invite.Click+=delegate{OfferInvite(dialog);};", src)
        offer = src.split("static void OfferInvite")[1].split("static TextBlock")[0]
        self.assertIn("MessageBoxResult.No)!=MessageBoxResult.Yes)return;", offer)
        self.assertLess(offer.index("MessageBoxResult.Yes"), offer.index("Process.Start"))
        self.assertIn("new ProcessStartInfo(InviteUrl)", offer)
        self.assertNotRegex(offer, r"\.Text|\.Password|\.Request|Clipboard|HttpClient")
        self.assertNotIn("InviteUrl", src.split("save.Click+=")[1])

    def test_guarded_reconnect(self):
        view = (FILES/"quick/Desktop.cs").read_text("utf8")
        self.assertIn('openButton.Content="重新校验并恢复"', view)
        self.assertEqual(view.count('Button("Open",async ()=>await Act("open"))'),1)
        self.assertNotIn('op="recover"',view)

    def test_components_are_explicit(self):
        src = (SRC/"Wizard.cs").read_text("utf8")
        block = src.split("async void EnableFeature")[1].split("void ProfilePicker")[0]
        self.assertIn("/All /LimitAccess /NoRestart",block)
        self.assertIn("MessageBoxDefaultButton.Button2",block)
        self.assertEqual(2,len(re.findall(r"delegate\{EnableFeature\((?:true|false)\);",src)))
        self.assertNotRegex(src, r"(?i)shutdown\.exe|restart-computer|/forcerestart")

    def test_helper_status_read_only(self):
        api = runpy.run_path(str(FILES/"first_run.py"))
        bundle = {name:b"fixture" for name,*_ in api["HELPERS"]}
        status = api["helper_status"]
        with tempfile.TemporaryDirectory(dir=BASE) as tmp, patch.dict(status.__globals__,unpack=lambda:bundle):
            home=Path(tmp)
            self.assertEqual(status(home).count("待补齐"),3)
            self.assertFalse(list(home.iterdir()))
            paths=api["plan"](home,bundle,set(bundle))
            for path,data in paths.items():
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(data)
            self.assertEqual(status(home).count("已配置"),3)
            first=next(iter(paths))
            first.write_bytes(b"different")
            self.assertEqual(status(home).count("存在冲突"),1)
            self.assertEqual(first.read_bytes(),b"different")
