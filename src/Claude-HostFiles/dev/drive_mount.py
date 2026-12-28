"""The ordinary workstation user's private FUSE 3 mount. No path from Windows is executed."""
import base64
import contextlib
import ctypes as c
import errno
import json
import os
from pathlib import Path
import platform
import re
import secrets
import select
import shutil
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time

BASE = Path(__file__).resolve().parent
if __package__:
    from . import drive_link as link
else:
    sys.path.insert(0, str(BASE))
    import drive_link as link

PICK = "/00 选择其他文件夹…"
TTL = 1.8
DIR = dict(d=True, n=0, t=0, v="folder")


def fail(code):
    raise OSError(code, "private folder")


class Document:
    def __init__(self, name, version):
        self.name, self.version = name, version
        self.lock = threading.RLock()
        self.temp = tempfile.TemporaryFile(mode="w+b")
        self.dirty = self.failed = False
        self.checked = 0
        self.source = None

    def size(self):
        return os.fstat(self.temp.fileno()).st_size


class Drive:
    def __init__(self):
        self.lock = threading.Lock()
        self.connection = None
        self.items, self.lists = {}, {}
        self.handles, self.next_id = {}, 0
        self.epoch = 0

    def attach(self, connection):
        with self.lock:
            self.connection = connection
            self.items.clear()
            self.lists.clear()
            self.epoch += 1

    def clear(self):
        with self.lock:
            self.epoch += 1
            self.items.clear()
            self.lists.clear()

    def online(self):
        with self.lock:
            conn = self.connection
        if conn is None or conn.closed.is_set():
            fail(errno.ENOTCONN)
        return conn

    def query(self, op, path, **data):
        return self.online().call(op, path=path, **data)

    def attr(self, path, refresh=False):
        self.online()
        if path in ("/", PICK):
            return DIR
        with self.lock:
            item = self.items.get(path)
            epoch = self.epoch
            if not refresh and item and item[0] > time.monotonic():
                return item[1]
        row = self.query("attr", path)
        with self.lock:
            if epoch == self.epoch:
                if len(self.items) > 25000:
                    self.items.clear()
                self.items[path] = (time.monotonic()+TTL, row)
        return row

    def listing(self, path):
        self.online()
        if path == PICK:
            self.online().call("pick")
            self.clear()
            return []
        with self.lock:
            row = self.lists.get(path)
            epoch = self.epoch
            if row and row[0] > time.monotonic():
                return row[1]
        rows, ticket = [], ""
        limit = time.monotonic() + link.TIMEOUT
        while True:
            page = self.query("list", path, ticket=ticket, offset=len(rows))
            rows.extend(page["entries"])
            ticket = page["ticket"]
            if not ticket:
                break
            if time.monotonic() > limit or len(rows) > 20000:
                fail(errno.ETIMEDOUT)
        if path == "/":
            rows.insert(0, (PICK[1:], DIR))
        now = time.monotonic()
        result = []
        with self.lock:
            if len(self.items)+len(rows)>25000:
                self.items.clear()
            for name, row in rows:
                if not name or name in (".", "..") or "/" in name or "\0" in name or len(name.encode())>255:
                    continue
                result.append(name)
                if epoch == self.epoch:
                    self.items[path.rstrip("/")+"/"+name] = (now+TTL, row)
            if len(self.lists) >= 24:
                self.lists.clear()
            if epoch == self.epoch:
                self.lists[path] = (now+(.65 if path=="/" else TTL), result)
        return result

    def get(self, handle):
        self.online()
        with self.lock:
            doc = self.handles.get(handle)
        if doc is None:
            fail(errno.EBADF)
        return doc

    def open(self, path, flags, create=False):
        if path in ("/", PICK):
            fail(errno.EISDIR)
        source = self.online()
        if create:
            try:
                self.attr(path, True)
            except FileNotFoundError:
                pass
            else:
                fail(errno.EEXIST)
            attrs = dict(v="new", n=0)
        else:
            attrs = self.attr(path, True)
            if attrs["d"]:
                fail(errno.EISDIR)
            if attrs["n"] > link.LIMIT:
                fail(errno.EFBIG)
        doc = Document(path, attrs["v"])
        try:
            if create or flags & os.O_TRUNC:
                doc.dirty = True
            else:
                total = attrs["n"]
                offset, until = 0, time.monotonic()+15
                while offset < total or not offset:
                    result = self.query("read", path, offset=offset, v=doc.version)
                    part = base64.b64decode(result["data"], validate=True)
                    if total != result["size"] or offset+len(part)>total or total and not part:
                        fail(errno.EIO)
                    doc.temp.write(part)
                    offset += len(part)
                    if offset == total:
                        break
                    if time.monotonic()>until:
                        fail(errno.ETIMEDOUT)
                doc.temp.flush()
            doc.source, doc.checked = source, time.monotonic()+TTL
            with self.lock:
                if len(self.handles) >= 128:
                    fail(errno.EMFILE)
                self.next_id += 1
                self.handles[self.next_id] = doc
                return self.next_id
        except BaseException:
            doc.temp.close()
            raise

    def read(self, handle, offset, n):
        doc = self.get(handle)
        with doc.lock:
            # Do not serve an old open descriptor across a revocation or a new link
            # without consulting Windows. Uncommitted new documents exist only here.
            conn = self.online()
            if doc.version != "new" and (conn is not doc.source or time.monotonic() >= doc.checked):
                if conn.call("attr", path=doc.name)["v"] != doc.version:
                    fail(errno.ESTALE)
                doc.source, doc.checked = conn, time.monotonic()+TTL
            doc.temp.seek(offset)
            return doc.temp.read(n)

    def write(self, handle, offset, data):
        doc = self.get(handle)
        with doc.lock:
            if doc.failed:
                fail(errno.EIO)
            if offset < 0 or offset+len(data) > link.LIMIT:
                doc.failed = True
                fail(errno.EFBIG)
            doc.temp.seek(offset)
            try:
                count = doc.temp.write(data)
                doc.temp.flush()
            except OSError:
                doc.failed = True
                raise
            doc.dirty = True
            return count

    def commit(self, handle):
        doc = self.get(handle)
        with doc.lock:
            if doc.failed:
                fail(errno.EIO)
            if not doc.dirty:
                return
            doc.temp.seek(0)
            total, ticket, offset = doc.size(), secrets.token_hex(16), 0
            doc.failed = True  # ambiguous disconnect: close must never resubmit the same edit
            until = time.monotonic()+15
            while True:
                block = doc.temp.read(link.CHUNK)
                end = offset+len(block) == total
                if not block and not end:
                    fail(errno.EIO)
                result = self.query("put", doc.name, data=base64.b64encode(block).decode(),
                                    offset=offset, end=end, ticket=ticket, v=doc.version)
                offset += len(block)
                if end:
                    break
                if result["offset"] != offset or time.monotonic()>until:
                    fail(errno.ETIMEDOUT)
            doc.version = result["v"]
            doc.dirty = doc.failed = False
            self.clear()

    def release(self, handle):
        try:
            self.commit(handle)
        finally:
            with self.lock:
                doc = self.handles.pop(handle, None)
            if doc is not None:
                doc.temp.close()

    def truncate(self, path, n, handle=None):
        if not 0 <= n <= link.LIMIT:
            fail(errno.EFBIG)
        key = handle or self.open(path, os.O_RDWR)
        try:
            doc = self.get(key)
            with doc.lock:
                doc.temp.truncate(n)
                doc.dirty = True
        finally:
            if not handle:
                self.release(key)

    def change(self, op, path, new=None, flags=0):
        if path in ("/", PICK) or new in ("/", PICK):
            fail(errno.EACCES)
        if flags not in (0, 1):
            fail(errno.EINVAL)
        with self.lock:
            busy = any(d.name in (path, new) and d.dirty for d in self.handles.values())
        if busy:
            fail(errno.EBUSY)
        data = {} if op=="mkdir" else dict(v=self.attr(path)["v"])
        if new is not None:
            try:
                attrs = self.attr(new)
            except FileNotFoundError:
                attrs = {"v":"new"}
            if flags == 1 and attrs["v"] != "new":
                fail(errno.EEXIST)
            data.update(to=new, dest=attrs["v"])
        try:
            self.query(op, path, **data)
        finally:
            self.clear()

    def close(self):
        self.attach(None)
        with self.lock:
            for doc in self.handles.values():
                doc.temp.close()
            self.handles.clear()


