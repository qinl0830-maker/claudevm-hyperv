using System;
using System.ComponentModel;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Virtualization.Client.Interop;
using AxMicrosoft.Virtualization.Client.Interop;

namespace ClaudeVM {
 internal sealed class SessionWindow : System.Windows.Forms.Form {
  [ComImport, Guid("C1E6743A-41C1-4A74-832A-0DD06C1C7A0E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface PasswordSetter { void SetClearTextPassword(IntPtr bstr); }
  readonly AxMsRdpClient10NotSafeForScripting client=new AxMsRdpClient10NotSafeForScripting();
  readonly System.Windows.Forms.Timer resizeTimer=new System.Windows.Forms.Timer();
  const string Service="00000d3d-facb-11e6-bd58-64006a7986d3";
  const string DesktopTitle="Claude VM · 工作机桌面";
  Size remoteSize;
  bool closing, sessionConnected, canEnlargeImage;
  int resizeAttempts;
  // Notify the viewer's own helper to reconsider focus. No input, paths or data are sent.
  static void NotifyPasteFocus(object sender,EventArgs args){
   try{
    using(var self=System.Diagnostics.Process.GetCurrentProcess())
    using(var pulse=EventWaitHandle.OpenExisting(@"Local\CvmPasteFocus-"+self.Id,
          System.Security.AccessControl.EventWaitHandleRights.Modify)){pulse.Set();}
   }catch(WaitHandleCannotBeOpenedException){}
    catch(UnauthorizedAccessException){}
    catch(System.Security.SecurityException){}
    catch(IOException){}
  }
  internal SessionWindow(string mode){
   Activated+=NotifyPasteFocus;
   Deactivate+=NotifyPasteFocus;
   Text=DesktopTitle;StartPosition=FormStartPosition.CenterScreen;
   Size size;switch(mode){case "auto":size=new Size((int)(Screen.PrimaryScreen.WorkingArea.Width*.86),(int)(Screen.PrimaryScreen.WorkingArea.Height*.86));break;case "1600x900":size=new Size(1600,900);break;case "1920x1080":size=new Size(1920,1080);break;case "1366x768":size=new Size(1366,768);break;case "fullscreen":size=Screen.PrimaryScreen.Bounds.Size;break;default:throw new InvalidDataException();}
   if(mode=="fullscreen"){FormBorderStyle=FormBorderStyle.None;WindowState=FormWindowState.Maximized;}
   var area=Screen.PrimaryScreen.WorkingArea;ClientSize=new Size(Math.Min(area.Width-30,size.Width),Math.Min(area.Height-66,size.Height));
   ((ISupportInitialize)client).BeginInit();client.Dock=DockStyle.Fill;Controls.Add(client);((ISupportInitialize)client).EndInit();
   resizeTimer.Tick+=delegate{UpdateDisplay();};
   ClientSizeChanged+=delegate{QueueDisplayUpdate();};
   client.OnConnected+=delegate{sessionConnected=true;QueueDisplayUpdate();};
   client.OnLoginComplete+=delegate{QueueDisplayUpdate();};
   client.OnRemoteDesktopSizeChange+=(sender,args)=>{
    if(closing || args.width<=0 || args.height<=0)return;
    remoteSize=new Size(args.width,args.height);
    if(remoteSize!=DisplaySize())return;
    resizeTimer.Stop();Text=DesktopTitle;
   };
   FormClosing+=delegate{closing=true;resizeTimer.Stop();};client.OnDisconnected+=(sender,args)=>{sessionConnected=false;resizeTimer.Stop();if(!closing)BeginInvoke((Action)(()=>{Text="Claude VM · 桌面连接已断开";client.Visible=false;Controls.Add(new Label{Text="桌面连接已断开（代码 "+args.discReason+"）。关闭此窗口后，可在工作台重新校验并连接。",Dock=DockStyle.Fill,TextAlign=ContentAlignment.MiddleCenter});}));};
  }
  Size DisplaySize(){
   // MS-RDPEDISP requires an even width and dimensions between 200 and 8192 pixels.
   return new Size(Math.Max(200,Math.Min(8192,ClientSize.Width)) & ~1,
                   Math.Max(200,Math.Min(8192,ClientSize.Height)));
  }
  void QueueDisplayUpdate(){
   resizeTimer.Stop();
   if(closing || !sessionConnected || WindowState==FormWindowState.Minimized)return;
   resizeAttempts=0;
   resizeTimer.Interval=300;
   resizeTimer.Start();
  }
  void UpdateDisplay(){
   resizeTimer.Stop();
   if(closing || !sessionConnected || WindowState==FormWindowState.Minimized)return;
   var size=DisplaySize();
   if(size==remoteSize){Text=DesktopTitle;return;}
   if(resizeAttempts>=3){
    Text=DesktopTitle+(canEnlargeImage?" · 本地适配":" · 远端未确认窗口尺寸");
    return;
   }
   resizeAttempts++;
   // The display channel may still be starting. Wait for the remote size event before accepting the change.
   resizeTimer.Interval=1500;
   resizeTimer.Start();
   try{
    using(var graphics=CreateGraphics()){
     uint widthMM=(uint)Math.Round(size.Width*25.4/graphics.DpiX);
     uint heightMM=(uint)Math.Round(size.Height*25.4/graphics.DpiY);
     uint scale=(uint)Math.Min(500,Math.Max(100,Math.Round(graphics.DpiX*100/96.0)));
     client.UpdateSessionDisplaySettings((uint)size.Width,(uint)size.Height,widthMM,heightMM,0,scale,100);
    }
   }catch(COMException){/* Retry on the timer while the dynamic display channel opens. */}
  }
  protected override void Dispose(bool disposing){
   if(disposing){closing=true;sessionConnected=false;resizeTimer.Dispose();}
   base.Dispose(disposing);
  }
  internal void Configure(Guid machine,bool textClipboard){
   if(machine==Guid.Empty)throw new InvalidDataException();
   var extended=(IMsRdpExtendedSettings)client.GetOcx();object enabled=true,service=Service;
   extended.set_Property("HvSocketEnabled",ref enabled);extended.set_Property("HvSocketServiceId",ref service);
   client.Server=machine.ToString("D");remoteSize=DisplaySize();client.DesktopWidth=remoteSize.Width;client.DesktopHeight=remoteSize.Height;client.ColorDepth=32;
   client.TransportSettings.GatewayUsageMethod=0;var adv=client.AdvancedSettings9;
   adv.EnableAutoReconnect=false;adv.EnableCredSspSupport=false;adv.SmartSizing=true;adv.BitmapPersistence=0;
   // SmartSizing alone only shrinks the image. EnableZoom also fits larger windows while waiting for xrdp.
   try{extended.set_Property("EnableZoom",ref enabled);canEnlargeImage=true;}catch(COMException){canEnlargeImage=false;}
   adv.RedirectDrives=false;adv.RedirectDevices=false;adv.RedirectPorts=false;adv.RedirectPrinters=false;adv.RedirectSmartCards=false;adv.RedirectPOSDevices=false;adv.RedirectClipboard=textClipboard;adv.AudioCaptureRedirectionMode=false;
   var local=(IMsRdpClientNonScriptable5)client.GetOcx();local.RedirectDynamicDevices=false;local.RedirectDynamicDrives=false;local.AllowCredentialSaving=false;local.PromptForCredentials=false;local.PromptForCredsOnClient=false;
   adv.CachePersistenceActive=0;
   client.ConnectingText="正在通过 Hyper-V 套接字连接工作机…";
  }
  internal void Supply(Login store){store.Read((user,secret)=>{client.UserName=user;client.Domain="Xorg";var native=(PasswordSetter)client.GetOcx();IntPtr buffer=Marshal.SecureStringToBSTR(secret);try{native.SetClearTextPassword(buffer);}finally{Marshal.ZeroFreeBSTR(buffer);}});}
  internal static void Open(Guid machine,string mode,bool textClipboard){
   if(machine!=Login.Registered())throw new InvalidDataException();
   ShowSession(mode,window=>{window.Configure(machine,textClipboard);if(Environment.GetEnvironmentVariable("CVM_QUICK_VIEW")=="1"&&mode!="fullscreen")window.WindowState=FormWindowState.Maximized;window.Supply(new Login(Files.Root+@"\state",machine));window.client.Connect();});
  }
  static void ShowSession(string mode,Action<SessionWindow> connect){
   var started=new TaskCompletionSource<bool>();var thread=new Thread(()=>{try{using(var window=new SessionWindow(mode)){
    window.Shown+=delegate{try{connect(window);started.TrySetResult(true);}catch{started.TrySetResult(false);window.Close();}};
    Application.Run(window);
   }}catch{started.TrySetResult(false);}finally{started.TrySetResult(false);}});
   thread.IsBackground=true;thread.SetApartmentState(ApartmentState.STA);thread.Start();if(!started.Task.GetAwaiter().GetResult())throw new IOException();
  }
 }
}
