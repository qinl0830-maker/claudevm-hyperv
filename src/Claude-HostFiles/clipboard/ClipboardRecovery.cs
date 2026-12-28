using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

internal sealed class ClipboardRecovery {
    const string Broker=@"@ROOT@\Claude-HyperV\app\ClaudeVM.exe";
    const string Title="Claude VM · 工作机桌面";
    const string Channel="RdpClipRdrWindowClass";
    const uint Update=0x031d;
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern IntPtr GetClipboardOwner();
    [DllImport("user32.dll")] static extern IntPtr GetOpenClipboardWindow();
    [DllImport("user32.dll")] static extern uint GetClipboardSequenceNumber();
    [DllImport("user32.dll")] static extern bool IsClipboardFormatAvailable(uint format);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr w,out int id);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr w,StringBuilder buf,int max);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr FindWindowEx(IntPtr parent,IntPtr after,string cls,string title);
    [DllImport("user32.dll",SetLastError=true,CharSet=CharSet.Unicode)] static extern IntPtr SendMessageTimeout(IntPtr w,uint msg,IntPtr wp,IntPtr lp,uint flags,uint timeout,out IntPtr result);

    static int Pid(IntPtr w) {
        int id=0;
        if(w!=IntPtr.Zero)GetWindowThreadProcessId(w,out id);
        return id;
    }
    static bool Focused(int pid) {
        IntPtr w=GetForegroundWindow();
        if(Pid(w)!=pid)return false;
        var title=new StringBuilder(128);
        GetWindowText(w,title,title.Capacity);
        string s=title.ToString();
        return s==Title || s.StartsWith(Title+" · ",StringComparison.Ordinal);
    }
    static IntPtr Receiver(int pid) {
        IntPtr found=IntPtr.Zero,w=IntPtr.Zero;
        for(int i=0;i<128;i++) {
            w=FindWindowEx(IntPtr.Zero,w,Channel,null);
            if(w==IntPtr.Zero)return found;
            if(Pid(w)!=pid)continue;
            if(found!=IntPtr.Zero)return IntPtr.Zero;
            found=w;
        }
        return IntPtr.Zero;
    }
    static bool Text(int pid) {
        // Match the host route. Mixed Office data remains on the native text path.
        return IsClipboardFormatAvailable(13) && !IsClipboardFormatAvailable(15)
            && Pid(GetClipboardOwner())!=pid;
    }
    // One bounded retry for each return to the desktop. Never synthesize paste or keys.
    internal sealed class Policy {
        uint seq;
        bool wasFocused,armed;
        long due,expiry,limit;
        int attempts;
        internal bool Tick(uint current,bool focused,bool text,bool busy,long now) {
            if(current!=seq) {
                seq=current;armed=false;attempts=0;
                // A fast copy and Alt+Tab can both happen between two focus samples.
                // Keep one bounded notification, never read data or inject keys here.
                if(current!=0 && (!focused || !wasFocused))armed=true;
            }
            if(!focused) {wasFocused=false;return false;}
            if(!wasFocused) {wasFocused=true;due=now+100;expiry=now+2600;limit=now+5000;attempts=0;}
            if(armed && busy && now<=expiry)expiry=Math.Min(limit,Math.Max(expiry,now+600));
            if(!armed || !text || busy || attempts>=2 || now<due || now>expiry)return false;
            attempts++;due=now+850;
            return true;
        }
        internal void Delivered(){attempts=2;}
    }
    static bool Notify(IntPtr w,uint message) {
        IntPtr result;
        return SendMessageTimeout(w,message,IntPtr.Zero,IntPtr.Zero,0x22,350,out result)!=IntPtr.Zero;
    }
    static void Check(bool v){if(!v)throw new InvalidOperationException();}
    static int Test(){
        var p=new Policy();
        Check(!p.Tick(1,false,true,false,0));
        Check(!p.Tick(1,true,true,false,1));
        Check(!p.Tick(1,true,true,true,110));
        Check(p.Tick(1,true,true,false,210));
        Check(!p.Tick(1,true,true,false,300));
        Check(p.Tick(1,true,true,false,1120));
        Check(!p.Tick(1,true,true,false,2100));
        Check(!p.Tick(1,false,true,false,2500));
        Check(!p.Tick(1,true,true,false,2600));
        Check(p.Tick(1,true,true,false,2750));
        p.Delivered();
        Check(!p.Tick(1,true,true,false,3900));
        Check(!p.Tick(2,true,true,false,4100));
        Check(!p.Tick(2,true,true,false,4400));
        Check(!p.Tick(3,false,false,false,4700));
        Check(!p.Tick(3,true,false,false,4800));
        Check(!p.Tick(3,true,false,false,5000));
        Check(!p.Tick(3,true,true,false,8000));
        Check(!p.Tick(0,false,true,false,8100));
        Check(!p.Tick(0,true,true,false,8200));
        Check(!p.Tick(0,true,true,false,8400));
        // The only interval in which sequence 8 first appears is already focused.
        foreach(int step in new[]{25,50,100,107,125,200}) {
            var rapid=new Policy();
            Check(!rapid.Tick(7,false,false,false,100));
            Check(!rapid.Tick(8,true,true,false,200));
            int count=0;
            for(long t=200+step;t<3200;t+=step){
                if(rapid.Tick(8,true,true,t<450,t)){count++;rapid.Delivered();}
            }
            Check(count==1);
            Check(!rapid.Tick(9,true,true,false,3400));
            Check(!rapid.Tick(9,true,true,false,3600));
        }
        // A busy owner can briefly hold the clipboard across desktop restore.
        p=new Policy();
        Check(!p.Tick(4,false,true,false,0));
        Check(!p.Tick(4,true,true,true,1));
        for(long t=2400;t<=3600;t+=400)Check(!p.Tick(4,true,true,true,t));
        Check(p.Tick(4,true,true,false,3800));
        p.Delivered();
        Check(!p.Tick(4,true,true,false,4800));
        Check(!p.Tick(5,false,true,false,5100));
        Check(!p.Tick(5,true,true,true,5200));
        for(long t=5400;t<=10200;t+=200)Check(!p.Tick(5,true,true,true,t));
        Check(!p.Tick(5,true,true,false,10201));
        using(var sink=new TestWindow()) {
            Check(Notify(sink.Handle,Update) && sink.Count==1);
        }
        return 0;
    }
    sealed class TestWindow:System.Windows.Forms.NativeWindow, IDisposable {
        internal int Count;
        internal TestWindow(){CreateHandle(new System.Windows.Forms.CreateParams());}
        protected override void WndProc(ref System.Windows.Forms.Message m) {
            if(m.Msg==Update){Count++;return;}
            base.WndProc(ref m);
        }
        public void Dispose(){DestroyHandle();}
    }
    static int Main(string[] args) {
        try {
            if(args.Length==1 && args[0]=="--self-test")return Test();
            int pid;
            if(args.Length!=1 || !int.TryParse(args[0],out pid) || pid<=0)return 2;
            using(var broker=Process.GetProcessById(pid)) {
                if(!String.Equals(broker.MainModule.FileName,Broker,StringComparison.OrdinalIgnoreCase))return 3;
                bool first;
                using(var single=new Mutex(true,@"Local\ClaudeVMClipboard-"+pid,out first))
                using(var delivered=new EventWaitHandle(false,EventResetMode.ManualReset,@"Local\ClaudeVMClipboardRefreshed-"+pid)) {
                    if(!first)return 0;
                    var policy=new Policy();
                    var timer=Stopwatch.StartNew();
                    // Seed the current sequence so a recent copy also works at startup.
                    policy.Tick(GetClipboardSequenceNumber(),false,false,false,0);
                    while(!broker.WaitForExit(100)) {
                        bool focus=Focused(pid);
                        uint seq=GetClipboardSequenceNumber();
                        if(!policy.Tick(seq,focus,focus && Text(pid),GetOpenClipboardWindow()!=IntPtr.Zero,timer.ElapsedMilliseconds))continue;
                        IntPtr w=Receiver(pid);
                        if(w==IntPtr.Zero || broker.HasExited || !Focused(pid) || Pid(w)!=pid ||
                            !Text(pid) || GetClipboardSequenceNumber()!=seq || GetOpenClipboardWindow()!=IntPtr.Zero)continue;
                        if(Notify(w,Update)){policy.Delivered();delivered.Set();}
                    }
                }
            }
            return 0;
        }catch(Exception){return 4;}
    }
}
