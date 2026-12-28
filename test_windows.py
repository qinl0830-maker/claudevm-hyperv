"""Replay only synthetic desktop metadata, without opening any real window."""
import ctypes as C,unittest,sys,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent/"src/Claude-HostFiles/view"))
import claude_window as c
from unittest.mock import patch
def row(w,**flags):
    return dict(dict(id=w,pid=42,normal=True,parent=0,active=False,input=True,modal=False,full=False,hidden=False,local=True,width=1450,height=830,stamp=w),**flags)
def pick(rows,preferred=None):
    a=c.choose(rows,preferred)
    return a['id'] if a else None
class LaunchGeometry(unittest.TestCase):
    def test_installed_portal_only_changes_the_app_environment(self):
        with patch.object(Path, "is_file", return_value=True):
            args, env = self.options({"DISPLAY":":77"})
        self.assertIn("--xdg-portal-required-version=3",args)
        self.assertEqual(env["GTK_USE_PORTAL"],"1")
        self.assertIn("--force-renderer-accessibility=on-screen",args)

    def options(self, env):
        before = env.copy()
        with patch.object(c.os, 'environ', env), patch.object(c.Path, 'home', return_value=Path.cwd()), \
                patch.object(c.subprocess, 'Popen') as run:
            c.launch_desktop()
        self.assertEqual(run.call_count, 1)
        self.assertEqual(before, env)
        self.assertIsNot(env, run.call_args.kwargs['env'])
        return run.call_args.args[0], run.call_args.kwargs['env']

    def test_only_launch_uses_basic_geometry(self):
        with patch.object(Path, "is_file", return_value=False):
            args, env = self.options({'DISPLAY': ':77'})
        self.assertEqual([c.APP, '--force-renderer-accessibility=on-screen'], args)
        self.assertEqual({'DISPLAY': ':77', 'ACCESSIBILITY_ENABLED': '1'}, env)

    def test_explicit_accessibility_opt_out_is_respected(self):
        for original in ({'NO_AT_BRIDGE': '1'}, {'GTK_A11Y': 'none'},
                         {'ACCESSIBILITY_ENABLED': '0'}, {'ACCESSIBILITY_ENABLED': 'false'}):
            with patch.object(Path, "is_file", return_value=False):
                self.assertEqual(([c.APP], original), self.options(original))

class Test(unittest.TestCase):
    def test_active(self):self.assertEqual(pick([row(1),row(2,active=True)]),2)
    def test_minimized(self):self.assertEqual(pick([row(1,hidden=True),row(2)]),2)
    def test_recent(self):self.assertEqual(pick([row(1),row(2)]),2)
    def test_skip_disabled(self):self.assertEqual(pick([row(1,input=False),row(2)]),2)
    def test_skip_child(self):self.assertEqual(pick([row(1,parent=2),row(2)]),2)
    def test_skip_other_desktop(self):self.assertEqual(pick([row(3,local=False),row(1)]),1)
    def test_preference(self):self.assertEqual(pick([row(2,active=True),row(1)],(1,42)),1)
    def test_stale(self):self.assertEqual(pick([row(2,active=True),row(1)],(1,77)),2)
    def test_modal(self):self.assertIsNone(pick([row(1),row(2,modal=True,parent=1)]))
    def test_empty(self):self.assertIsNone(pick([]))
    def test_hidden_only(self):self.assertEqual(pick([row(1,hidden=True)]),1)
    def test_no_input(self):self.assertIsNone(pick([row(1,input=False)]))
    def test_no_dialog(self):self.assertIsNone(pick([row(1,normal=False)]))
if __name__=='__main__':unittest.main(argv=[sys.argv[0]])
