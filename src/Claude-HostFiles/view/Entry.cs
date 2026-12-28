using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Text;
using System.Threading;

namespace ClaudeVM {
 // One entry, one window. A second start only asks the running program to show itself.
 // The signals are named events without any content. They bring a window or a menu to the front and
 // can neither admit a network connection nor name a file or a program.
 internal static class Entry {
  internal enum Found {Shown,First,Busy}
  internal static string Prefix=@"Local\ClaudeView";
  [DllImport("user32.dll")] static extern bool AllowSetForegroundWindow(int process);
  // The program the user just clicked may pass its place in front on to another one.
  internal static void Yield(int process=-1){AllowSetForegroundWindow(process);}
  static EventWaitHandle Known(string name){
   try{return EventWaitHandle.OpenExisting(Prefix+name,EventWaitHandleRights.Modify|EventWaitHandleRights.Synchronize);}
   catch(WaitHandleCannotBeOpenedException){return null;}catch(UnauthorizedAccessException){return null;}catch(IOException){return null;}
  }
  internal static bool Ask(string name){
   Yield();
   using(var pulse=Known(name)){if(pulse==null)return false;pulse.Set();return true;}
  }
  internal static void Answer(){using(var pulse=Known("Shown"))if(pulse!=null)pulse.Set();}
  // Another start holds the mutex. Either it answers and shows its window, or it is just ending and this start takes over.
  internal static Found Again(Mutex single,int wait){
   var clock=Stopwatch.StartNew();
   try{
    while(clock.ElapsedMilliseconds<wait){
     using(var ask=Known("Again"))using(var answer=Known("Shown")){
      if(ask!=null&&answer!=null){
       answer.WaitOne(0);Yield();ask.Set();
       int left=Math.Max(1,wait-(int)clock.ElapsedMilliseconds),got=WaitHandle.WaitAny(new WaitHandle[]{answer,single},left);
       return got==0?Found.Shown:got==1?Found.First:Found.Busy;
      }
     }
     if(single.WaitOne(150))return Found.First;
    }
   }catch(AbandonedMutexException){return Found.First;}
   return Found.Busy;
  }
  // Listens in the ordinary program. The action runs where the listener was made.
  internal sealed class Ear : IDisposable {
   readonly EventWaitHandle signal;readonly RegisteredWaitHandle wait;
   internal Ear(string name,Action heard){
    var home=SynchronizationContext.Current??new System.Windows.Forms.WindowsFormsSynchronizationContext();
    signal=new EventWaitHandle(false,EventResetMode.AutoReset,Prefix+name);
    if(heard!=null)wait=ThreadPool.RegisterWaitForSingleObject(signal,(s,late)=>home.Post(x=>heard(),null),null,Timeout.Infinite,false);
   }
   public void Dispose(){if(wait!=null)wait.Unregister(null);signal.Dispose();}
  }
 }

 // What is still missing before Claude can open by itself. Only looks at marks that the setup left behind.
 internal static class FirstUse {
  static string State(string name){string file=Path.Combine(Files.Root,"state",name);Files.Local(file);return file;}
  static bool Has(string name){try{return File.Exists(State(name));}catch(IOException){return false;}catch(UnauthorizedAccessException){return false;}}
  internal static bool Installed(){return Has("WS.id")&&(!Has("setup.owner")||Has("setup.complete"));}
  internal static bool Begun(){return Has("setup.owner");}
  // Claude in the workstation and this computer have talked to each other at least once.
  // An installation that came from an earlier version was connected there, before this mark existed.
  internal static string Updated=Path.Combine(Path.GetDirectoryName(Files.Root),"ClaudeVM-update.dat");
  internal static bool Met(){return Has("claude-ready.txt")||File.Exists(Updated);}
  // Or the setup has already put everything in place for it.
  internal static string Paired="setup.paired";
  internal static bool Connected(){return Met()||Has(Paired);}
  internal static void Remember(){
   if(Has("claude-ready.txt"))return;
   try{File.WriteAllText(State("claude-ready.txt"),"1",new UTF8Encoding(false));}catch(IOException){}catch(UnauthorizedAccessException){}
  }
  // What the setup waits for before it has the rights. It leaves one of these words behind, anything else is not shown.
  internal static string Say(string word){
   switch(word){
    case "form":return "请在弹出的窗口里填写网络线路。\n没有通过检查时，填好的内容会留着。";
    case "uac":return "请在 Windows 的权限提示里点「是」。\n没看到时，点任务栏上闪烁的盾牌图标。";
    default:return "正在检查这台电脑，几秒钟就好。";
   }
  }
  // The same command as the entry 配置工作机, without a console and with the window that shows what happens.
  internal static ProcessStartInfo Setup(IntPtr window,string answer){
   string script=Path.Combine(Files.Root,@"host\SetupLauncher.ps1");Files.Local(script);
   if(!File.Exists(script))throw new IOException();
   string shell=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),@"WindowsPowerShell\v1.0\powershell.exe");
   return new ProcessStartInfo(shell,"-NoProfile -STA -ExecutionPolicy Bypass -File \""+script+"\" -Window "+window.ToInt64()+(answer.Length==0?"":" -Answer "+answer)){WorkingDirectory=Files.Root,UseShellExecute=false,CreateNoWindow=true};
  }
  internal static ProcessStartInfo Background(string arguments=""){
   string program=Path.Combine(Files.Root,@"app\ClaudeVM.exe");Files.Local(program);
   return new ProcessStartInfo(program,arguments){WorkingDirectory=Files.Root,UseShellExecute=false};
  }
 }
}
