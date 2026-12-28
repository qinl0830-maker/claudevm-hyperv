"""The test of a line before it is saved, against small servers on this computer. Nothing leaves it, and nothing real is asked.

The TLS below is real, only without certificates: both sides use a key exchange that needs none."""
import json
import re
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
HOST = next((p.parent for p in (ROOT/"src").glob("*/host/route_check.py")), None)
if HOST:
    sys.path.insert(0, str(HOST))
    import route_check as line
WINDOWS = sys.platform == "win32"


def nameless(server=False):
    made = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    if not server:
        made.check_hostname, made.verify_mode = False, ssl.CERT_NONE
    made.maximum_version = ssl.TLSVersion.TLSv1_2
    made.set_ciphers("AECDH-AES256-SHA:@SECLEVEL=0")
    return made


class Proxy:
    """A SOCKS5 server that never connects anywhere. It plays the station behind itself as well."""

    def __init__(self, first=b"\x05\x02", login=0, reply=0, body="198.18.7.9", status=200, tls=False, slow=0, drop="", down=()):
        self.first, self.login, self.reply, self.body, self.status, self.tls, self.slow, self.drop, self.down = first, login, reply, body, status, tls, slow, drop, down
        self.seen, self.asked = [], []
        self.door = socket.create_server(("127.0.0.1", 0))
        self.port = self.door.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                talk, _ = self.door.accept()
            except OSError:
                return
            threading.Thread(target=self.answer, args=(talk,), daemon=True).start()

    def answer(self, talk):
        talk.settimeout(5)
        try:
            with (nameless(True).wrap_socket(talk, server_side=True) if self.tls else talk) as talk:
                time.sleep(self.slow)
                if talk.recv(3) != b"\x05\x01\x02" or self.drop == "hello":
                    return
                talk.sendall(self.first)
                if self.first != b"\x05\x02":
                    return
                head = talk.recv(2)
                user = talk.recv(head[1])
                self.seen.append((user, talk.recv(talk.recv(1)[0])))
                if self.drop == "login":
                    return
                talk.sendall(bytes([1, self.login]))
                if self.login:
                    return
                head = talk.recv(5)
                name = talk.recv(head[4]).decode()
                self.asked.append((name, struct.unpack("!H", talk.recv(2))[0]))
                talk.sendall(bytes([5, 1 if name in self.down else self.reply, 0, 1, 0, 0, 0, 0, 0, 0]))
                if self.reply or name in self.down:
                    return
                under = line.Secure.__new__(line.Secure)  # the station speaks TLS inside whatever the proxy speaks
                under.line, under.into, under.out = talk, ssl.MemoryBIO(), ssl.MemoryBIO()
                under.tls = nameless(True).wrap_bio(under.into, under.out, server_side=True)
                under.run(under.tls.do_handshake)
                text = b""
                while b"\r\n\r\n" not in text:
                    text += under.recv(4096)
                assert text.startswith(b"GET / HTTP/1.1\r\nHost: " + name.encode() + b"\r\n")
                body = self.body.encode()
                under.sendall(b"HTTP/1.1 %d x\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % (self.status, len(body)) + body)
                under.run(under.tls.unwrap)
        except (OSError, ssl.SSLError, IndexError, AssertionError):
            pass


@unittest.skipUnless(HOST, "part of the product")
class Check(unittest.TestCase):
    def ask(self, proxy, port=None, adapter=1, **more):
        data = dict(address="proxy.example.net", port=port or proxy.port, username="user-1", password="not:a real@one", **more)
        # The servers are on this computer, so this one address counts as public here. On other systems nothing is tied to an adapter.
        patches = [mock.patch.object(line, "ipv4", side_effect=lambda x: x), mock.patch.object(line, "context", nameless), mock.patch.object(line, "WAIT", 1.5)]
        if not WINDOWS:
            patches.append(mock.patch.object(line, "UNICAST_IF", socket.IP_TTL))
            adapter = 1 << 24
        for p in patches:
            p.start()
        try:
            return line.check(data, "127.0.0.1", adapter)
        except line.Fault as error:
            return str(error)
        finally:
            for p in patches:
                p.stop()

    def test_a_good_line(self):
        for tls in (False, True):
            proxy = Proxy(tls=tls)
            answer = self.ask(proxy, tls=tls)
            self.assertEqual("198.18.7.9", answer["ipv4"])
            self.assertLess(answer["ms"], 3000)
            self.assertEqual([(b"user-1", b"not:a real@one")], proxy.seen)
            self.assertEqual([("api.ipify.org", 443)], proxy.asked)  # the name goes to the other end, nobody here looks it up

    def test_every_fault_has_its_word(self):
        for word, proxy in (("login", Proxy(login=1)), ("login", Proxy(drop="login")), ("way", Proxy(first=b"\x05\xff")), ("other", Proxy(first=b"HT")), ("closed", Proxy(drop="hello")),
                            ("exit", Proxy(reply=2)), ("station", Proxy(status=503)), ("station", Proxy(body="no address")), ("station", Proxy(body="1.1.1.1 9.9.9.9")), ("silent", Proxy(slow=4))):
            self.assertEqual(word, self.ask(proxy), vars(proxy))
        self.assertEqual("tls", self.ask(Proxy(), tls=True))
        with socket.create_server(("127.0.0.1", 0)) as free:
            port = free.getsockname()[1]
        self.assertIn(self.ask(None, port), ("refused", "silent"))  # Windows tries for two seconds before it says no

    def test_one_station_may_be_away(self):
        proxy = Proxy(down=("api.ipify.org",))
        self.assertEqual("198.18.7.9", self.ask(proxy)["ipv4"])
        self.assertEqual(["api.ipify.org", "checkip.amazonaws.com"], [name for name, _ in proxy.asked])

    def test_a_wrong_login_is_tried_once(self):
        """Some providers lock an account after a few."""
        proxy = Proxy(login=1)
        self.ask(proxy)
        self.assertEqual(1, len(proxy.seen))

    def test_certificates_are_checked(self):
        with mock.patch.object(line, "ipv4", side_effect=lambda x: x):
            made = line.context()
        self.assertEqual((ssl.CERT_REQUIRED, True), (made.verify_mode, made.check_hostname))

    @unittest.skipUnless(WINDOWS, "the way Windows ties a connection to an adapter")
    def test_it_never_takes_another_way(self):
        proxy = Proxy()
        self.assertEqual("vpn", self.ask(proxy, adapter=0x00FFFFFE))
        self.assertEqual([], proxy.seen)
        with mock.patch.object(line, "WAIT", 1.5):
            made = line.connect("127.0.0.1", proxy.port, 1)
        with made:
            self.assertEqual(1, made.getsockopt(socket.IPPROTO_IP, line.UNICAST_IF))  # goes in as network order, comes back as host order

    def test_only_a_whole_line_is_tried(self):
        good = dict(address="proxy.example.net", port=1080, username="u", password="x")
        for bad in (dict(port="1080"), dict(port=0), dict(address="http://x.net"), dict(address="10.0.0.1"), dict(username=""), dict(password=""), dict(username="ü" * 200)):
            with self.assertRaises(ValueError, msg=bad), mock.patch.object(line, "connect", side_effect=AssertionError):
                line.check({**good, **bad}, "1.1.1.1", 1)
        with self.assertRaises(ValueError):
            line.check(good, "192.168.1.5", 1)


@unittest.skipUnless(HOST and WINDOWS, "runs in Windows PowerShell")
class Shell(unittest.TestCase):
    """RouteCheck.ps1 as the form starts it. The network of this PC is not asked: the adapter and the part that connects are stand-ins."""
    ANSWER = "import json,sys\nprint(json.dumps({'ipv4': '1.1.1.1', 'args': sys.argv[1:], 'line': json.loads(sys.stdin.buffer.readline().decode('utf-8-sig'))}))\n"

    def ask(self, line, adapter="[pscustomobject]@{ifIndex=42}", program=ANSWER):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            for name in ("host", "state"):
                (root/name).mkdir()
            shutil.copyfile(HOST/"RouteCheck.ps1", root/"host"/"RouteCheck.ps1")
            (root/"state"/"python.txt").write_text(sys.executable + "\n", "utf-8")
            (root/"host"/"GuidedRelay.ps1").write_text("function Get-GuidedVpn([string]$Address){%s}\n" % adapter, "utf-8")
            (root/"host"/"route_check.py").write_text(program, "utf-8")
            before = sorted(p.relative_to(root) for p in root.rglob("*"))
            done = subprocess.run(["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(root/"host"/"RouteCheck.ps1")],
                                  input=(json.dumps(line, ensure_ascii=False) + "\n").encode("utf-8"), capture_output=True, timeout=60)
            self.assertEqual(before, sorted(p.relative_to(root) for p in root.rglob("*")))  # nothing is written down
        return json.loads(done.stdout.decode("utf-8"))

    def test_the_line_goes_through_unchanged(self):
        line = dict(address="1.1.1.1", port=1080, username="user-1", password="ü \"中文\" $x `n %PATH%", tls=False, sni="")
        answer = self.ask(line)
        self.assertEqual((["1.1.1.1", "42"], line), (answer["args"], answer["line"]))

    def test_what_goes_wrong_has_a_word(self):
        line = dict(address="1.1.1.1", port=1080)
        self.assertEqual({"why": "vpn"}, self.ask(line, "throw 'wizard-vpn-unavailable'"))
        self.assertEqual({"why": "failed"}, self.ask(line, program="raise SystemExit(1)"))
        self.assertEqual({"why": "failed"}, self.ask(line, program=""))
        for bad in ("", "a b", "1.1.1.1;x", "[2606:4700::1]"):
            self.assertEqual({"why": "failed"}, self.ask(dict(address=bad)), bad)

    def test_the_adapter_is_judged_by_the_function_of_the_gateway(self):
        self.assertIn('. "$PSScriptRoot\\GuidedRelay.ps1"', (HOST/"RouteCheck.ps1").read_text("utf-8-sig"))
        done = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ". '%s'; (Get-Command Get-GuidedVpn).CommandType" % (HOST/"GuidedRelay.ps1")],
                              capture_output=True, timeout=60)
        self.assertEqual("Function", done.stdout.decode().strip())


@unittest.skipUnless(HOST, "part of the product")
class Words(unittest.TestCase):
    def test_the_form_explains_every_word(self):
        python, shell = (HOST/"route_check.py").read_text("utf-8"), (HOST/"RouteCheck.ps1").read_text("utf-8-sig")
        form = (HOST.parent/"app"/"NetworkForm.cs").read_text("utf-8-sig")
        words = set(re.findall(r'Fault\("([a-z]+)"\)', python)) | set(re.findall(r'take\(.*"([a-z]+)"\)', python)) | set(re.findall(r"\$why='([a-z]+)'", shell))
        block = form[form.index("Reasons=new "):]
        told = set(re.findall(r'\{"([a-z]+)","', block[:block.index("};")]))
        self.assertEqual(words - {"failed"}, told)
        self.assertEqual(11, len(told))


if __name__ == "__main__":
    unittest.main()
