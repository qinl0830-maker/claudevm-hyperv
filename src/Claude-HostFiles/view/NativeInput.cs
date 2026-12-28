using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

namespace ClaudeVM {
 // One authenticated channel to the input box inside the workstation. Finished text goes in, the caret
 // position comes back. Nothing typed is written to disk, to a log or to the clipboard.
 // B announces a sentence, so that the workstation remembers which box had the focus. T brings its text.
 // After one text that was not confirmed, no further text leaves until the user has decided.
 internal sealed class TextChannel : IDisposable {
  sealed class HyperVEndPoint : EndPoint {
   readonly Guid machine,service;
   internal HyperVEndPoint(Guid machine,Guid service){this.machine=machine;this.service=service;}
   public override AddressFamily AddressFamily{get{return (AddressFamily)34;}}
   public override EndPoint Create(SocketAddress address){return this;}
   public override SocketAddress Serialize(){
    var a=new SocketAddress((AddressFamily)34,36);
    byte[] vm=machine.ToByteArray(),id=service.ToByteArray();
    for(int i=0;i<16;i++){a[4+i]=vm[i];a[20+i]=id[i];}
    return a;
   }
  }
  internal struct Reply{internal bool Received,Sent,Held;internal char Status;internal Rectangle Caret;}
  sealed class Job{internal byte Kind;internal byte[] Body;internal Action<Reply> Done;internal int Asked;}
  readonly Func<Stream> open;
  readonly byte[] key;
  readonly BlockingCollection<Job> jobs=new BlockingCollection<Job>(512);
  Stream stream;byte[] session;uint sequence;
  bool windows,wrote,blocked;
  volatile bool disposed;
  static readonly byte[] Protocol={2};
  internal static byte[] Named(int id,string text){return Join(Order(unchecked((uint)id)),new UTF8Encoding(false).GetBytes(text));}
  internal static byte[] Version(){return Protocol;}
  internal TextChannel(Func<Stream> open,byte[] pair){
   this.open=open;key=Mac(pair,Encoding.ASCII.GetBytes("cvm/ime/1"));
   new Thread(Loop){IsBackground=true}.Start();
  }
  // Hyper-V socket to the registered workstation only. No TCP, no DNS, no network adapter.
  internal static Stream Connect(Guid machine,int port=50331){
   var s=new Socket((AddressFamily)34,SocketType.Stream,(ProtocolType)1);
   try{
    s.SendTimeout=s.ReceiveTimeout=4000;
    s.Connect(new HyperVEndPoint(machine,new Guid(port,unchecked((short)0xfacb),0x11e6,0xbd,0x58,0x64,0,0x6a,0x79,0x86,0xd3)));
    return new NetworkStream(s,true);
   }catch{s.Close();throw;}
  }
  static byte[] Mac(byte[] key,params byte[][] parts){
   using(var h=new HMACSHA256(key)){
    foreach(var p in parts)h.TransformBlock(p,0,p.Length,null,0);
    h.TransformFinalBlock(new byte[0],0,0);return h.Hash;
   }
  }
  static bool Same(byte[] a,byte[] b){
   if(a.Length!=b.Length)return false;
   int d=0;for(int i=0;i<a.Length;i++)d|=a[i]^b[i];return d==0;
  }
  static byte[] Read(Stream s,int n){
   var b=new byte[n];int at=0;
   while(at<n){int got=s.Read(b,at,n-at);if(got<=0)throw new EndOfStreamException();at+=got;}
   return b;
  }
  static byte[] Join(params byte[][] parts){using(var m=new MemoryStream()){foreach(var p in parts)m.Write(p,0,p.Length);return m.ToArray();}}
  static byte[] Order(uint n){return new[]{(byte)(n>>24),(byte)(n>>16),(byte)(n>>8),(byte)n};}
  static byte[] Label(string s){return Encoding.ASCII.GetBytes(s);}
  void Handshake(){
   var s=open();
   try{
    var a=new byte[32];using(var r=RandomNumberGenerator.Create())r.GetBytes(a);
    s.Write(a,0,32);s.Flush();
    var both=Join(a,Read(s,32));
    if(!Same(Read(s,32),Mac(key,Label("ime-guest"),both)))throw new IOException();
    session=both;sequence=0;stream=s;
   }catch{s.Dispose();throw;}
  }
  Reply Exchange(byte kind,byte[] body){
   bool change=kind=='W'||kind=='L';
   if(stream==null){
    Handshake();
    // A new connection always starts with the Linux input method.
    if(windows&&!change)Exchange((byte)'W',Protocol);
   }
   if(stream.CanTimeout)stream.ReadTimeout=change?14000:4000;
   var head=new[]{kind,(byte)(body.Length>>8),(byte)body.Length};
   var stamp=Order(++sequence);
   var frame=Join(head,body,Mac(key,Label("ime-host"),session,stamp,head,body));
   if(kind=='T')wrote=true;
   stream.Write(frame,0,frame.Length);stream.Flush();
   var reply=Read(stream,17);
   if(!Same(Read(stream,32),Mac(key,Label("ime-done"),session,stamp,reply)))throw new IOException();
   Func<int,int> at=i=>reply[i]<<24|reply[i+1]<<16|reply[i+2]<<8|reply[i+3];
   if(change)windows=kind=='W'&&reply[0]=='2';
   return new Reply{Received=true,Status=(char)reply[0],Caret=new Rectangle(at(1),at(5),at(9),at(13))};
  }
  void Loop(){
   try{
    foreach(var job in jobs.GetConsumingEnumerable()){
     var reply=new Reply();bool text=job.Kind=='T';
     if(job.Kind=='+'){blocked=false;continue;}
     // Text that waited too long is reported as not delivered. It never appears later by surprise.
     if(!disposed&&unchecked(Environment.TickCount-job.Asked)<5000&&!(text&&blocked)){
      wrote=false;
      try{reply=Exchange(job.Kind,job.Body);}
      catch(Exception){
       // The text may already have arrived. It is never sent a second time.
       if(stream!=null)stream.Dispose();
       stream=null;
      }
      // Never written: certainly not typed. Written without an answer: nobody can tell.
      reply.Sent=wrote;
     }
     else if(text&&blocked)reply.Held=true;
     if(text&&!(reply.Received&&reply.Status=='Y'))blocked=true;
     if(job.Done!=null)try{job.Done(reply);}catch(Exception){}
    }
   }catch(ObjectDisposedException){}
   if(stream!=null)stream.Dispose();
  }
  // The user has seen the notice and goes on.
  internal void Continue(){Send('+',null,null);}
  internal bool Send(char kind,byte[] body,Action<Reply> done){
   if(disposed)return false;
   try{return jobs.TryAdd(new Job{Kind=(byte)kind,Body=body??new byte[0],Done=done,Asked=Environment.TickCount});}
   catch(InvalidOperationException){return false;}
  }
  public void Dispose(){if(disposed)return;disposed=true;jobs.CompleteAdding();}
 }

