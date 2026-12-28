using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace ClaudeVM {
 // The Claude window with the real remote desktop control and the installed Windows input method,
 // connected to the loopback server. The text side runs the workstation's own protocol code.
 // Everything happens on an invisible desktop. No virtual machine takes part.
 internal static partial class LiveFixture {
  [DllImport("user32.dll")] static extern bool PostMessageW(IntPtr w,int m,IntPtr a,IntPtr b);
  [DllImport("imm32.dll")] static extern IntPtr ImmGetContext(IntPtr w);
  [DllImport("imm32.dll")] static extern bool ImmReleaseContext(IntPtr w,IntPtr c);
  [DllImport("imm32.dll")] static extern bool ImmSetOpenStatus(IntPtr c,bool open);
  [DllImport("imm32.dll",CharSet=CharSet.Unicode)] static extern bool ImmSetCompositionStringW(IntPtr c,int i,byte[] a,int n,byte[] b,int k);
  [DllImport("imm32.dll")] static extern bool ImmNotifyIME(IntPtr c,int a,int i,int v);
  const BindingFlags Any=BindingFlags.Instance|BindingFlags.Static|BindingFlags.NonPublic;
  static string log;static int command;static SessionWindow w;static NativeInput ime;
  static void Check(string name,bool ok){Console.WriteLine((ok?"PASS ":"FAIL ")+name);}
  static T Field<T>(object o,string name){return (T)o.GetType().GetField(name,Any).GetValue(o);}
  static string Phase(){return typeof(SessionWindow).GetField("phase",Any).GetValue(w).ToString();}
  static bool Until(int ms,Func<bool> done){var t=Stopwatch.StartNew();while(t.ElapsedMilliseconds<ms){if(done())return true;Thread.Sleep(15);}return done();}
  static List<Dictionary<string,object>> Events(string kind){
   string all;
   using(var f=new FileStream(log,FileMode.Open,FileAccess.Read,FileShare.ReadWrite))using(var r=new StreamReader(f))all=r.ReadToEnd();
   return all.Split('\n').Select(s=>s.TrimEnd()).Where(s=>s.EndsWith("}")).Select(s=>Bridge.Read(s)).Where(e=>(string)e["event"]==kind).ToList();
  }
  static int Links(){return Events("connected").Count;}
  static List<string> Texts(){return Events("text").Where(e=>true.Equals(e["ok"])).Select(e=>(string)e["text"]).ToList();}
  static void Tell(string name){
   using(var c=new TcpClient()){
    c.Connect("127.0.0.2",command);var s=c.GetStream();s.ReadTimeout=5000;
    var b=Encoding.UTF8.GetBytes(name+"\n");s.Write(b,0,b.Length);s.ReadByte();
   }
  }
  static void On(Action a){w.Invoke(a);}
  // Runs on the keyboard window's own thread, as the input method itself does.
  static void There(Action a){
   var done=new ManualResetEventSlim();
   typeof(NativeInput).GetMethod("Post",Any).Invoke(ime,new object[]{(Action)(()=>{try{a();}finally{done.Set();}})});
   done.Wait(5000);
  }
  static bool Compose(string text){
   bool ok=false;
   There(()=>{
    IntPtr h=ime.Window,c=ImmGetContext(h);
    if(c==IntPtr.Zero)return;
    try{
     ImmSetOpenStatus(c,true);
     var b=Encoding.Unicode.GetBytes(text);
     ok=ImmSetCompositionStringW(c,9,b,b.Length,null,0)&&ImmNotifyIME(c,0x15,1,0);
    }finally{ImmReleaseContext(h,c);}
   });
   return ok;
  }
  static bool Context(){bool has=false;There(()=>{var c=ImmGetContext(ime.Window);has=c!=IntPtr.Zero;if(has)ImmReleaseContext(ime.Window,c);});return has;}
  static void Key(int vk,int scan){
   int seen=ime.Seen;
   PostMessageW(ime.Window,0x100,(IntPtr)vk,(IntPtr)(1|scan<<16));
   PostMessageW(ime.Window,0x101,(IntPtr)vk,new IntPtr(0xC0000001L|(long)scan<<16));
   Until(1000,()=>ime.Seen>=seen+2);
  }
  static void Toggle(){On(()=>typeof(SessionWindow).GetMethod("ToggleIme",Any).Invoke(w,null));}

  // The window part and the typing part run side by side, each with its own server, so the whole test stays short.
  internal static void Run(string ports,bool typing){
   var p=ports.Split(',').Select(int.Parse).ToArray();
   log=Path.Combine(Files.Root,typing?@"tmp\typing-events.txt":@"tmp\live-events.txt");command=p[1];
   var sent=new List<string>();
   SessionWindow.FixturePort=p[0];
   SessionWindow.FixtureText=()=>{var c=new TcpClient{NoDelay=true};c.Connect("127.0.0.2",p[2]);var s=c.GetStream();s.ReadTimeout=4000;return s;};
   Desktop.FixtureSend=m=>{lock(sent)sent.Add(m);return closed&&m=="connect"?13:0;};
   var id=new Guid("5f0c1b1e-9a3d-4f62-8d53-2f1f6a7b9c10");
   // The other part keeps to the input method over there, so nothing of it is in its way.
   SessionWindow.FixtureIme=Path.Combine(Files.Root,"tmp","ime-"+Process.GetCurrentProcess().Id+".txt");
   if(!typing)File.WriteAllText(SessionWindow.FixtureIme,"0");
   Application.EnableVisualStyles();
   var clock=Stopwatch.StartNew();
   SessionWindow.Open(id,"1366x768",true);
   w=(SessionWindow)typeof(SessionWindow).GetField("current",Any).GetValue(null);
   Check("真实控件连上后进入使用状态",Until(15000,()=>Phase()=="Live"));
   if(typing){Typing();Targets(id);Interruptions(id);Off();OldHelper();Console.WriteLine("END");return;}
   Console.WriteLine("INFO 首次连接到可用 "+clock.ElapsedMilliseconds+" ms（其中固定等待 350 ms，本机回环）");
   IntPtr handle=IntPtr.Zero;On(()=>handle=w.Handle);
   Thread.Sleep(2600);
   Check("连上后保持稳定，不会反复重连（连接 "+Links()+" 次）",Links()==1&&Phase()=="Live");
   lock(sent)Check("请求打开 Claude 并设置文字缩放",sent.Contains("connect")&&sent.Any(s=>s.StartsWith("scale-")));
   Resize();
   Minimise();
   Recover(id,handle);
   Paste();
   Console.WriteLine("END");
  }
  static void Resize(){
   int before=Links();
   On(()=>{w.WindowState=FormWindowState.Normal;w.Size=new Size(1101,760);});
   Thread.Sleep(3100);
   bool fits=false;
   On(()=>{var rdp=Field<Control>(w,"client");fits=rdp.Visible&&rdp.Size==DisplayFit.Remote(w.ClientSize);});
   Check("没有动态分辨率通道时画面也填满新尺寸",fits);
   Check("调整窗口不重建桌面连接",Links()==before&&Phase()=="Live");
   On(()=>w.Size=new Size(990,680));
   Thread.Sleep(2600);
   Check("再次拉伸也保留原会话",Links()==before&&Phase()=="Live");
  }
  static void Minimise(){
   int before=Links();
   for(int i=0;i<3;i++){On(()=>w.WindowState=FormWindowState.Minimized);Thread.Sleep(120);On(()=>w.WindowState=FormWindowState.Normal);Thread.Sleep(250);}
   Thread.Sleep(900);
   Check("反复最小化和还原不会断开",Links()==before&&Phase()=="Live");
  }
  static volatile bool closed; // Claude itself is not open in the workstation
  static void Recover(Guid id,IntPtr handle){
   int before=Links();
   Tell("cut");
   Check("断线后转入恢复界面",Until(8000,()=>Phase()=="Lost"));
   Thread.Sleep(300);
   Check("没有重新放行之前不会自行连接",Links()==before);
   var t=Stopwatch.StartNew();
   closed=true;SessionWindow.Open(id,"1366x768",true);
   bool ok=Until(15000,()=>Phase()=="Live");
   Console.WriteLine("INFO 放行后恢复画面 "+t.ElapsedMilliseconds+" ms");
   IntPtr now=IntPtr.Zero;On(()=>now=w.Handle);
   Check("放行后在原窗口恢复画面",ok&&now==handle&&Links()==before+1);
   Func<string> strip=()=>{string s="";On(()=>s=Field<Panel>(w,"strip").Visible?Field<Label>(w,"stripText").Text:"");return s;};
   Check("Claude 没有打开时，用一句话说明怎么办",Until(2500,()=>strip().Contains("双击")));
   SessionFixture.Shot(w,"claude-closed");
   Until(7000,()=>strip()=="");closed=false;
  }
  static void Paste(){
   Func<string> strip=()=>{string s="";On(()=>s=Field<Panel>(w,"strip").Visible?Field<Label>(w,"stripText").Text:"");return s;};
   string file=Desktop.PasteRoute();
   File.WriteAllText(file,"12:00:00 image paste-key focused");Thread.Sleep(800);
   Check("粘贴成功时窗口不打扰",strip()=="");
   File.WriteAllText(file,"12:00:01 files guest-unfocused focused");
   Check("粘贴失败时在窗口里说明原因",Until(2500,()=>strip().Contains("输入框")));
   SessionFixture.Shot(w,"paste-hint");
   Check("提示几秒后自动消失",Until(7000,()=>strip()==""));
  }
  [StructLayout(LayoutKind.Sequential)] struct ImeForm{public int Style;public Point At;public int L,T,R,B;}
  [StructLayout(LayoutKind.Sequential)] struct ImeList{public int Index;public ImeForm Form;}
  [DllImport("imm32.dll")] static extern bool ImmGetCompositionWindow(IntPtr c,out ImeForm form);
  [DllImport("imm32.dll")] static extern bool ImmGetCandidateWindow(IntPtr c,int index,out ImeList list);
  static bool ReportedPosition(Rectangle at){
   bool ok=false;
   There(()=>{
    IntPtr h=ime.Window,c=ImmGetContext(h);
    if(c==IntPtr.Zero)return;
    try{
     ImeForm f;ImeList list;
     bool a=ImmGetCompositionWindow(c,out f),b=ImmGetCandidateWindow(c,0,out list);
     Console.WriteLine("INFO IME position "+a+"/"+b+" "+f.At+" "+list.Form.At+" wanted "+at.Location);
     ok=a&&b&&f.At==at.Location&&list.Form.At==at.Location&&list.Form.B>=at.Bottom;
    }finally{ImmReleaseContext(h,c);}
   });
   return ok;
  }
  static void Typing(){
   bool on=Until(6000,()=>{ime=Field<NativeInput>(w,"native");return ime!=null&&ime.Enabled;});
   Check("没有选过时，默认就用 Windows 输入法，工作机交出输入框",on&&Events("mode").Any(e=>true.Equals(e["windows"])));
   string record=SessionWindow.FixtureIme;Func<string> first=()=>{string s="";On(()=>s=Field<Panel>(w,"strip").Visible?Field<Label>(w,"stripText").Text:"");return s;};
   Check("第一次用上时说明一次，并告诉用户怎么换回去",Until(3000,()=>first().Contains("换回虚拟机"))&&File.ReadAllText(record).Trim()=="1");
   if(!on)return;
   Check("光标位置跟随工作机的输入框",Until(3000,()=>ime.Caret.Height>=18&&Math.Abs(ime.Caret.X-100)<=2&&Math.Abs(ime.Caret.Y-200)<=2));
   var area=new Size(800,600);var desk=new Size(1600,1200);var hit=new Point(540,424);
   Check("候选位置按远端坐标缩放，优先于点击位置",NativeInput.Anchor(area,new Rectangle(200,400,1,40),desk,hit)==new Rectangle(100,200,1,20));
   Check("候选位置在光标为空时靠近点击处",NativeInput.Anchor(area,Rectangle.Empty,desk,hit).Contains(hit));
   Check("零点占位不能导致候选框飞到左上角",NativeInput.Anchor(area,new Rectangle(0,0,1,5),desk,hit).Contains(hit));
   Check("光标越界或还没点击时留在窗口内",NativeInput.Anchor(area,new Rectangle(-1,22,1,10),desk,null).Location==new Point(400,400));
   Check("最小化不使用空窗口的位置",NativeInput.Anchor(Size.Empty,Rectangle.Empty,desk,hit).IsEmpty);
   var oldLine=new Rectangle(200,400,1,40);
   Check("放大桌面中的旧行以本地点击位置为准",NativeInput.ClickAnchor(area,oldLine,desk,hit,oldLine).Contains(hit));
   Check("点击底部输入框，正文光标抖动两个像素仍算旧位置",NativeInput.ClickAnchor(area,new Rectangle(202,398,1,40),desk,hit,oldLine).Contains(hit));
   Check("重新聚焦后首次点击，旧位置在正文中间",NativeInput.ClickAnchor(area,oldLine,desk,hit,Rectangle.Empty).Contains(hit));
   Check("同一行右侧空白处点击按实际行末定位",NativeInput.ClickAnchor(area,oldLine,desk,new Point(510,209),oldLine).X==100);
   Check("新光标与点击不同也优先采用新光标",NativeInput.ClickAnchor(area,new Rectangle(302,200,1,40),desk,hit,oldLine).Location==new Point(151,100));

   int passed=ime.Passed;
   Tell("body_jitter");
   PostMessageW(ime.Window,0x201,(IntPtr)1,(IntPtr)((424<<16)|540));
   PostMessageW(ime.Window,0x202,IntPtr.Zero,(IntPtr)((424<<16)|540));
   bool probed=Until(1800,()=>Events("jitter_probe").Any()&&Field<Rectangle>(ime,"sourceCaret").X==102);
   var aim=ime.Caret;
   Console.WriteLine("INFO click "+hit+" effective "+aim+" measured="+probed);
   Check("点击输入框后正文坐标持续抖动，系统拼音和候选位置仍在点击处",
         probed&&aim.Contains(hit)&&ReportedPosition(aim)&&Texts().Count==0);
   Tell("late_click");PostMessageW(ime.Window,0x202,IntPtr.Zero,(IntPtr)((226<<16)|338));
   Check("空白处点击的首个回执滞后时，无须方向键也跟到行末",
      Until(2300,()=>Events("first_probe").Any()&&Math.Abs(ime.Caret.X-158)<=2)&&ime.Passed==passed);
   Tell("late_word");
   Tell("empty_editor");
   bool composed=Half("你好，世界");
   bool aligned=Until(1500,()=>Events("fresh_position").Any()&&Math.Abs(ime.Caret.X-345)<=2&&Math.Abs(ime.Caret.Y-296)<=2);
   Check("新建空白输入框直接打拼音，第一次位置尚未就绪时自动跟到行首",composed&&aligned);
   Check("首个词的拼音及候选排除区跟随行首，不移动光标也不上屏",ReportedPosition(ime.Caret)&&aligned&&ime.Passed==passed&&Texts().Count==0);
   Finish();
   Check("系统输入法的文字完整到达",composed&&Until(3000,()=>Texts().Contains("你好，世界"))&&Texts().Count==1);
   if(!composed)return;
   Check("选词回执仍含旧坐标时，下一句开始前刷新且不重发",
      Until(2300,()=>Math.Abs(ime.Caret.X-242)<=2)&&Texts().Count==1);
   // Some editors keep returning the pre-commit rectangle until a real key is passed
   // through RDP. Waiting or querying again must not put preedit on the last word.
   var lineRect=new Rectangle(220,300,1,20);
   Check("零个新字使用原始坐标",NativeInput.Beside(area,lineRect,0)==lineRect);
   var zoomed=NativeInput.Beside(new Size(1600,1200),new Rectangle(440,600,2,40),2);
   Check("缩放后显示偏移随字高同比变化",zoomed.X==NativeInput.Beside(area,lineRect,2).X*2&&zoomed.Y==600);
   var bottom=NativeInput.Beside(area,new Rectangle(782,580,1,20),2);
   Check("右下角空间不足时避开原行且不超出窗口",bottom.Bottom<580&&bottom.Y>=0&&bottom.X>=0&&bottom.Right<area.Width);
   Check("长句或混排不按固定字宽累加",NativeInput.Beside(area,lineRect,9).Y>lineRect.Bottom);
   int baseline=Texts().Count;int oldX=ime.Caret.X,oldY=ime.Caret.Y;
   int beforeKeys=ime.Passed;
   bool written=Compose("测试")&&Until(3000,()=>Texts().Count==baseline+1);
   Thread.Sleep(2500);
   bool second=Half("你好");
   Thread.Sleep(260);
   Rectangle preeditPos=ime.Caret;
   Check("选词后 2.5 秒仍是旧坐标，第二次拼音避开刚上屏的两个汉字",
         written&&second&&preeditPos.Y==oldY&&preeditPos.X>=oldX+30&&preeditPos.X<=oldX+40);
   Check("预编辑位置与候选排除区已写入 Windows 输入法",ReportedPosition(preeditPos));
   Finish();
   bool ended=Until(3000,()=>Texts().Count==baseline+2);Thread.Sleep(230);
   Check("两次确认仍未更新坐标，显示位置继续跟随，不回退到第一组",
         ended&&ime.Caret.Y==oldY&&ime.Caret.X>=oldX+60&&ime.Caret.X<=oldX+80);
   Check("定位不产生方向键，两个词各上屏一次",
         ime.Passed==beforeKeys&&Texts().Skip(baseline).SequenceEqual(new[]{"测试","你好"}));
   Tell("late_click");PostMessageW(ime.Window,0x202,IntPtr.Zero,(IntPtr)((226<<16)|338));
   Check("点击后舍弃前一位置，采用下一次有效坐标",
         Until(2000,()=>Math.Abs(ime.Caret.X-158)<=2)&&Texts().Count==baseline+2);
   bool mixed=Compose("符号，A")&&Until(1500,()=>Texts().Count==baseline+3);
   Check("混排收到相同坐标时避开原行",mixed&&Until(1200,()=>ime.Caret.Y>oldY+20));
   Key(0x25,0x4b);
   Check("正常方向键使临时位置作废",Until(1500,()=>Math.Abs(ime.Caret.X-158)<=2&&ime.Caret.Y==oldY));
   // The old editor is halfway up the page. The new, empty composer stays
   // focused but keeps reporting that old line even after all three polls.
   int beforeBottom=Texts().Count;
   Click(158,210);Thread.Sleep(180);
   Click(521,635);
   bool firstBottom=Half("是");
   Thread.Sleep(400);
   var clickedRow=ime.Caret;
   bool atBottom=ReportedPosition(clickedRow);
   Check("点击底部输入框后连续收到正文旧坐标，首字拼音和候选条仍在点击行",
         firstBottom&&atBottom&&Math.Abs(clickedRow.X-521)<=2&&clickedRow.Contains(521,635)&&Texts().Count==beforeBottom);
   Finish();
   Check("点击后首字只送一次",Until(2500,()=>Texts().Count==beforeBottom+1)&&Texts().Last()=="是");
   Click(158,210);
   Check("再点回原行仍使用原行光标",Until(1000,()=>Math.Abs(ime.Caret.X-158)<=2&&ime.Caret.Y==oldY));
   int start=Texts().Count;var want=new List<string>();var t=Stopwatch.StartNew();
   for(int i=0;i<60;i++){want.Add("第"+i+"句，标点：“好”。");Compose(want[i]);}
   bool all=Until(5000,()=>Texts().Count>=start+60);
   Console.WriteLine("INFO 连续 60 句用时 "+t.ElapsedMilliseconds+" ms");
   Thread.Sleep(200);
   Check("连续 60 句顺序正确，没有遗漏或重复",all&&Texts().Skip(start).SequenceEqual(want));

   int seen=ime.Passed;Key(0x41,0x1E);
   Check("英文和快捷键仍直接交给远程控件",Until(2000,()=>ime.Passed==seen+2)&&Texts().Count==start+60);

   start=Texts().Count;
   PostMessageW(ime.Window,0x100,(IntPtr)0xE5,(IntPtr)(1|0x31<<16));PostMessageW(ime.Window,0x101,(IntPtr)0x4E,new IntPtr(0xC0310001L));
   seen=ime.Passed;Thread.Sleep(250);
   Check("输入法用掉的按键不会漏到 Claude",ime.Passed==seen);

   Tell("slow");
   seen=ime.Passed;Compose("先到文字");Key(0x0D,0x1C);
   Thread.Sleep(200);
   bool waited=ime.Passed==seen;
   Check("文字送达之前，回车会等着",waited&&Until(3000,()=>ime.Passed==seen+2)&&Texts().Last()=="先到文字");

   Tell("drop");
   int enters=ime.Entered,count=Texts().Count;Func<string> strip=()=>{string s="";On(()=>s=Field<Label>(w,"stripText").Text);return s;};
   Compose("断线的一句");Key(0x0D,0x1C);
   bool told=Until(4000,()=>strip().Contains("是否已输入"));
   Thread.Sleep(200);
   Check("文字没送到时，回车不会误发送，并提示用户",told&&ime.Entered==enters&&Pending("断线的一句")&&!strip().Contains("断线的一句"));
   Press("stripDone");Settled();
   Compose("恢复后的一句");
   Check("输入通道自动恢复，没送到的文字不会重复出现",Until(4000,()=>Texts().Count==count+1)&&Texts().Last()=="恢复后的一句");
   Key(0x0D,0x1C);
   Check("恢复正常后，回车照常发送",Until(2000,()=>ime.Entered==enters+1));

   // The loss is known before Enter is pressed, as with a real person.
   Tell("drop");enters=ime.Entered;Compose("又断了一句");
   told=Until(4000,()=>Pending("又断了一句"));Thread.Sleep(400);
   Key(0x0D,0x1C);
   bool held=Until(2000,()=>strip().Contains("回车已拦下")&&Pending("又断了一句")&&!strip().Contains("又断了一句"));Thread.Sleep(200);
   Check("断线之后才按的回车也会先拦下，并说明原因",told&&held&&ime.Entered==enters);
   Key(0x0D,0x1C);
   Thread.Sleep(200);
   Check("未处理的内容不会因第二次回车而发出",ime.Entered==enters&&Pending("又断了一句"));
   Press("stripDone");Settled();
   Key(0x0D,0x1C);
   Check("明确处理暂存内容后回车恢复",Until(2000,()=>ime.Entered==enters+1));

   Tell("hidden");PostMessageW(ime.Window,0x202,IntPtr.Zero,IntPtr.Zero);
   Check("密码框自动停用输入法",Until(3000,()=>ime.Password)&&!Context());
   Tell("text");PostMessageW(ime.Window,0x202,IntPtr.Zero,IntPtr.Zero);
   Check("离开密码框后恢复",Until(3000,()=>!ime.Password)&&Context());

  }
  static void Off(){
   int seen;
   Toggle();
   Check("关闭后工作机输入法恢复",Until(5000,()=>false.Equals(Events("mode").Last()["windows"])&&!ime.Enabled)&&!Context());
   Check("确认已有可用输入法后才提示成功",Until(2000,()=>Bar().Contains("已启用虚拟机输入法")));
   SessionFixture.Shot(w,"virtual-keyboard");
   Check("记住用户的选择",File.ReadAllText(SessionWindow.FixtureIme).Trim()=="0");
   foreach(string state in new[]{"no_linux","legacy_linux"}){
    Toggle();Check("恢复到 Windows 输入法 "+state,Until(4000,()=>ime.Enabled&&Context()));
    Tell(state);Toggle();
    Check("无确认或旧回执不报成功 "+state,Until(5000,()=>!ime.Enabled&&!Context()&&Bar().Contains("未确认输入法"))&&!Bar().Contains("已启用"));
   }
   Tell("linux_ok");Toggle();Toggle();
   Check("快速往返后只保留最后的选择",Until(5000,()=>!ime.Enabled&&!Context()&&Bar().Contains("已启用虚拟机输入法")&&false.Equals(Events("mode").Last()["windows"])));
   seen=ime.Passed;Key(0x42,0x30);Thread.Sleep(200);
   Check("关闭后不再处理任何按键",ime.Passed==seen);
   var saved=typeof(SessionWindow).GetMethod("ImeSaved",Any);Func<bool> starts=()=>(bool)saved.Invoke(null,null);
   bool off=!starts();string file=SessionWindow.FixtureIme,was=File.ReadAllText(file);
   File.WriteAllText(file,"1");bool chosen=starts();File.Delete(file);bool fresh=starts();File.WriteAllText(file,was);
   Check("选了虚拟机输入法的，下次打开仍是虚拟机输入法；没选过的才用默认",off&&chosen&&fresh);
  }
 }
}
