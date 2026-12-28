"""One press of Ctrl+V leaves at most one paste. The shipped loop and sending code against the shipped receiving code.

Only the clipboard, the focus and the hotkey are scripted. Both programs talk over an ordinary socket pair."""
import contextlib
import importlib.util
import socket
import threading
import time
import unittest
from unittest.mock import Mock, patch

import test_attachments

GUEST = next(p for p in (test_attachments.ROOT / "src").rglob("ctrl_v.py") if p.parent.name == "clipboard")
spec = importlib.util.spec_from_file_location("ctrl_v_paste_once", GUEST)
guest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guest)


class Desk:
    """A Windows desktop with a clipboard, and a workstation that answers with the shipped code."""

    def __init__(self, app, body=b"I\x89PNG\r\n\x1a\none", focus=(True,), answer=b"K", lose=False, on_ask=None):
        self.app, self.body, self.focus, self.answer, self.lose, self.on_ask = app, body, list(focus), answer, lose, on_ask
        self.front, self.number, self.presses, self.pasted, self.asked, self.routes, self.turns = True, 5, 0, [], 0, [], 0
        self.busy_reads = 0
        (app.HERE.parent / "pair.bin").write_bytes(b"p" * 32)
        self.key = app.mac(b"p" * 32, b"cvm/attachment/1")

    def connect(self):
        ours, theirs = socket.socketpair()

        def serve():
            with theirs:
                try:
                    guest.receive_attachment(theirs, self.key, self.active, self.apply)
                except Exception:
                    pass
        threading.Thread(target=serve, daemon=True).start()
        return ours

    def active(self):
        self.asked += 1
        if self.on_ask:
            self.on_ask(self)
        return 77 if self.focus[min(self.asked, len(self.focus)) - 1] else 0

    def apply(self, target, item):
        self.pasted.append(item[0])
        if self.lose:
            raise EOFError("the line breaks before the answer")
        return self.answer

    def frame(self, valid):
        if self.busy_reads:
            self.busy_reads -= 1
            return None
        return self.body if valid() else None

    def run(self, presses=1, turns=12):
        """The real loop. One press arrives per turn until all have been made."""
        self.presses, app = presses, self.app
        desk, waiting = self, []

        def next_turn(*_):
            desk.turns += 1
            if desk.presses and desk.turns % 3 == 2:
                desk.presses -= 1
                waiting.append(1)
                later[0] += 1
            return desk.turns < turns * max(1, presses)

        def peek(message, *_):
            if not waiting:
                return 0
            waiting.pop()
            message._obj.wParam = 74
            return 1
        later = [0.0]
        clock = Mock(wraps=time, monotonic=lambda: time.monotonic() + later[0])

        class Link:
            def __init__(self, *_): self.s = None
            def __enter__(self): return self
            def __exit__(self, *_): self.s and self.s.close()
            def settimeout(self, n): self.s and self.s.settimeout(3)
            def connect(self, _): self.s = desk.connect()
            def __getattr__(self, name): return getattr(self.s, name)
        user = Mock(GetClipboardSequenceNumber=lambda: desk.number, RegisterHotKey=lambda *_: 1, PeekMessageW=peek,
                    GetAsyncKeyState=lambda _: 0, IsClipboardFormatAvailable=lambda n: n == 8)
        system = Mock(WaitForSingleObject=lambda _p, ms: time.sleep(ms / 1000) or 258)
        with patch.multiple(app, u=user, k=system, time=clock, await_route=next_turn, foreground=lambda _: desk.front, clipboard_frame=desk.frame,
                            normal_access=contextlib.nullcontext,
                            probe_thread=Mock(), state_only=Mock(), last_route=lambda kind, state, _f: desk.routes.append(state)), \
                patch.object(app, "socket", Mock(socket=Link)):
            app._attachment_loop(1, 1, None)
        return self


class PasteOnce(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = test_attachments.load()

    def test_one_press_one_paste(self):
        desk = Desk(self.app).run()
        self.assertEqual((1, ["paste-key"]), (len(desk.pasted), desk.routes))

    def test_the_same_content_several_times(self):
        """Every press pastes once, also when nothing new was copied in between."""
        for body in (b"I\x89PNG\r\n\x1a\none", b"T" + "同一句话，再来一次。🙂".encode()):
            with self.subTest(body=body[:1]):
                desk = Desk(self.app, body=body).run(presses=4)
                self.assertEqual((4, 1, ["paste-key"] * 4), (len(desk.pasted), len(set(desk.pasted)), desk.routes))

    def test_window_still_being_restored(self):
        desk = Desk(self.app, focus=(False, False, True)).run()
        self.assertEqual((1, 3, ["paste-key"]), (len(desk.pasted), desk.asked, desk.routes))

    def test_clipboard_changes_while_waiting(self):
        def change(desk):
            desk.number = 6
        desk = Desk(self.app, focus=(False, True), on_ask=change).run()
        self.assertEqual((0, 1), (len(desk.pasted), desk.asked))
        self.assertNotIn("paste-key", desk.routes)

    def test_other_program_comes_to_the_front_while_waiting(self):
        def leave(desk):
            desk.front = False
        desk = Desk(self.app, focus=(False, True), on_ask=leave).run()
        self.assertEqual((0, 1), (len(desk.pasted), desk.asked))

    def test_clipboard_is_locked_by_another_program(self):
        desk = Desk(self.app)
        desk.busy_reads = 1
        desk.run()
        self.assertEqual((0, ["changed"]), (len(desk.pasted), desk.routes))

    def test_answer_lost_after_pasting(self):
        desk = Desk(self.app, lose=True).run()
        self.assertEqual((1, 1, ["failed"]), (len(desk.pasted), desk.asked, desk.routes))

    def test_workstation_is_not_sure(self):
        desk = Desk(self.app, answer=b"U").run()
        self.assertEqual((1, ["failed"]), (len(desk.pasted), desk.routes))

    def test_next_press_works_after_a_failure(self):
        desk = Desk(self.app)
        desk.busy_reads = 1
        desk.run(presses=2)
        self.assertEqual((1, ["changed", "paste-key"]), (len(desk.pasted), desk.routes))

    def test_receiving_starts_before_the_content(self):
        """The workstation knows about a transfer before its content, so another press cannot paste something older."""
        ours, theirs = socket.socketpair()
        steps, key = [], b"k" * 32
        worker = threading.Thread(target=lambda: guest.receive_attachment(
            theirs, key, lambda: 1, lambda *_: steps.append("paste") or b"K", lambda: steps.append("begin")), daemon=True)
        worker.start()
        ours.settimeout(3)
        with ours, theirs:
            self.assertEqual("paste-key", self.app.attachment_exchange(ours, key, lambda: b"Tabc"))
            worker.join(3)
        self.assertEqual(["begin", "paste"], steps)


if __name__ == "__main__":
    unittest.main()
