"""The Code approval window is simulated. No real display, keys, account or actions."""
import importlib.util, unittest
from unittest.mock import Mock, patch
from pathlib import Path
spec=importlib.util.spec_from_file_location("code_display",Path(__file__).parent/"src/Claude-HostFiles/view/claude_window.py")
w=importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)

def item(i,**kw):
    return dict(dict(id=i,pid=551,normal=True,alive=True,claude=True,parent=0,active=False,
                     input=True,modal=False,full=False,wide=False,hidden=False,local=True,
                     width=480,height=640,stamp=i),**kw)

class Approval(unittest.TestCase):
    def setUp(self):
        self.main=item(1,width=1100)
        self.box=item(2,approval=True,active=True)
        self.ui=Mock(spec=w.Screen)
        self.ui.clients.return_value=[self.main,self.box]
        self.ui.root=0
        self.ui.prop.return_value=[2]
        self.ctrl=w.Together.__new__(w.Together)
        self.ctrl.ui=self.ui
        self.ctrl.main=self.ctrl.told=self.ctrl.pull=self.ctrl.wide=None
        self.ctrl.absent=False
        self.ctrl.since={}
        self.ctrl.pids=set()
        self.ctrl.line=Mock()
        self.ctrl.widen=Mock()
        self.ctrl.shape=Mock(return_value=0)
    def test_window_with_no_transient_owner_does_not_take_the_main_slot(self):
        self.ctrl.look(self.ui.clients(),1)
        self.assertEqual(1,self.ctrl.main)
        self.ctrl.shape.assert_not_called()
        self.assertIsNone(w.choose(self.ui.clients()))
    def test_first_appearance_alone_does_not_become_main(self):
        self.ctrl.look([self.box],4)
        self.assertIsNone(self.ctrl.main)
        self.assertEqual("live",self.ctrl.told)
    def test_minimized_main_does_not_hide_an_active_prompt(self):
        self.main["hidden"]=True
        self.ctrl.look(self.ui.clients(),4)
        self.assertEqual("live",self.ctrl.told)
    def test_show_brings_the_dialog_forward_without_maximizing(self):
        self.ctrl.show()
        self.ui.notify.assert_called_once_with(2,"_NET_ACTIVE_WINDOW",2,0,0)
        self.ctrl.widen.assert_not_called()
    def test_hidden_dialog_stays_hidden_until_asked(self):
        self.box.update(hidden=True)
        self.ctrl.show()
        self.ui.notify.assert_called_once_with(1,"_NET_ACTIVE_WINDOW",2,0,0)
        self.ui.notify.reset_mock()
        self.assertEqual("found",self.ctrl.approval())
        self.ui.notify.assert_called_once_with(2,"_NET_ACTIVE_WINDOW",2,0,0)
    def test_ambiguous_or_off_desktop_never_raised(self):
        for rows in ([self.main], [self.box,item(3,approval=True)],
                     [dict(self.box,local=False)],[dict(self.box,alive=False)]):
            self.ui.clients.return_value=rows
            self.assertEqual("absent",self.ctrl.approval())
        self.ui.notify.assert_not_called()
    def test_exact_caption_only(self):
        for raw in ("授权 Claude","Authorize Claude","Approve Claude","授權 Claude"):
            self.assertTrue(w.is_approval(raw.encode()))
        for raw in ("Claude","Authorize Claude - Browser","我的授权 Claude","", "Approve Claude\0"):
            self.assertFalse(w.is_approval(raw.encode()))

class OpenLatency(unittest.TestCase):
    def setUp(self):
        self.view=w.Screen.__new__(w.Screen)
        self.age=30
        self.seconds=0
        self.view.created=0
        self.view.atom=lambda _:10
        self.view.prop=lambda *a:[1]
        self.view.root=12
        self.view.notify=Mock()
        self.view.clients=lambda: [item(1,active=True)] if self.launch.called else []
        self.launch=self.enterContext(patch.object(w,'launch_desktop'))
        self.process=self.enterContext(patch.object(w,'desktop_roots',return_value={}))
        self.enterContext(patch.object(w,'panels'))
        self.enterContext(patch.object(w.time,'monotonic',side_effect=lambda:self.seconds+self.age))
        self.enterContext(patch.object(w.time,'sleep',side_effect=self.advance))
    def advance(self,dt):self.seconds+=dt
    def test_established_session_with_no_client_does_not_sleep_three_seconds(self):
        self.assertEqual(b'Y',self.view.act(b'O'))
        self.assertLess(self.seconds,.6)
        self.launch.assert_called_once_with()
    def test_first_session_still_allows_restoration(self):
        self.age=0
        self.view.clients=lambda: [item(1,active=True)] if self.seconds>=2.75 else []
        self.assertEqual(b'Y',self.view.act(b'O'))
        self.launch.assert_not_called()
    def test_only_remainder_of_cold_start_grace(self):
        self.age=2.65
        dispatch=[]
        self.launch.side_effect=lambda: dispatch.append(self.seconds)
        self.assertEqual(b'Y',self.view.act(b'O'))
        self.launch.assert_called_once_with()
        self.assertAlmostEqual(dispatch[0],.35)
    def test_existing_process_gets_its_own_restore_interval(self):
        self.age=2.65
        self.process.return_value={733:1}
        self.view.clients=lambda: [item(1,active=True)] if self.seconds>=2.5 else []
        self.assertEqual(b'Y',self.view.act(b'O'))
        self.launch.assert_not_called()
    def test_client_begins_restoring_during_grace(self):
        self.age=2.8
        self.process.side_effect=lambda: {734:1} if self.seconds>=.15 else {}
        self.view.clients=lambda: [item(1,active=True)] if self.seconds>=1.5 else []
        self.assertEqual(b'Y',self.view.act(b'O'))
        self.launch.assert_not_called()
    def test_existing_process_restoring_not_opened_twice(self):
        self.process.return_value={731:1}
        self.view.clients=lambda: [item(1,active=True)] if self.seconds>=1.5 else []
        self.assertEqual(b'Y',self.view.act(b'O'))
        self.launch.assert_not_called()
    def test_race_between_fast_check_and_showing_main(self):
        self.view.clients=Mock(side_effect=[[],[item(1)],[item(1)]])
        self.assertEqual(b'Y',self.view.act(b'O'))
        self.launch.assert_not_called()
        self.assertLess(self.seconds,.3)
    def test_health_probe_never_opens_client(self):
        self.assertEqual(b'Y',self.view.act(b'P'))
        self.launch.assert_not_called()
        self.process.assert_not_called()

