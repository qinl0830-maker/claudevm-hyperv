"""Paired private directory channel. Each connection has independent sequence spaces."""
import errno
import hmac
import json
import queue
import secrets
import socket
import struct
import threading
import time

PORT = 50301
FRAME = 512 * 1024
CHUNK = 192 * 1024
LIMIT = 32 * 1024 * 1024
VERSION = b"cvm-folders-v1:"
TIMEOUT = 6


def mac(key, data):
    return hmac.digest(key, data, "sha256")


class Stream:
    def __init__(self, sock):
        self.sock = sock
        self.sock.settimeout(TIMEOUT + 2)

    def read(self, count):
        data = bytearray()
        while len(data) < count:
            chunk = self.sock.recv(count - len(data))
            if not chunk:
                raise EOFError()
            data.extend(chunk)
        return bytes(data)

    def recv_bytes(self, limit=FRAME):
        n, = struct.unpack(">I", self.read(4))
        if not 0 < n <= min(FRAME, limit):
            raise ValueError("frame size")
        return self.read(n)

    def send_bytes(self, data):
        self.sock.sendall(struct.pack(">I", len(data)) + data)

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()


class Channel:
    def __init__(self, stream, key, windows):
        if len(key) != 32:
            raise ValueError("pair")
        self.stream, self.lock = stream, threading.Lock()
        self.prefix = b"W" if windows else b"L"
        self.other = b"L" if windows else b"W"
        self.sent = self.seen = 0
        local = secrets.token_bytes(32)
        stream.send_bytes(local)
        remote = stream.recv_bytes(32)
        if len(remote) != 32:
            raise ValueError("nonce")
        self.key = mac(key, VERSION + (local + remote if windows else remote + local))
        stream.send_bytes(mac(self.key, self.prefix))
        if not hmac.compare_digest(stream.recv_bytes(32), mac(self.key, self.other)):
            raise ValueError("unpaired")

    def send(self, id_, obj):
        body = json.dumps([id_, obj], separators=(",", ":"), ensure_ascii=False).encode("utf8")
        if len(body) + 32 > FRAME:
            raise ValueError("payload size")
        with self.lock:
            self.sent += 1
            sig = mac(self.key, self.prefix + struct.pack(">Q", self.sent) + body)
            self.stream.send_bytes(sig + body)

    def receive(self):
        packet = self.stream.recv_bytes(FRAME)
        body = packet[32:]
        self.seen += 1
        sig = mac(self.key, self.other + struct.pack(">Q", self.seen) + body)
        if not hmac.compare_digest(sig, packet[:32]):
            raise ValueError("signature")
        number, data = json.loads(body)
        if type(number) is not int or not 0 < number < 2**63 or not isinstance(data, dict):
            raise ValueError("message")
        return number, data


class Calls:
    """Complete independent requests out of order. Never repeat a lost write or rename."""
    def __init__(self, sock, key):
        self.conn = Channel(Stream(sock), key, False)
        self.lock, self.closed = threading.Lock(), threading.Event()
        self.waiting, self.id = {}, 0
        self.last = time.monotonic()
        threading.Thread(target=self._answers, daemon=True).start()

    def close(self):
        with self.lock:
            if self.closed.is_set():
                return
            self.closed.set()
            self.conn.stream.close()
            for event, row in self.waiting.values():
                event.set()

    def _answers(self):
        try:
            while not self.closed.is_set():
                number, data = self.conn.receive()
                with self.lock:
                    event, row = self.waiting[number]
                    row.update(data)
                    self.last = time.monotonic()
                    event.set()
        except (OSError, EOFError, KeyError, TypeError, ValueError, RecursionError):
            pass
        finally:
            self.close()

    def call(self, op, timeout=TIMEOUT, **data):
        event, row = threading.Event(), {}
        with self.lock:
            if self.closed.is_set():
                raise OSError(errno.ENOTCONN, "folders offline")
            if len(self.waiting) >= 32:
                raise OSError(errno.EBUSY, "queue full")
            self.id += 1
            number = self.id
            self.waiting[number] = event, row
        try:
            self.conn.send(number, dict(data, op=op))
            if not event.wait(timeout):
                self.close()
                raise OSError(errno.ETIMEDOUT, "folders timeout")
            if not row:
                raise OSError(errno.EIO, "no reply")
            if row.get("errno"):
                raise OSError(row["errno"], "folder operation refused")
            return row["value"]
        except (ValueError, EOFError, KeyError, TypeError) as e:
            self.close()
            raise OSError(errno.EIO, "invalid reply") from e
        finally:
            with self.lock:
                self.waiting.pop(number, None)


def serve(stream, key, route):
    """The Windows endpoint has a bounded queue separate from the file tool."""
    ch = Channel(stream, key, True)
    jobs = queue.Queue(24)
    gone = threading.Event()

    def answer():
        while not gone.is_set():
            try:
                number, request = jobs.get(timeout=.5)
            except queue.Empty:
                continue
            try:
                if gone.is_set():
                    return
                try:
                    value = dict(value=route(request))
                except OSError as exc:
                    value = dict(errno=exc.errno if exc.errno and 0 < exc.errno < 256 else errno.EIO)
                except (ValueError, KeyError, TypeError, OverflowError):
                    value = dict(errno=errno.EACCES)
                except Exception:
                    value = dict(errno=errno.EIO)
                if not gone.is_set():
                    try:
                        ch.send(number, value)
                    except (ValueError, UnicodeError):
                        ch.send(number, dict(errno=errno.EOVERFLOW))
            except (OSError, EOFError):
                gone.set()
                return

    for _ in range(8):
        threading.Thread(target=answer, daemon=True).start()
    try:
        while not gone.is_set():
            number, data = ch.receive()
            try:
                jobs.put_nowait((number, data))
            except queue.Full:
                ch.send(number, dict(errno=errno.EBUSY))
    finally:
        gone.set()
