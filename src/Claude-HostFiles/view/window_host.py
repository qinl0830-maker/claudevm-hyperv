"""One authenticated window request over Hyper-V sockets, no TCP or DNS."""
import socket,os,hmac,sys,time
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
def main(action):
    from uuid import UUID
    raw = (HOME.parent/'Claude-HyperV/state/WS.id').read_text().strip()
    if str(UUID(raw)) != raw:return 10
    address = (raw, '%08x-facb-11e6-bd58-64006a7986d3' % 50325)
    cmd={'open':b'O','desktop':b'D','check':b'P','connect':b'O'}[action]
    k=mac((HOME/'pair.bin').read_bytes(),b'view-1')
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