class Graceful(unittest.TestCase):
    def setUp(self):
        self.find=self.enterContext(patch.object(w,'desktop_roots',create=True))
        self.pin=self.enterContext(patch.object(w.os,'pidfd_open',return_value=17,create=True))
        self.signal=self.enterContext(patch.object(w.signal,'pidfd_send_signal',create=True))
        self.close=self.enterContext(patch.object(w.os,'close'))
        self.wait=self.enterContext(patch.object(w.select,'select',return_value=([17],[],[])))
        self.launch=self.enterContext(patch.object(w,'launch_desktop'))
    def test_upgrade_waits_for_the_identified_process_and_does_not_relaunch(self):
        self.find.side_effect=[{7:345},{7:345},{}]
        with patch.object(w,"claudes",return_value={}):
            self.assertTrue(w.stop_for_update())
        self.pin.assert_called_once_with(7)
        self.signal.assert_called_once_with(17,w.signal.SIGTERM)
        self.close.assert_called_once_with(17)
        self.launch.assert_not_called()
    def test_upgrade_without_a_verified_owner_never_signals_a_name_match(self):
        self.find.side_effect=[{}, {7:345,8:4},{7:345},{7:400}]
        with patch.object(w,"claudes",return_value={7:("claude-desktop",1)}):
            for case in ["lookalike","two","reused"]:
                with self.subTest(case=case):
                    self.assertFalse(w.stop_for_update())
        self.signal.assert_not_called()
        self.launch.assert_not_called()
    def test_update_while_already_closed_reports_success_without_a_signal(self):
        self.find.return_value={}
        with patch.object(w,"claudes",return_value={}):
            self.assertTrue(w.stop_for_update())
        self.signal.assert_not_called()
        self.launch.assert_not_called()
    def test_exit_does_not_leave_the_updater_racing_children(self):
        self.find.side_effect=[{7:345},{7:345},{},{}]
        with patch.object(w,"claudes",side_effect=[{9:("claude",1)},{}]), patch.object(w.time,"sleep"):
            self.assertTrue(w.stop_for_update())
        self.signal.assert_called_once_with(17,w.signal.SIGTERM)
        self.launch.assert_not_called()
    def test_approval_does_not_authorize_install_after_autorelaunch(self):
        self.find.side_effect=[{7:345},{7:345},{10:580}]
        self.assertFalse(w.stop_for_update())
        self.launch.assert_not_called()
    def test_upgrade_reply_is_bound_to_one_well_formed_request(self):
        ui=w.Together.__new__(w.Together)
        ui.line=Mock()
        ui.restarting=w.threading.Lock()
        tag="9"*32
        with patch.object(w,"stop_for_update",return_value=True,create=True) as stop, \
             patch.object(w.threading,"Thread",side_effect=lambda target,daemon:Mock(start=target)):
            ui.obey(dict(t="quit-update",tag="not-valid"))
            ui.line.tell.assert_not_called()
            ui.restarting.acquire()
            ui.obey(dict(t="quit-update",tag=tag))
            ui.line.tell.assert_called_once_with("quit",tag=tag,ok=False)
            stop.assert_not_called()
            ui.line.tell.reset_mock()
            ui.restarting.release()
            ui.obey(dict(t="quit-update",tag=tag))
            stop.assert_called_once_with()
            ui.line.tell.assert_called_once_with("quit",tag=tag,ok=True)
            self.assertFalse(ui.restarting.locked())
    def test_single_main_only_once_and_wait_for_exit(self):
        self.find.side_effect=[{7:345},{7:345},{}]
        self.assertEqual("started",w.reopen_client())
        self.pin.assert_called_once_with(7)
        self.signal.assert_called_once_with(17,w.signal.SIGTERM)
        self.close.assert_called_once_with(17)
        self.launch.assert_called_once_with()
    def test_ambiguous_pid_reused_or_absent(self):
        for seq in ([{}],[{7:345,9:3}],[{7:345},{7:350}]):
            self.find.side_effect=seq
            self.assertEqual("unsafe",w.reopen_client())
        self.signal.assert_not_called()
        self.launch.assert_not_called()
    def test_no_kill_or_second_launch_on_timeout(self):
        self.find.return_value={7:345}
        self.wait.return_value=([],[],[])
        self.assertEqual("busy",w.reopen_client())
        self.signal.assert_called_once_with(17,w.signal.SIGTERM)
        self.launch.assert_not_called()
    def test_normal_relaunch_by_another_process(self):
        self.find.side_effect=[{7:345},{7:345},{21:1}]
        self.assertEqual("started",w.reopen_client())
        self.launch.assert_not_called()
    def test_unsupported_platform_fails_closed(self):
        self.find.return_value={7:345}
        self.pin.side_effect=OSError()
        self.assertEqual("unsafe",w.reopen_client())
        self.signal.assert_not_called()
        self.launch.assert_not_called()
