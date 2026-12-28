"""File system endpoint in the ordinary Windows owner process. Never run by the relay."""
import base64
import collections
import contextlib
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
import threading
import time

import changes
import copies
import files as f
import grants
import places
import review_batches
from dev import drive_link as link

PICK = "00 选择其他文件夹…"
PAGE = 240
_picker = threading.Lock()
_last_pick = 0.


def strict():
    return f.strict() or grants.strict()


def _dismiss(proc):
    # Give a modal dialog a chance to re-enable its owner on disconnect.
    user = ctypes.windll.user32
    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_ssize_t)
    def visit(hwnd, _):
        pid = ctypes.c_ulong()
        window = ctypes.c_void_p(hwnd)
        user.GetWindowThreadProcessId(window, ctypes.byref(pid))
        if pid.value == proc.pid and user.IsWindowVisible(window):
            user.PostMessageW(window, 0x10, 0, 0)  # WM_CLOSE
        return 1
    user.EnumWindows(visit, 0)
    try:
        proc.communicate(timeout=1)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()


def _picker_dialog(kind, stop):
    # The ordinary user's signed-in desktop, never the elevated relay. Only the
    # fixed verb crosses the process boundary. No shell, clipboard or temp file.
    if kind not in ("folder", "file", "files") or strict() or stop.is_set():
        return []
    exe = f.BASE / "view/ClaudeView.exe"
    with subprocess.Popen([str(exe), "--pick", kind], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        end = time.monotonic() + 180
        while True:
            try:
                data, _ = proc.communicate(timeout=.2)
                break
            except subprocess.TimeoutExpired:
                if stop.is_set() or strict() or time.monotonic() > end:
                    _dismiss(proc)
                    return []
        if proc.returncode or len(data) > 65536:
            raise OSError(errno.EIO, "picker")
        paths = json.loads(data)
        if (type(paths) is not list or len(paths) > (10 if kind == "files" else 1)
                or not all(type(p) is str for p in paths)):
            deny()
        return [Path(p) for p in paths]


def _grant(path):
    path = f.access.ordinary(path)
    _safe(path, True)
    info(path, True)
    if path == Path(path.anchor) or strict():
        deny()
    relative = places.select_folder(path, confirmed=True)
    key = "/" + relative.as_posix()
    if locate(key)[0] != path:
        deny()
    return key


def _attachments(paths):
    if not 1 <= len(paths) <= 10:
        deny()
    snapshots, total, names = [], 0, set()
    for raw in paths:
        p = f.access.ordinary(raw)
        _safe(p, False)
        attrs = info(p, False)
        total += attrs["n"] + 6 + len(p.name.encode("utf8"))
        if not attrs["n"] or total > link.LIMIT or p.name.casefold() in names or p.name.startswith("."):
            deny()
        names.add(p.name.casefold())
        content = _read(p, attrs["v"])
        if strict() or f.access.ordinary(p) != p or info(p, False) != attrs:
            deny()
        snapshots.append((p.name, content))
    return snapshots


def deny():
    raise OSError(errno.EACCES, "folder access")


def parts(path):
    if not isinstance(path, str) or len(path) > 1024 or not path.startswith("/") or "\\" in path:
        deny()
    names = path[1:].split("/") if path != "/" else []
    if len(names) > 100 or any(not n or n in (".", "..") or f.access.odd(n) for n in names):
        deny()
    return names


def _project(name):
    if name.casefold() in (PICK.casefold(), "工作台源码") or f.access.closed(name, True):
        deny()
    root = places.root(name)
    if root is None:
        root = f.PROJECTS / name
        if not root.is_dir() or not grants.autonomous(root):
            raise FileNotFoundError(errno.ENOENT, "unshared")
    f.access.ordinary(root)
    if places.zone(root) or f.check(f.PROJECTS, name, True) != root:
        deny()
    return root


def _safe(p, directory):
    if f.access.closed(p.name, directory) or places.zone(p) or p.name.lower().startswith(".cvm-"):
        deny()
    if any(s.casefold() in f.access.KEY_FOLDERS for s in p.parts):
        deny()
    # Even an individually opened key file is not exported to other desktop programs.
    if not directory and (f.access.closed(p.name, False) or f.access.listed(p.parts[:-1], p.name)):
        deny()


def locate(path, write=False):
    names = parts(path)
    if not names:
        deny()
    root = _project(names[0])
    p = root.joinpath(*names[1:])
    f.access.ordinary(p)
    directory = p.is_dir()
    _safe(p, directory)
    rel = "/".join(names)
    if f.check(f.PROJECTS, rel, directory) != p or f.rel(p).as_posix().casefold() != rel.casefold():
        deny()
    if write:
        if len(names) == 1 or grants.review_only(root) or strict():
            deny()
        if f.may_change(p).as_posix().casefold() != rel.casefold():
            deny()
        f.access.no_program(p.name)
    return p, rel, root


def info(p, folder=None):
    st = p.lstat()
    is_dir = stat.S_ISDIR(st.st_mode)
    if folder is not None and is_dir != folder:
        raise OSError(errno.EISDIR if is_dir else errno.ENOTDIR, "wrong kind")
    if f.access.linked(st) or not is_dir and (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1):
        deny()
    tag = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    return dict(d=is_dir, n=0 if is_dir else st.st_size, t=st.st_mtime_ns,
                v=hashlib.sha256(repr(tag).encode()).hexdigest()[:32])


def directories():
    names = set(places.names())
    with contextlib.suppress(OSError):
        for p in f.PROJECTS.iterdir():
            if not p.name.startswith(".") and p.is_dir():
                names.add(p.name)
    for name in sorted(names, key=str.casefold):
        try:
            yield name, info(_project(name), True)
        except (OSError, ValueError):
            continue


def _read(p, expected):
    attrs = info(p, False)
    if attrs["v"] != expected:
        raise OSError(errno.EAGAIN, "changed")
    if attrs["n"] > link.LIMIT:
        raise OSError(errno.EFBIG, "file limit")
    blob = f.fmt.raw(p)
    copies.plain(blob, p.suffix.lower(), p.name)
    if info(p, False) != attrs:
        raise OSError(errno.EAGAIN, "changed")
    return blob


def _old(p, expected):
    if expected != "new":
        return _read(p, expected)
    if os.path.lexists(p):
        raise OSError(errno.EEXIST, "already exists")
    return None


def record_picker(revision):
    # An authenticated helper may suppress redundant installation only.
    # The guest never selects a destination or supplies any file contents.
    if not isinstance(revision, str) or len(revision) != 64:
        return
    try:
        import uuid
        state = f.VM / "state"
        machine = uuid.UUID((state / "WS.id").read_text("utf-8-sig").strip())
        wanted = hashlib.sha256((f.VM / "workstation/picker_portal.py").read_bytes()).hexdigest()
        if revision == wanted and state.resolve() == state:
            (state / ("picker-v1-%s-%s.ready" % (machine, wanted))).touch(exist_ok=False)
    except (OSError, ValueError):
        pass


class Windows:
    def __init__(self):
        self.uploads = {}
        self.cache = collections.OrderedDict()
        self.turn = threading.Lock()
        self.listings = {}
        self.alive = True
        self.picking = None
        self.result = None
        self.snapshots = []

    def cancel(self, expected=None):
        with self.turn:
            if self.picking and (expected is None or self.picking is expected):
                self.picking.set()
                self.picking = self.result = None
                self.snapshots = []

    def start(self, kind, browse=False):
        if kind not in ("folder", "file", "files"):
            deny()
        with self.turn:
            if (not self.alive or self.picking or browse and time.monotonic()-_last_pick < 3
                    or not _picker.acquire(False)):
                return False
            stop = self.picking = threading.Event()
        threading.Thread(target=self.select, args=(kind, stop, browse), daemon=True).start()
        return True

    def select(self, kind, stop, browse):
        global _last_pick
        result, snapshots = {}, []
        try:
            paths = _picker_dialog(kind, stop)
            if kind != "files" and len(paths) > 1:
                deny()
            if paths and not stop.is_set() and self.alive and not strict():
                if kind == "folder":
                    result = dict(folder=_grant(paths[0]))
                else:
                    snapshots = _attachments(paths)
                    result = dict(files=[(n, len(b)) for n, b in snapshots])
        except (ValueError, OSError, subprocess.SubprocessError):
            pass
        finally:
            _last_pick = time.monotonic()
            _picker.release()
            if browse:
                self.cancel(stop)
            else:
                with self.turn:
                    if self.picking is stop:
                        self.result, self.snapshots = result, snapshots
                # Discard bytes even if the requester disappears before ACK.
                if not stop.wait(60):
                    self.cancel(stop)

    def selected(self, row):
        if set(row) != {"op", "index", "offset"}:
            deny()
        i, start = row["index"], row["offset"]
        with self.turn:
            if (type(i) is not int or type(start) is not int or
                    not 0 <= i < len(self.snapshots) or not 0 <= start < len(self.snapshots[i][1])):
                deny()
            data = self.snapshots[i][1][start:start+link.CHUNK]
        return base64.b64encode(data).decode("ascii")

    def close(self):
        self.alive = False
        self.cancel()
        with self.turn:
            self.uploads.clear()
            self.cache.clear()
            self.listings.clear()

    def entries(self, path, offset, ticket):
        if path == "/":
            folder = None
        else:
            folder = locate(path)[0]
            if not folder.is_dir():
                raise OSError(errno.ENOTDIR, "not a folder")
        if offset:
            with self.turn:
                stamp, saved, entries = self.listings[ticket]
                if saved != path or time.monotonic() - stamp > 5:
                    raise OSError(errno.EAGAIN, "list changed")
        else:
            entries = []
            if folder is None:
                entries = list(directories())
            else:
                with os.scandir(folder) as scan:
                    for entry in scan:
                        try:
                            p = Path(entry.path)
                            if f.access.odd(p.name) or entry.is_symlink():
                                continue
                            _safe(p, entry.is_dir(follow_symlinks=False))
                            attrs = info(p)
                            entries.append((p.name, attrs))
                        except (OSError, ValueError):
                            continue
                        if len(entries) > 20000:
                            raise OSError(errno.EOVERFLOW, "folder limit")
                if locate(path)[0] != folder:
                    deny()
            if len(entries) > PAGE:
                ticket = secrets.token_hex(12)
                with self.turn:
                    while len(self.listings) >= 4:
                        self.listings.pop(next(iter(self.listings)))
                    self.listings[ticket] = (time.monotonic(), path, entries)
        more = offset + PAGE < len(entries)
        if not more and ticket:
            with self.turn:
                self.listings.pop(ticket, None)
        return dict(entries=entries[offset:offset + PAGE], ticket=ticket if more else "")

    def read(self, path, expected, offset):
        p, _, _ = locate(path)
        attrs = info(p, False)
        if expected != attrs["v"]:
            raise OSError(errno.EAGAIN, "changed")
        with self.turn:
            blob = self.cache.get((p, expected))
        if blob is None:
            blob = _read(p, expected)
            with self.turn:
                while self.cache and (len(self.cache) >= 40 or sum(map(len, self.cache.values())) + len(blob) > link.LIMIT):
                    self.cache.popitem(last=False)
                self.cache[p, expected] = blob
        if strict() or locate(path)[0] != p or info(p, False) != attrs:
            deny()
        return dict(data=base64.b64encode(blob[offset:offset + link.CHUNK]).decode(), size=len(blob))

    def upload(self, path, data):
        p, rel, root = locate(path, True)
        expected, ticket = data["v"], data["ticket"]
        if not isinstance(ticket, str) or len(ticket) != 32 or not isinstance(expected, str):
            deny()
        offset = data["offset"]
        piece = base64.b64decode(data["data"], validate=True)
        if type(offset) is not int or not 0 <= offset <= link.LIMIT or len(piece) > link.CHUNK:
            deny()
        ref = grants.record(root).stem
        with self.turn:
            now = time.monotonic()
            self.uploads = {k: v for k, v in self.uploads.items() if now - v[0] < 18}
            if offset == 0 and ticket not in self.uploads and len(self.uploads) < 8:
                self.uploads[ticket] = (now, path, expected, ref, bytearray())
            _, target, version, who, buf = self.uploads[ticket]
            if (path, expected, ref, offset) != (target, version, who, len(buf)):
                deny()
            if offset + len(piece) > link.LIMIT or sum(len(v[4]) for v in self.uploads.values()) + len(piece) > 2*link.LIMIT:
                self.uploads.pop(ticket)
                raise OSError(errno.EFBIG, "limit")
            buf.extend(piece)
            self.uploads[ticket] = (now, path, expected, ref, buf)
            if data["end"] is not True:
                return dict(offset=len(buf))
            del self.uploads[ticket]
            new = bytes(buf)
        copies.plain(new, p.suffix.lower(), p.name)
        with review_batches.direct(p):
            old = _old(p, expected)
            if (not self.alive or locate(path, True)[0] != p or grants.record(root).stem != ref):
                deny()
            if old != new:
                f._replace(f.PROJECTS, rel, new, old)
            return info(p, False)

    def change(self, op, path, data):
        p, rel, root = locate(path, True)
        with review_batches.direct(p):
            if not self.alive or locate(path, True)[0] != p:
                deny()
            if op == "mkdir":
                p.mkdir()
                return info(p, True)
            if op == "rmdir":
                if info(p, True)["v"] != data["v"]:
                    raise OSError(errno.EAGAIN, "changed")
                p.rmdir()  # empty directories only
                return True
            old = _read(p, data["v"])
            if op == "unlink":
                undo = changes.before(rel, p, old, None)
                try:
                    if locate(path, True)[0] != p or info(p, False)["v"] != data["v"]:
                        deny()
                    p.unlink()
                except BaseException:
                    undo()
                    raise
                return True
            q, dest, other = locate(data["to"], True)
            if root != other:
                raise OSError(errno.EXDEV, "separate projects")
            if q == p:
                return info(p, False)
            review_batches.no_pending(root)
            prior = _old(q, data["dest"])
            copies.plain(old, q.suffix.lower(), q.name)
            unrecord = [changes.before(rel, p, old, None)]
            try:
                unrecord.append(changes.before(dest, q, prior, old))
                if (not self.alive or locate(path, True)[0] != p or locate(data["to"], True)[0] != q or
                        info(p, False)["v"] != data["v"] or prior is not None and info(q, False)["v"] != data["dest"]):
                    deny()
                (os.rename if prior is None else os.replace)(p, q)
            except BaseException:
                for callback in reversed(unrecord):
                    callback()
                raise
            return info(q, False)

    def __call__(self, row):
        op = row["op"]
        enabled = self.alive and not strict()
        if not enabled:
            self.cancel()
        if op == "status":
            if set(row) == {"op", "picker"}:
                record_picker(row["picker"])
            return dict(enabled=enabled)
        if not enabled:
            deny()
        if op == "pick" and (set(row) == {"op"} or row == dict(op="pick", path="/选择其他文件夹…")):
            return self.start("folder", browse=True)
        if op == "choose" and set(row) == {"op", "kind"}:
            return self.start(row["kind"])
        if op == "chosen" and set(row) == {"op"}:
            with self.turn:
                return self.result if self.picking else {}
        if op == "selected":
            return self.selected(row)
        if op == "dismiss" and set(row) == {"op"}:
            self.cancel()
            return True
        if op in ("pick", "choose", "chosen", "dismiss"):
            deny()
        path = row["path"]
        parts(path)
        offset = row.get("offset", 0)
        if type(offset) is not int or offset < 0:
            deny()
        if op == "list":
            return self.entries(path, offset, row.get("ticket"))
        if op == "attr":
            return info(locate(path)[0])
        if op == "read":
            return self.read(path, row["v"], offset)
        if op == "put":
            return self.upload(path, row)
        if op in ("mkdir", "rmdir", "rename", "unlink"):
            return self.change(op, path, row)
        raise OSError(errno.ENOSYS, "operation")


def listen(address, pair):
    from multiprocessing.connection import Listener
    with Listener(address + "-Folders", family="AF_PIPE") as listener:
        while True:
            endpoint = Windows()
            try:
                with listener.accept() as channel:
                    link.serve(channel, pair.read_bytes(), endpoint)
            except (OSError, EOFError, ValueError, TypeError, RecursionError):
                pass
            finally:
                endpoint.close()
