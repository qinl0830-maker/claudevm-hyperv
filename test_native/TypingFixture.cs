using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace ClaudeVM {
 // What happens to a sentence when something changes before it is finished. Second half of LiveFixture.
 internal static partial class LiveFixture {
  [DllImport("user32.dll")] static extern int GetKeyboardLayoutList(int n,IntPtr[] list);
  [DllImport("user32.dll")] static extern IntPtr ActivateKeyboardLayout(IntPtr layout,uint flags);
  static string Bar(){string s="";On(()=>s=Field<Panel>(w,"strip").Visible?Field<Label>(w,"stripText").Text:"");return s;}
  // Only read the text after a user action. The default notification must not quote it.
  static string PeekValue(){
   string text="";On(()=>{var item=Field<Label>(w,"draftPreview");text=item.Visible?item.Text:"";});return text;
  }
  static bool Pending(string part){
   string value="";On(()=>value=Field<MissedText>(w,"missed").Preview());return value.Contains(part);
  }
  static string Offer(string name){string s="";On(()=>{var b=Field<Button>(w,name);s=b.Visible?b.Text:"";});return s;}
  static void Press(string name){On(()=>Field<Button>(w,name).PerformClick());}
  static void Settled(){Until(3000,()=>Bar()==""&&!ime.Paused);Thread.Sleep(60);}
  // A sentence that is still being composed. The workstation has been told that it began.
  static bool Half(string text){
   int before=Events("begin").Count;bool ok=false;
   There(()=>{
    IntPtr h=ime.Window,c=ImmGetContext(h);
    if(c==IntPtr.Zero)return;
    try{ImmSetOpenStatus(c,true);var b=Encoding.Unicode.GetBytes(text);ok=ImmSetCompositionStringW(c,9,b,b.Length,null,0);}
    finally{ImmReleaseContext(h,c);}
   });
   return ok&&Until(3000,()=>Events("begin").Count>before);
  }
  static void Finish(){There(()=>{IntPtr h=ime.Window,c=ImmGetContext(h);if(c==IntPtr.Zero)return;try{ImmNotifyIME(c,0x15,1,0);}finally{ImmReleaseContext(h,c);}});}
  static void Click(int x,int y){
   var at=(IntPtr)(y<<16|x);int seen=ime.Seen;
   PostMessageW(ime.Window,0x201,(IntPtr)1,at);PostMessageW(ime.Window,0x202,IntPtr.Zero,at);
   Until(1000,()=>ime.Seen>=seen+2);
  }
  // Confirmed texts, Enter presses and clicks in the order in which they were handed to the Claude window.
  static List<string> Received(int skip){return ime.Order.Skip(skip).ToList();}
  static int Mark(){return Received(0).Count;}

  static void Targets(Guid id){
   On(()=>Field<System.Windows.Forms.Timer>(w,"pasteTimer").Stop()); // the other half of the test writes that file
   int n=Texts().Count;
   bool half=Half("发给甲的话");Tell("move");Finish();
   Check("没写完就换了输入框，文字不会进到新框里",half&&Until(3000,()=>Pending("发给甲的话"))&&Texts().Count==n);
   Check("待确认时不公开原文",!Bar().Contains("发给甲的话")&&PeekValue()==""&&Offer("stripPeek")=="查看");
   bool fits=false;On(()=>{var p=Field<Panel>(w,"strip");fits=p.Width<w.ClientSize.Width&&p.Height<w.ClientSize.Height/3&&p.Left>0&&p.Right<=w.ClientSize.Width;});
   Check("输入提示只占窗口一角，不占满一行",fits);
   SessionFixture.Shot(w,"draft-quiet");
   // Keep the private test form away from the pointer without moving the user's mouse.
   On(()=>{var p=Field<Panel>(w,"strip");if(p.ClientRectangle.Contains(p.PointToClient(Cursor.Position)))w.Left-=p.Width+4;});
   Check("五秒后自动收起，没有丢弃暂存文字",Until(6500,()=>Bar()=="")&&Pending("发给甲的话"));
   On(()=>Field<Action>(Field<TitleButton>(w,"draft"),"click")());
   Check("自动收起后仍能打开待确认的输入",Bar().Contains("已切换")&&PeekValue()=="");
   bool badge=false;
   On(()=>{var mark=Field<TitleButton>(w,"draft");var menu=Field<TitleButton>(w,"button");
    badge=mark.Visible&&mark.Right<=menu.Left&&mark.Left>=w.Left;Field<Action>(mark,"click")();});
   Check("收起后保留标题栏入口和草稿",badge&&Bar()==""&&Pending("发给甲的话"));
   SessionFixture.Shot(w,"draft-folded");
   On(()=>Field<Action>(Field<TitleButton>(w,"draft"),"click")());
   Check("标题栏可以找回，仍然隐藏原文",Bar().Contains("已切换")&&PeekValue()=="");
   Press("stripPeek");Check("只有主动查看才能读到暂存文字",PeekValue()=="发给甲的话");
   Press("stripPeek");Check("再次点击隐藏暂存文字",PeekValue()=="");
   Press("stripPeek");
   On(()=>{w.WindowState=FormWindowState.Minimized;w.WindowState=FormWindowState.Normal;});
   Check("最小化后不再展示原文，草稿仍可找回",PeekValue()==""&&Pending("发给甲的话"));
   Check("说明原因，并让用户决定",Bar().Contains("已切换")&&Offer("stripPut")=="放到光标处"&&Offer("stripDone")=="不要了");
   SessionFixture.Shot(w,"typing-missed");
   int enters=ime.Entered;
   Compose("接着打的一句");
   Check("停下之后，后面打的文字也先不提交",Until(2000,()=>Pending("接着打的一句"))&&Texts().Count==n);
   Key(0x0D,0x1C);
   Check("停下之后，回车先拦下",Until(2000,()=>Bar().Contains("回车已拦下")&&Pending("发给甲的话")&&!Bar().Contains("发给甲的话"))&&ime.Entered==enters);
   Press("stripPut");
   Check("用户点「放到光标处」后，按原来的顺序只输入一次",Until(3000,()=>Texts().Count==n+1)&&Texts().Last()=="发给甲的话接着打的一句");
   Settled();Thread.Sleep(300);
   Check("之后恢复正常，没有重复",Texts().Count==n+1&&Bar()=="");
   Key(0x0D,0x1C);
   Check("处理完以后回车直接发送",Until(2000,()=>ime.Entered==enters+1));

   n=Texts().Count;half=Half("这是口令");Tell("hidden");Finish();
   bool told=Until(3000,()=>Bar().Contains("密码框"));
   Check("中途切到密码框，文字不会输入，也不会显示出来",half&&told&&!Bar().Contains("口令")&&PeekValue()==""&&Offer("stripPeek")==""&&Offer("stripPut")==""&&Texts().Count==n);
   Tell("text");Click(300,300);
   Press("stripDone");Settled();
   Check("回到普通输入框后可以继续",Until(3000,()=>!ime.Password&&Context()));
   Compose("继续写");
   Check("密码框的文字没有补发",Until(3000,()=>Texts().Count==n+1)&&Texts().Last()=="继续写");

   n=Texts().Count;Tell("unsure");Compose("也许到了");
   told=Until(3000,()=>Bar().Contains("是否已输入"));
   Check("不确定有没有到时，直接说明并请用户核对",told&&Offer("stripPut")=="没有，放到光标处"&&Offer("stripDone")=="已经有了");
   SessionFixture.Shot(w,"typing-unsure");
   Press("stripDone");Settled();Thread.Sleep(400);
   Check("用户说已经有了，就不再输入",Texts().Count==n&&Bar()=="");
   Tell("unsure");Compose("第一句不确定");Compose("第二句没提交");
   told=Until(3000,()=>Pending("第一句不确定"));Thread.Sleep(200);
   bool alone=!Pending("第二句")&&!Bar().Contains("第一句不确定");
   Press("stripDone");
   told&=Until(2000,()=>Pending("第二句没提交"));
   Press("stripPut");
   Check("不确定的和确定没到的分开问",told&&alone&&Until(3000,()=>Texts().Count==n+1)&&Texts().Last()=="第二句没提交");
   Settled();

   int from=Mark();half=Half("点别处之前的字");Click(300,300);
   Check("打字中途点了别处，文字先落在原来的框，再执行点击",half&&Until(3000,()=>Received(from).Count>=2)&&Received(from).SequenceEqual(new[]{"点别处之前的字","<click>"}));
   from=Mark();Tell("slow");Compose("慢一点到");Click(310,310);
   Check("文字还在路上时，点击也会等着",Until(3000,()=>Received(from).Count>=2)&&Received(from).SequenceEqual(new[]{"慢一点到","<click>"}));

   from=Mark();Tell("slow");Compose("第一条");Key(0x0D,0x1C);Compose("第二条");Click(320,320);Compose("第三条");Key(0x0D,0x1C);
   Check("线路慢的时候，文字、回车和点击仍按操作的先后到达",Until(4000,()=>Received(from).Count>=6)&&Received(from).SequenceEqual(new[]{"第一条","<enter>","第二条","<click>","第三条","<enter>"}));
   from=Mark();var want=new List<string>();
   for(int i=0;i<40;i++){Compose("第"+i+"条");Key(0x0D,0x1C);want.Add("第"+i+"条");want.Add("<enter>");}
   bool all=Until(8000,()=>Received(from).Count>=80);Thread.Sleep(150);
   Check("连续 40 次「打字、回车」，每个回车都在自己那句之后",all&&Received(from).SequenceEqual(want));
   from=Mark();
   foreach(char c in "表情😀和语音")PostMessageW(ime.Window,0x100,(IntPtr)0xE7,(IntPtr)((int)c<<16|1));
   // Windows turns such a key into the character itself. Without a real sender the character is posted here.
   There(()=>typeof(NativeInput).GetField("expectText",Any).SetValue(ime,true));
   foreach(char c in "表情😀和语音")PostMessageW(ime.Window,0x102,(IntPtr)(int)c,(IntPtr)1);
   Until(3000,()=>string.Concat(Received(from)).Length>=8);Thread.Sleep(200);
   Check("表情和语音一个一个送来的字符，合起来完整且不重复",string.Concat(Received(from))=="表情😀和语音");
  }

  static void Interruptions(Guid id){
   int n=Texts().Count;
   bool half=Half("线路断开前");Tell("kick");PostMessageW(ime.Window,0x202,IntPtr.Zero,IntPtr.Zero);
   Until(2000,()=>Events("kicked").Count>0);Thread.Sleep(200);Finish();
   Check("输入连接中途断开，重连后不会把旧句子送出去",half&&Until(4000,()=>Pending("线路断开前"))&&Texts().Count==n);
   Press("stripPut");
   Check("用户确认后才补上，只补一次",Until(3000,()=>Texts().Count==n+1)&&Texts().Last()=="线路断开前");
   Settled();

   n=Texts().Count;half=Half("最小化之前");
   On(()=>w.WindowState=FormWindowState.Minimized);Thread.Sleep(200);On(()=>w.WindowState=FormWindowState.Normal);Thread.Sleep(300);
   Finish();Thread.Sleep(400);
   int extra=Texts().Count-n;
   Check("打字中途最小化再还原，文字最多到一次",half&&(extra==0||extra==1&&Texts().Last()=="最小化之前"));
   Compose("还原之后");
   Check("还原后照常输入",Until(3000,()=>Texts().Count==n+extra+1)&&Texts().Last()=="还原之后"&&Bar()=="");

   var list=new IntPtr[16];int count=GetKeyboardLayoutList(16,list);IntPtr back=IntPtr.Zero;
   if(count>1){
    n=Texts().Count;half=Half("切换之前");
    There(()=>{back=ActivateKeyboardLayout((IntPtr)1,0);});Thread.Sleep(300);
    There(()=>ActivateKeyboardLayout(back,0));Thread.Sleep(200);
    Finish();Thread.Sleep(300);extra=Texts().Count-n;
    Compose("切换回来");
    Check("打字中途切换输入法，不重复，切回来照常输入",half&&extra<=1&&Until(3000,()=>Texts().Count==n+extra+1)&&Texts().Last()=="切换回来");
   }else Console.WriteLine("INFO 这台电脑只有一种键盘布局，没有测试切换");

   // The picture breaks off while a sentence is on its way and Enter is already waiting behind it.
   n=Texts().Count;int from=Mark();Tell("slow");Compose("断线时在路上");Key(0x0D,0x1C);Compose("还没送出的一句");Thread.Sleep(80);Tell("cut");
   bool lost=Until(8000,()=>Phase()=="Lost");Thread.Sleep(500);
   SessionWindow.Open(id,"1366x768",true);
   bool again=Until(15000,()=>Phase()=="Live")&&Until(6000,()=>ime.Enabled&&ime.Window!=IntPtr.Zero&&Context());
   On(()=>Field<System.Windows.Forms.Timer>(w,"pasteTimer").Stop());Thread.Sleep(400);
   Check("画面断线重连后，路上的文字只到一次，等着的回车不会补发",lost&&again&&Received(from).SequenceEqual(new[]{"断线时在路上"}));
   Check("断线时还没送出的文字不会自动补，也不会不声不响地丢掉",Until(3000,()=>Pending("还没送出的一句"))&&Texts().Count==n+1);
   Press("stripDone");Settled();
   Compose("重连之后");
   Check("重连后照常输入",Until(3000,()=>Texts().Count==n+2)&&Texts().Last()=="重连之后"&&Bar()=="");

   n=Texts().Count;Tell("unsure");Compose("只在主动查看时出现");
   bool pending=Until(3000,()=>Pending("只在主动查看时出现"));
   Press("stripPeek");bool shown=PeekValue()=="只在主动查看时出现";
   Tell("cut");lost=Until(8000,()=>Phase()=="Lost");Thread.Sleep(200);
   bool cleared=false;
   On(()=>cleared=Field<Label>(w,"draftPreview").Text==""&&!Field<bool>(w,"revealed"));
   Check("断线时立即清除查看过的预览",pending&&shown&&lost&&cleared);
   SessionWindow.Open(id,"1366x768",true);
   again=Until(15000,()=>Phase()=="Live")&&Until(6000,()=>ime.Enabled&&Context());
   On(()=>Field<System.Windows.Forms.Timer>(w,"pasteTimer").Stop());
   Check("恢复后只保留待确认入口，不露原文也不重发",again&&PeekValue()==""&&Bar()==""&&Pending("只在主动查看时出现")&&Texts().Count==n);
   On(()=>Field<Action>(Field<TitleButton>(w,"draft"),"click")());
   Press("stripDone");Settled();
  }
  static void OldHelper(){
   Tell("old");Toggle();
   Check("工作机助手还是旧版时，不冒险使用，并说明会自动更新",Until(4000,()=>Bar().Contains("旧版"))&&!ime.Enabled);
   Tell("new");Toggle();
  }
 }
}
