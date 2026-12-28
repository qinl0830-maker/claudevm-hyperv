import base64, hashlib, json, os, secrets, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import socket,ssl,subprocess,http.client,contextlib
import io, zipfile
sys.path.insert(0,str(Path(__file__).resolve().parent/'src/Claude-HostFiles'))
import verified_fetch as vf
import project_shell as ps
import grants, portable_tools, first_run
import host
import files

W=Path(__file__).resolve().parent
L=files.BASE
ORIGINAL_SHA=vf.CATALOG["jq"]["sha"]
key=secrets.token_bytes(32)
old=(L/"dev/client.in").read_bytes().replace(b"PAIR_KEY",key.hex().encode())

class LocalWire:
    def __enter__(self):return self
    def __exit__(self,*a):pass
    def bind(self,a):pass
    def listen(self,n):pass
    def close(self):pass
    def settimeout(self,n):pass
    def accept(self):
        self.challenge=secrets.token_hex(32).encode()
        self.line=self.challenge+b'\n'
        return self,None
    def makefile(self,mode):return contextlib.nullcontext(self)
    def readline(self,n):return self.line
    def sendall(self,line):
        assert len(line)<4*1024*1024
        self.line=host.process(self.challenge,line)+b'\n'

class FakeFile:
    def __init__(self,name):self.name=name
    def iterdir(self):return iter([FakeFile("lo"),FakeFile("cvmws0")])
    def read_text(self):return "1"

class FakeConn:
    def __enter__(self):return self
    def __exit__(self,*a):pass
    def settimeout(self,*a):pass
    def setsockopt(self,level,opt,nic):assert nic==b"cvmws0\0"
    def bind(self,p):assert p==("172.29.252.2",0)
    def connect(self,p):assert p==("1.1.1.1",443)
    def getsockname(self):return ("172.29.252.2",4470)
    def getpeername(self):return ("1.1.1.1",443)
    def load_verify_locations(self,path):assert path.startswith("/etc/")
    def wrap_socket(self,raw,server_hostname):
        self.name=server_hostname
        return self
    def sendall(self,value):assert value.startswith(b"GET /") and b"Authorization" not in value

