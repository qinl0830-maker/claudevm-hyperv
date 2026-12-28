using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.ComponentModel;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;

namespace ClaudeVM {
 // One lasting connection to the window helper in the workstation, signed like every other request.
 // It carries the state of the Claude window, notifications, saved files and colours. Nothing is stored or logged.
 // An older helper closes it at once. Then everything works as before and the next look comes a minute later.
 internal sealed class LiveLine : IDisposable {
  internal const int Port=50325;
  readonly Func<Stream> open;readonly byte[] key;readonly string role;
  readonly Action linked;readonly Action<Dictionary<string,object>> heard;readonly Action<byte[]> part;
  readonly object gate=new object();
  readonly BlockingCollection<string> waiting=new BlockingCollection<string>(300);
  readonly ManualResetEvent end=new ManualResetEvent(false);readonly AutoResetEvent soon=new AutoResetEvent(false);
  readonly Timer pulse;
  volatile Stream stream;byte[] session;uint sent;
  internal LiveLine(Func<Stream> open,byte[] pair,string role,Action linked,Action<Dictionary<string,object>> heard,Action<byte[]> part=null){
   this.open=open;this.role=role;this.linked=linked;this.heard=heard;this.part=part;key=Mac(pair,Label("view-1"));
   new Thread(Listen){IsBackground=true}.Start();
   new Thread(Speak){IsBackground=true}.Start();
   // The workstation undoes what it changed when it hears nothing for 50 seconds.
   pulse=new Timer(delegate{Tell(new{t="ping"});},null,15000,15000);
  }
  // Orders keep their sequence. Without a connection they are dropped: the state is told anew when it is back.
  internal void Tell(object row){
   try{waiting.TryAdd(Bridge.Json(row));}catch(InvalidOperationException){}
  }
  // The picture is back, so the workstation is there. No reason to wait any longer.
  internal void Nudge(){soon.Set();}
  void Speak(){
   try{
    foreach(string row in waiting.GetConsumingEnumerable())lock(gate){
     if(stream==null)continue;
     try{Put(stream,row);}catch(Exception){stream.Dispose();stream=null;}
    }
   }catch(ObjectDisposedException){}
  }
  void Put(Stream s,string row){
   var body=new UTF8Encoding(false).GetBytes(row);
   var frame=Join(Order((uint)body.Length),body,Mac(key,Label("live-host"),session,Order(++sent),body));
   s.Write(frame,0,frame.Length);s.Flush();
  }
  void Listen(){
   int failed=0;
   while(!end.WaitOne(0)){
    int began=Environment.TickCount;bool older=false;
    try{
     using(var s=open()){
      older=!Hello(s);
      if(!older){
       linked();
       for(uint got=1;;got++){
        int size=(int)Number(Read(s,4));
        if(size<=0||size>1048576)throw new InvalidDataException();
        var body=Read(s,size);
        if(!Same(Read(s,32),Mac(key,Label("live-guest"),session,Order(got),body)))throw new InvalidDataException();
        if(body[0]=='='){if(part!=null){var data=new byte[size-1];Buffer.BlockCopy(body,1,data,0,size-1);part(data);}}
        else heard(Bridge.Read(new UTF8Encoding(false,true).GetString(body)));
       }
      }
     }
    }catch(Exception){/* The wait below decides when the next attempt comes. */}
    lock(gate)stream=null;
    // Two windows must not push each other out again and again: a short life counts as a failure.
    failed=unchecked(Environment.TickCount-began)>20000?0:Math.Min(failed+1,5);
    if(WaitHandle.WaitAny(new WaitHandle[]{end,soon},older?60000:700<<failed)==0)return;
   }
  }
  // False means that the helper does not know this request yet.
  bool Hello(Stream s){
   var a=new byte[32];using(var r=RandomNumberGenerator.Create())r.GetBytes(a);
   s.Write(a,0,32);s.Flush();
   var both=Join(a,Read(s,32));
   if(!Same(Read(s,32),Mac(key,Label("guest"),both)))throw new InvalidDataException();
   var ask=Join(Label("N"),Mac(key,Label("host"),both,Label("N")));
   s.Write(ask,0,ask.Length);s.Flush();
   byte[] status;
   try{status=Read(s,1);}catch(IOException){return false;}
   if(status[0]!='Y'||!Same(Read(s,32),Mac(key,Label("done"),both,Label("NY"))))throw new InvalidDataException();
   if(s.CanTimeout)s.ReadTimeout=Timeout.Infinite;
   lock(gate){session=both;sent=0;Put(s,Bridge.Json(new{role=role}));stream=s;}
   return true;
  }
  static uint Number(byte[] b){return (uint)(b[0]<<24|b[1]<<16|b[2]<<8|b[3]);}
  static byte[] Order(uint n){return new[]{(byte)(n>>24),(byte)(n>>16),(byte)(n>>8),(byte)n};}
  static byte[] Label(string s){return Encoding.ASCII.GetBytes(s);}
  static byte[] Join(params byte[][] parts){using(var m=new MemoryStream()){foreach(var p in parts)m.Write(p,0,p.Length);return m.ToArray();}}
  static byte[] Mac(byte[] key,params byte[][] parts){using(var h=new HMACSHA256(key))return h.ComputeHash(Join(parts));}
  static bool Same(byte[] a,byte[] b){if(a.Length!=b.Length)return false;int d=0;for(int i=0;i<a.Length;i++)d|=a[i]^b[i];return d==0;}
  static byte[] Read(Stream s,int n){
   var b=new byte[n];int at=0;
   while(at<n){int got=s.Read(b,at,n-at);if(got<=0)throw new EndOfStreamException();at+=got;}
   return b;
  }
  public void Dispose(){
   if(end.WaitOne(0))return;
   end.Set();pulse.Dispose();waiting.CompleteAdding();
   var s=stream;if(s!=null)s.Dispose(); // without the lock: a write that hangs must not hold up the window
  }
 }

