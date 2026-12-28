"""Isolated catalog tests. All transports and name lookups are replaced before use."""
from pathlib import Path
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import Mock, patch
import io
import json
import socket
import ssl
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / "src/Claude-HyperV/host"))
try:
    import subscription as sub
    import simple_route as cli
finally:
    sys.path.pop(0)


class SubscriptionFeedback(unittest.TestCase):
    def setUp(self):
        self.marker = "demo-never-show-this"
        self.url = "https://example.invalid/feed?q=" + self.marker
        self.dns = self.enterContext(patch.object(sub.socket, "getaddrinfo",
                                    return_value=[(socket.AF_INET, 0, 0, "", ("1.1.1.1", 443))]))
        self.net = self.enterContext(patch.object(sub.http.client, "HTTPSConnection"))
        self.reply = self.net.return_value.getresponse.return_value
        self.reply.status = 200
        self.reply.read.return_value = b"proxies: []"
        self.enterContext(patch.object(sub.ssl, "create_default_context", return_value=object()))
        self.enterContext(patch.object(sub.socket, "create_connection", side_effect=AssertionError("no sockets")))

    def read(self, code, url=None):
        line = json.dumps(url or self.url).encode() + b"\n"
        inp = Mock(buffer=io.BytesIO(line))
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, "stdin", inp), patch.object(sys, "argv", ["fixture", "catalog"]), \
             redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(cli.cli(), code)
        self.assertNotIn(self.marker, out.getvalue()+err.getvalue())
        self.assertEqual(err.getvalue(), "")
        if code:
            self.assertEqual(out.getvalue(), "")
        return out.getvalue()

    def test_http_causes_are_not_reported_as_incompatible_nodes(self):
        for http, result in [(401,12),(403,12),(404,13),(410,13),(429,14),(502,15)]:
            with self.subTest(http=http):
                self.reply.status = http
                self.read(result)

    def test_specific_failures_are_redacted(self):
        for exc, result in [(TimeoutError,7),(ssl.SSLCertVerificationError,8),(ssl.SSLError,9),
                            (ConnectionResetError,10),(OSError,2),(RuntimeError,1)]:
            with self.subTest(error=exc):
                self.net.return_value.getresponse.side_effect = exc(self.marker)
                self.read(result)
        self.assertEqual(self.net.return_value.close.call_count,6)

    def test_denied_origins_never_receive_the_link(self):
        for url in ("http://example.invalid/sub", "https://user@example.invalid/sub",
                    "https://example.invalid/path#fragment"):
            self.read(4,url)
        self.net.assert_not_called()
        self.dns.assert_not_called()
        self.reply.status = 302
        for uri in ("https://other.invalid/path", "https://example.invalid:444/other"):
            self.net.reset_mock()
            self.dns.reset_mock()
            self.reply.getheader.return_value = uri
            self.read(11)
            self.assertEqual(self.net.call_count, 1)
            self.assertEqual(self.dns.call_count, 1)

    def test_private_answers_and_unresolved_domains_do_not_connect(self):
        self.dns.return_value = [(socket.AF_INET,0,0,"",("127.0.0.1",443))]
        self.read(6)
        self.dns.return_value = []
        self.read(5)
        self.dns.side_effect = socket.gaierror(self.marker)
        self.read(5)
        self.net.assert_not_called()

    def test_redirect_bound_and_same_origin(self):
        self.reply.status = 307
        self.reply.getheader.return_value = "/next"
        self.read(11)
        self.assertEqual(self.net.call_count,4)
        alternate = Mock(status=200)
        alternate.read.return_value = b"proxies: []"
        self.net.return_value.getresponse.side_effect = [self.reply, alternate]
        self.read(3)

    def test_oversize_html_and_no_nodes(self):
        self.reply.read.return_value = b"X" * (sub.LIMIT+1)
        self.read(16)
        self.reply.read.assert_called_with(sub.LIMIT+1)
        self.reply.read.return_value = b"  <!doctype html>\n" + self.marker.encode()
        self.read(18)
        self.reply.read.return_value = b"proxies: []"
        self.read(3)

    def test_success_uses_original_catalog_only(self):
        self.reply.read.return_value = ("proxies:\n- {type: ss, server: example.invalid, port: 443, "
                                        "cipher: aes-256-gcm, password: "+self.marker+"}").encode()
        with patch.object(cli, "wrap", return_value="wrapped") as wrapped:
            response = json.loads(self.read(0))
            self.assertEqual(response,[{"label":"1. ss   example.invalid:443","choice":"wrapped"}])
            self.assertEqual(wrapped.call_count,1)
        self.assertEqual(self.net.call_count,1)