# Ubuntu 24.04 amd64 glibc stat and the public libfuse3 high-level operation table.
# Unsupported architectures fail closed rather than guessing the ABI.
P, S, N, I, U, O = c.c_void_p, c.c_char_p, c.c_size_t, c.c_int, c.c_uint, c.c_int64
class Stat(c.Structure):
    _fields_ = [(k, c.c_uint64) for k in ("dev","ino","nlink")] + [
        (k,U) for k in ("mode","uid","gid","pad")] + [(k,O) for k in
        ("rdev","size","blksize","blocks","atime","ans","mtime","mns","ctime","cns","pad1","pad2","pad3")]


class File(c.Structure):
    _fields_ = [("flags",I),("bits",U),("padding",U),("fh",c.c_uint64)]


FP = c.POINTER(File)
Fill = c.CFUNCTYPE(I, P, S, P, O, I)
FIELDS = ("getattr readlink mknod mkdir unlink rmdir symlink rename link chmod chown truncate open "
          "read write statfs flush release fsync setxattr getxattr listxattr removexattr opendir "
          "readdir releasedir fsyncdir init destroy access create").split()


def run_fuse(drive, mountpoint):
    if (sys.platform != "linux" or platform.machine() != "x86_64" or c.sizeof(Stat)!=144 or
            File.fh.offset!=16 or os.getuid()==0 or os.geteuid()!=os.getuid()):
        raise RuntimeError("unsupported ABI or user")
    lib = c.CDLL("libfuse3.so.3")
    if not 314 <= lib.fuse_version() < 400:
        raise RuntimeError("libfuse3 version")
    table, refs = (P*len(FIELDS))(), []

    def bind(name, types, fn):
        def invoke(*args):
            try:
                path = args[0].decode("utf8") if args[0] else ""
                return fn(path, *args[1:]) or 0
            except OSError as e:
                return -e.errno if e.errno and 0 < e.errno < 256 else -errno.EIO
            except (UnicodeError, ValueError):
                return -errno.EINVAL
            except Exception:
                return -errno.EIO
        cb = c.CFUNCTYPE(I,S,*types)(invoke)
        refs.append(cb)
        table[FIELDS.index(name)] = c.cast(cb,P)

    def getattr_(p, st, fi):
        if fi and fi.contents.fh:
            doc = drive.get(fi.contents.fh)
            row = dict(d=False, n=doc.size(), t=time.time_ns())
        else:
            row = drive.attr(p)
        a = st.contents
        a.uid, a.gid, a.nlink = os.getuid(), os.getgid(), 2 if row["d"] else 1
        a.mode = (stat.S_IFDIR|0o700) if row["d"] else (stat.S_IFREG|0o600)
        a.size, a.blksize, a.blocks = row["n"], 4096, (row["n"]+511)//512
        sec, ns = divmod(row["t"], 10**9)
        a.mtime = a.atime = a.ctime = sec
        a.mns = a.ans = a.cns = ns

    def listing(p, dest, fill, offset, fi, flags):
        entries = [".","..",*drive.listing(p)]
        for i in range(offset,len(entries)):
            if fill(dest, entries[i].encode(), None, i+1, 0):
                break

    def open_(p, fi, create=False):
        fi.contents.fh = drive.open(p, fi.contents.flags, create)
        fi.contents.bits |= 2  # direct_io, no kernel file data left after revocation

    def read(p, buf, length, offset, fi):
        data = drive.read(fi.contents.fh, offset, length)
        c.memmove(buf, data, len(data))
        return len(data)

    bind("getattr",(c.POINTER(Stat),FP),getattr_)
    bind("readdir",(P,Fill,O,FP,I),listing)
    bind("mkdir",(U,),lambda p,m: drive.change("mkdir",p))
    for op in ("unlink","rmdir"):
        bind(op,(),lambda p,op=op: drive.change(op,p))
    bind("rename",(S,U),lambda p,q,flags:drive.change("rename",p,q.decode("utf8"),flags))
    bind("open",(FP,),open_)
    bind("create",(U,FP),lambda p,m,fi:open_(p,fi,True))
    bind("read",(P,N,O,FP),read)
    bind("write",(P,N,O,FP),lambda p,buf,n,off,fi: drive.write(fi.contents.fh,off,c.string_at(buf,n)))
    bind("truncate",(O,FP),lambda p,n,fi: drive.truncate(p,n,fi.contents.fh if fi else None))
    bind("flush",(FP,),lambda p,fi:drive.commit(fi.contents.fh))
    bind("fsync",(I,FP),lambda p,d,fi:drive.commit(fi.contents.fh))
    bind("release",(FP,),lambda p,fi:drive.release(fi.contents.fh))
    args = [b"cvm-folders", b"-f", b"-o",
            b"fsname=ClaudeVM16,default_permissions,auto_unmount,attr_timeout=0.15,entry_timeout=0.15,negative_timeout=0",
            os.fsencode(mountpoint)]
    lib.fuse_main_real.argtypes = (I,c.POINTER(S),P,N,P)
    lib.fuse_main_real.restype = I
    return lib.fuse_main_real(len(args),(S*len(args))(*args),table,c.sizeof(table),None)


