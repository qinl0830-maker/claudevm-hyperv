"""Actual Linux FUSE calls, local paired transport. The Windows side is a dictionary in this test."""
import base64
import errno
import hashlib
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE if (HERE/"drive_mount.py").is_file() else HERE.parents[1]/"src/Claude-HostFiles/dev"))
import drive_mount as m
import drive_link as link


def report(line):
    print("CVM16X "+line, flush=True)


def run(picked=None):
    assert os.getuid() != 0
    data = {"/Documents/A.txt":b"original"}
    requests = []
    def attr(name):
        if name=="/Documents":
            return m.DIR
        if name not in data:
            raise FileNotFoundError(errno.ENOENT,"absent")
        return dict(n=len(data[name]), d=False, t=time.time_ns(), v=hashlib.sha256(data[name]).hexdigest())
    def route(row):
        op,path = row["op"],row.get("path")
        requests.append(op)
        if op=="list":
            names = ["Documents"] if path=="/" else [p.rsplit("/",1)[1] for p in data]
            return dict(ticket="",entries=[[n,attr(path.rstrip("/")+"/"+n)] for n in names])
        if op=="attr":
            return attr(path)
        if op=="read":
            return dict(data=base64.b64encode(data[path]).decode(),size=len(data[path]))
        if op=="put":
            old = attr(path)["v"] if path in data else "new"
            if old!=row["v"]:
                raise OSError(errno.EAGAIN, "stale")
            assert row["end"]
            data[path]=base64.b64decode(row["data"])
            return attr(path)
        if op=="rename":
            data[row["to"]]=data.pop(path)
            return True
        if op=="unlink":
            del data[path]
            return True
        raise ValueError()
    def attach():
        a,b=socket.socketpair()
        def host():
            try:
                with a:link.serve(link.Stream(a), key, route)
            except (OSError, EOFError):
                pass
        threading.Thread(target=host,daemon=True).start()
        return link.Calls(b, key)

    key = secrets.token_bytes(32)
    with tempfile.TemporaryDirectory() as folder:
        d=m.Drive()
        ch=attach()
        d.attach(ch)
        t=threading.Thread(target=m.run_fuse,args=(d,folder),daemon=True)
        t.start()
        root=Path(folder)
        try:
            for _ in range(100):
                if os.path.ismount(root):break
                time.sleep(.04)
            assert os.path.ismount(folder)
            report("PASS real-fuse-mount")
            p=root/"Documents"/"A.txt"
            assert "Documents" in os.listdir(root)
            assert p.read_bytes()==b"original"
            report("PASS read")
            if picked:
                picked(p.parent,data)
                requests.clear()
            with p.open("wb") as stream:
                stream.write("新内容".encode())
                stream.flush()
                assert data["/Documents/A.txt"]==b"original"
            assert data["/Documents/A.txt"]=="新内容".encode()
            report("PASS no-early-write")
            assert requests.count("put")==1
            q=p.with_suffix(".part")
            q.write_bytes(b"sample")
            q.replace(p)
            assert p.read_bytes()==b"sample" and not q.exists()
            report("PASS rename-after-close")
            ch.close()
            try:p.read_bytes()
            except OSError:pass
            else:raise AssertionError("silent read while offline")
            ch=attach();d.attach(ch)
            assert p.read_bytes()==b"sample"
            report("PASS reconnect")
            with p.open("r+b") as file:
                file.write(b"X")
                file.flush()
                data["/Documents/A.txt"]=b"edited"
                try:file.close()
                except OSError:pass
                else:raise AssertionError("conflict")
            assert p.read_bytes()==b"edited"
            report("PASS conflict")
            p.unlink()
            assert not data
            report("PASS remove")
        finally:
            if os.path.ismount(folder):
                import subprocess
                subprocess.run(["/usr/bin/fusermount3","-uz",folder],check=True,timeout=5)
                t.join(5)
            ch.close()
        assert not os.path.ismount(folder)
        report("PASS unmounted")


def test_modes():
    import contextlib
    import subprocess
    key=secrets.token_bytes(32)
    stop,standard=threading.Event(),threading.Event()
    paused,waiting,resume,picked=(threading.Event() for _ in range(4))
    def host(sock):
        try:
            with sock:
                def route(r):
                    if paused.is_set():
                        waiting.set()
                        resume.wait(14)
                    if r["op"]=="status":
                        return dict(enabled=standard.is_set())
                    if r["op"]=="pick":
                        picked.set()
                        return True
                    if r["op"]=="list":
                        entries=[["授权",m.DIR]]
                        if picked.is_set():entries.append(["第二个项目",m.DIR])
                        return dict(entries=entries,ticket="")
                    raise ValueError()
                link.serve(link.Stream(sock),key,route)
        except (OSError, EOFError):
            pass
    def until(test):
        for _ in range(100):
            if test():return
            time.sleep(.05)
        raise RuntimeError("state timeout")
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)/"我的电脑"
        path=str(Path(temp)/"vr")
        server=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        server.bind(path);server.listen(2)
        worker=threading.Thread(target=m.supervise,args=(server,key,root,lambda:not stop.is_set()),daemon=True)
        worker.start()
        def connect():
            s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
            s.connect(path)
            threading.Thread(target=host,args=(s,),daemon=True).start()
            return s
        try:
            ch=connect()
            time.sleep(1.0)
            assert not os.path.ismount(root)
            report("PASS strict-no-mount")
            for i in range(3):
                standard.set()
                until(lambda:m.owned_mount(root))
                assert "授权" in os.listdir(root)
                ch.shutdown(socket.SHUT_RDWR)
                time.sleep(.13)
                ch=connect()
                until(lambda:ready(root))
                standard.clear()
                until(lambda:not os.path.ismount(root))
                report("PASS reconnect-and-unmount-"+str(i))
            standard.set()
            until(lambda:m.owned_mount(root))
            ch.shutdown(socket.SHUT_RDWR)
            time.sleep(.3)
            start=time.monotonic()
            try:os.listdir(root)
            except OSError:pass
            else:raise AssertionError("must disconnect")
            assert time.monotonic()-start<2
            report("PASS unavailable-bounded")
            # The channel is still open, but Windows stops answering, as on sleep.
            ch=connect()
            until(lambda:ready(root))
            assert os.listdir(root/m.PICK.lstrip("/"))==[]
            until(lambda:"第二个项目" in os.listdir(root))
            report("PASS selected-folder-refresh")
            time.sleep(.8)
            paused.set()
            start=time.monotonic()
            try:os.listdir(root)
            except OSError:pass
            else:raise AssertionError("hung host must not return stale entries")
            elapsed=time.monotonic()-start
            assert waiting.is_set() and elapsed<link.TIMEOUT+1.2
            report("PASS silent-host-bound-ms="+str(round(1000*elapsed)))
            paused.clear()
            resume.set()
            ch=connect()
            until(lambda:ready(root))
            assert "第二个项目" in os.listdir(root)
            report("PASS reconnected-after-silence")
        finally:
            stop.set()
            resume.set()
            worker.join(5)
            server.close()
            if os.path.ismount(root):
                subprocess.run(["/usr/bin/fusermount3","-uz",str(root)],timeout=3)
        assert not worker.is_alive()
        report("PASS supervisor-stopped")


def ready(root):
    try:return "授权" in os.listdir(root)
    except OSError:return False


if __name__=="__main__":
    run()
    test_modes()
