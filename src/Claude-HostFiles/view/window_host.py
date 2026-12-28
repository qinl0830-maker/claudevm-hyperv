"""One authenticated window request over Hyper-V sockets, no TCP or DNS."""
import socket,os,hmac,sys,time,struct,json,hashlib,zlib
from pathlib import Path
HOME=Path(__file__).resolve().parent.parent
def mac(k,data):return hmac.digest(k,data,'sha256')
def read(s,n):
    b=b''
    while len(b)<n:
        part=s.recv(n-len(b))
        if not part:raise EOFError
        b+=part
    return b
def request(s,k,cmd):
    a=os.urandom(32);s.sendall(a)
    ab=a+read(s,32)
    if not hmac.compare_digest(read(s,32),mac(k,b'guest'+ab)):return 12
    s.settimeout(22)
    s.sendall(cmd+mac(k,b'host'+ab+cmd))
    status=read(s,1)
    if not hmac.compare_digest(read(s,32),mac(k,b'done'+ab+cmd+status)):return 12
    return {b'Y':0,b'N':13,b'F':14}.get(status,15)
SCALES={100:b'a',125:b'b',150:b'c',175:b'd',200:b'e',225:b'f',250:b'g',300:b'h'}
def follow(s,k,package,agree=True):
    """Compare the helpers in the workstation with this installation and send newer ones when needed.

    0 same version, 20 sent, 21 an older helper without this ability, 22 changed by hand, 23 did not finish."""
    a=os.urandom(32);s.sendall(a)
    ab=a+read(s,32)
    if not hmac.compare_digest(read(s,32),mac(k,b'guest'+ab)):return 12
    s.sendall(b'U'+mac(k,b'host'+ab+b'U'))
    try:size=struct.unpack('>I',read(s,4))[0]
    except (EOFError,ConnectionError):return 21
    if size>65536:return 12
    now=read(s,size)
    if not hmac.compare_digest(read(s,32),mac(k,b'have'+ab+now)):return 12
    now=json.loads(now);have=now['have']
    package_info=json.loads(zlib.decompress(package));files=package_info['files']
    groups=({'paste_guest.py','ctrl_v.py'},{'claude_window.py','native_ime.py'},{'bridge.py','toolbox.py','workroom.py'})
    need=set().union(*(g for g in groups if g&set(have)))
    if 'bridge.py' in need:
        need.update({'drive_link.py','drive_mount.py'} & set(files))
    want={n:hashlib.sha256(files['windows_files.py' if n=='bridge.py' else n].encode()).hexdigest() for n in need}
    last=now.get('last') or {}
    # Files in place are not enough. The update also has to report that every helper started.
    if want==have and (agree or last.get('ok') is True):return 0
    failed=last.get('ok') is False and last.get('release')==package_info['release']
    if failed and (not agree or last.get('reason')=='edited'):return 22 if last.get('reason')=='edited' else 23
    if not agree:return 24
    s.settimeout(22)
    s.sendall(struct.pack('>I',len(package))+package+mac(k,b'package'+ab+package))
    status=read(s,1)
    if not hmac.compare_digest(read(s,32),mac(k,b'done'+ab+b'U'+status)):return 12
    return 20 if status==b'Y' else 23
class Older(Exception):
    """The helper in the workstation does not know this request yet."""
def tools(s,k,ask):
    a=os.urandom(32);s.sendall(a)
    ab=a+read(s,32)
    if not hmac.compare_digest(read(s,32),mac(k,b'guest'+ab)):raise ValueError('pair')
    data=json.dumps(ask).encode()
    s.sendall(b'T'+mac(k,b'host'+ab+b'T')+struct.pack('>I',len(data))+data+mac(k,b'ask'+ab+data))
    s.settimeout(25)
    try:size=struct.unpack('>I',read(s,4))[0]
    except (EOFError,ConnectionError):raise Older() from None
    if size>1048576:raise ValueError('size')
    answer=read(s,size)
    if not hmac.compare_digest(read(s,32),mac(k,b'answer'+ab+answer)):raise ValueError('pair')
    return json.loads(answer)
def workstation(ask):
    """For the owner's page about tools. Raises OSError when the workstation is not running."""
    address,k=pair()
    with socket.socket(socket.AF_HYPERV,socket.SOCK_STREAM,socket.HV_PROTOCOL_RAW) as s:
        s.settimeout(3);s.connect(address);s.settimeout(40);return tools(s,k,ask) # removing large tools takes a moment
def update(connect,k,package):
    # Success is only what the restarted helper reports itself.
    with connect() as s:first=follow(s,k,package)
    if first!=20:return first
    end=time.monotonic()+20;result=23
    while time.monotonic()<end:
        time.sleep(1)
        try:
            with connect() as s:result=follow(s,k,package,False)
        except (OSError,EOFError):continue
        if result in (0,22,23):return 20 if result==0 else result
    return 23
def pair():
    from uuid import UUID
    raw = (HOME.parent/'Claude-HyperV/state/WS.id').read_text().strip()
    if str(UUID(raw)) != raw:raise ValueError('id')
    return (raw, '%08x-facb-11e6-bd58-64006a7986d3' % 50325), mac((HOME/'pair.bin').read_bytes(),b'view-1')
def main(action):
    try:address,k=pair()
    except ValueError:return 10
    if action=='update':
        def connect():
            s=socket.socket(socket.AF_HYPERV,socket.SOCK_STREAM,socket.HV_PROTOCOL_RAW)
            s.settimeout(3);s.connect(address);return s
        return update(connect,k,(HOME/'view/guest-helpers.bin').read_bytes())
    if action.startswith('scale-'):cmd=SCALES[int(action[6:])]
    else:cmd={'open':b'O','desktop':b'D','check':b'P','connect':b'O'}[action]
    end=time.monotonic()+(22 if action=='connect' else 3)
    while True:
        with socket.socket(socket.AF_HYPERV,socket.SOCK_STREAM,socket.HV_PROTOCOL_RAW) as s:
            s.settimeout(3)
            if s.connect_ex(address)==0:return request(s,k,cmd)
        if time.monotonic()>=end:return 11
        time.sleep(.5)
if __name__=='__main__':
    try:sys.exit(main(sys.argv[1]))
    except Exception:sys.exit(16)