def owned_mount(folder):
    # Only ever detach the mount created by this user at this exact path.
    for line in Path("/proc/self/mountinfo").read_text("utf8","replace").splitlines():
        parts = line.split()
        if len(parts) >= 10 and parts[4] == str(folder) and "-" in parts:
            i = parts.index("-")
            return (parts[i+1] in ("fuse", "fuse.cvm-folders") and parts[i+2]=="ClaudeVM16"
                    and "user_id="+str(os.getuid()) in parts[i+3].split(","))
    return False


def receive_files(conn, files, kind, cancelled):
    if not 1 <= len(files) <= (10 if kind == "files" else 1):
        fail(errno.EINVAL)
    # A private, short-lived snapshot. No project, no parent grant, no write-back.
    root = Path(tempfile.mkdtemp(prefix="cvm-upload-", dir=os.environ.get("XDG_RUNTIME_DIR")))
    paths, total = [], 0
    try:
        for i, (name, size) in enumerate(files):
            if (not name or name.startswith(".") or "/" in name or "\\" in name or
                    type(size) is not int or size < 1 or total + size > link.LIMIT):
                fail(errno.EINVAL)
            total += size
            path = root / name
            with path.open("xb") as out:
                for offset in range(0, size, link.CHUNK):
                    if cancelled(0):
                        fail(errno.ECANCELED)
                    data = base64.b64decode(conn.call("selected", index=i, offset=offset), validate=True)
                    if len(data) != min(link.CHUNK, size-offset):
                        fail(errno.EIO)
                    out.write(data)
            path.chmod(0o400)
            paths.append(path)
        cleanup = threading.Timer(900, shutil.rmtree, (root,), {"ignore_errors":True})
        cleanup.daemon = True
        cleanup.start()
        return paths
    except Exception:
        shutil.rmtree(root, ignore_errors=True)
        raise


