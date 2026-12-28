"""Paste results: every refusal has a reason, only undelivered content is repeated."""
import contextlib
import ctypes
import importlib.util
import os
from pathlib import Path
import re
import socket
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent
VIEW = next(p for p in (ROOT / "src").rglob("DropPanel.cs")).parent
HOST = next(p for p in (ROOT / "src").rglob("paste_host.py") if p.parent.name == "clipboard")


def load():
    """The helper as shipped, with a throw-away folder in place of the installation."""
    folder = tempfile.TemporaryDirectory()
    base = Path(folder.name)
    copy = base / "desk/clipboard/paste_host.py"
    copy.parent.mkdir(parents=True)
    copy.write_bytes(HOST.read_bytes())
    state = base / "Claude-HyperV/state"
    state.mkdir(parents=True)
    (state / "WS.id").write_text("00000000-0000-4000-8000-000000000001")
    spec = importlib.util.spec_from_file_location("paste_host_test", copy)
    module = importlib.util.module_from_spec(spec)
    stubs = contextlib.nullcontext() if os.name == "nt" else patch.multiple(
        ctypes, create=True, WinDLL=Mock(), get_last_error=Mock(return_value=0))
    lacking = {} if os.name == "nt" else {"AF_HYPERV": 34, "HV_PROTOCOL_RAW": 1}
    with stubs, patch.multiple(socket, create=True, **lacking) if lacking else contextlib.nullcontext():
        spec.loader.exec_module(module)
    module.folder = folder
    return module