class Test(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, CVM_STRICT="1"))
        tmp=tempfile.TemporaryDirectory(dir=W)
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.tools=self.root/"tools"
        self.tools.mkdir()
        self.enterContext(patch.object(ps.ctypes.windll.shell32,"IsUserAnAdmin",return_value=0))
        self.project=self.root/"Projects/演示 软件"
        self.project.mkdir(parents=True)
        self.enterContext(patch.multiple(files,PROJECTS=self.project.parent,BASE=self.root/"bridge"))
        self.enterContext(patch.multiple(ps,SHELL_DIR=self.root, _find_wsb=lambda:True))
        self.enterContext(patch.object(portable_tools,"LIBRARY",self.root/"library"))
        self.permission=grants.record(self.project)
        self.permission.parent.mkdir(parents=True)
        self.permission.write_bytes(b"v1")
        self.identity="same"
        self.ip="8.8.8.8"
        self.seen=[]
        self.route="172.29.252.1"
        self.dns="Link 2 (cvmws0): 172.29.252.1"
        self.dnsanswer="1.1.1.1"
        self.redirect="https://release-assets.githubusercontent.com/github-production-release-asset/abc/file?test"
        self.data=b"MZ"+b"x"*1048576
        self.answers=[self.ip]*4
        self.want=hashlib.sha256(self.data).hexdigest()
        self.enterContext(patch.multiple(vf,_context=lambda:(self.identity,self.ip),_session=None))
        self.enterContext(patch.dict(vf.CATALOG['jq'],sha=self.want))
        self.enterContext(patch.object(vf,'_proof',side_effect=lambda ticket,ip,name:self.ctx['sign']((name+'-v1/'+ticket+'/'+ip).encode())))
        self.enterContext(patch.multiple(ps,TOOLS_DIR=self.tools,))
        self.enterContext(patch.multiple(host,BASE=files.BASE,PAIR=SimpleNamespace(read_bytes=lambda:key)))
        self.enterContext(patch.object(socket,'getaddrinfo',side_effect=AssertionError('no DNS test')))
        self.enterContext(patch.object(socket,'socket',side_effect=AssertionError('no network test')))
        self.enterContext(patch.object(ssl,'SSLContext',side_effect=lambda *_:FakeConn()))
        self.enterContext(patch.object(http.client,'HTTPResponse',side_effect=self.response))
        self.enterContext(patch.object(subprocess,'check_output',side_effect=self.inspect))
        self.ctx=dict(__name__='test')
        src=old
        assert ORIGINAL_SHA.encode() in src
        src=src.replace(ORIGINAL_SHA.encode(),self.want.encode())
        exec(src,self.ctx)
        # Linux file locks do not exist here. One session at a time is enough for these tests, test_collab.py has several.
        self.ctx.update(QUEUE=self.root/'queue',fcntl=SimpleNamespace(flock=lambda *_:None,LOCK_EX=2,LOCK_NB=4,LOCK_SH=1))
        self.ctx.update(sys=SimpleNamespace(platform='linux'),os=SimpleNamespace(getuid=lambda:1000),Path=FakeFile,
            socket=SimpleNamespace(AF_VSOCK=40,SOCK_STREAM=1,VMADDR_CID_ANY=0,AF_INET=2,SOL_SOCKET=1,SO_BINDTODEVICE=25,
                 socket=lambda af,_: LocalWire() if af==40 else FakeConn()))
    def inspect(self,args,**kw):
        if args[0].endswith('/ip'):return json.dumps([dict(gateway=self.route,dev="cvmws0")])
        if args[1]=='dns':return self.dns
        return args[-1]+': '+self.dnsanswer+' -- link: cvmws0'
    def response(self,tls):
        self.seen.append(tls.name)
        redirect=tls.name=='github.com'
        if tls.name in ('api.ipify.org','checkip.amazonaws.com'):
            body=self.answers.pop(0).encode()
        else:body=self.data
        resp=FakeConn()
        resp.status=302 if redirect else 200
        resp.length=len(body)
        resp.begin=lambda:None
        resp.getheader=lambda k,d:self.redirect if k=="Location" else d
        resp.read=lambda n:body[:n]
        return resp
    def fetch(self,cmd="@fetch jq"):
        r=self.ctx['handle'](dict(id=1,method='tools/call',params=dict(name='project_command',arguments=dict(action="run",project="演示 软件",command=cmd))))['result']
        return r['isError'],json.loads(r['content'][0]['text'])
    def blocked(self):
        error,content=self.fetch()
        self.assertTrue(error,content)
        self.assertNotIn(self.ip,str(content))
        self.assertEqual(list(self.tools.iterdir()),[])
    def test_permission(self):
        self.permission.unlink()
        self.blocked()
        self.assertFalse(self.seen)
        self.assertFalse(ps.dispatch("run",project=self.project.name,command="@tools dust")["download_allowed"])
        self.permission.write_bytes(b"v1")
        self.assertTrue(grants.allowed(self.project))
        self.project.rename(self.root/"renamed")
        self.project.mkdir()
        self.assertFalse(grants.allowed(self.project))
    def test_unlisted(self):
        for name in ("工作台源码","../","other","",None):
            with self.assertRaises(ValueError):
                ps.dispatch("pkg_begin",project=name,command="jq")
    def test_grant_revoked(self):
        begin=ps.dispatch("pkg_begin",project=self.project.name,command="jq")
        self.permission.unlink()
        with self.assertRaises(ValueError):
            ps.dispatch("pkg_check",project=self.project.name,command=begin["ticket"]+" "+64*"a")
    def test_offline(self):
        lib=portable_tools.LIBRARY
        lib.mkdir()
        (lib/"example.exe").write_bytes(self.data)
        pin=lib/"example.exe.sha256"
        pin.write_text("0"*64)
        def cmd(q):return ps.dispatch("run",project=self.project.name,command=q)
        self.assertIn("local-example",cmd("@tools example")["offline_installable"])
        with self.assertRaises(ValueError):cmd("@install local-example")
        self.assertFalse(list(self.tools.iterdir()))
        pin.write_text(self.want)
        self.assertTrue(cmd("@install local-example")["installed"])
        self.assertTrue(cmd("@install local-example")["reused"])
        self.assertFalse(self.seen)
    def test_guest_plan(self):
        keys={x[0]:b"abc" for x in first_run.HELPERS}
        home=self.root/"user"
        helpers=first_run.helpers
        plan=helpers.wanted(home,keys,keys,None)
        self.assertEqual(len(plan),2*len(first_run.HELPERS))
        self.assertEqual(len(helpers.wanted(home,keys,["claude_window.py"],None)),2)
        home.mkdir()
        self.assertEqual(set(helpers.compare(home.resolve(),helpers.wanted(home.resolve(),keys,keys,None)).values()),{"new"})
        for path,data in plan.items():
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
        plan=helpers.wanted(home.resolve(),keys,keys,None)
        self.assertEqual(set(helpers.compare(home.resolve(),plan).values()),{"same"})
        path.write_bytes(b"conflict")
        self.assertEqual(list(helpers.compare(home.resolve(),plan).values()).count("edited"),1)
    def test_pins_match(self):
        self.assertEqual({k:(v["url"],v["sha"]) for k,v in vf.CATALOG.items()}, self.ctx["_DOWNLOADS"])
    def test_cross_project(self):
        begin=vf.serve("pkg_begin",self.project.name,"jq",self.tools)
        with self.assertRaises(ValueError):
            vf.serve("pkg_check","other",begin["ticket"]+" "+64*"a",self.tools)
    def test_3_valid(self):
        error,r=self.fetch()
        self.assertFalse(error,r)
        self.assertTrue(r['installed'])
        self.assertEqual(self.data,(self.tools/'jq.exe').read_bytes())
        self.assertEqual(len(self.seen),6)
        self.assertTrue(self.fetch()[1]['reused'])
        self.assertEqual(len(self.seen),6)
    def test_4_wrong_ip(self):
        self.answers[:2]=['9.9.9.9']*2
        self.blocked()
        self.assertNotIn('github.com',self.seen)
    def test_5_drift(self):
        self.answers[-1]='9.9.9.9'
        self.blocked()
        self.assertEqual(len(self.seen),6)
    def test_6_monitor(self):
        with patch.object(vf,'_context',side_effect=ValueError('stop')):self.blocked()
        self.assertFalse(self.seen)
    def test_7_dns(self):
        self.dns+='\nGlobal: 1.1.1.1'
        self.blocked()
        self.assertFalse(self.seen)
    def test_8_redirect(self):
        self.redirect='https://untrusted.invalid/file'
        self.blocked()
        self.assertEqual(len(self.seen),3)
    def test_9_digest(self):
        self.data=b'MZchanged'
        self.blocked()
    def test_10_route(self):
        self.route='172.29.252.3'
        self.blocked()
        self.assertFalse(self.seen)
    def test_11_private_result(self):
        self.dnsanswer='127.0.0.1'
        self.blocked()
        self.assertFalse(self.seen)
    def test_12_session_change(self):
        with patch.object(vf,'_context',side_effect=[('a',self.ip),('b',self.ip)]):
            self.blocked()
            self.assertNotIn("github.com",self.seen)
    def test_13_no_replace(self):
        (self.tools/'jq.exe').write_bytes(b'MZprevious')
        self.assertTrue(self.fetch()[0])
        self.assertEqual((self.tools/'jq.exe').read_bytes(),b'MZprevious')
        self.assertFalse(self.seen)
    def test_14_no_commit(self):
        result=vf.serve("pkg_begin","演示 软件","jq",self.tools)
        with self.assertRaises(ValueError):
            vf.serve("pkg_commit","演示 软件",result["ticket"]+" "+base64.b64encode(self.data).decode(),self.tools)
        self.assertFalse(list(self.tools.iterdir()))
    def test_15_oversize(self):
        self.data=b'MZ'+b'x'*(vf.LIMIT+1)
        self.blocked()


    def zip_asset(self,name,member=None,data=b'MZfake'):
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w",zipfile.ZIP_DEFLATED) as z:
            z.writestr(member or vf.CATALOG[name]['member'],data)
            z.writestr('../bad.exe',b'MZother')
        self.data=b.getvalue()
        digest=hashlib.sha256(self.data).hexdigest()
        self.enterContext(patch.dict(vf.CATALOG[name],sha=digest))
        self.ctx['_DOWNLOADS'][name]=(vf.CATALOG[name]['url'],digest)
        self.answers=[self.ip]*4

    def test_zip(self):
        for name in ('dust','fd','hyperfine','oxipng','jpegoptim'):
            self.zip_asset(name)
            err,result=self.fetch('@fetch '+name)
            self.assertFalse(err,result)
            self.assertEqual((self.tools/(name+'.exe')).read_bytes(),b'MZfake')
            self.assertTrue(self.fetch('@fetch '+name)[1]['reused'])
            self.assertFalse((self.root/'bad.exe').exists())
        self.assertEqual(len(self.seen),30)

    def test_wrong_member(self):
        self.zip_asset('dust',member='../dust.exe')
        self.assertTrue(self.fetch('@fetch dust')[0])
        self.assertFalse(list(self.tools.iterdir()))

    def test_zip_bad_exe(self):
        self.zip_asset('dust',data=b'text')
        self.assertTrue(self.fetch('@fetch dust')[0])
        self.assertFalse(list(self.tools.iterdir()))

    def test_replace(self):
        self.zip_asset('dust')
        self.assertFalse(self.fetch('@fetch dust')[0])
        (self.tools/'dust.exe').write_bytes(b'MZother')
        self.assertTrue(self.fetch('@fetch dust')[0])
        self.assertEqual((self.tools/'dust.exe').read_bytes(),b'MZother')

    def test_unknown(self):
        for bad in ('@fetch', '@fetch url', '@fetch ../dust', '@fetch jq && echo x','@fetch https://example.com/x','@fetch dust --force'):
            self.assertTrue(self.fetch(bad)[0])
        self.assertFalse(self.seen)

    def test_block_wrong_name_proof(self):
        self.zip_asset('dust')
        with patch.object(vf,'_proof',side_effect=lambda t,i,n:self.ctx['sign'](('jq-v1/'+t+'/'+i).encode())):
            self.assertTrue(self.fetch('@fetch dust')[0])
        self.assertNotIn('github.com',self.seen)

    def test_catalog_lookup(self):
        for word,tool in [('空间统计','dust'),('文件查找','fd'),('基准测试','hyperfine'),('PNG','oxipng'),('jpg','jpegoptim'),('json','jq')]:
            r=ps.dispatch('run',project='演示 软件',command='@tools '+word)
            self.assertEqual(r['verified_guest'][tool]['command'],'@fetch '+tool)
            self.assertFalse(r['executed'])

    def test_monitor_at_publish(self):
        self.zip_asset('dust')
        with patch.object(vf,'_context',side_effect=[(self.identity,self.ip)]*4+[ValueError('changed')]):
            self.assertTrue(self.fetch('@fetch dust')[0])
        self.assertFalse(list(self.tools.iterdir()))

    def test_tampered_cache(self):
        self.zip_asset('dust')
        self.assertFalse(self.fetch('@fetch dust')[0])
        next(self.root.glob('verified-*.zip')).write_bytes(b'corrupt')
        self.assertTrue(self.fetch('@fetch dust')[0])
        self.assertEqual(len(self.seen),6)


    def test_temporary(self):
        callback=self.inspect
        seen=[]
        def transient(args,**kw):
            if "query" in args:
                seen.append(args)
                if len(seen)<3:raise subprocess.TimeoutExpired(args,8)
            return callback(args,**kw)
        with patch.object(subprocess,"check_output",side_effect=transient),patch("time.sleep"):
            self.zip_asset("dust")
            err,answer=self.fetch("@fetch dust")
            self.assertFalse(err,answer)
            self.assertEqual(len(seen),8)
            self.assertEqual(seen[0],seen[1])
            self.assertEqual(seen[1],seen[2])

    def test_restrict(self):
        callback=self.inspect
        for mode in ("invalid","limit","changed","nxdomain"):
            self.dns="Link 2 (cvmws0): 172.29.252.1"
            seen=[]
            def denied(args,**kw):
                if "query" in args:
                    seen.append(args)
                    if mode=="invalid":return "127.0.0.1"
                    if mode=="changed":self.dns="Global: 127.0.0.1"
                    if mode=="nxdomain":raise subprocess.CalledProcessError(1,args,stderr="NXDOMAIN")
                    raise subprocess.TimeoutExpired(args,8)
                return callback(args,**kw)
            with patch.object(subprocess,"check_output",side_effect=denied),patch("time.sleep"):
                self.blocked()
                self.assertEqual(len(seen),3 if mode=="limit" else 1)
                self.assertFalse(self.seen)

if __name__=="__main__":unittest.main()