 // Files that Claude saved in the workstation come to the download folder of Windows, in a folder of their own.
 // They are marked as coming from the internet, so Windows and Office treat them with the usual care.
 internal sealed class SavedFile : IDisposable {
  [DllImport("shell32.dll",CharSet=CharSet.Unicode)] static extern int SHGetKnownFolderPath([MarshalAs(UnmanagedType.LPStruct)] Guid id,uint flags,IntPtr token,out IntPtr path);
  [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern SafeFileHandle CreateFileW(string name,uint access,uint share,IntPtr security,uint how,uint flags,IntPtr model);
  internal const long Most=500L*1024*1024;
  readonly string folder,name,temp;readonly long size;long got;FileStream output;readonly SHA256 sum=SHA256.Create();
  internal static string Folder(){
   IntPtr text;
   if(SHGetKnownFolderPath(new Guid("374DE290-123F-4565-9164-39C4925E467B"),0,IntPtr.Zero,out text)!=0)throw new IOException();
   try{return Path.Combine(Marshal.PtrToStringUni(text),"Claude");}finally{Marshal.FreeCoTaskMem(text);}
  }
  // The name comes from the other computer. Only what is a plain Windows file name remains of it.
  internal static string Plain(string name){
   name=(name??"").Split('/','\\').Last();
   name=new string(name.Select(c=>Path.GetInvalidFileNameChars().Contains(c)||Char.IsControl(c)||Char.GetUnicodeCategory(c)==System.Globalization.UnicodeCategory.Format?'_':c).ToArray()).Trim().TrimEnd('.',' ');
   string tail=Path.GetExtension(name);if(tail.Length>20)tail="";
   string body=name.Substring(0,name.Length-tail.Length);
   if(body.Length>120)body=body.Substring(0,Char.IsHighSurrogate(body[119])?119:120).TrimEnd('.',' ');
   if(body.Length==0)body="文件";
   if(Regex.IsMatch(body,@"^(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³])(?:\..*)?$",RegexOptions.IgnoreCase))body="_"+body;
   return body+tail;
  }
  internal SavedFile(string folder,string name,long size){
   if(size<=0||size>Most)throw new IOException();
   this.folder=folder;this.name=Plain(name);this.size=size;
   Directory.CreateDirectory(folder);
   // Not through a link that leads somewhere else.
   if((File.GetAttributes(folder)&FileAttributes.ReparsePoint)!=0)throw new IOException();
   if(new DriveInfo(Path.GetPathRoot(folder)).AvailableFreeSpace<size+200L*1024*1024)throw new Win32Exception(112);
   temp=Path.Combine(folder,"~"+Guid.NewGuid().ToString("N")+".part");
   output=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None);
  }
  internal void Add(byte[] data){
   if(got+data.Length>size)throw new InvalidDataException();
   output.Write(data,0,data.Length);sum.TransformBlock(data,0,data.Length,null,0);got+=data.Length;
  }
  // The finished file, under a name that was free. Nothing is ever replaced.
  internal string Finish(string digest){
   sum.TransformFinalBlock(new byte[0],0,0);
   output.Flush(true);output.Dispose();output=null;
   if(got!=size||BitConverter.ToString(sum.Hash).Replace("-","").ToLowerInvariant()!=digest)throw new InvalidDataException();
   Mark(temp);
   for(int i=1;i<1000;i++){
    string path=Path.Combine(folder,i==1?name:Path.GetFileNameWithoutExtension(name)+" ("+i+")"+Path.GetExtension(name));
    try{File.Move(temp,path);return path;}catch(IOException){if(!File.Exists(path)&&!Directory.Exists(path))throw;}
   }
   throw new IOException();
  }
  static void Mark(string path){
   using(var h=CreateFileW(path+":Zone.Identifier",0x40000000,0,IntPtr.Zero,2,0x80,IntPtr.Zero)){
    if(h.IsInvalid)return; // a drive without such marks
    var text=Encoding.ASCII.GetBytes("[ZoneTransfer]\r\nZoneId=3\r\n");
    using(var f=new FileStream(h,FileAccess.Write))f.Write(text,0,text.Length);
   }
  }
  public void Dispose(){
   if(output!=null){output.Dispose();output=null;}
   sum.Dispose();
   try{if(File.Exists(temp))File.Delete(temp);}catch(IOException){}catch(UnauthorizedAccessException){}
  }
 }

