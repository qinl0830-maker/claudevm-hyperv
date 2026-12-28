"""Try a SOCKS5 line before it is saved: log in, ask which address the world sees, and say in one word what went wrong.

The connection is tied to the adapter of the VPN. If that adapter does not carry it, the test fails. It never takes another way.
This only saves a wasted installation. The gateway makes all of its own checks later, whatever is said here."""
import json
import re
import socket
import ssl
import struct
import sys
import time

from subscription import hostname, ipv4, port, word

STATIONS = ("api.ipify.org", "checkip.amazonaws.com")  # the same two the gateway asks
WAIT = 8
UNICAST_IF = 31


class Fault(Exception):
    """Its text is one of the words the form explains."""


def connect(address, number, adapter):
    line = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        line.settimeout(WAIT)
        line.setsockopt(socket.IPPROTO_IP, UNICAST_IF, struct.pack("!I", adapter))
        line.connect((address, number))
        return line
    except TimeoutError:
        line.close()
        raise Fault("silent")
    except ConnectionRefusedError:
        line.close()
        raise Fault("refused")
    except OSError:
        line.close()
        raise Fault("vpn")


class Secure:
    """TLS over any line, also over a line that is TLS itself."""

    def __init__(self, line, name):
        self.line, self.into, self.out = line, ssl.MemoryBIO(), ssl.MemoryBIO()
        self.tls = context().wrap_bio(self.into, self.out, server_hostname=name)
        self.run(self.tls.do_handshake)

    def run(self, act, *values):
        while True:
            result = None
            try:
                result = act(*values)
                waiting = False
            except ssl.SSLWantReadError:
                waiting = True
            if self.out.pending:
                self.line.sendall(self.out.read())
            if not waiting:
                return result
            data = self.line.recv(16384)
            if data:
                self.into.write(data)
            else:
                self.into.write_eof()

    def sendall(self, data):
        self.run(self.tls.write, data)

    def recv(self, size):
        try:
            return self.run(self.tls.read, size)
        except (ssl.SSLZeroReturnError, ssl.SSLEOFError):
            return b""


def context():
    return ssl.create_default_context()


def take(line, size, gone):
    data = b""
    while len(data) < size:
        part = line.recv(size - len(data))
        if not part:
            raise Fault(gone)
        data += part
    return data


def login(line, user, secret):
    line.sendall(b"\x05\x01\x02")
    answer = take(line, 2, "closed")
    if answer[0] != 5:
        raise Fault("other")
    if answer[1] != 2:
        raise Fault("way")
    user, secret = user.encode(), secret.encode()
    line.sendall(bytes([1, len(user)]) + user + bytes([len(secret)]) + secret)
    if take(line, 2, "login")[1]:
        raise Fault("login")


def through(line, name):
    line.sendall(b"\x05\x01\x00\x03" + bytes([len(name)]) + name.encode() + struct.pack("!H", 443))
    answer = take(line, 4, "exit")
    if answer[0] != 5 or answer[1]:
        raise Fault("exit")
    size = {1: 4, 4: 16}.get(answer[3])
    take(line, (size or take(line, 1, "exit")[0]) + 2, "exit")


def seen(line, name):
    line = Secure(line, name)
    line.sendall(b"GET / HTTP/1.1\r\nHost: " + name.encode() + b"\r\nAccept: */*\r\nConnection: close\r\n\r\n")
    data = b""
    while len(data) < 16384:
        part = line.recv(4096)
        if not part:
            break
        data += part
    head, _, body = data.partition(b"\r\n\r\n")
    found = re.findall(rb"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])", body)
    if not re.match(rb"HTTP/1\.[01] 200 ", head) or len(found) != 1:
        raise Fault("station")
    return ipv4(found[0].decode("ascii"))


def check(data, address, adapter):
    server = hostname(data["address"])
    address, number = ipv4(address), port(data["port"])
    user, secret = word(data["username"], 255), word(data["password"], 255)
    if max(len(user.encode()), len(secret.encode())) > 255:
        raise ValueError("invalid SOCKS5 credentials")
    name = hostname(data.get("sni") or server) if data.get("tls") else None
    said = ""
    for station in STATIONS:
        began = time.monotonic()
        base = connect(address, number, adapter)
        try:
            line = base
            if name:
                try:
                    line = Secure(base, name)
                except (ssl.SSLError, ConnectionError):
                    raise Fault("tls")
            login(line, user, secret)
            try:
                through(line, station)
                return {"ipv4": seen(line, station), "ms": round((time.monotonic() - began) * 1000)}
            except (Fault, OSError, ValueError) as error:  # one station may be away
                said = str(error) if isinstance(error, Fault) else "station"
        except TimeoutError:
            raise Fault("silent")
        except ConnectionError:
            raise Fault("closed")
        finally:
            base.close()
    raise Fault(said)


if __name__ == "__main__":
    try:
        result = check(json.loads(sys.stdin.buffer.readline(16384).decode("utf-8-sig")), sys.argv[1], int(sys.argv[2]))
    except Fault as error:
        result = {"why": str(error)}
    except Exception:
        result = {"why": "failed"}
    print(json.dumps(result))
