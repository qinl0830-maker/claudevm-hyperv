"""Synthetic EWMH windows on a private Xorg :96 in an offline test VM.

Only the executable identity of our two fake windows is substituted. The production
code reads real X11 attributes and sends its own activation message. No account,
browser, Claude process, clipboard, key event or mouse event is involved.
"""
import os
from pathlib import Path
import sys
from unittest.mock import patch


def run():
    if (sys.flags.optimize or os.environ.get("DISPLAY") != ":96"
            or set(os.listdir("/sys/class/net")) != {"lo"}):
        raise SystemExit("Requires private :96, normal assertions and zero network adapters.")
    from Xlib import X, Xatom, display
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src/Claude-HostFiles/view"))
    import claude_window as view
    d=display.Display()
    root=d.screen().root
    atom=d.intern_atom
    stack=atom("_NET_CLIENT_LIST_STACKING")
    active=atom("_NET_ACTIVE_WINDOW")
    if root.query_tree().children or root.get_full_property(stack,Xatom.WINDOW) is not None:
        raise SystemExit("Display already in use.")
    root.change_attributes(event_mask=X.SubstructureNotifyMask)

    def title(w,text):
        w.change_property(atom("_NET_WM_NAME"),atom("UTF8_STRING"),8,text.encode("utf8"))
        d.sync()

    def create(name,width):
        w=root.create_window(10,10,width,540,0,d.screen().root_depth,
                             X.InputOutput,X.CopyFromParent,background_pixel=d.screen().white_pixel)
        w.set_wm_class("claude","Claude")
        w.change_property(atom("_NET_WM_PID"),Xatom.CARDINAL,32,[os.getpid()])
        title(w,name)
        w.map()
        return w

    main=create("Claude",960)
    popup=create("授权 Claude",480)
    root.change_property(stack,Xatom.WINDOW,32,[popup.id,main.id])
    root.change_property(active,Xatom.WINDOW,32,[main.id])
    d.sync()
    ui=view.Screen()
    together=view.Together.__new__(view.Together)
    together.ui=ui

    def events():
        ui.x.XSync(ui.d,0)
        d.sync()
        changes=[]
        while d.pending_events():
            event=d.next_event()
            if event.type==X.ClientMessage:
                changes.append((event.window.id,event.client_type))
        return changes

    try:
        assert not view.prompts(ui.clients(),hidden=True)
        assert together.approval()=="absent" and not events()
        with patch.object(view,"desktop_exe",lambda pid: pid==os.getpid()):
            rows=ui.clients()
            assert [r["id"] for r in view.prompts(rows)]==[popup.id]
            assert view.choose(rows) is None and "授权" not in str(rows)
            assert ui.act(b"O")==b"Y" and events()==[(popup.id,active)]
            popup.unmap()
            d.sync()
            assert view.choose(ui.clients())["id"]==main.id
            assert together.approval()=="found" and events()==[(popup.id,active)]
            title(popup,"授权 Claude - unexpected")
            assert together.approval()=="absent" and not events()
            title(popup,"Approve Claude")
            popup.map()
            d.sync()
            assert together.approval()=="found" and events()==[(popup.id,active)]
            main.configure(width=480)
            title(main,"Authorize Claude")
            assert together.approval()=="absent" and ui.act(b"O")==b"F" and not events()
        print("PASS private X11: owner, foreground, hidden, title, ambiguous, no maximize")
    finally:
        root.delete_property(stack)
        root.delete_property(active)
        main.destroy()
        popup.destroy()
        d.sync()
        d.close()


if __name__=="__main__":
    run()
