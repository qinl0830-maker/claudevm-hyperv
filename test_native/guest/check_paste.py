"""The workstation's paste helper with real windows, the real clipboard and real key presses on a private display.

  private_display.sh <folder> <display> python3 check_paste.py <ctrl_v.py> <folder>
The Hyper-V socket is replaced by an ordinary local one and the pairing key is made up. The daily desktop is not used.
"""
import ctypes, hashlib, hmac, importlib.util, json, os, secrets, shutil, socket, struct, subprocess, sys, tempfile, threading, time
from pathlib import Path
import gi
gi.require_version('Gtk', '3.0'); gi.require_version('Gdk', '3.0')
from gi.repository import Gtk, Gdk, GLib
if os.environ.get('DISPLAY') in (None, ':10', ':0'): raise SystemExit('private display only')
HERE = Path(__file__).resolve().parent; BASE = Path(sys.argv[2]).resolve(); BASE.mkdir(parents=True, exist_ok=True)
KEY = secrets.token_bytes(32); (BASE / 'bridge.py').write_text('KEY=bytes.fromhex("%s")\n' % KEY.hex())
spec = importlib.util.spec_from_file_location('ctrl_v_test', sys.argv[1]); helper = importlib.util.module_from_spec(spec); spec.loader.exec_module(helper)
DOOR = tempfile.mkdtemp(prefix='cvm-') + '/door'  # a local address has to be short
class Local:
    """The socket module, with one local address in place of the Hyper-V one."""
    AF_VSOCK, VMADDR_CID_ANY = -1, 0
    def __getattr__(self, name): return getattr(socket, name)
    def socket(self, family, kind):
        s = socket.socket(socket.AF_UNIX, kind); bind = s.bind
        class Door:
            def __getattr__(self, n): return getattr(s, n)
            def bind(self, _): bind(DOOR)
        return Door()
helper.socket = Local()
passed = failed = 0
def check(name, good, more=''):
    global passed, failed
    if good: passed += 1
    else: failed += 1
    print('PASS' if good else 'FAIL', name, more, flush=True)
# ---- a window that takes pasted things like a chat box does ----
wm = subprocess.Popen([sys.executable, str(HERE / 'input_wm.py')]); time.sleep(.4)
got = []
def window(title, name):
    w = Gtk.Window(title=title); w.set_wmclass(name, name); w.set_default_size(400, 90); area = Gtk.TextView(); w.add(area)
    def key(_w, e):
        if not (e.state & Gdk.ModifierType.CONTROL_MASK and Gdk.keyval_to_lower(e.keyval) == Gdk.KEY_v): return False
        board = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        for kind in ('image/png', 'text/uri-list', 'UTF8_STRING'):
            data = board.wait_for_contents(Gdk.Atom.intern(kind, False))
            if data and data.get_data(): got.append((name, kind, data.get_data())); break
        else: got.append((name, 'nothing', b''))
        return True
    w.connect('key-press-event', key); w.show_all(); w.present(); return w
claude = window('Claude', 'claude')
def ui(fn):
    done = threading.Event(); out = []
    GLib.idle_add(lambda: (out.append(fn()), done.set()) and False); done.wait(5); return out[0] if out else None
# ---- the Windows side: the same bytes as clipboard/paste_host.py ----
k = hmac.digest(KEY, b'cvm/attachment/1', 'sha256'); mac = lambda b: hmac.digest(k, b, 'sha256')
def readn(s, n):
    b = b''
    while len(b) < n:
        part = s.recv(n - len(b))
        if not part: raise EOFError
        b += part
    return b
def send(body, slow=0, cut=False, during=None):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(8); s.connect(DOOR); a = os.urandom(32); s.sendall(a); challenge = a + readn(s, 32); flag = readn(s, 1)
        assert readn(s, 32) == mac(b'guest' + challenge + flag)
        if flag != b'Y': return 'unfocused'
        s.sendall(struct.pack('!I', len(body)) + body[:10])
        if during: during()
        time.sleep(slow)
        if cut: return 'cut'
        digest = hashlib.sha256(body).digest(); s.sendall(body[10:] + mac(b'body' + challenge + digest))
        answer = readn(s, 1); assert readn(s, 32) == mac(b'done' + challenge + digest + answer); return answer.decode()
PNG = lambda mark: b'I\x89PNG\r\n\x1a\n' + mark
def files(**all):
    body = b'F' + bytes([len(all)])
    for n, d in all.items(): n = n.replace('_', '.').encode(); body += struct.pack('!IH', len(d), len(n)) + n + d
    return body
from Xlib import X, XK, display
from Xlib.ext import xtest
d = display.Display(); code = lambda n: d.keysym_to_keycode(XK.string_to_keysym(n))
def press():
    for n, way in (('Control_L', X.KeyPress), ('v', X.KeyPress), ('v', X.KeyRelease), ('Control_L', X.KeyRelease)): xtest.fake_input(d, way, code(n)); d.sync(); time.sleep(.01)
