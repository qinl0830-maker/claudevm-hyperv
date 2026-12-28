"""One way in: a double click ends in Claude, the management window stays in the background."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
import zipfile
import build

SRC = build.ROOT / "src"
FILES = next(p for p in SRC.iterdir() if (p / "view").is_dir())
APP = next(p for p in SRC.glob("*/app") if (p / "Desktop.xaml").is_file())


def text(path):
    return path.read_text("utf-8-sig")


class OneEntry(unittest.TestCase):
    def test_new_files_are_part_of_the_product(self):
        names = {Path(n).name for n in build.sources()}
        for name in ("Entry.cs", "StartPage.cs", "SetupPage.cs", "TitleButton.cs", "MenuLook.cs"):
            self.assertIn(name, names)
            self.assertIn("'" + name + "'", text(FILES / "view/build.py"))

    def test_both_windows_read_the_same_mark(self):
        self.assertIn('State("claude-ready.txt")', text(FILES / "view/Entry.cs"))
        self.assertIn(r'\state\claude-ready.txt', text(FILES / "quick/Desktop.cs"))

    def test_the_check_is_not_shortened(self):
        # The first start goes through the full request. Only a second double click skips it, and that one admits nothing.
        view = text(FILES / "view/Desktop.in")
        start = view[view.index("async Task Open()"):view.index("async Task<bool> FilesReady")]
        self.assertLess(start.index('op="open"'), start.index("keeper.Admitted"))
        self.assertLess(start.index("if(OK(opened))break;"), start.index("keeper.Admitted"))
        again = view[view.index("void Reopened()"):view.index("static void Run(")]
        self.assertNotIn("Request", again)
        self.assertNotIn("Admitted", again)

    def test_menu_wishes_do_not_reach_the_network(self):
        window = text(FILES / "view/SessionWindow.in")
        act = window[window.index("void Do(string act){"):window.index("internal static void Progress")]
        for word in ("Admitted", "Open(", "Login", "Process.Start", "Seal"):
            self.assertNotIn(word, act.replace("Reopen(", ""))

    def test_installer_makes_one_icon_from_its_windows_only(self):
        wizard, update = text(SRC / "Wizard.cs"), text(SRC / "Update.cs")
        install = wizard[wizard.index("static void Install("):wizard.index("static void Links(")]
        links = wizard[wizard.index("static void Links("):wizard.index("static readonly string[] DailyNames")]
        self.assertNotIn("Desktop", install + links)
        self.assertEqual(re.findall(r"OnDesktop\(root,(\w+)", wizard), ["true"])  # in the sentence at the end of an installation
        self.assertEqual(len(re.findall(r"OpenWith\(root\)", wizard)), 1)
        self.assertEqual(re.findall(r"OnDesktop\(root,(\w+)", update), ["older"])
        command = update[update.index("static int UpdateCommand"):]
        self.assertNotIn("Desktop", command)

    def test_installer_leads_straight_into_the_setup(self):
        wizard = text(SRC / "Wizard.cs")
        self.assertIn("deploy.Checked=true", wizard)
        self.assertEqual(wizard.count('"--setup"'), 1)
        end = wizard[wizard.index("if(done){"):wizard.index("root=CheckFolder(path.Text)")]
        self.assertIn('if(deploy.Checked)using(Process.Start(new ProcessStartInfo(Daily(root),"--setup")', end)
        self.assertIn('args[0]=="--setup"', text(FILES / "view/Desktop.in"))
        # The choice stands on the first page, and a finished installation acts on it by itself.
        self.assertIn('"装好后接着部署：填一次线路，同意一次权限，其余自动完成（推荐）",34,287,560,28);deploy.Checked=true;deploy.Visible=!CheckOnly;', wizard)
        self.assertLess(wizard.index("done=true;features.Enabled"), wizard.index("if(done&&deploy.Checked)next.PerformClick();"))

    def test_nothing_restarts_the_computer(self):
        wizard = text(SRC / "Wizard.cs")
        self.assertEqual(re.findall(r"RunOnce", wizard), ["RunOnce"])
        self.assertIn("Registry.CurrentUser.CreateSubKey", wizard)
        self.assertEqual(wizard.count("Later()"), 1)  # only after Windows has said that a restart is needed
        self.assertIn("if(proc.ExitCode==3010)WaitForRestart(name);", wizard)
        self.assertIn("if(offer&&!sandbox)WaitForRestart(name);", wizard)

    def test_one_number_everywhere(self):
        number = text(APP / "version.txt").strip()
        for name, said in ((SRC / "Update.cs", 'Release="%s"'), (APP / "Desktop.xaml", '"%s 正式版"'), (FILES / "quick/WatchHistory.cs", '"ClaudeVM %s ·'), (build.ROOT / "README.md", "**%s 正式版**"), (build.ROOT / "ACCEPTANCE.md", "## %s 正式版")):
            self.assertIn(said % number, text(name), name.name)
            self.assertNotIn(number + " 候选版", text(name), name.name)

    def test_ordinary_words(self):
        # What a user reads every day has no word for the machinery.
        for name in ("StartPage.cs", "TitleButton.cs", "OwnerTray.cs", "Desktop.in", "SessionWindow.in", "SessionState.cs", "NativeInput.cs", "DropPanel.cs", "DropOverlay.cs", "Together.cs"):
            said = "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', re.sub(r"//.*", "", text(FILES / "view" / name))))
            said = said.replace("Claude VM · 工作机桌面", "")  # the name of the other window, by which the programs find it
            # When the gateway itself is the cause, and on the button that starts it again, it is called by its name. Nowhere else.
            for sentence in ("网关没有回应", "重启网关就能恢复", "重启网关并重连", "网关只在虚拟机关着的时候重启", "正在重启网关"):
                said = said.replace(sentence, "")
            for word in ("工作机", "工作台", "网关", "中继"):
                self.assertNotIn(word, said, name)


@unittest.skipUnless(os.name == "nt", "Windows desktop")
class DesktopIcon(unittest.TestCase):
    def test_icon(self):
        csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        names = ("System.Security", "System.ServiceProcess", "System.Management", "System.IO.Compression", "System.Windows.Forms",
                 "System.Drawing", "Microsoft.CSharp", "System.Web.Extensions")
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "entry.exe"
            quiet = dict(capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            made = subprocess.run([csc, "/nologo", "/platform:x64", "/target:exe", "/codepage:65001", "/main:ClaudeVM.Setup.DesktopEntryFixture",
                                   "/win32manifest:" + str(APP / "desktop.manifest"),
                                   *("/reference:" + n + ".dll" for n in names), "/out:" + str(exe),
                                   *(SRC / n for n in build.INSTALLER), build.ROOT / "test_native/DesktopEntryFixture.cs"], cwd=tmp, **quiet)
            self.assertEqual(made.returncode, 0, made.stdout)
            home = Path(tmp) / "home"
            home.mkdir()
            done = subprocess.run([exe, home], timeout=30, **quiet)
            report = (done.stdout + done.stderr).decode("utf8", "replace")
            self.assertEqual(done.returncode, 0, report)
            self.assertIn("PASS desktop entry", report)

    def test_first_page_of_the_installer(self):
        """The real window with made-up reports about the PC. No installation or activation. Registration uses a temporary fixture key."""
        csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        names = ("System.Security", "System.ServiceProcess", "System.Management", "System.IO.Compression", "System.Windows.Forms",
                 "System.Drawing", "Microsoft.CSharp", "System.Web.Extensions")
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "InstallerFixture.exe"
            quiet = dict(stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
            (Path(tmp) / "contents.tsv").write_text("0" * 64 + "\tfixture.txt\n", "ascii")
            made = subprocess.run([csc, "/nologo", "/codepage:65001", "/platform:x64", "/target:exe", "/main:ClaudeVM.Setup.InstallerFixture",
                                   "/resource:contents.tsv,setup-files", *("/reference:" + n + ".dll" for n in names), "/out:" + str(exe),
                                   *(SRC / n for n in build.INSTALLER), build.ROOT / "test_native/InstallerFixture.cs"], cwd=tmp, **quiet)
            self.assertEqual(made.returncode, 0, made.stdout)
            with zipfile.ZipFile(exe, "a") as bundle:
                bundle.writestr("fixture.txt", "stand-in")
            home = Path(tmp) / "home"
            home.mkdir()
            done = subprocess.run([exe, home], timeout=60, **quiet)
            report = done.stdout.decode("utf8", "replace")
            self.assertEqual(done.returncode, 0, report)
            self.assertIn("PASS installer page", report)


if __name__ == "__main__":
    unittest.main()
