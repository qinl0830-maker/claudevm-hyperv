"""Run only in the disposable, signed-out, zero-NIC desktop fixture.
Pass the installed chooser the real X parent, never synthesize a Claude click.
"""
import base64
import contextlib
import os
from pathlib import Path
import socket
import sys

HERE = Path(__file__).resolve().parent
if (HERE/'dev/drive_mount.py').is_file():
    sys.path.insert(0,str(HERE))
else:
    sys.path[:0] = [str(HERE.parents[1]/'src/Claude-HostFiles'), str(HERE.parents[1]/'src/Claude-HyperV/workstation')]
import threading
import time
from urllib.parse import unquote, urlsplit
from Xlib import X,display
from gi.repository import Gio,GLib
from dev import drive_mount as m, drive_link as wire
from picker_portal import claude_window, FRONT, PATH

if os.getuid()==0 or os.listdir("/sys/class/net")!=["lo"] or os.environ.get("CVM_PICKER_FIXTURE")!="1":
    raise SystemExit("requires isolated signed-out picker fixture")
d=display.Display()
w=next(w for w in d.screen().root.query_tree().children if w.get_attributes().map_state==X.IsViewable
       and "com.anthropic.Claude" in (w.get_wm_class() or ()))
parent="x11:%x"%w.id
assert claude_window("",parent)
seen=[]
enabled=True
mode="ready"
folder=Path.home()/"我的电脑"
attrs=dict(d=True,n=0,t=0,v="folder")
def endpoint(row):
    op=row["op"]
    if op=="status":
        return dict(enabled=enabled)
    if op=="choose":
        assert set(row)=={"op","kind"}
        seen.append(row["kind"])
        return True
    if op=="chosen":
        if mode=="wait":return None
        if mode=="cancel":return {}
        if seen[-1]=="folder":return dict(folder="/新资料")
        return dict(files=[["附件 %d.txt"%i,5] for i in range(2 if seen[-1]=="files" else 1)])
    if op=="selected":
        return base64.b64encode(b"demo"+str(row["index"]).encode()).decode()
    if op=="dismiss":return True
    if op=="attr" and row["path"]=="/新资料":return attrs
    if op=="list":
        return dict(entries=[["新资料",attrs]] if seen else [],ticket="")
    raise FileNotFoundError(2,"fixture")
a,b=socket.socketpair()
key=os.urandom(32)
def serve():
    with contextlib.suppress(OSError, EOFError):
        wire.serve(wire.Stream(b),key,endpoint)
threading.Thread(target=serve,daemon=True).start()
conn=wire.Calls(a,key)
owner=m.Supervisor(folder)
assert not folder.exists() and not m.owned_mount(folder)
owner.admit(conn)
for _ in range(50):
    if m.owned_mount(folder):break
    time.sleep(.1)
assert m.owned_mount(folder)
assert os.listdir(folder)==[m.PICK[1:]]
threading.Thread(target=m.picker_loop,args=(owner,lambda:True),daemon=True).start()
time.sleep(.2)
bus=Gio.bus_get_sync(Gio.BusType.SESSION,None)
def request(kind,local=False,close=False):
    loop=GLib.MainLoop()
    reply=[]
    opts=dict(directory=GLib.Variant("b",kind=="folder"),multiple=GLib.Variant("b",kind=="files"))
    def answer(bus,sender,path,interface,signal,args):
        reply.append(args.unpack())
        loop.quit()
    sub=bus.signal_subscribe(FRONT,"org.freedesktop.portal.Request","Response",None,None,
                             Gio.DBusSignalFlags.NONE,answer)
    handle=bus.call_sync(FRONT,PATH,"org.freedesktop.portal.FileChooser","OpenFile",
                         GLib.Variant("(ssa{sv})",(parent,"NoPath",opts)),None,Gio.DBusCallFlags.NONE,7000,None).unpack()[0]
    def stop():
        loop.quit()
        return False
    safety=GLib.timeout_add(5400,stop)
    def abort():
        windows=[x.get_wm_class() for x in d.screen().root.query_tree().children
                 if x.get_attributes().map_state==X.IsViewable]
        print("LOCAL" if local else "CLOSE",windows)
        assert any("portal" in str(c).lower() for c in windows)==local
        bus.call_sync(FRONT,handle,"org.freedesktop.portal.Request","Close",None,None,
                      Gio.DBusCallFlags.NONE,3000,None)
        reply.append(("closed",{}))
        loop.quit()
        return False
    if local or close:
        GLib.timeout_add(1800,abort)
    loop.run()
    bus.signal_unsubscribe(sub)
    assert reply, "portal timeout"
    GLib.source_remove(safety)
    code,meta=reply[0]
    print("PORTAL",kind,code,seen)
    if local or close:
        assert code=="closed"
        time.sleep(.3)
        return
    assert not any("portal" in str(x.get_wm_class()).lower() for x in d.screen().root.query_tree().children
                   if x.get_attributes().map_state==X.IsViewable)
    assert code==(1 if mode=="cancel" else 0)
    files=[Path(unquote(urlsplit(x).path)) for x in meta.get("uris",[])]
    if code==1:assert not files
    elif kind=="folder":
        assert files==[folder/"新资料"] and files[0].is_dir()
        assert os.listdir(folder)==[m.PICK[1:],"新资料"]
    else:
        assert len(files)==(2 if kind=="files" else 1)
        for i,path in enumerate(files):
            assert path.read_bytes()==b"demo"+str(i).encode() and path.stat().st_mode&0o777==0o400
try:
    for k in ("folder","file","files"):request(k)
    mode="cancel"
    request("file")
    mode="wait"
    request("folder",close=True)
    enabled=False
    request("folder",local=True)
    conn.close()
    request("file",local=True)
    assert seen==["folder","file","files","file","folder"]
    print("PASS Portal 7")
finally:
    owner.stop()
    conn.close()
    if not m.owned_mount(folder):
        folder.rmdir()
