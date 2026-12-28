"""Finished text must reach the box where its sentence began, or no box at all. Runs on Linux only.

Usage: private_display.sh <empty folder> <display number> python3 check_input.py <native_ime.py> [--old] [--firefox]
Real GTK window, or real Firefox with an offline page, on a private display and message bus. The daily desktop, its
clipboard, its input method and Claude are never touched. --old speaks the 1.2 protocol, to show what 1.2 did.
"""
import base64,ctypes as C,importlib.util,json,os,queue,random,re,socket,struct,subprocess,sys,tempfile,threading,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
OLD='--old' in sys.argv;FIREFOX='--firefox' in sys.argv
assert os.environ.get('DISPLAY','') not in ('',':0',':10',':10.0'),'needs a private display'
spec=importlib.util.spec_from_file_location('native_ime',sys.argv[1]);n=importlib.util.module_from_spec(spec);spec.loader.exec_module(n)
from gi.repository import Gio,GLib
bus=Gio.bus_get_sync(Gio.BusType.SESSION,None);service=n.Service(bus,Gio,GLib);calls=[]
switch=n.Switch(service,lambda:calls.append('stop'),lambda:calls.append('start'))
run=n.runner(GLib);K=os.urandom(32);folder=tempfile.TemporaryDirectory();PATH=folder.name+'/s'
server=socket.socket(socket.AF_UNIX);server.bind(PATH);server.listen(1)
threading.Thread(target=n.listen,args=(server,K,n.actions(service,switch,run),lambda:run(lambda:(switch.linux(),(0,0,0,0)))),daemon=True).start()
threading.Thread(target=GLib.MainLoop().run,daemon=True).start()
results=[]
def check(name,ok,detail=''):
    results.append(bool(ok));print(('ok    ' if ok else 'FAIL  ')+name+('  | '+str(detail) if detail!='' else ''),flush=True)
class Host:
    """The Windows side, without a window."""
    def __init__(self):
        self.s=socket.socket(socket.AF_UNIX);self.s.settimeout(6);self.s.connect(PATH);a=os.urandom(32);self.s.sendall(a)
        b=n.readn(self.s,32);self.t=a+b;assert n.readn(self.s,32)==n.mac(K,b'ime-guest'+self.t);self.i=0;self.id=0
    def ask(self,cmd,body=b''):
        self.i+=1;h=cmd+struct.pack('!H',len(body));st=struct.pack('!I',self.i)
        self.s.sendall(h+body+n.mac(K,b'ime-host'+self.t+st+h+body));r=n.readn(self.s,17)
        assert n.readn(self.s,32)==n.mac(K,b'ime-done'+self.t+st+r);return r[:1].decode()
    def on(self):return self.ask(b'W',b'' if OLD else b'\2')
    def begin(self):
        self.id+=1;return self.ask(b'C') if OLD else self.ask(b'B',struct.pack('!I',self.id))
    def text(self,s):return self.ask(b'T',s.encode() if OLD else struct.pack('!I',self.id)+s.encode())
