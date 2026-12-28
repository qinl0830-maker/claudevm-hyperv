"""Ordinary-user FileChooser backend for the paired Cinnamon workstation.

The distribution portal owns org.freedesktop.portal.Desktop. Only its OpenFile
requests for Claude's X11 window can reach the mount helper. Never forward the
title, path, filters, options, app ID or request handle to Windows.
"""
import json
import os
from pathlib import Path
import re
import socket
import struct
import threading
from urllib.parse import urlsplit

from gi.repository import Gio, GLib

PATH = "/org/freedesktop/portal/desktop"
FRONT = "org.freedesktop.portal.Desktop"
IFACE = "org.freedesktop.impl.portal.FileChooser"
REQUEST = "org.freedesktop.impl.portal.Request"
GTK = "org.freedesktop.impl.portal.desktop.gtk"
NAME = "org.freedesktop.impl.portal.desktop.cvm"
METHODS = ("OpenFile", "SaveFile", "SaveFiles")
XML = ('<node><interface name="'+IFACE+'"><property name="version" type="u" access="read"/>' +
       ''.join('<method name="'+name+'">'+
               ''.join('<arg type="'+sig+'" direction="in"/>' for sig in ("o","s","s","s","a{sv}"))+
               '<arg type="u" direction="out"/><arg type="a{sv}" direction="out"/></method>'
               for name in METHODS) +
       '</interface><interface name="'+REQUEST+'"><method name="Close"/></interface></node>')
NODE = Gio.DBusNodeInfo.new_for_xml(XML)
REPLY = GLib.VariantType.new("(ua{sv})")


def claude_window(app, parent):
    if app and app.lower() not in ("com.anthropic.claude", "claude-desktop"):
        return False
    from Xlib import display, X
    d = display.Display()
    try:
        def prop(w, name):
            v = w.get_full_property(d.intern_atom(name), X.AnyPropertyType)
            return v.value[0] if v and len(v.value) else 0
        if re.fullmatch(r"x11:(?:0x)?[a-fA-F0-9]{1,8}", parent):
            xid = int(parent[4:], 16)
        elif not parent:
            xid = prop(d.screen().root, "_NET_ACTIVE_WINDOW")
        else:
            return False
        if not xid:
            return False
        window = d.create_resource_object("window", xid)
        pid = prop(window, "_NET_WM_PID")
        return (bool(pid) and window.get_attributes().map_state == X.IsViewable
                and "com.anthropic.Claude" in (window.get_wm_class() or ())
                and os.path.samefile("/proc/%s/exe" % pid, "/usr/bin/claude-desktop"))
    finally:
        d.close()


def response(code, uris=None):
    results = {"uris":GLib.Variant("as", uris)} if uris else {}
    return GLib.Variant("(ua{sv})", (code, results))


class Job:
    def __init__(self, portal, sender, method, args, invocation):
        self.portal, self.sender, self.method = portal, sender, method
        self.args, self.invocation = args, invocation
        self.handle = args.get_child_value(0).get_string()
        self.peer = None
        self.local = False
        self.finished = False
        self.reg = portal.bus.register_object(self.handle, NODE.interfaces[1], self.close, None, None)
        portal.pending[self.handle] = self

    def finish(self, result):
        if not self.finished:
            self.finished = True
            self.portal.bus.unregister_object(self.reg)
            self.portal.pending.pop(self.handle, None)
            self.invocation.return_value(result)
        return False

    def close(self, bus, sender, path, interface, name, args, invocation):
        if sender != self.sender:
            invocation.return_dbus_error("org.freedesktop.DBus.Error.AccessDenied", "request owner")
            return
        if self.local:
            bus.call(GTK, self.handle, REQUEST, "Close", None, None, Gio.DBusCallFlags.NONE, 2000, None, None)
        if self.peer:
            try:
                self.peer.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.finish(response(1))
        invocation.return_value(None)

    def fallback(self):
        if not self.finished and not self.local:
            self.local = True
            self.portal.bus.call(GTK, PATH, IFACE, self.method, self.args, REPLY,
                                 Gio.DBusCallFlags.NONE, 300000, None, self.complete)
        return False

    def complete(self, bus, result):
        try:
            self.finish(bus.call_finish(result))
        except GLib.Error:
            self.finish(response(2))

    def run(self):
        try:
            _, app, parent, _, options = self.args.unpack()
            folder, multiple = options.get("directory", False), options.get("multiple", False)
            if (self.method != "OpenFile" or options.get("choices")
                    or not claude_window(app, parent)):
                GLib.idle_add(self.fallback)
                return
            kind = b"folder" if folder else (b"files" if multiple else b"file")
            with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
                self.peer = peer
                peer.settimeout(2)
                peer.connect("\0cvm-filechooser-" + str(os.getuid()))
                if struct.unpack("3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1] != os.getuid():
                    raise ValueError("uid")
                if self.finished:
                    return
                peer.send(kind)
                peer.settimeout(195)
                uris = json.loads(peer.recv(65536))
            if uris is None:
                GLib.idle_add(self.fallback)
                return
            if (not isinstance(uris, list) or len(uris) > (10 if kind == b"files" else 1)
                    or any(not u.startswith("file:///") or urlsplit(u).netloc for u in uris)):
                GLib.idle_add(self.finish, response(2))
                return
            GLib.idle_add(self.finish, response(0, uris) if uris else response(1))
        except Exception:
            # Fail open only to the workstation's ordinary local dialog.
            GLib.idle_add(self.fallback)


class Portal:
    def __init__(self, bus):
        self.bus = bus
        self.pending = {}
        self.reg = bus.register_object(PATH, NODE.interfaces[0], self.receive,
                                       lambda *args: GLib.Variant("u", 3), None)

    def receive(self, bus, sender, path, interface, name, args, invocation):
        try:
            owner = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                  "GetNameOwner", GLib.Variant("(s)", (FRONT,)), None,
                                  Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
            if sender != owner:
                invocation.return_dbus_error("org.freedesktop.DBus.Error.AccessDenied", "portal only")
                return
            if len(self.pending) >= 8 or args.get_child_value(0).get_string() in self.pending:
                invocation.return_value(response(1))
                return
            job = Job(self, sender, name, args, invocation)
            threading.Thread(target=job.run, daemon=True).start()
        except GLib.Error:
            invocation.return_value(response(2))


if __name__ == "__main__" and os.geteuid() != 0:
    loop = GLib.MainLoop()
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    backend = Portal(bus)
    Gio.bus_own_name_on_connection(bus, NAME, Gio.BusNameOwnerFlags.NONE, None, lambda *_: loop.quit())
    loop.run()