class Attachments(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load()

    def run_deliver(self, answers, valid=lambda: True):
        now = [0.0]
        sends = []

        def once():
            sends.append(now[0])
            return answers[min(len(sends), len(answers)) - 1]

        def wait(seconds):
            now[0] += seconds
            return True
        return self.app.deliver(once, valid, wait, lambda: now[0]), sends

    def test_waits_for_window_that_is_being_restored(self):
        result, sends = self.run_deliver(["guest-unfocused", "unavailable", "paste-key"])
        self.assertEqual(("paste-key", 3), (result, len(sends)))

    def test_never_repeats_after_content_was_sent(self):
        for state in ("failed", "focus-lost", "refused", "changed", "too-large", "paste-key"):
            result, sends = self.run_deliver([state, "paste-key"])
            self.assertEqual((state, 1), (result, len(sends)))

    def test_gives_up_soon(self):
        result, sends = self.run_deliver(["guest-unfocused"])
        self.assertEqual("guest-unfocused", result)
        self.assertLess(sends[-1], 2.6)

    def test_stops_when_clipboard_changes(self):
        result, sends = self.run_deliver(["guest-unfocused", "paste-key"], valid=lambda: False)
        self.assertEqual(("guest-unfocused", 1), (result, len(sends)))

    def exchange(self, guest, get):
        """The product's own sending code against a scripted workstation on an ordinary socket pair."""
        ours, theirs = socket.socketpair()
        key = b"k" * 32
        app = self.app

        def serve():
            with theirs:
                try:
                    guest(theirs, key)
                except (OSError, EOFError):
                    pass
        worker = threading.Thread(target=serve, daemon=True)
        worker.start()

        class Link:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                ours.close()

            def connect(self, address):
                pass

            def __getattr__(self, name):
                return getattr(ours, name)
        fake = Mock(wraps=socket)
        fake.socket = lambda *a: Link()
        fake.AF_HYPERV, fake.HV_PROTOCOL_RAW = 34, 1
        with patch.dict(app.attach_send.__globals__, socket=fake, ATTACH_ADDR=("", "")):
            result = app.attach_send(key, get)
        worker.join(3)
        return result

    @staticmethod
    def hello(s, key, app, flag=b"Y"):
        challenge = app.readn(s, 32) + b"g" * 32
        s.sendall(challenge[32:] + flag + app.mac(key, b"guest" + challenge + flag))
        return challenge

    def test_lost_answer_after_sending_is_uncertain(self):
        def guest(s, key):
            self.hello(s, key, self.app)
            self.app.readn(s, 4 + 5 + 32)
        self.assertEqual("failed", self.exchange(guest, lambda: b"Thell"))

    def test_lost_answer_before_sending_can_be_repeated(self):
        self.assertEqual("unavailable", self.exchange(lambda s, key: self.app.readn(s, 32), lambda: b"Thello"))

    def test_unfocused_workstation_receives_nothing(self):
        asked = []
        result = self.exchange(lambda s, key: self.hello(s, key, self.app, b"N"), lambda: asked.append(1))
        self.assertEqual(("guest-unfocused", []), (result, asked))

    def test_reasons_reach_the_caller(self):
        def refuse(state):
            raise self.app.Refused(state)
        for state in self.app.REASONS:
            self.assertEqual(state, self.exchange(lambda s, key: self.hello(s, key, self.app), lambda: refuse(state)))

        def locked():
            raise PermissionError
        self.assertEqual("access-denied", self.exchange(lambda s, key: self.hello(s, key, self.app), locked))

    def test_every_status_word_has_a_sentence(self):
        words = (VIEW / "SessionState.cs").read_text("utf-8")
        words = words[words.index("class PasteNotice"):words.index("class DisplayFit")]
        source = HOST.read_text("utf-8")
        listed = re.search(r"if state not in \((.*?)\*REASONS\)", source, re.S)[1]
        states = set(re.findall(r"'([a-z-]+)'", listed)) | set(self.app.REASONS)
        silent = {"native", "paste-key", "manual", "unknown"}
        for state in states - silent:
            self.assertIn('"%s"' % state, words, state)

    def test_blocked_types_are_the_same_on_both_sides(self):
        panel = (VIEW / "DropPanel.cs").read_text("utf-8")
        block = panel[panel.index("Blocked=new"):panel.index(".Split(' ')")]
        self.assertEqual(self.app.BLOCKED_EXT, set(" ".join(re.findall(r'"([^"]*)"', block)).split()))
        words, = re.findall(r'Regex\("\((.*?)\)"', panel)
        self.assertEqual(self.app.TELLING.pattern, "(?i)(" + words + ")")
        code, = re.findall(r'Code=new HashSet<string>\("([^"]*)"', panel)
        self.assertEqual(self.app.CODE_EXT, set(code.split()))
        self.assertIn("Limit=32L*1024*1024", panel)
        self.assertEqual(32 * 1024 * 1024, self.app.CAP)

    @unittest.skipUnless(os.name == "nt", "Windows file rules")
    def test_file_reasons(self):
        with tempfile.TemporaryDirectory(dir=ROOT.parent) as folder:
            base = Path(folder).resolve()

            def why(*paths):
                try:
                    return self.app.file_frame([str(p) for p in paths])[:1]
                except self.app.Refused as e:
                    return e.state
            good = base / "报价单.txt"
            good.write_text("内容", "utf-8")
            (base / "空.txt").write_bytes(b"")
            (base / "a.exe").write_bytes(b"x")
            (base / "假.txt").write_bytes(b"MZ" + b"0" * 40)
            with (base / "大.bin2").open("wb") as f:
                f.truncate(self.app.CAP)
            (base / "二").mkdir()
            (base / "二/报价单.txt").write_text("x", "utf-8")
            self.assertEqual(b"F", why(good))
            self.assertEqual("empty", why(base / "空.txt"))
            self.assertEqual("file-type", why(base / "a.exe"))
            self.assertEqual("file-type", why(base / "假.txt"))
            self.assertEqual("too-large", why(base / "大.bin2"))
            self.assertEqual("folder", why(base / "二"))
            self.assertEqual("same-name", why(good, base / "二/报价单.txt"))
            self.assertEqual("too-many", why(*[good] * 11))
            # A folder that only has the same name as the program is an ordinary one. The running installation stays closed.
            for real in (self.app.ROOT, self.app.HERE.parent):
                double = base / real.name
                double.mkdir()
                (double / "说明.txt").write_text("x", "utf-8")
                self.assertEqual(b"F", why(double / "说明.txt"))
                (real / "说明.txt").write_text("x", "utf-8")
                self.assertEqual("file-place", why(real / "说明.txt"))
            for name, reason in (("网站密码.xlsx", "maybe-keys"), ("client_secret.json", "maybe-keys"), ("密码.key", "file-type"), ("reset_password.py", b"F")):
                (base / name).write_text("x", "utf-8")
                self.assertEqual(reason, why(base / name), name)


if __name__ == "__main__":
    unittest.main(verbosity=1)