class Form:
    """Three GTK boxes: a, b and a password box."""
    def __init__(self):
        self.p=subprocess.Popen([sys.executable,str(HERE/'input_form.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,bufsize=1,env={**os.environ,'GTK_IM_MODULE':'fcitx'})
        self.box={};self.sent=False;self.moved=threading.Event();threading.Thread(target=self.read,daemon=True).start()
    def read(self):
        for line in self.p.stdout:
            name,_,rest=line.strip().partition(' ')
            if name in('a','b','pw'):self.box[name]=json.loads(rest)
            elif name=='SUBMIT':self.sent=True
            elif name=='focus':self.moved.set()
    def go(self,name,wait=True):
        self.moved.clear();self.p.stdin.write(name+'\n')
        if wait:self.moved.wait(3);time.sleep(.15)
    def clear(self):self.p.stdin.write('clear\n');time.sleep(.1);self.box.clear()
    def texts(self):time.sleep(.12);return {k:v for k,v in self.box.items() if v}
    def close(self):self.p.kill();self.p.wait()
class Page:
    """The same three boxes in one web page. Firefox uses one input context for all of them."""
    KEYS=dict(a=0xffbf,b=0xffc0,pw=0xffc1,clear=0xffc4)
    def __init__(self):
        self.dir=tempfile.TemporaryDirectory();prefs=(('browser.shell.checkDefaultBrowser','false'),('datareporting.policy.dataSubmissionEnabled','false'),('app.update.enabled','false'),
            ('network.proxy.type','1'),('network.proxy.http','"127.0.0.1"'),('network.proxy.http_port','9'),('network.proxy.ssl','"127.0.0.1"'),('network.proxy.ssl_port','9'),
            ('browser.aboutwelcome.enabled','false'),('browser.preonboarding.enabled','false'),('termsofuse.bypassNotification','true'),('trailhead.firstrun.didSeeAboutWelcome','true'),('browser.startup.homepage_override.mstone','"ignore"'))
        Path(self.dir.name,'user.js').write_text(''.join('user_pref("%s",%s);\n'%x for x in prefs))
        self.wm=subprocess.Popen([sys.executable,str(HERE/'input_wm.py')],stderr=subprocess.DEVNULL);time.sleep(.4)
        self.p=subprocess.Popen(['/usr/lib/firefox/firefox','--no-remote','--profile',self.dir.name,'file://'+str(HERE/'input_page.html')],env={**os.environ,'GTK_IM_MODULE':'fcitx','MOZ_CRASHREPORTER_DISABLE':'1'},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        x=self.x=C.CDLL('libX11.so.6');x.XOpenDisplay.restype=C.c_void_p;self.d=C.c_void_p(x.XOpenDisplay(None));self.xt=C.CDLL('libXtst.so.6')
        end=time.time()+30
        while time.time()<end and not self.state():time.sleep(.3)
    def state(self):
        # The page reports through its window title: base64 of JSON, so nothing depends on the terminal's language.
        out=subprocess.run(['xwininfo','-root','-tree'],capture_output=True,text=True).stdout;m=re.search(r'T:([A-Za-z0-9+/=]+)!',out)
        return json.loads(base64.b64decode(m[1])) if m else None
    def go(self,name,wait=True):
        k=self.x.XKeysymToKeycode(self.d,C.c_ulong(self.KEYS[name]))
        self.xt.XTestFakeKeyEvent(self.d,k,1,C.c_ulong(0));self.xt.XTestFakeKeyEvent(self.d,k,0,C.c_ulong(0));self.x.XFlush(self.d)
        if wait:time.sleep(.25)
    def clear(self):self.go('clear')
    def texts(self):time.sleep(.3);s=self.state();return {k:v for k,v in s.items() if v and k!='at'}
    def close(self):self.p.terminate();self.p.wait(10);self.wm.kill()
def wait_for(h,want='Y'):
    end=time.time()+15
    while time.time()<end and h.ask(b'C')!=want:time.sleep(.1)
h=Host();check('Windows input can be switched on',h.on() in 'Y2',calls);app=(Page if FIREFOX else Form)();wait_for(h)
app.go('a')
h.begin();r=h.text('你好，世界！😀');t=app.texts();check('ordinary sentence arrives',r=='Y' and t=={'a':'你好，世界！😀'},(r,t));app.clear()
h.begin();r=[h.text('第一段'),h.text('第二段')];t=app.texts();check('one sentence in two pieces arrives',r==['Y','Y'] and t=={'a':'第一段第二段'},(r,t));app.clear()
s='春眠不觉晓处处闻啼鸟夜来风雨声花落知多少'*(2 if FIREFOX else 5);took=[]
for ch in s:
    t=time.perf_counter();h.begin();r=h.text(ch);took.append(time.perf_counter()-t)
    if r!='Y':break
took.sort();got=app.texts();check(str(len(s))+' short sentences in a row: all there, in order, once',got=={'a':s},'median %.1f ms, slowest %.1f ms'%(took[len(took)//2]*1e3,took[-1]*1e3) if got=={'a':s} else (r,got));app.clear()
for other,name in (('b','another box'),('pw','a password box')):
    app.go('a');h.begin();app.go(other);r=h.text('不该出现');t=app.texts();check('focus moves to %s before the sentence is finished: typed nowhere'%name,not t,(r,t));app.clear()
    app.go('a');h.begin();app.go(other);app.go('a');r=h.text('不该出现');t=app.texts()
    check('there and back again through %s: not guessed'%name,not t,(r,t));app.clear()
app.go('pw');r=(h.begin(),h.text('不该出现'));t=app.texts();check('sentence begun in a password box: typed nowhere',not t,(r,t));app.clear()
app.go('a');h.begin();r=[h.text('前半')];app.go('b');r.append(h.text('后半'));app.go('a');r.append(h.text('尾巴'));t=app.texts()
check('after a refusal the rest of that sentence is refused as well',t=={'a':'前半'},(r,t));app.clear()
app.go('a');r=[]
for bad in ('你好\n','\r','a\tb','\x1b[A','x'*2001,'\u202e'):h.begin();r.append(h.text(bad))
check('line breaks and control characters never get through',not app.texts() and 'Y' not in r and not getattr(app,'sent',False),r);app.clear()
# Focus changes at the very same moment as the sentence is finished.
app.go('a');random.seed(7);silent=told=claimed=fine=0
for i in range(30 if FIREFOX else 100):
    app.go('a');h.begin();app.go(random.choice(('b','pw')),False);time.sleep(random.random()*(.02 if FIREFOX else .003));r=h.text('字');t=app.texts()
    if set(t)-{'a'}:silent,told=silent+(r=='Y'),told+(r!='Y')
    elif r=='Y' and not t:claimed+=1
    else:fine+=1
    app.clear()
# Nobody can stop an application that moves its own focus in the very moment the text arrives. It must be reported.
check('the page moves its focus within milliseconds of the text: never unnoticed',silent==0 and claimed==0,
    '%d wrong and unnoticed, %d wrong but reported as uncertain, %d claimed without arriving, %d right'%(silent,told,claimed,fine))
# What the user does is held back by Windows until the answer is there. Then nothing can overtake the text.
wrong=0
for i in range(15 if FIREFOX else 60):
    app.go('a');h.begin();r=h.text('字');app.go(random.choice(('b','pw')),False);t=app.texts();wrong+=not(r=='Y' and t=={'a':'字'});app.clear()
check('the user clicks elsewhere right after a sentence, click held back until the answer: always in the first box',wrong==0,'%d wrong'%wrong)
# The connection breaks between beginning and end.
app.go('a');h.begin();h.s.close();time.sleep(.5);calls.clear();h=Host();h.on();wait_for(h);r=h.text('断线前的句子') if OLD else h.ask(b'T',struct.pack('!I',1)+'断线前的句子'.encode());t=app.texts()
check('a sentence begun before a reconnect is not delivered afterwards',not t,(r,t));app.clear()
h.begin();r=h.text('重连后');t=app.texts();check('a new sentence after the reconnect arrives',r=='Y' and t=={'a':'重连后'},(r,t));app.clear()
if not FIREFOX:
    app.go('b')
    a=min((p for p in service.contexts),key=lambda p:int(p.rsplit('/',1)[1]))
    class Reply:
        def return_value(self,v):pass
    # A key that is let go after the focus has left its box.
    run(lambda:(service.use(getattr(service,'bus',bus),service.contexts[a]['sender'],a,'','ProcessKeyEvent',GLib.Variant('(uuubu)',(65,38,0,True,0)),Reply()),(0,0,0,0)))
    r=h.begin();r+=h.text('在乙');t=app.texts();check('a late key release does not pull the text back to the old box',t=={'b':'在乙'},(r,t));app.clear()
    if not OLD:
        h.s.close();time.sleep(.4);h=Host();check('a Windows side that cannot name targets is not served',h.ask(b'W')=='N' and not service.active);check('it can still switch on afterwards',h.on()=='2');wait_for(h)
        # The main loop is stuck: nobody can tell whether the text went out.
        release=threading.Event();real=service.commit
        def stuck(i,t):release.wait(5);return b'Y'
        service.commit=stuck;h.begin();r=h.text('卡住');service.commit=real;release.set();check('no answer in time is reported as uncertain, not as refused',r=='U',r)
    app.close();time.sleep(.4);r=(h.begin(),h.text('无'));check('no application left: refused',r[1]=='N',r)
else:app.close()
print('%d checks, %d failed'%(len(results),results.count(False)));sys.stdout.flush();os._exit(results.count(False)!=0)