 // Lets the user's own Windows input method type into Claude.
 // The remote desktop control owns a keyboard window on a separate thread and switches input methods off
 // for it. This class switches them on again on that same thread. Ordinary keys stay with the control.
 // The control also pulls queued key messages by itself while handling another message, so keys must be
 // sorted where messages are taken from the queue. Replacing only the window procedure would lose some.
 internal sealed class NativeInput : IDisposable {
  delegate IntPtr WindowProc(IntPtr window,int message,IntPtr w,IntPtr l);
  delegate IntPtr QueueProc(int code,IntPtr taken,IntPtr message);
  [StructLayout(LayoutKind.Sequential)] struct Point32{public int X,Y;}
  [StructLayout(LayoutKind.Sequential)] struct Box{public int L,T,R,B;}
  [StructLayout(LayoutKind.Sequential)] struct Msg{public IntPtr Window;public int Id;public IntPtr W,L;public int Time;public Point32 At;}
  [StructLayout(LayoutKind.Sequential)] struct CompositionForm{public int Style;public Point32 At;public Box Area;}
  [StructLayout(LayoutKind.Sequential)] struct CandidateForm{public int Index,Style;public Point32 At;public Box Area;}
  [DllImport("imm32.dll")] static extern IntPtr ImmGetContext(IntPtr window);
  [DllImport("imm32.dll")] static extern bool ImmReleaseContext(IntPtr window,IntPtr context);
  [DllImport("imm32.dll")] static extern bool ImmAssociateContextEx(IntPtr window,IntPtr context,uint flags);
  [DllImport("imm32.dll",CharSet=CharSet.Unicode)] static extern int ImmGetCompositionStringW(IntPtr context,int kind,byte[] data,int size);
  [DllImport("imm32.dll")] static extern bool ImmNotifyIME(IntPtr context,int action,int index,int value);
  [DllImport("imm32.dll")] static extern bool ImmSetCompositionWindow(IntPtr context,ref CompositionForm form);
  [DllImport("imm32.dll")] static extern bool ImmSetCandidateWindow(IntPtr context,ref CandidateForm form);
  [DllImport("user32.dll")] static extern IntPtr DefWindowProcW(IntPtr window,int message,IntPtr w,IntPtr l);
  [DllImport("user32.dll")] static extern IntPtr CallWindowProcW(IntPtr proc,IntPtr window,int message,IntPtr w,IntPtr l);
  [DllImport("user32.dll")] static extern IntPtr SetWindowLongPtrW(IntPtr window,int index,IntPtr value);
  [DllImport("user32.dll")] static extern bool PostMessageW(IntPtr window,int message,IntPtr w,IntPtr l);
  [DllImport("user32.dll")] static extern bool TranslateMessage(ref Msg message);
  [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr window,out Box box);
  [DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr window,out int process);
  [DllImport("user32.dll")] static extern IntPtr SetWindowsHookExW(int kind,QueueProc proc,IntPtr module,int thread);
  [DllImport("user32.dll")] static extern bool UnhookWindowsHookEx(IntPtr hook);
  [DllImport("user32.dll")] static extern IntPtr CallNextHookEx(IntPtr hook,int code,IntPtr w,IntPtr l);
  const int ResultText=0x800,Run=0x8000+77,HoldLimit=400,Gap=90;
  readonly TextChannel channel;
  readonly Action<string> trouble;
  // Text that did not reach the box: the text, whether that is uncertain, the reason, other keys held back.
  readonly Action<string,bool,char,int> missed;
  readonly Func<Size> remote;
  readonly WindowProc windowProc;
  readonly QueueProc queueProc;
  readonly ConcurrentQueue<Action> actions=new ConcurrentQueue<Action>();
  readonly HashSet<int> swallowed=new HashSet<int>();
  // One thing the user did: a key or click, the beginning of a sentence, or its text. Open: more characters may follow.
  sealed class Step{internal Msg Key;internal bool IsKey,Open;internal int Ident;internal string Text;}
  readonly Queue<Step> line=new Queue<Step>();
  Step burst;
  readonly Timer pulse,later,refresh;
  IntPtr window,before,hook;
  int waiting,failures,ident,pressed,mode,place;
  bool enabled,privateBox,asking,askAgain,layoutFollowup,composing,expectText,moving;
  // begun: the workstation knows the box of the current sentence. used: part of that sentence was handed over.
  // paused: a text was not confirmed. lost: the next Enter would send a message that lacks this text.
  // A second Enter can be key repeat. Only an explicit choice on the draft clears this guard.
  bool begun,used,paused,lost;
  char high;
  Rectangle caret,sourceCaret,beforeClick;
  // Number of wide characters confirmed since the last distinct position. No text is kept.
  int covered;
  Point? location;
  bool pendingClick;
  Size clickArea;
  bool positioning,ownCaret;
  [StructLayout(LayoutKind.Sequential)] struct ThreadInfo{
   public int Size,Flags;public IntPtr Active,Focus,Capture,Menu,Move,Caret;public Box Area;
  }
  [DllImport("user32.dll")] static extern IntPtr GetFocus();
  [DllImport("user32.dll")] static extern bool GetGUIThreadInfo(int thread,ref ThreadInfo info);
  [DllImport("user32.dll")] static extern bool CreateCaret(IntPtr window,IntPtr bitmap,int width,int height);
  [DllImport("user32.dll")] static extern bool DestroyCaret();
  [DllImport("user32.dll")] static extern bool SetCaretPos(int x,int y);
#if FIXTURE
  internal int Passed,Entered;
  internal bool Paused{get{return paused;}}
  internal int Clicked,Seen;
  readonly List<string> order=new List<string>();
  // What reached Claude, in this order: confirmed texts, Enter and clicks.
  internal string[] Order{get{lock(order)return order.ToArray();}}
  void Note(string what){lock(order)order.Add(what);}
  void Count(Msg m){if(m.Id==0x201)Note("<click>");if(m.Id==0x100&&m.W.ToInt64()==0x0D)Note("<enter>");if(m.Id>=0x200){Clicked++;return;}Passed++;if(m.Id==0x100&&m.W.ToInt64()==0x0D)Entered++;}
  internal IntPtr Window{get{return window;}}
  internal bool Password{get{return privateBox;}}
  internal Rectangle Caret{get{return caret;}}
#endif
  internal bool Enabled{get{return enabled;}}
  // An earlier helper cannot name a target. It is replaced by the next file service start.
  internal bool OldHelper{get;private set;}
  internal NativeInput(TextChannel channel,Func<Size> remote,Action<string> trouble,Action<string,bool,char,int> missed){
   this.channel=channel;this.remote=remote;this.trouble=trouble;this.missed=missed;
   windowProc=OnWindow;queueProc=OnQueue;
   // The workstation returns to its own input method after 45 seconds without a sign of life.
   pulse=new Timer(delegate{Post(()=>AskCaret());},null,15000,15000);
   refresh=new Timer(delegate{Post(RefreshCaret);},null,Timeout.Infinite,Timeout.Infinite);
   later=new Timer(delegate{Post(Move);},null,Timeout.Infinite,Timeout.Infinite);
  }
  // Runs on the keyboard window's own thread. All state below belongs to that thread.
  void Post(Action action){
   actions.Enqueue(action);
   if(window!=IntPtr.Zero)PostMessageW(window,Run,IntPtr.Zero,IntPtr.Zero);
  }
  internal bool Attach(IntPtr target){
   if(target==IntPtr.Zero)return false;
   if(target==window)return true;
   Release();
   int process,thread=GetWindowThreadProcessId(target,out process);
   if(thread==0||process!=System.Diagnostics.Process.GetCurrentProcess().Id)return false;
   hook=SetWindowsHookExW(3,queueProc,IntPtr.Zero,thread);
   if(hook==IntPtr.Zero)return false;
   window=target;
   before=SetWindowLongPtrW(target,-4,Marshal.GetFunctionPointerForDelegate(windowProc));
   if(before==IntPtr.Zero){UnhookWindowsHookEx(hook);hook=IntPtr.Zero;window=IntPtr.Zero;return false;}
   Post(()=>Associate(enabled&&!privateBox));
   return true;
  }
  void Release(){
   if(window==IntPtr.Zero)return;
   place++;covered=0;DropAnchor();location=null;beforeClick=sourceCaret=caret=Rectangle.Empty;
   SetWindowLongPtrW(window,-4,before);UnhookWindowsHookEx(hook);
   window=before=hook=IntPtr.Zero;
   Clear();
  }
  void Associate(bool on){covered=0;ImmAssociateContextEx(window,IntPtr.Zero,on?0x10u:0u);if(!on){composing=false;DropAnchor();beforeClick=sourceCaret=caret=Rectangle.Empty;location=null;}}