def pick_paths(drive, folder, kind, cancelled):
    if kind not in ("folder", "file", "files"):
        return []
    conn = drive.online()
    if not conn.call("status", timeout=3).get("enabled"):
        return None
    if not conn.call("choose", kind=kind, timeout=3):
        return []
    try:
        until = time.monotonic()+185
        while not cancelled(.12) and time.monotonic()<until:
            result = conn.call("chosen", timeout=3)
            if result is None:
                continue
            if not result:
                return []
            if kind == "folder":
                key = result["folder"]
                if (not key.startswith("/") or "\\" in key or key == PICK
                        or any(n in ("", ".", "..") for n in key[1:].split("/"))):
                    fail(errno.EINVAL)
                drive.clear()
                if drive.online() is not conn or not drive.attr(key, refresh=True)["d"]:
                    return []
                paths = [folder / key[1:]]
            else:
                paths = receive_files(conn, result["files"], kind, cancelled)
            if drive.online() is conn and not cancelled(0) and conn.call("status")["enabled"]:
                return paths
            return []
        return []
    finally:
        with contextlib.suppress(OSError):
            conn.call("dismiss", timeout=3)


def picker_loop(owner, alive):
    # Only a same-uid session portal can request a verb. No TCP listener and
    # no new cross-VM port. The paired drive connection remains the authority.
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as server:
        server.bind("\0cvm-filechooser-" + str(os.getuid()))
        server.listen(1)
        server.settimeout(.5)
        while alive():
            try:
                peer, _ = server.accept()
            except socket.timeout:
                continue
            with peer:
                try:
                    if struct.unpack("3i",peer.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]!=os.getuid():
                        continue
                    peer.settimeout(1)
                    kind = peer.recv(16).decode("ascii")
                    if not owned_mount(owner.folder):
                        peer.send(b"null")
                        continue
                    paths = pick_paths(owner.drive, owner.folder, kind, lambda s: select.select([peer],[],[],s)[0])
                    uris = None if paths is None else [path.as_uri() for path in paths]
                    peer.send(json.dumps(uris).encode("ascii"))
                except (OSError, ValueError, KeyError, TypeError):
                    # EOF lets the portal select its local backend.
                    continue


