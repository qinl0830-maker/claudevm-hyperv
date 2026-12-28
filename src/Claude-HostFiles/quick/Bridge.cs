using System;
using System.IO;
using System.IO.Pipes;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Diagnostics;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Runtime.InteropServices;
using System.Collections.Generic;
using System.Web.Script.Serialization;
using System.Text.RegularExpressions;
using Microsoft.Win32.SafeHandles;

namespace ClaudeVM {
 internal class Bridge : IDisposable {
  internal const string Home=Files.Root+@"\app";
  internal static readonly UTF8Encoding Utf=new UTF8Encoding(false,true);
  internal static void ValidatePeer(SafePipeHandle pipe,int expected,bool client){uint pid;bool found=client?GetNamedPipeClientProcessId(pipe,out pid):GetNamedPipeServerProcessId(pipe,out pid);if(!found||pid!=expected)throw new IOException();}
  internal static string Json(object obj){return new JavaScriptSerializer().Serialize(obj);}
  internal static Dictionary<string,object> Read(string data){if(data==null || data.Length>131072)throw new IOException();return new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(data);}
  [DllImport("kernel32.dll")]static extern bool GetNamedPipeServerProcessId(SafePipeHandle pipe,out uint pid);
  [DllImport("kernel32.dll")]static extern bool GetNamedPipeClientProcessId(SafePipeHandle pipe,out uint pid);
  NamedPipeServerStream pipe;StreamReader reader;StreamWriter writer;Process helper;
  internal void Connect(){
   var acl=new PipeSecurity();acl.SetAccessRuleProtection(true,false);acl.AddAccessRule(new PipeAccessRule(WindowsIdentity.GetCurrent().User,PipeAccessRights.FullControl,AccessControlType.Allow));
   string name="ClaudeVM-"+Guid.NewGuid().ToString("N");
   pipe=new NamedPipeServerStream(name,PipeDirection.InOut,1,PipeTransmissionMode.Byte,PipeOptions.Asynchronous,8192,8192,acl);
   string exe=Process.GetCurrentProcess().MainModule.FileName;
   helper=Process.Start(new ProcessStartInfo(exe,"--worker "+name+" "+Process.GetCurrentProcess().Id+(Desktop.Quick?" quick":"")){UseShellExecute=true,Verb="runas",WorkingDirectory=Home});
   var pending=pipe.BeginWaitForConnection(null,null);
   if(!pending.AsyncWaitHandle.WaitOne(20000))throw new IOException();pipe.EndWaitForConnection(pending);
   ValidatePeer(pipe.SafePipeHandle,helper.Id,true);
   reader=new StreamReader(pipe,Utf);writer=new StreamWriter(pipe,Utf){AutoFlush=true};
  }
  internal Dictionary<string,object> Run(object request,Action<string> progress){
   lock(writer){writer.WriteLine(Json(request));for(;;){var row=Read(reader.ReadLine());if(!row.ContainsKey("stage"))return row;progress(row["stage"] as string);}}
  }
  public void Dispose(){if(pipe!=null)pipe.Dispose();if(helper!=null)helper.Dispose();}
  internal static void Broker(string[] args){
   foreach(var key in new[]{"APPDATA","LOCALAPPDATA"})Environment.SetEnvironmentVariable(key,Files.Root+@"\tmp");
   bool quick=args.Length==4&&args[3]=="quick";if(!quick&&args.Length!=3 || !Regex.IsMatch(args[1],@"^ClaudeVM-[a-f0-9]{32}$") || !new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator))return;
   if(quick)Environment.SetEnvironmentVariable("CVM_QUICK_VIEW","1");
   int id;if(!Int32.TryParse(args[2],out id))return;
   using(var remote=Process.GetProcessById(id))using(var self=Process.GetCurrentProcess()){
    if(!String.Equals(remote.MainModule.FileName,self.MainModule.FileName,StringComparison.OrdinalIgnoreCase)||remote.SessionId!=self.SessionId)return;
    using(var client=new NamedPipeClientStream(".",args[1],PipeDirection.InOut,PipeOptions.None,TokenImpersonationLevel.Identification)){
     client.Connect(12000);ValidatePeer(client.SafePipeHandle,id,false);
     using(var input=new StreamReader(client,Utf))using(var output=new StreamWriter(client,Utf){AutoFlush=true}){
      bool approved=false;string line;while((line=input.ReadLine())!=null){var req=Read(line);
       if((string)req["op"]=="files"){
        string channelId=Convert.ToString(req["channel"]);
        if(!quick||!approved||!Regex.IsMatch(channelId,@"\A[a-f0-9]{32}\z"))return;
        var start=FileProcess("relay.py",channelId);
        using(var stream=File.OpenRead(@"@ROOT@\Claude-HostFiles\relay.py"))
        using(var hash=System.Security.Cryptography.SHA256.Create()){
         if(BitConverter.ToString(hash.ComputeHash(stream)).Replace("-","")!="@RELAY@"){output.WriteLine(Json(new{ok=false,code="Failed"}));continue;}
         Process.Start(start);
        }
        output.WriteLine(Json(new{ok=true}));continue;
       }
       if(!Regex.IsMatch(Convert.ToString(req["op"]),"^(status|open|select|create|prepare|send|receive|sync|stop|login|desktop-check|desktop-install|desktop-state)$"))return;
       if((string)req["op"]=="open"){
        approved=false;
        Worker(line,output);approved=lastAdmitted;
       }else{if((string)req["op"]=="stop")approved=false;Worker(line,output);}
      }
     }
    }
   }
  }
  internal static ProcessStartInfo FileProcess(string script,string args){
   string dir=@"@ROOT@\Claude-HostFiles", path=Path.Combine(dir,script);
   Files.Local(path);
   var info=new ProcessStartInfo(@"@PYTHON@","-I -B -X utf8 \""+path+"\" "+args){WorkingDirectory=dir,UseShellExecute=false,CreateNoWindow=true};
   info.EnvironmentVariables["TEMP"]=info.EnvironmentVariables["TMP"]=Files.Root+@"\tmp";
   return info;
  }
  // The list of folders belongs to places.py. It checks every folder itself and answers with the list or a plain reason.
  internal static Dictionary<string,object> Places(string verb,string value){
   var start=FileProcess("places.py",verb);
   start.RedirectStandardInput=true;start.RedirectStandardOutput=true;start.StandardOutputEncoding=Utf;
   using(var child=Process.Start(start)){
    try{
     // The path stays in this private pipe, off the command line.
     var bytes=Utf.GetBytes(value);
     child.StandardInput.BaseStream.Write(bytes,0,bytes.Length);child.StandardInput.Close();
     var answer=child.StandardOutput.ReadToEndAsync();
     if(!child.WaitForExit(30000)||child.ExitCode!=0)throw new IOException();
     return Read(answer.Result);
    }finally{
     if(!child.HasExited){try{child.Kill();}catch{}}
    }
   }
  }
  [ThreadStatic]static bool lastAdmitted;
  static void Worker(string request,TextWriter output){
   lastAdmitted=false;
   string system=Environment.GetFolderPath(Environment.SpecialFolder.System),tmp=Files.Root+@"\tmp";
   var start=new ProcessStartInfo(Path.Combine(system,@"WindowsPowerShell\v1.0\powershell.exe"),"-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File \""+Home+"\\Worker.ps1\""){
    WorkingDirectory=Files.Root,UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,StandardOutputEncoding=Utf};
   foreach(var key in new[]{"TEMP","TMP","APPDATA","LOCALAPPDATA"})start.EnvironmentVariables[key]=tmp;
   start.EnvironmentVariables["PSModuleAnalysisCachePath"]=Path.Combine(tmp,"desktop-module-cache");start.EnvironmentVariables["PSModulePath"]=Path.Combine(system,@"WindowsPowerShell\v1.0\Modules");start.EnvironmentVariables["PYTHONUTF8"]="1";start.EnvironmentVariables["PYTHONNOUSERSITE"]="1";
   using(var proc=Process.Start(start)){
    proc.ErrorDataReceived+=delegate{};proc.BeginErrorReadLine();var bytes=Utf.GetBytes(request+"\n");proc.StandardInput.BaseStream.Write(bytes,0,bytes.Length);proc.StandardInput.BaseStream.Flush();proc.StandardInput.BaseStream.Close();
    string row,final=null;bool connected=true;
    while((row=proc.StandardOutput.ReadLine())!=null){try{var data=Read(row);
     if(data.ContainsKey("ok")){final=row;continue;}
     if(data.ContainsKey("stage")&&connected)output.WriteLine(Json(new{stage=(string)data["stage"]}));
    }catch(IOException){connected=false;}catch(ArgumentException){}catch(InvalidOperationException){}}
    proc.WaitForExit();if(!connected)return;
    if(final==null||(proc.ExitCode!=0&&(bool)Read(final)["ok"])){output.WriteLine(Json(new{ok=false,code="Failed"}));return;}
    if((string)Read(request)["op"]=="open" && (bool)Read(final)["ok"]){try{
     var admitted=(Dictionary<string,object>)Read(final)["data"];SessionWindow.Open(Guid.ParseExact((string)admitted["machine"],"D"),(string)admitted["mode"],(bool)admitted["textClipboard"]);
    }catch{output.WriteLine(Json(new{ok=false,code="DesktopTransport",admitted=true}));return;}}
    lastAdmitted=(string)Read(request)["op"]=="open" && (bool)Read(final)["ok"];
    output.WriteLine(final);
   }
  }
 }
}