def since(n, wait=1.0): time.sleep(wait); return [(a, b, bytes(c)) for a, b, c in got[n:]]
def run():
    global got
    try:
        time.sleep(.8); n = len(got)
        answer = send(b'T' + '一段文字'.encode()); now = since(n, .5)
        check('文字粘贴一次', answer == 'K' and now == [('claude', 'UTF8_STRING', '一段文字'.encode())], (answer, now) if len(now) != 1 else '')
        n = len(got); answer = send(PNG(b'first')); now = since(n, .5)
        check('图片粘贴一次', answer == 'K' and [x[1:] for x in now] == [('image/png', PNG(b'first')[1:])])
        n = len(got); answer = send(files(报告_docx=b'PK-one', 数据_csv=b'1,2')); now = since(n, .5)
        names = [x for x in now[0][2].decode().split('\r\n') if x] if len(now) == 1 else []
        from urllib.parse import unquote, urlsplit
        kept = [Path(unquote(urlsplit(x).path)) for x in names]
        check('两个文件一次粘贴，原名和内容不变', answer == 'K' and [p.name for p in kept] == ['报告.docx', '数据.csv'] and [p.read_bytes() for p in kept] == [b'PK-one', b'1,2'])
        time.sleep(1.2); n = len(got); answer = send(PNG(b'old')); since(n, 1.3); n = len(got)
        answer = send(PNG(b'new'), slow=.8, during=lambda: (time.sleep(.2), press())); now = since(n)
        check('传图途中又按一次 Ctrl+V，只粘贴新图，不会先贴出旧图', answer == 'K' and [x[2][-3:] for x in now] == [b'new'], [x[2][-5:] for x in now])
        time.sleep(1.2); n = len(got); answer = send(PNG(b'broken'), cut=True); time.sleep(.3); press(); now = since(n)
        check('传到一半断开，什么都不会贴出来', not any(b'broken' in x[2] for x in now) and not any(b'new' in x[2] for x in now), [x[2][-6:] for x in now])
        n = len(got); answer = send(PNG(b'again')); now = since(n, .5)
        check('断开之后下一次照常粘贴', answer == 'K' and len(now) == 1)
        # The program is stuck before the step begins. The focus question itself times out here, so nothing may be sent at all.
        n = len(got); GLib.idle_add(lambda: time.sleep(3.2) or False, priority=GLib.PRIORITY_HIGH)
        answer = send(PNG(b'late')); now = since(n, 2.2); check('助手卡住时不发送，过后也不会补贴', answer == 'unfocused' and not now, (answer, [x[2][-4:] for x in now]))
        # It gets stuck after the focus question and before pasting.
        n = len(got); answer = send(PNG(b'later'), during=lambda: (time.sleep(.3), GLib.idle_add(lambda: time.sleep(3) or False, priority=GLib.PRIORITY_HIGH), time.sleep(.1))); now = since(n, 2)
        check('粘贴前卡住，明确回答没有粘贴，过后也不会补贴', answer == 'F' and not now, (answer, [x[2][-5:] for x in now]))
        real = helper.Keys.bind; slow = [1]
        def bind(self, target):
            if slow and not target: slow.clear(); time.sleep(2.6)
            return real(self, target)
        helper.Keys.bind = bind; n = len(got); answer = send(PNG(b'middle')); now = since(n, 1.5); helper.Keys.bind = real
        check('粘贴到一半卡住，回答不确定，而不是「没有粘贴」', answer == 'U' and len(now) == 1, (answer, len(now)))
        other = ui(lambda: window('Other', 'other')); time.sleep(.5); n = len(got)
        check('焦点在别的程序时不接收', send(PNG(b'x')) == 'unfocused' and not since(n, .4))
        ui(claude.present); time.sleep(.5); n = len(got)
        answer = send(PNG(b'moved'), slow=.3, during=lambda: ui(other.present)); now = since(n, .6)
        check('传输途中切到别的程序，不粘贴到那里', answer == 'F' and not now, (answer, now))
        ui(claude.present); time.sleep(.5); n = len(got); times = []
        for i in range(20):
            t = time.monotonic(); answer = send(PNG(b'n%02d' % i)); times.append(time.monotonic() - t); time.sleep(.12)
            if answer != 'K': break
        now = since(n, .5)
        check('连续 20 张图，每张一次，顺序不变', [x[2][-3:] for x in now] == [b'n%02d' % i for i in range(20)], '每张中位 %.0f ms' % (sorted(times)[len(times) // 2] * 1000))
    except Exception as e:
        import traceback; traceback.print_exc(); check('测试本身完成', False, repr(e))
    finally:
        print('%d passed, %d failed' % (passed, failed), flush=True); wm.kill(); shutil.rmtree(Path(DOOR).parent); os._exit(failed > 0)
folder = BASE; keys = helper.Keys(); helper.install_receiver(keys, folder, GLib)
GLib.timeout_add(30, keys.tick); threading.Thread(target=run, daemon=True).start(); Gtk.main()