class Supervisor:
    def __init__(self, folder):
        self.folder = folder
        self.drive = Drive()
        self.thread = None

    def admit(self, conn):
        if self.thread and self.thread.is_alive():
            self.drive.attach(conn)
            return
        if owned_mount(self.folder):
            self.stop()
        self.folder.mkdir(exist_ok=True, mode=0o700)
        st = self.folder.lstat()
        if (not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode & 0o077
                or self.folder.resolve()!=self.folder or any(self.folder.iterdir())):
            fail(errno.EACCES)
        self.drive = Drive()
        self.drive.attach(conn)
        self.thread = threading.Thread(target=run_fuse, args=(self.drive,self.folder), daemon=True)
        self.thread.start()

    def stop(self):
        self.drive.attach(None)
        for _ in range(5):
            if owned_mount(self.folder):
                subprocess.run(["/usr/bin/fusermount3","-uz",str(self.folder)],timeout=3,check=False,
                               stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                break
            if not self.thread or not self.thread.is_alive():
                break
            time.sleep(.08)
        if self.thread:
            self.thread.join(1)
        self.drive.close()


def picker_revision():
    try:
        marker = Path("/var/lib/cvm-picker-v1").read_text("ascii")
        if re.fullmatch("[a-f0-9]{64}", marker) and all(Path(p).is_file() for p in (
                "/usr/share/xdg-desktop-portal/portals/cvm.portal",
                "/usr/share/dbus-1/services/org.freedesktop.impl.portal.desktop.cvm.service",
                "/etc/xdg/xdg-desktop-portal/portals.conf", "/opt/cvm/picker_portal.py")):
            return marker
    except (OSError, UnicodeError):
        pass
    return ""


def supervise(server, key, folder, alive):
    owner = Supervisor(folder)
    if server.family == socket.AF_VSOCK:
        threading.Thread(target=picker_loop,args=(owner,alive),daemon=True).start()
    server.settimeout(.65)
    lost = None
    try:
        while alive():
            if lost is not None and time.monotonic()-lost >= 8:
                owner.stop()
                lost = None
            try:
                sock, address = server.accept()
            except socket.timeout:
                continue
            conn = None
            try:
                if server.family == socket.AF_VSOCK and address[0] != socket.VMADDR_CID_HOST:
                    continue
                conn = link.Calls(sock, key)
                enabled = None
                revision = picker_revision()
                while alive() and not conn.closed.is_set():
                    state = conn.call("status", timeout=3, **({"picker": revision} if revision else {}))
                    revision = ""
                    if state.get("enabled") is True:
                        if enabled is not True or not owner.thread.is_alive():
                            owner.admit(conn)
                        enabled, lost = True, None
                    else:
                        if enabled is not False:
                            owner.stop()
                        enabled, lost = False, None
                    conn.closed.wait(.7)
            except (OSError, EOFError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
                pass
            finally:
                if conn:
                    conn.close()
                sock.close()
                if owner.thread and owner.thread.is_alive() and lost is None:
                    lost = time.monotonic()
    finally:
        owner.stop()


def main():
    import fcntl
    import pwd
    if os.getuid()==0 or os.geteuid()!=os.getuid() or pwd.getpwuid(os.getuid()).pw_name!="claude":
        return
    home = Path("/home/claude")
    if (Path.home()!=home or BASE!=home/".local/share/cvm-hostfiles" or home.resolve()!=home or
            BASE.stat().st_uid!=os.getuid() or (BASE/"bridge.py").is_symlink()):
        return
    os.umask(0o077)
    parent = os.getppid()
    with (BASE/"drive_mount.py").open("rb") as marker:
        # During helper updates the previous session can still be unmounting.
        for retry in range(13):
            try:
                fcntl.flock(marker, fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if retry==12 or os.getppid()!=parent:
                    return
                time.sleep(.25)
        match = re.search(rb'KEY=bytes\.fromhex\("([0-9a-f]{64})"\)',(BASE/"bridge.py").read_bytes())
        if not match:
            return
        key = bytes.fromhex(match[1].decode("ascii"))
        with socket.socket(socket.AF_VSOCK,socket.SOCK_STREAM) as server:
            for i in range(12):
                try:
                    server.bind((socket.VMADDR_CID_ANY,link.PORT))
                    break
                except OSError as e:
                    if e.errno!=errno.EADDRINUSE or i==11:
                        raise
                    time.sleep(.4)
            server.listen(2)
            supervise(server,key,home/"我的电脑",lambda:parent>1 and os.getppid()==parent)


if __name__=="__main__":
    main()
