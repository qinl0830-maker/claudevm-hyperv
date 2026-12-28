"""Smallest possible window manager for a private test display: focuses each new window like a real desktop."""
from Xlib import X, Xatom, display, protocol
d = display.Display(); r = d.screen().root; A = d.intern_atom
chk = r.create_window(0, 0, 1, 1, 0, d.screen().root_depth)
for w in (r, chk): w.change_property(A('_NET_SUPPORTING_WM_CHECK'), Xatom.WINDOW, 32, [chk.id])
chk.change_property(A('_NET_WM_NAME'), A('UTF8_STRING'), 8, b'tiny')
r.change_property(A('_NET_SUPPORTED'), Xatom.ATOM, 32, [A('_NET_ACTIVE_WINDOW'), A('_NET_SUPPORTING_WM_CHECK'), A('_NET_WM_STATE'), A('_NET_WM_STATE_FOCUSED')])
r.change_attributes(event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask); d.sync()
def focus(w):
    w.change_property(A('WM_STATE'), A('WM_STATE'), 32, [1, 0]); w.change_property(A('_NET_WM_STATE'), Xatom.ATOM, 32, [A('_NET_WM_STATE_FOCUSED')])
    r.change_property(A('_NET_ACTIVE_WINDOW'), Xatom.WINDOW, 32, [w.id]); w.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    if A('WM_TAKE_FOCUS') in (w.get_wm_protocols() or []):
        w.send_event(protocol.event.ClientMessage(window=w, client_type=A('WM_PROTOCOLS'), data=(32, [A('WM_TAKE_FOCUS'), 0, 0, 0, 0])))
    d.flush()
d.set_error_handler(lambda *_: None)
while True:
    e = d.next_event()
    if e.type == X.MapRequest: e.window.map(); d.sync(); focus(e.window)
    elif e.type == X.ConfigureRequest: e.window.configure(**{k: getattr(e, k) for k, b in (('x', 1), ('y', 2), ('width', 4), ('height', 8)) if e.value_mask & b}); d.flush()
    elif e.type == X.ClientMessage and e.client_type == A('_NET_ACTIVE_WINDOW'): focus(e.window)
