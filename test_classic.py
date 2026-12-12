"""Offline protocol tests. No Hyper-V calls and no real Windows Sandbox."""
from pathlib import Path
import sys,tempfile,unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
sys.path.insert(0,str(Path(__file__).resolve().parent/"src/Claude-HostFiles"))
import project_shell as ps
import classic


class ExistingClient(unittest.TestCase):
    def test_leave_existing_client_alone(self):
        with patch.object(classic,'busy',return_value=True), patch.object(classic.subprocess,'Popen') as spawn:
            with self.assertRaisesRegex(RuntimeError,'未接管'):
                classic.Client(Path('WindowsSandbox.exe'),Path('example.wsb'))
            spawn.assert_not_called()


class Classic(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)))
        self.inbox=self.root/'in'
        self.out=self.root/'out'
        self.inbox.mkdir()
        self.out.mkdir()
        self.clock=0
        self.cancel=False
        self.info={}
        self.stages=[]
        self.client=self.enterContext(patch.object(classic,'Client')).return_value
        self.client.close.return_value='automatic'
        self.client.active.return_value=True
        self.enterContext(patch.object(classic.time,'monotonic',side_effect=lambda:self.clock))
        self.enterContext(patch.object(classic.time,'sleep',side_effect=self.tick))
        self.enterContext(patch.object(classic,'busy',return_value=False))
        self.mode="normal"
        self.config=ps._sandbox_config(self.root/"project",self.inbox,self.out,self.root/"tools",self.root/"workspace",True,2048)

    def tick(self,seconds):
        self.clock+=1
        key=(self.inbox/'ticket').read_text()
        if self.mode=='never':return
        if self.mode=='cancel':
            self.cancel=True
            return
        if self.mode=='network':
            (self.out/('final-'+key)).write_text('network')
            return
        if self.clock==1:
            (self.out/'final-other').write_text('exit:0')
            (self.out/'done.flag').write_text('done')
        if self.clock==9:(self.out/('ready-'+key)).write_text(key)
        if not (self.inbox/('go-'+key)).exists():return
        self.assertGreater(self.clock,9)
        if self.mode=='hang':return
        if self.mode=='cancel_running':
            self.cancel=True
            return
        code=7 if self.mode=='failed' else 0
        (self.out/'exitcode.txt').write_text(str(code if self.mode!='bad' else 3))
        (self.out/('final-'+key)).write_text('exit:'+str(code))

    def run_sample(self):
        return classic.run(Path("WindowsSandbox.exe"),self.root,self.config,"powershell",
            r"C:\work\project\A&B",5,self.info,ps.f.policy.local,
            lambda p,i:self.stages.append(i["stage"]),lambda:self.cancel)

    def test_receipt(self):
        self.assertEqual(self.run_sample(),('completed',0))
        self.assertEqual(self.stages,['classic_start','classic_exec','classic_closing'])
        self.assertEqual(self.info["classic_close"],"automatic")
        cfg=ET.parse(self.root/'classic.wsb').getroot()
        self.assertEqual(cfg.findtext("LogonCommand/Command"),classic.LOGON)
        self.assertNotIn("A&B",classic.LOGON)
        cfg.remove(cfg.find("LogonCommand"))
        self.assertEqual(ET.tostring(cfg),ET.tostring(ET.fromstring(self.config)))

    def test_unready(self):
        self.mode='never'
        with self.assertRaisesRegex(RuntimeError,'启动超时'):self.run_sample()
        self.assertFalse(list(self.inbox.glob("go-*")))
        self.client.close.assert_called_once()

    def test_timeout_after_readiness(self):
        self.mode='hang'
        self.assertEqual(self.run_sample(),('timed_out',None))
        self.assertEqual(self.clock,14)
        self.assertTrue(list(self.inbox.glob("stop-*")))
        self.client.close.assert_called_once()

    def test_cancel(self):
        self.mode="cancel"
        self.assertEqual(self.run_sample(),('cancelled',None))
        self.assertFalse(list(self.inbox.glob("go-*")))
        self.client.close.assert_called_once()

    def test_cancel_running(self):
        self.mode="cancel_running"
        self.assertEqual(self.run_sample(),('cancelled',None))
        self.assertTrue(list(self.inbox.glob("stop-*")))
        self.client.close.assert_called_once()

    def test_network(self):
        self.mode="network"
        with self.assertRaisesRegex(RuntimeError,'网络'):self.run_sample()
        self.assertFalse(list(self.inbox.glob("go-*")))
        self.client.close.assert_called_once()

    def test_mismatch(self):
        self.mode="bad"
        with self.assertRaisesRegex(RuntimeError,'mismatch'):self.run_sample()
        self.client.close.assert_called_once()

    def test_error_code(self):
        self.mode="failed"
        self.assertEqual(self.run_sample(),('failed',7))

    def test_ambiguous_close(self):
        self.client.close.return_value="unconfirmed"
        with self.assertRaisesRegex(RuntimeError,'关闭'):self.run_sample()
        self.assertEqual(self.info["classic_close"],'unconfirmed')

    def test_select(self):
        (self.root/"System32").mkdir()
        (self.root/"System32/WindowsSandbox.exe").touch()
        with patch.object(ps,'WIN',self.root):
            with patch.object(ps,'_find_wsb',return_value=True):self.assertEqual(ps._backend(),'cli')
            with patch.object(ps,'_find_wsb',return_value=None):self.assertEqual(ps._backend(),'classic')