  // Asks the workstation to hand its input box over, or to give it back to the Linux input method.
  internal void Use(bool windows,Action<bool> done){
   // Run both directions on the keyboard thread, in menu order. Do not accept a late
   // acknowledgement from an earlier switch or keep Windows composing during the handoff.
   Post(()=>{
    int ticket=++mode;
    if(!windows){
     if(composing)Finish();
     enabled=false;Associate(false);
    }
    Action<TextChannel.Reply> complete=r=>Post(()=>{
     if(ticket!=mode)return;
     enabled=windows&&r.Received&&r.Status=='2';
     OldHelper=windows&&r.Received&&r.Status=='Y';
     failures=0;privateBox=false;
     Associate(enabled);
     if(enabled)AskCaret();
     if(done!=null)done(windows?enabled:r.Received&&r.Status=='F');
    });
    if(!channel.Send(windows?'W':'L',windows?TextChannel.Version():null,complete))complete(new TextChannel.Reply());
   });
  }
  // The picture carries clicks, while the IME has a faster, separate channel.
  // Coalesce follow-up position queries. Never replay a click, key or committed text.
  void AfterEdit(bool firstLayout=false){
   if(!enabled)return;
   layoutFollowup=firstLayout;
   refresh.Change(firstLayout?45:125,Timeout.Infinite);
  }
  void RefreshCaret(){
   // A moving editor can publish a second layout after its initial focus.
   // One last look while still composing. No periodic retries or key events.
   if(layoutFollowup&&composing&&!used)AfterEdit();
   AskCaret();
  }
  void AskCaret(){
   if(!enabled||window==IntPtr.Zero)return;
   if(asking){askAgain=true;return;}
   int ticket=mode,where=place;
   asking=channel.Send('C',null,r=>Post(()=>{
    asking=false;
    if(ticket==mode&&where==place)Learn(r);
    if(askAgain){askAgain=false;AskCaret();}
   }));
  }
  void Learn(TextChannel.Reply r,string confirmed=null){
   if(!enabled)return;
   if(!r.Received){
    covered=0;
    if(r.Held||++failures<3)return;
    enabled=false;Associate(false);
    Use(false,ok=>trouble(ok?"已切回虚拟机输入法。":"输入法未就绪，请点回输入框后重新切换。"));
    return;
   }
   failures=0;
   // S: the focused box hides what is typed. Input methods must stay off there.
   bool hide=r.Status=='S';
   if(hide!=privateBox&&"YSNM".IndexOf(r.Status)>=0){privateBox=hide;Associate(!hide);}
   if(privateBox)return;
   // Chromium can echo the same nonempty rectangle for B, T and every C until
   // the next native key. Repeated observations of it cannot undo a reservation.
   if(r.Status!='Y'||r.Caret.Location!=sourceCaret.Location)covered=0;
   else if(confirmed!=null)covered=Reserve(covered,confirmed);
   sourceCaret=r.Caret;
   Position();
  }
  // Coordinates always belong to the focused RDP input window. No screen reads.
  internal static Rectangle Anchor(Size client,Rectangle source,Size desktop,Point? click){
   int w=client.Width,h=client.Height;
   if(w<2||h<2)return Rectangle.Empty;
   if(desktop.Width>0&&desktop.Height>0&&source.X>=0&&source.Y>=0&&
      source.X<desktop.Width&&source.Y<desktop.Height&&source.Height>0&&source.Height<=desktop.Height&&
      (source.X!=0||source.Y!=0)){
    double sx=(double)w/desktop.Width,sy=(double)h/desktop.Height;
    int x=(int)(source.X*sx),y=(int)(source.Y*sy);
    int height=Math.Min(h,Math.Max(1,(int)(source.Height*sy)));
    return new Rectangle(x,Math.Min(h-height,y),Math.Max(1,(int)(Math.Min(8,Math.Max(0,source.Width))*sx)),height);
   }
   // Some Electron fields return a zero rectangle before the first confirmed character.
   Point p=click.GetValueOrDefault();
   bool inside=click.HasValue&&p.X>=0&&p.X<w&&p.Y>=0&&p.Y<h&&(p.X!=0||p.Y!=0);
   int line=Math.Min(h,20);
   return new Rectangle(inside?p.X:w/2,Math.Max(0,Math.Min(h-line,inside?p.Y-line/2:h*2/3)),1,line);
  }
  // An editor can keep echoing the pre-click caret across every poll. Compare
  // rows in client pixels. A real new position, even far left of the click,
  // wins immediately. This is only a display hint, never a new input target.
  internal static Rectangle ClickAnchor(Size client,Rectangle source,Size desktop,Point? click,Rectangle previous){
   Rectangle at=Anchor(client,source,desktop,click);
   bool stale=previous.Height<=0||
      (Math.Abs((long)previous.X-source.X)<=2&&Math.Abs((long)previous.Y-source.Y)<=2);
   if(stale&&click.HasValue&&
      new Rectangle(Point.Empty,client).Contains(click.Value)&&click.Value!=Point.Empty&&
      Math.Abs(click.Value.Y-at.Y-at.Height/2)>Math.Max(32,2*at.Height))
    return Anchor(client,Rectangle.Empty,desktop,click);
   return at;
  }
  const int MaxInline=8;
  static int Reserve(int prior,string text){
   if(prior+text.Length>MaxInline)return MaxInline+1;
   foreach(char c in text)if(c<'\u3400'||c>'\u9fff')return MaxInline+1;
   return prior+text.Length;
  }
  // A display hint only. Keep the original measured anchor separate. Short Chinese
  // words in a stale single line get a conservative full-width advance. With mixed
  // text, long runs or no horizontal room, put preedit off the occupied row.
  internal static Rectangle Beside(Size client,Rectangle anchor,int cells){
   if(cells<=0||anchor.Height<=0)return anchor;
   int h=anchor.Height;
   int advance=(int)Math.Ceiling(cells*h*0.9);
   if(cells<=MaxInline&&client.Width-anchor.X>=advance+5*h)
    return new Rectangle(anchor.X+advance,anchor.Y,anchor.Width,h);
   int gap=Math.Max(2,h/5);
   int y=anchor.Bottom+gap;
   if(y+h>client.Height)y=Math.Max(0,anchor.Y-h-gap);
   return new Rectangle(Math.Min(anchor.X,Math.Max(0,client.Width-5*h)),y,anchor.Width,h);
  }
  bool CaretOwner(out IntPtr owner){
   owner=IntPtr.Zero;
   int process,thread=GetWindowThreadProcessId(window,out process);
   var info=new ThreadInfo{Size=Marshal.SizeOf(typeof(ThreadInfo))};
   if(thread==0||!GetGUIThreadInfo(thread,ref info))return false;
   owner=info.Caret;return true;
  }
  void DropAnchor(){
   IntPtr owner;
   if(ownCaret&&window!=IntPtr.Zero&&CaretOwner(out owner)&&owner==window)DestroyCaret();
   ownCaret=false;
  }
  void Position(){
   Box b;
   if(!enabled||privateBox||positioning||window==IntPtr.Zero||!GetClientRect(window,out b))return;
   var client=new Size(b.R-b.L,b.B-b.T);
   var desk=remote();
   if(client!=clickArea){location=null;pendingClick=false;}
   var measured=Anchor(client,sourceCaret,desk,location);
   var at=pendingClick?ClickAnchor(client,sourceCaret,desk,location,beforeClick):measured;
   if(at==measured&&sourceCaret.Height>0)pendingClick=false;
   caret=Beside(client,at,covered);
   if(caret.Height<=0||GetFocus()!=window)return;
   IntPtr c=ImmGetContext(window);
   if(c==IntPtr.Zero)return;
   positioning=true;
   try{
    // Modern Chinese IMEs may also consult the thread's system caret. Leave another control's caret alone.
    IntPtr owner;
    if(composing&&CaretOwner(out owner)){
     if(owner==IntPtr.Zero)ownCaret=CreateCaret(window,IntPtr.Zero,1,caret.Height);
     if(ownCaret&&(owner==IntPtr.Zero||owner==window))SetCaretPos(caret.X,caret.Y);
    }
    var form=new CompositionForm{Style=0x20,At=new Point32{X=caret.X,Y=caret.Y}};
    ImmSetCompositionWindow(c,ref form);
    var list=new CandidateForm{Style=0x80,At=form.At,Area=new Box{L=caret.X,T=caret.Y,R=caret.Right,B=caret.Bottom}};
    ImmSetCandidateWindow(c,ref list);
   }finally{positioning=false;ImmReleaseContext(window,c);}
  }
  string Finished(){
   IntPtr c=ImmGetContext(window);
   if(c==IntPtr.Zero)return "";
   try{
    int size=ImmGetCompositionStringW(c,ResultText,null,0);
    if(size<=0||size>200000)return "";
    var data=new byte[size];ImmGetCompositionStringW(c,ResultText,data,size);
    return Encoding.Unicode.GetString(data);
   }finally{ImmReleaseContext(window,c);}
  }
  // Remembers in the workstation which box has the focus now. Text for any other box is refused there.
  void Begin(){
   begun=true;used=false;unchecked{ident++;}
   Put(new Step{Ident=ident});AfterEdit();
  }
  void Commit(string text){
   if(text.Length==0)return;
   if(!begun||used&&!composing)Begin();
   used=true;
   for(int at=0;at<text.Length;){
    int n=Math.Min(1500,text.Length-at);
    if(at+n<text.Length&&char.IsHighSurrogate(text[at+n-1]))n--;
    Put(new Step{Ident=ident,Text=text.Substring(at,n)});at+=n;
   }
  }
  void Put(Step step){line.Enqueue(step);Move();}
  bool Busy{get{return waiting>0||line.Count>0;}}
  // Hands over what is first in line. A key waits until the texts before it are confirmed. A sentence after a key
  // waits a moment, because keys travel with the picture and texts on their own, shorter way.
  void Move(){
   if(moving)return;
   moving=true;
   try{
    while(line.Count>0){
     var s=line.Peek();
     if(s.IsKey){
      if(waiting>0)return;
      line.Dequeue();Press(s.Key);
      CallWindowProcW(before,s.Key.Window,s.Key.Id,s.Key.W,s.Key.L);
      if(s.Key.Id==0x202){AskCaret();AfterEdit();}
      continue;
     }
     int rest=Gap-unchecked(Environment.TickCount-pressed);
     if(rest>0&&rest<=Gap){later.Change(rest,Timeout.Infinite);return;}
     if(s.Open)return;
     line.Dequeue();
     if(s.Text==null){
      int ticket=mode,where=place;
      channel.Send('B',TextChannel.Named(s.Ident,""),r=>Post(()=>{
       if(mode!=ticket||place!=where)return;
       Learn(r);
       // A newly focused editor may not have seen a native key yet. Its first
       // layout can lag focus. Query it now and keep the coalesced follow-up.
       if(r.Received&&r.Status=='Y'&&ident==s.Ident&&composing&&!used){
        AskCaret();AfterEdit(true);
       }
      }));
     }
     else if(paused){lost=true;missed(s.Text,false,'P',0);}
     else{
      waiting++;
      if(!channel.Send('T',TextChannel.Named(s.Ident,s.Text),r=>Post(()=>Delivered(r,s.Text))))Delivered(new TextChannel.Reply(),s.Text);
     }
    }
   }finally{moving=false;}
  }
  // A key or click that goes to the control now.
  void Press(Msg m){
   int vk=(int)(m.W.ToInt64()&0xFFFF);
   if(m.Id==0x201||m.Id==0x202){
    long xy=m.L.ToInt64();location=new Point(unchecked((short)xy),unchecked((short)(xy>>16)));
    Box b;
    pendingClick=GetClientRect(window,out b);
    clickArea=new Size(b.R-b.L,b.B-b.T);
    if(sourceCaret.Height>0)beforeClick=sourceCaret;
    place++;covered=0;sourceCaret=Rectangle.Empty;
    // The RDP control can consume WM_LBUTTONUP in its message loop,
    // before the subclass sees it. Move the display hint immediately.
    // Coalesce a fresh measurement even when no window callback follows.
    if(enabled&&!privateBox){
     Position();
     if(m.Id==0x202)AfterEdit();
    }
   }
   if((m.Id==0x100||m.Id==0x104)&&(vk<0x10||vk>0x14)){covered=0;beforeClick=Rectangle.Empty;pendingClick=false;}
   if(m.Id==0x101&&vk!=0xE5&&vk!=0xE7)AfterEdit();
   if(m.Id==0x201||m.Id==0x204||m.Id==0x207||(m.Id==0x100||m.Id==0x104)&&(vk<0x10||vk>0x14))pressed=Environment.TickCount;
#if FIXTURE
   Count(m);
#endif
  }
  // Ends the composition now, as Windows programs do when the user clicks elsewhere. The text arrives in OnWindow.
  void Finish(){
   IntPtr c=ImmGetContext(window);
   if(c==IntPtr.Zero)return;
   try{ImmNotifyIME(c,0x15,1,0);}finally{ImmReleaseContext(window,c);}
  }
  // Emoji panel, voice typing and similar tools send single characters. A burst travels as one text.
  void One(char c){
   if(char.IsHighSurrogate(c)){high=c;return;}
   string text=char.IsLowSurrogate(c)?(high!=0?new string(new[]{high,c}):""):c.ToString();
   high=(char)0;
   if(text.Length==0)return;
   if(burst!=null&&burst.Text.Length>=1000){burst.Open=false;burst=null;}
   if(burst==null){
    if(!begun||!composing)Begin();
    used=true;
    var mine=burst=new Step{Ident=ident,Text=text,Open=true};
    Put(mine);
    Post(()=>{mine.Open=false;if(burst==mine)burst=null;Move();});
   }else burst.Text+=text;
  }
  void Delivered(TextChannel.Reply r,string text){
   if(waiting>0)waiting--;
   bool ok=r.Received&&r.Status=='Y',enter=false;
#if FIXTURE
   if(ok)Note(text);
#endif
   if(!ok){
    // Keys and clicks behind it must not act on a sentence that is incomplete. A click may be on Send.
    // Texts behind it are not typed either. Move reports them.
    int dropped=0;bool more=false;
    lost=paused=true;
    for(int n=line.Count;n>0;n--){
     var s=line.Dequeue();
     if(!s.IsKey||s.Key.Id==0x101||s.Key.Id==0x105){more|=s.Text!=null;line.Enqueue(s);continue;}
     if(s.Key.Id==0x100&&s.Key.W.ToInt64()==0x0D)enter=true;
     else if(s.Key.Id==0x100||s.Key.Id==0x201)dropped++;
    }
    char why=r.Received?r.Status:r.Sent?'U':r.Held?'P':'L';
    missed(text,why=='U',why,dropped);
    if(enter&&!more)Warn();
   }
   Learn(r,ok?text:null);
   if(ok)AfterEdit();
   Move();
  }
  // The picture is gone. Keys and clicks for it must not act on the next one. Texts that never left are reported.
  internal void Quiet(){Post(Clear);}
  void Clear(){
   var left=line.Where(s=>s.Text!=null).Select(s=>s.Text).ToArray();
   covered=0;line.Clear();burst=null;swallowed.Clear();composing=begun=used=false;high=(char)0;
   foreach(string text in left){lost=paused=true;missed(text,false,'L',0);}
  }
  // The user has read the notice. put: type the text into the box that has the focus now, once.
  // more: other texts still wait for a decision, so nothing new may overtake them.
  internal void Settle(string put,bool more){
   Post(()=>{
    lost=false;Resume();
    if(put!=null){composing=false;Begin();Commit(put);}
    if(more)lost=paused=true;
   });
  }
  void Resume(){if(!paused)return;paused=false;channel.Continue();}
  static int Scan(IntPtr l){return (int)(l.ToInt64()>>16)&0x1FF;}
  // Do not let Enter send an incomplete draft, including a second press while its warning is collapsed.
  void Warn(){lost=true;missed("",false,'E',0);}
  bool Withhold(ref Msg m){
   if((m.W.ToInt64()&0xFFFF)!=0x0D)return false;
   int scan=Scan(m.L);
   if(m.Id==0x101)return swallowed.Remove(scan);
   if(m.Id!=0x100)return false;
   if((m.L.ToInt64()&0x40000000)!=0&&swallowed.Contains(scan))return true;
   if(!lost)return false;
   swallowed.Add(scan);Warn();
   return true;
  }
  bool Hold(Msg m){if(line.Count<HoldLimit)Put(new Step{IsKey=true,Key=m});return true;}
  // True when the control must not see this key message.
  bool Take(ref Msg m){
   int vk=(int)(m.W.ToInt64()&0xFFFF);
   switch(m.Id){
    case 0x201:case 0x203:case 0x204:case 0x206:case 0x207:case 0x209:
     // A click ends the sentence where it was begun. Only then may the focus move.
     if(composing)Finish();
     goto case 0x202;
    case 0x202:case 0x205:case 0x208:
     bool press=m.Id!=0x202&&m.Id!=0x205&&m.Id!=0x208;
     if(line.Count>0||press&&waiting>0)return Hold(m);
     // With this click the user has chosen a place. New text may go there. Missed text still waits for a decision.
     if(press)Resume();
     return false;
    case 0x100:case 0x104:
     // 0xE5: the input method uses this key. 0xE7: emoji panel, voice typing and similar tools.
     if(vk==0xE5||vk==0xE7){
      if(vk==0xE5){swallowed.Add(Scan(m.L));if(!composing)Begin();}
      expectText=true;TranslateMessage(ref m);return true;
     }
     expectText=false;
     if(Busy)return Hold(m);
     return false;
    case 0x101:case 0x105:
     if(vk==0xE7||swallowed.Remove(Scan(m.L)))return true;
     if(Busy)return Hold(m);
     return false;
    case 0x102:
     if(expectText&&vk>=0x20){One((char)vk);return true;}
     return false;
   }
   return false;
  }
  IntPtr OnQueue(int code,IntPtr taken,IntPtr message){
#if FIXTURE
   if(code>=0&&taken.ToInt64()==1){var seen=(Msg)Marshal.PtrToStructure(message,typeof(Msg));if(seen.Window==window&&(seen.Id==0x100||seen.Id==0x101||seen.Id==0x201||seen.Id==0x202))Seen++;}
#endif
   if(code>=0&&taken.ToInt64()==1&&(enabled&&!privateBox||lost||swallowed.Count>0)){
    try{
     var m=(Msg)Marshal.PtrToStructure(message,typeof(Msg));
     if(m.Window==window&&(m.Id>=0x100&&m.Id<=0x105||m.Id>=0x201&&m.Id<=0x209)){
      if(m.Id<0x200&&Withhold(ref m)||enabled&&!privateBox&&Take(ref m)){m.Id=0;m.W=m.L=IntPtr.Zero;Marshal.StructureToPtr(m,message,false);}
      else Press(m);
     }
    }catch(Exception){/* Never let an exception cross into the control's message loop. */}
   }
   return CallNextHookEx(hook,code,taken,message);
  }
  IntPtr OnWindow(IntPtr h,int message,IntPtr w,IntPtr l){
   IntPtr next=before;
   try{
    if(message==Run){Action action;while(actions.TryDequeue(out action))action();return IntPtr.Zero;}
    if(message==0x82){Release();return CallWindowProcW(next,h,message,w,l);}
    if(enabled&&!privateBox){
     switch(message){
      case 0x286:One((char)w.ToInt64());return IntPtr.Zero;
      case 0x10D:{
       if(!begun||used)Begin();composing=true;Position();
       var result=DefWindowProcW(h,message,w,l);Position();return result;
      }
      case 0x10E:composing=false;DropAnchor();return DefWindowProcW(h,message,w,l);
      case 0x10F:
       long flags=l.ToInt64();
       if((flags&ResultText)!=0){Commit(Finished());flags&=~(long)ResultText;}
       return flags!=0?DefWindowProcW(h,message,w,(IntPtr)flags):IntPtr.Zero;
      case 0x282:{
       var result=DefWindowProcW(h,message,w,l);
       if(w.ToInt64()==5||w.ToInt64()==3)Position(); // IMN_OPENCANDIDATE / IMN_CHANGECANDIDATE
       return result;
      }
      case 0x281:case 0x284:case 0x285:case 0x288:return DefWindowProcW(h,message,w,l);
     }
    }
    if(message==0x8){place++;covered=0;DropAnchor();location=null;beforeClick=sourceCaret=caret=Rectangle.Empty;}
    if(enabled&&(message==0x202||message==0x7)){
     var done=CallWindowProcW(next,h,message,w,l);
     Position();AskCaret();AfterEdit();return done;
    }
   }catch(Exception){/* Fall through to the control. */}
   return CallWindowProcW(next,h,message,w,l);
  }
  public void Dispose(){Release();pulse.Dispose();later.Dispose();refresh.Dispose();channel.Dispose();}
 }
}