 // What Claude wants to tell the person at the PC: its notifications, and files it saved.
 internal sealed class Arrivals : IDisposable {
  internal sealed class Offer{internal int Id;internal string Name;internal long Size;}
  readonly LiveLine line;readonly string folder;
  readonly Func<bool> watching,fetch;readonly Action<string,string,Action> tell;readonly Action claude;readonly Action<string> show;
  readonly List<Offer> offers=new List<Offer>();
  // Only what the person at the PC asked for is written, under the name that was shown.
  readonly Dictionary<int,Offer> wanted=new Dictionary<int,Offer>();
  SavedFile now;string problem;
  // watching: the Claude window is in front. fetch: bring files over without asking.
  internal Arrivals(Func<Stream> open,byte[] pair,string folder,Func<bool> watching,Func<bool> fetch,Action<string,string,Action> tell,Action claude,Action<string> show){
   this.folder=folder;this.watching=watching;this.fetch=fetch;this.tell=tell;this.claude=claude;this.show=show;
   line=new LiveLine(open,pair,"owner",Linked,Heard,Part);
  }
  void Linked(){
   bool half;
   lock(offers){half=wanted.Count>0;offers.Clear();wanted.Clear();}
   Drop();problem=null;
   if(half)tell("没有取回文件","连接断开过，文件没有取完。请从托盘菜单「Claude 保存的文件」里再取一次。",null);
  }
  internal Offer[] Offers{get{lock(offers)return offers.ToArray();}}
  internal void Fetch(Offer offer){
   lock(offers){if(wanted.ContainsKey(offer.Id))return;wanted[offer.Id]=offer;}
   line.Tell(new{t="get",id=offer.Id});
  }
  Offer Asked(Dictionary<string,object> row,bool done){
   lock(offers){Offer offer;int id=Convert.ToInt32(row["id"]);if(wanted.TryGetValue(id,out offer)&&done)wanted.Remove(id);return offer;}
  }
  static string Brief(string name){return name.Length>36?name.Substring(0,22)+"…"+name.Substring(name.Length-12):name;}
  void Drop(){if(now!=null){now.Dispose();now=null;}}
  static string Text(Dictionary<string,object> row,string key,int most){
   object value;string text=row.TryGetValue(key,out value)?value as string??"":"";
   return text.Length>most?text.Substring(0,most):text;
  }
  // All of this runs on the thread of the connection, one message after the other.
  void Heard(Dictionary<string,object> row){
   switch(Text(row,"t",20)){
    case "note":
     // While Claude is in front, it shows by itself what is new.
     if(watching())break;
     string title=Text(row,"title",60),words=Text(row,"text",220);
     tell(title.Length==0?"Claude":title,words.Length==0?"点这里回到 Claude。":words,claude);
     break;
    case "file":
     var offer=new Offer{Id=Convert.ToInt32(row["id"]),Name=SavedFile.Plain(Text(row,"name",300)),Size=Convert.ToInt64(row["size"])};
     lock(offers){offers.RemoveAll(o=>o.Name==offer.Name);offers.Insert(0,offer);if(offers.Count>8)offers.RemoveAt(8);}
     // Known from before the connection broke: back in the menu, without another word.
     if(row.ContainsKey("old"))break;
     if(fetch())Fetch(offer);
     else tell("Claude 保存了「"+Brief(offer.Name)+"」","点这里放到电脑的「下载\\Claude」文件夹。",()=>Fetch(offer));
     break;
    case "start":
     Drop();problem=null;
     var asked=Asked(row,false);if(asked==null)break;
     try{now=new SavedFile(folder,asked.Name,Convert.ToInt64(row["size"]));}
     catch(Win32Exception){problem="电脑上的空间不够。清理后，在托盘菜单「Claude 保存的文件」里再取一次。";}
     catch(Exception){problem="不能写入「下载\\Claude」文件夹。请检查这个文件夹，再从托盘菜单里取一次。";}
     break;
    case "end":Finish(row);break;
   }
  }
  void Part(byte[] data){
   if(now==null)return;
   try{now.Add(data);}catch(Exception){Drop();problem="没有写完。请从托盘菜单「Claude 保存的文件」里再取一次。";}
  }
  void Finish(Dictionary<string,object> row){
   string path=null;
   if(Asked(row,true)==null){Drop();return;}
   try{if(now!=null&&true.Equals(row["ok"]))path=now.Finish(Text(row,"sha",64));}catch(Exception){}
   Drop();
   if(path!=null){tell("已放到「下载\\Claude」",Path.GetFileName(path)+"，点这里查看。",()=>show(path));return;}
   string why=Text(row,"why",20);
   tell("没有取回文件",problem??(why=="large"?"文件超过 500 MB。可以让 Claude 把它存到共享的项目文件夹里。":why=="gone"?"文件已经被移动、改动或删除。可以让 Claude 再保存一次。":"传输中断或内容不完整，没有保存。请从托盘菜单里再取一次。"),null);
   problem=null;
  }
  public void Dispose(){line.Dispose();}
 }

 // Light or dark, as Windows is set for apps.
 internal static class Shade {
  [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr window,int kind,ref int value,int size);
  internal static bool Dark(){
   try{using(var k=Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"))return k!=null&&0.Equals(k.GetValue("AppsUseLightTheme"));}
   catch(System.Security.SecurityException){return false;}catch(UnauthorizedAccessException){return false;}
  }
  // Older versions of Windows do not know these and keep their own title bar.
  internal static void Title(IntPtr window,bool dark){
   int on=dark?1:0,colour=dark?0x191919:0xFFFFFF;
   try{DwmSetWindowAttribute(window,20,ref on,4);DwmSetWindowAttribute(window,35,ref colour,4);}
   catch(DllNotFoundException){}catch(EntryPointNotFoundException){}
  }
 }
}
