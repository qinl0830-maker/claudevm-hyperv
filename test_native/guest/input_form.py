import gi,json,sys;gi.require_version('Gtk','3.0')
from gi.repository import Gtk,GLib
w=Gtk.Window(title='t');b=Gtk.Box(orientation=1);w.add(b);box={}
for n in ('a','b','pw'):
    e=box[n]=Gtk.Entry();b.add(e)
    e.connect('changed',lambda x,n=n:print(n,json.dumps(x.get_text()),flush=True));e.connect('activate',lambda x,n=n:print('SUBMIT',flush=True))
box['pw'].set_visibility(False);box['pw'].set_input_purpose(Gtk.InputPurpose.PASSWORD)
w.set_default_size(500,120);w.move(40,60);w.show_all();w.present();box['a'].grab_focus()
if sys.argv[1:]==['--self-xid']:
    from gi.repository import GdkX11
    print(w.get_window().get_xid(),flush=True)
else:print('ready',flush=True)
def cmd(ch,_):
    line=sys.stdin.readline()
    if not line:Gtk.main_quit();return False
    line=line.strip()
    if line in box:box[line].grab_focus();print('focus',line,flush=True)
    elif line=='end_a':box['a'].set_position(-1);print('at-end',flush=True)
    elif line=='clear':[e.set_text('') for e in box.values()]
    return True
GLib.io_add_watch(sys.stdin,GLib.IO_IN,cmd);Gtk.main()
