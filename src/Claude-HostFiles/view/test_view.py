import sys,threading,queue,unittest,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import window_host as host,claude_window as guest
class Wire:
    def __init__(self):self.inbox=queue.Queue();self.sent=[]
    def sendall(self,d):
        self.sent.append(d)
        for x in d:self.other.inbox.put(bytes([x]))
    def recv(self,n):return self.inbox.get(timeout=2)
    def settimeout(self,n):pass
def wires():
    a,b=Wire(),Wire();a.other=b;b.other=a
    return a,b
class Tests(unittest.TestCase):
    def test_signed(self):
        for cmd in [b'O',b'D',b'P']:
            for status,rc in [(b'Y',0),(b'N',13),(b'F',14)]:
                calls=[];a,b=wires();k=os.urandom(32)
                def act(c):calls.append(c);return status
                t=threading.Thread(target=guest.serve_one,args=(a,k,act));t.start()
                self.assertEqual(host.request(b,k,cmd),rc);t.join();self.assertEqual(calls,[cmd])
    def test_replay_and_invalid(self):
        for cmd in (b'O',b'X',b'D'):
            k=os.urandom(32);a,b=wires();nonce=os.urandom(32)
            b.sendall(nonce+cmd+host.mac(k,b'host'+nonce+os.urandom(32)+cmd))
            guest.serve_one(a,k,lambda c:self.fail('accepted spoof'))
            self.assertEqual(len(a.sent),1)
    def test_untrusted_guest(self):
        a,b=wires();a.sendall(os.urandom(64))
        self.assertEqual(host.request(b,os.urandom(32),b'O'),12)
        self.assertEqual([len(p) for p in b.sent],[32])
if __name__=='__main__':unittest.main()
