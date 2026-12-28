using System;
using System.Collections.Generic;
using System.Collections.Specialized;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace ClaudeVM {
 // Drop layer and attachment rules. Windows are real, on an invisible desktop. The drag itself is simulated.
 internal static class DropFixture {
  [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr GetProp(IntPtr window,string name);
  const BindingFlags Any=BindingFlags.Instance|BindingFlags.NonPublic;
  static void Check(string name,bool ok){Console.WriteLine((ok?"PASS ":"FAIL ")+name);}
  static T Field<T>(object o,string name){return (T)o.GetType().GetField(name,Any).GetValue(o);}
  static void Pump(int ms){var end=DateTime.UtcNow.AddMilliseconds(ms);do{Application.DoEvents();Thread.Sleep(10);}while(DateTime.UtcNow<end);}

  internal static void Run(){
   Watch();Words();News();
   Exception error=null;
   var t=new Thread(()=>{try{Rules();Layer();}catch(Exception e){error=e;}});
   t.SetApartmentState(ApartmentState.STA);t.Start();t.Join();
   if(error!=null)Check("拖放测试没有异常 "+error.GetType().Name+" "+error.Message,false);
   Console.WriteLine("END");
  }
  static void Note(string home,string id,string project,long time,string file){
   string folder=Path.Combine(home,id);Directory.CreateDirectory(Path.Combine(folder,"inbox"));
   File.WriteAllText(Path.Combine(folder,"project.txt"),project+"\tC:\\x\n#0\n");
   File.WriteAllText(Path.Combine(folder,"inbox",time.ToString("D20")+"-ab.tsv"),"a\tb\t1\t2\t3\t"+file+"\n#0\n");
  }
  static void News(){
   string home=Path.Combine(Path.GetTempPath(),"cvm-news-"+Guid.NewGuid().ToString("N"));
   try{
    Check("还没有任何改动时不提醒",new ChangeNews(home).Next(0)==null);
    Note(home,"a","合同",1,"旧.md");
    var n=new ChangeNews(home);
    Check("启动前的改动不重复提醒，但菜单会标出",n.Next(0)==null&&n.Next(100)==null&&n.Waiting());
    Note(home,"a","合同",2,"报价\\一.xlsx");Note(home,"a","合同",3,"报价\\一.xlsx");
    Check("Claude 还在改时不打扰",n.Next(200)==null&&n.Next(215)==null);
    Note(home,"a","合同",4,"二.md");
    Check("继续改就继续等",n.Next(219)==null&&n.Next(238)==null);
    var got=n.Next(240);
    Check("停下 20 秒后提醒一次，同一个文件只算一个",got!=null&&got.Project=="合同"&&got.Title=="Claude 改了「合同」里的 2 个文件"&&n.Next(245)==null);
    Note(home,"a","合同",5,"三.md");
    Check("两分钟内不再打扰",n.Next(250)==null&&n.Next(300)==null);
    got=n.Next(361);
    Check("只改一个文件时直接说出文件名",got!=null&&got.Title=="Claude 改了「合同」里的 三.md");
    Note(home,"a","合同",6,"四.md");n.Next(500);Note(home,"b","报表",7,"五.md");
    foreach(string f in Directory.GetFiles(Path.Combine(home,"a","inbox")))File.Delete(f);
    got=n.Next(530);
    Check("已经在窗口里看过的不再提醒",got==null);
    got=n.Next(551);
    Check("另一个项目单独提醒",got!=null&&got.Project=="报表");
    News(n,home);
   }finally{if(Directory.Exists(home))Directory.Delete(home,true);}
  }
  static void News(ChangeNews n,string home){
   ChangeNews.News got=null;double at=0;
   for(int i=0;i<60&&got==null;i++){at=1000+i*10;Note(home,"c","长任务",100+i,i+".md");got=n.Next(at);}
   Check("一直不停地改时，四分钟提醒一次",got!=null&&at>=1240&&at<=1250);
  }
  static void Watch(){
   IntPtr claude=(IntPtr)1,files=(IntPtr)2,self=(IntPtr)3;
   var d=new DragWatch();
   Check("在 Claude 里选文字不会出现拖放层",d.Next(0,true,claude,claude,self)==DragWatch.Step.None&&d.Next(.2,true,claude,claude,self)==DragWatch.Step.None);
   d.Next(.3,false,claude,claude,self);
   d.Next(1,true,files,claude,self);
   Check("从别处拖来时才出现",d.Next(1.1,true,files,claude,self)==DragWatch.Step.None&&d.Next(1.2,true,claude,claude,self)==DragWatch.Step.Show);
   Check("不是拖文件时半秒内消失",d.Next(1.5,true,self,claude,self)==DragWatch.Step.None&&d.Next(1.8,true,self,claude,self)==DragWatch.Step.Hide);
   Check("同一次拖动不会再闪出来",d.Next(2,true,claude,claude,self)==DragWatch.Step.None);
   d.Next(2.1,false,files,claude,self);
   d.Next(3,true,files,claude,self);d.Next(3.1,true,claude,claude,self);d.Entered();
   Check("拖着文件停留多久都不会消失",d.Next(30,true,self,claude,self)==DragWatch.Step.None);
   Check("松开鼠标后等系统交付文件",d.Next(30.1,false,self,claude,self)==DragWatch.Step.None&&d.Next(30.5,false,self,claude,self)==DragWatch.Step.None);
   Check("没有交付时自动收起",d.Next(31.2,false,self,claude,self)==DragWatch.Step.Hide);
   d.Next(40,true,files,claude,self);d.Next(40.1,true,claude,claude,self);d.Entered();d.Left();
   Check("拖出去再拖回来仍可添加",d.Next(40.3,true,files,claude,self)==DragWatch.Step.None&&d.Next(40.5,true,claude,claude,self)==DragWatch.Step.Show);
   var none=new DragWatch();none.Next(0,true,files,IntPtr.Zero,self);
   Check("Claude 没有打开或已最小化时不出现",none.Next(.1,true,IntPtr.Zero,IntPtr.Zero,self)==DragWatch.Step.None);
  }
  static void Words(){
   Check("粘贴成功时不打扰",PasteNotice.Explain("12:00:00 image paste-key focused")==""&&PasteNotice.Explain("12:00:00 text native focused")=="");
   Check("焦点不对时说明怎么做",PasteNotice.Explain("12:00:00 files guest-unfocused focused").Contains("输入框"));
   Check("快捷键被占用时给出替代办法",PasteNotice.Explain("12:00:00 image hotkey-busy focused").Contains("拖到这里"));
   Check("无法识别的记录不显示",PasteNotice.Explain("12:00:00 image <b>x</b> focused")==""&&PasteNotice.Explain(null)==""&&PasteNotice.Explain("12:00:00 image nonsense focused")=="");
  }
  static string dir;
  static string Make(string name,int size){string p=Path.Combine(dir,name);using(var f=File.Create(p))f.SetLength(size);return p;}
  static string Why(params string[] paths){long total;return Attachments.Problem(paths,out total);}
  static void Rules(){
   dir=Path.Combine(Files.Root,@"tmp\drop");Directory.CreateDirectory(dir);
   string a=Make("报价单.xlsx",4000),b=Make("合同 终稿.docx",90000);
   long sum;
   Check("普通文件可以添加",Attachments.Problem(new[]{a,b},out sum)==""&&sum>94000);
   Check("文件夹说明正确做法",Why(dir).Contains("授权"));
   Check("空文件说明原因",Why(Make("空.txt",0)).Contains("空文件"));
   Check("超过大小时给出替代办法",Why(Make("大.pdf",33*1024*1024)).Contains("项目文件夹"));
   Check("合计大小也会检查",Why(Make("一.pdf",20*1024*1024),Make("二.pdf",20*1024*1024)).Contains("32 MB"));
   Check("超过 10 个时说明原因",Why(Enumerable.Range(0,11).Select(i=>Path.Combine(dir,i+".txt")).ToArray()).Contains("10 个"));
   Check("程序文件不能作为附件",Why(Make("安装.exe",10)).Contains("程序")&&Why(Make("a.exe.txt",10)).Contains("程序"));
   Check("名字像密码表时说明怎么办",Why(Make("网站密码.xlsx",10)).Contains("改个文件名"));
   Check("程序代码不会因为名字被拦",Why(Make("reset_password.py",10))=="");
   string cage=Path.Combine(dir,"Claude-Cage");Directory.CreateDirectory(cage);
   Check("从 Claude Cage 的文件夹拖来也可以",Why(Make(@"Claude-Cage\笔记.txt",10))=="");
   Directory.CreateDirectory(Path.Combine(dir,"另一处"));
   string twin=Path.Combine(dir,"另一处","报价单.xlsx");File.Copy(a,twin,true);
   Check("同名文件说明原因",Why(a,twin).Contains("都叫"));
   Check("文件不存在时说明原因",Why(Path.Combine(dir,"没有.txt")).Contains("找不到"));
   Check("过长的文件名会缩短",Why(Make(new String('长',60)+".exe",10)).Length<60);
  }
  static DragEventArgs Drag(object value){return new DragEventArgs(value as IDataObject??new DataObject(value),1,0,0,DragDropEffects.All,DragDropEffects.None);}
  static IDataObject Pack(params string[] paths){var d=new DataObject();var c=new StringCollection();c.AddRange(paths);d.SetFileDropList(c);return d;}
  static void Shot(Form w,string name){using(var b=new Bitmap(w.Width,w.Height)){w.DrawToBitmap(b,new Rectangle(Point.Empty,w.Size));b.Save(Path.Combine(Files.Root,"tmp",name+".png"),ImageFormat.Png);}}
  static void Layer(){
   Application.EnableVisualStyles();
   string a=Path.Combine(dir,"报价单.xlsx"),b=Path.Combine(dir,"合同 终稿.docx");
   using(var claude=new Form{Text="Claude",StartPosition=FormStartPosition.Manual,Location=new Point(60,60),ClientSize=new Size(1000,640)}){
    claude.Show();
    var shared=new List<string>();var calls=new List<string[]>();var answers=new Queue<string>(new[]{"paste-key","focus-lost","paste-key","focus-lost","focus-lost"});
    using(var layer=new DropOverlay(()=>claude.Handle,p=>{calls.Add(p);return Task.FromResult(answers.Dequeue());})){
     var target=(IDropTarget)layer;
     Action cover=()=>typeof(DropOverlay).GetMethod("Cover",Any).Invoke(layer,new object[]{claude.Handle});
     Func<string> title=()=>Field<string>(layer,"title"),detail=()=>Field<string>(layer,"detail");
     Pump(150);
     Check("平时不显示，但已登记接收文件",!layer.Visible&&GetProp(layer.Handle,"OleDropTargetInterface")!=IntPtr.Zero);
     cover();Pump(30);
     Check("正好盖住 Claude 的内容区域",layer.Visible&&layer.Bounds==claude.RectangleToScreen(claude.ClientRectangle));
     var e=Drag(Pack(a,b));target.OnDragEnter(e);Pump(30);
     Check("拖入文件时说明数量和大小",e.Effect==DragDropEffects.Copy&&title().StartsWith("松开鼠标")&&detail().Contains("2 个文件"));
     Shot(layer,"drop-ready");
     target.OnDragDrop(e);
     Check("松手时立即放开资源管理器",calls.Count==0&&!layer.Visible);
     Pump(120);
     Check("随后只提交一次",calls.Count==1&&calls[0].SequenceEqual(new[]{a,b})&&!layer.Visible);
     cover();e=Drag(Pack(dir,a));target.OnDragEnter(e);Pump(30);
     Check("文件夹和文件混在一起时说明原因",e.Effect==DragDropEffects.None&&detail().Contains("文件夹"));
     Shot(layer,"drop-refused");
     target.OnDragDrop(e);Pump(80);
     Check("不能添加的内容不会提交",calls.Count==1);
     using(var second=new DropOverlay(()=>claude.Handle,p=>{calls.Add(p);return Task.FromResult("paste-key");},p=>{shared.Add(p);})){
      typeof(DropOverlay).GetMethod("Cover",Any).Invoke(second,new object[]{claude.Handle});
      e=Drag(Pack(dir));((IDropTarget)second).OnDragEnter(e);Pump(30);
      Check("拖入文件夹时说清 Claude 能做什么",e.Effect==DragDropEffects.Copy&&Field<string>(second,"detail").Contains("读取和修改")&&Field<string>(second,"detail").Contains("留在原处"));
      Shot(second,"drop-folder");
      ((IDropTarget)second).OnDragDrop(e);Check("松手时先放开资源管理器",shared.Count==0&&!second.Visible);Pump(80);
      Check("文件夹只交一次，也不会当成附件",shared.Count==1&&shared[0]==dir&&calls.Count==1);
     }
     cover();e=Drag("一段文字");target.OnDragEnter(e);
     Check("拖文字时不挡住 Claude",e.Effect==DragDropEffects.None&&!layer.Visible);
     cover();e=Drag(Pack(a));target.OnDragEnter(e);target.OnDragDrop(e);Pump(120);
     Check("窗口没有回到前面时，请用户点一下",calls.Count==2&&layer.Visible&&title().StartsWith("点一下"));
     Shot(layer,"drop-click");
     typeof(Control).GetMethod("OnClick",Any).Invoke(layer,new object[]{EventArgs.Empty});Pump(120);
     Check("点一下后完成，不再重复",calls.Count==3&&!layer.Visible);
     cover();e=Drag(Pack(a));target.OnDragEnter(e);target.OnDragDrop(e);Pump(80);
     typeof(Control).GetMethod("OnClick",Any).Invoke(layer,new object[]{EventArgs.Empty});Pump(120);
     Check("仍然不行时停下，不会反复提示",calls.Count==5&&!layer.Visible);
    }
   }
  }
 }
}
