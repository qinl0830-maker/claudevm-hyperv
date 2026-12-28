// Read-only gate for a disposable guest configured with the XRDP test colour.
// The operator grants VMConnect access to that guest separately. No login or input.
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Threading;
using System.Text;
using System.Windows.Forms;
using Microsoft.Virtualization.Client.Interop;
using AxMicrosoft.Virtualization.Client.Interop;
internal static class EnhancedProbe {
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern IntPtr CreateDesktop(string name,IntPtr device,IntPtr mode,int flags,uint access,IntPtr security);
  [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)] struct Start{public int cb;public string reserved,desktop,title;public int x,y,w,h,cx,cy,fill,flags;public short show,cb2;public IntPtr res2,input,output,error;}
  [StructLayout(LayoutKind.Sequential)] struct Info{public IntPtr process,thread;public int pid,tid;}
  [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool CreateProcess(string app,StringBuilder line,IntPtr a,IntPtr b,bool inherit,uint flags,IntPtr env,string dir,ref Start start,out Info info);
  [DllImport("kernel32.dll")] static extern uint WaitForSingleObject(IntPtr handle,uint ms);
  [DllImport("kernel32.dll")] static extern bool GetExitCodeProcess(IntPtr handle,out uint code);
  [DllImport("kernel32.dll")] static extern bool TerminateProcess(IntPtr handle,uint code);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    [DllImport("user32.dll")] static extern bool CloseDesktop(IntPtr desk);
    [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr window);
    [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr window,IntPtr dc);
    [DllImport("gdi32.dll")] static extern uint GetPixel(IntPtr dc,int x,int y);
    [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr window,IntPtr dc,uint flags);
    [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr root,EnumProc callback,IntPtr data);
    delegate bool EnumProc(IntPtr handle,IntPtr data);
    static bool Mark(uint pixel){
        return pixel != UInt32.MaxValue && Math.Abs((int)(pixel&255)-0x23)<8 &&
            Math.Abs((int)((pixel>>8)&255)-0x6a)<8 && Math.Abs((int)((pixel>>16)&255)-0xa4)<8;
    }
    // Only test for the known colour on the probe's own control. Never capture a desktop.
    static bool Corners(IntPtr dc){
        return Mark(GetPixel(dc,24,34)) && Mark(GetPixel(dc,728,80)) && Mark(GetPixel(dc,620,534));
    }
    static bool Painted(IntPtr window) {
        var h=GetDC(window);
        if(h!=IntPtr.Zero)try{if(Corners(h))return true;}finally{ReleaseDC(window,h);}
        using(var b=new Bitmap(800,600))
        using(var g=Graphics.FromImage(b)){
            var dc=g.GetHdc();
            try{return PrintWindow(window,dc,3) && Corners(dc);}finally{g.ReleaseHdc(dc);}
        }
    }
    static int Trial(Guid id){
        int code=7;bool connected=false,ended=false;
        var elapsed=Stopwatch.StartNew();
        using(var frame=new Form())
        using(var client=new AxMsRdpClient10NotSafeForScripting())
        using(var timer=new System.Windows.Forms.Timer()){
            frame.ShowInTaskbar=false;frame.FormBorderStyle=FormBorderStyle.None;
            frame.ClientSize=new Size(800,600);frame.StartPosition=FormStartPosition.Manual;
            frame.Location=new Point(0,0);
            ((ISupportInitialize)client).BeginInit();client.Dock=DockStyle.Fill;
            frame.Controls.Add(client);((ISupportInitialize)client).EndInit();
            client.OnConnected+=delegate{connected=true;Console.WriteLine("RDP CONNECTED ms="+elapsed.ElapsedMilliseconds);};
            client.OnDisconnected+=(o,e)=>{
                if(!ended){code=10000+e.discReason;ended=true;frame.BeginInvoke((Action)frame.Close);}
            };
            timer.Interval=400;
            timer.Tick+=delegate{
                if(ended)return;
                bool seen=false;
                if(connected){
                    seen=Painted(client.Handle);
                    if(!seen)EnumChildWindows(client.Handle,delegate(IntPtr h,IntPtr unused){seen=Painted(h);return !seen;},IntPtr.Zero);
                }
                if(!seen && elapsed.Elapsed.TotalSeconds<25)return;
                code=seen ? 0 : connected ? 8 : 7;
                Console.WriteLine((seen?"PASS LAB_PIXELS":"STOP NO_TEST_FRAME")+" ms="+elapsed.ElapsedMilliseconds);
                ended=true;timer.Stop();
                if(client.Connected!=0)client.Disconnect();
                frame.Close();
            };
            frame.Shown+=delegate{
                var ext=(IMsRdpExtendedSettings)client.GetOcx();object enabled=true,service="00000d3d-facb-11e6-bd58-64006a7986d3";
                ext.set_Property("HvSocketEnabled",ref enabled);ext.set_Property("HvSocketServiceId",ref service);
                client.Server=id.ToString("D");client.DesktopWidth=800;client.DesktopHeight=600;client.ColorDepth=32;
                client.TransportSettings.GatewayUsageMethod=0;
                var a=client.AdvancedSettings9;
                a.EnableAutoReconnect=false;a.EnableCredSspSupport=false;a.SmartSizing=false;
                a.BitmapPersistence=0;a.CachePersistenceActive=0;
                a.RedirectDrives=false;a.RedirectDevices=false;a.RedirectPorts=false;a.RedirectPrinters=false;
                a.RedirectSmartCards=false;a.RedirectPOSDevices=false;a.RedirectClipboard=false;a.AudioCaptureRedirectionMode=false;
                var local=(IMsRdpClientNonScriptable5)client.GetOcx();
                local.RedirectDynamicDevices=false;local.RedirectDynamicDrives=false;local.AllowCredentialSaving=false;
                local.PromptForCredentials=false;local.PromptForCredsOnClient=false;
                timer.Start();client.Connect();
            };
            Application.Run(frame);
        }
        return code;
    }
    [STAThread]
    public static int Main(string[] args){
        Guid id;
        bool child=args.Length==2 && args[1]=="--probe";
        if((args.Length!=1 && !child) || !Guid.TryParseExact(args[0],"D",out id) || id==Guid.Empty)return 2;
        using(var user=WindowsIdentity.GetCurrent()){
            if(user.IsSystem || new WindowsPrincipal(user).IsInRole(WindowsBuiltInRole.Administrator)){
                Console.WriteLine("STOP NEED_ORDINARY_TOKEN");return 3;
            }
        }
        Console.WriteLine("PASS ordinary-token no-login clipboard=off drives=off");
        if(child){
            try{
                Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
                return Trial(id);
            }catch(Exception e){return e.HResult==0?5:e.HResult;}
        }
        string name="CvmProbe-"+Guid.NewGuid().ToString("N");
        IntPtr desk=CreateDesktop(name,IntPtr.Zero,IntPtr.Zero,0,0x10000000,IntPtr.Zero);
        if(desk==IntPtr.Zero)return 4;
        try{
            var start=new Start{desktop=name,cb=Marshal.SizeOf(typeof(Start))};Info childProcess;
            string exe=Process.GetCurrentProcess().MainModule.FileName;
            var line=new StringBuilder("\""+exe+"\" "+id.ToString("D")+" --probe");
            var sw=Stopwatch.StartNew();
            if(!CreateProcess(exe,line,IntPtr.Zero,IntPtr.Zero,false,0x08000000,IntPtr.Zero,System.IO.Path.GetDirectoryName(exe),ref start,out childProcess))return 10;
            try{
                if(WaitForSingleObject(childProcess.process,38000)!=0){TerminateProcess(childProcess.process,9);return 9;}
                uint result;if(!GetExitCodeProcess(childProcess.process,out result))return 11;
                Console.WriteLine((result==0?"PASS LAB_PIXELS":"STOP PROBE")+" code="+result+" ms="+sw.ElapsedMilliseconds);
                return unchecked((int)result);
            }finally{CloseHandle(childProcess.thread);CloseHandle(childProcess.process);}
        }finally{CloseDesktop(desk);}
    }
}
