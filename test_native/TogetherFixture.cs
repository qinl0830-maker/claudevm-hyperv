using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Net.Sockets;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace ClaudeVM {
 // Claude's own window buttons, notifications, saved files and colours. The real window with the real remote desktop
 // control and the real connection code of both sides, on an invisible desktop. What happens inside the workstation is
 // told by the test, its real part is tested on Linux.
 internal static partial class LiveFixture {
  static List<Dictionary<string,object>> Asked(string role,string kind){return Events("asked").Where(e=>(string)e["role"]==role&&(string)e["t"]==kind).ToList();}
  static int Lines(string role){return Events("line").Count(e=>(string)e["role"]==role);}
  static string Strip(){string s="";On(()=>s=Field<Panel>(w,"strip").Visible?Field<Label>(w,"stripText").Text:"");return s;}
  static FormWindowState Shape(){var s=FormWindowState.Normal;On(()=>s=w.WindowState);return s;}
  static void Say(string row){Tell("say window "+row);}
  static void Raise(string name){On(()=>typeof(Form).GetMethod(name,Any).Invoke(w,new object[]{EventArgs.Empty}));}
  static Func<Stream> Door(int port){return ()=>{var c=new TcpClient{NoDelay=true};c.Connect("127.0.0.2",port);var s=c.GetStream();s.ReadTimeout=4000;return s;};}

  internal static void Together(string ports){
   var p=ports.Split(',').Select(int.Parse).ToArray();
   log=Path.Combine(Files.Root,@"tmp\together-events.txt");command=p[1];
   SessionWindow.FixturePort=p[0];SessionWindow.FixtureLine=Door(p[2]);Desktop.FixtureSend=m=>0;
   var id=new Guid("5f0c1b1e-9a3d-4f62-8d53-2f1f6a7b9c10");Thread.Sleep(700);
   Application.EnableVisualStyles();
   var other=new Thread(()=>Owner(p[2]));other.Start();
   SessionWindow.Open(id,"1366x768",true);
   w=(SessionWindow)typeof(SessionWindow).GetField("current",Any).GetValue(null);
   Check("窗口连上后建立常驻连接",Until(15000,()=>Phase()=="Live")&&Until(6000,()=>Lines("window")==1));
   Buttons();Bars();Away();Colours();Again();
   other.Join();
   Console.WriteLine("END");
   bool shut=false;On(()=>w.FormClosing+=delegate{shut=true;Check("Claude 自己的关闭按钮会关上这个窗口",true);});
   Say("{\"t\":\"window\",\"s\":\"closed\",\"name\":\"\"}");
   // The window ends this program. Only a failure is still here.
   Thread.Sleep(4000);if(!shut)Check("Claude 自己的关闭按钮会关上这个窗口",false);
  }
  static void Buttons(){
   On(()=>w.WindowState=FormWindowState.Normal);Thread.Sleep(200);
   Say("{\"t\":\"max\"}");bool big=Until(2000,()=>Shape()==FormWindowState.Maximized);
   Say("{\"t\":\"max\"}");
   Check("Claude 自己的最大化按钮作用在 Windows 窗口上",big&&Until(2000,()=>Shape()==FormWindowState.Normal));
   int before=Asked("window","open").Count;
   Say("{\"t\":\"window\",\"s\":\"min\",\"name\":\"\"}");
   Check("Claude 自己的最小化按钮把窗口收进任务栏",Until(2000,()=>Shape()==FormWindowState.Minimized));
   Thread.Sleep(200);On(()=>w.WindowState=FormWindowState.Normal);
   Check("从任务栏还原时，工作机里的 Claude 一起还原",Until(3000,()=>Asked("window","open").Count==before+1));
   Say("{\"t\":\"window\",\"s\":\"live\",\"name\":\"\"}");Thread.Sleep(300);
   On(()=>w.WindowState=FormWindowState.Minimized);Thread.Sleep(150);On(()=>w.WindowState=FormWindowState.Normal);Thread.Sleep(400);
   Check("用 Windows 按钮最小化时不打扰 Claude",Asked("window","open").Count==before+1);
  }
  static void Bars(){
   int before=Asked("window","open").Count;
   Say("{\"t\":\"window\",\"s\":\"covered\",\"name\":\"文件\"}");
   Check("别的窗口挡住 Claude 时说明是谁",Until(2000,()=>Strip().Contains("文件")));SessionFixture.Shot(w,"together-covered");
   Press("stripOpen");Check("点一下就回到 Claude",Until(2000,()=>Asked("window","open").Count==before+1));
   Say("{\"t\":\"window\",\"s\":\"live\",\"name\":\"\"}");Check("回来后提示消失",Until(2000,()=>Strip()==""));
   typeof(SessionWindow).GetField("coverTime",Any).SetValue(null,900);
   Say("{\"t\":\"window\",\"s\":\"covered\",\"name\":\"终端\"}");
   Check("特意打开的窗口不会一直被提示条挡着",Until(2000,()=>Strip().Contains("终端"))&&Until(3000,()=>Strip()==""));
   typeof(SessionWindow).GetField("coverTime",Any).SetValue(null,12000);
   Say("{\"t\":\"window\",\"s\":\"gone\",\"name\":\"\"}");
   Check("Claude 退出时有说明和「重新打开」",Until(2000,()=>Strip().Contains("退出")));SessionFixture.Shot(w,"together-gone");
   Press("stripOpen");Check("重新打开",Until(2000,()=>Asked("window","open").Count==before+2)&&Strip().Contains("正在打开"));
   Say("{\"t\":\"window\",\"s\":\"live\",\"name\":\"\"}");Check("打开后窗口照常使用",Until(2000,()=>Strip()==""));
   Thread.Sleep(1200);Check("重新打开以后，窗口不会自己关上",!w.IsDisposed&&Phase()=="Live");
  }
  static void Away(){
   Raise("OnActivated");Thread.Sleep(200);int away=Asked("window","away").Count;
   Raise("OnDeactivate");Thread.Sleep(500);Raise("OnActivated");Thread.Sleep(1600);
   Check("只离开一瞬间时不动输入焦点",Asked("window","away").Count==away);
   int front=Asked("window","front").Count;
   Raise("OnDeactivate");bool gone=Until(3000,()=>Asked("window","away").Count==away+1);
   Raise("OnActivated");
   Check("切到别的程序后告诉 Claude，回来时马上交还焦点",gone&&Until(1000,()=>Asked("window","front").Count==front+1));
  }
  static void Colours(){
   Check("深浅色跟随 Windows",Asked("window","colours").Any(e=>Equals(e["dark"],Shade.Dark())));
   int before=Asked("window","colours").Count;
   On(()=>typeof(SessionWindow).GetMethod("ToggleColours",Any).Invoke(w,null));
   Check("关掉后恢复工作机自己的设置，并记住",Until(2000,()=>Asked("window","colours").Count==before+1)&&Asked("window","colours").Last()["dark"]==null&&File.ReadAllText(Path.Combine(Files.Root,@"state\colours.txt")).Trim()=="0");
   On(()=>typeof(SessionWindow).GetMethod("ToggleColours",Any).Invoke(w,null));
   foreach(bool dark in new[]{true,false}){
    On(()=>typeof(SessionWindow).GetMethod("Dress",Any).Invoke(w,new object[]{dark}));
    Say("{\"t\":\"window\",\"s\":\"covered\",\"name\":\"文件\"}");Until(1000,()=>Strip()!="");SessionFixture.Shot(w,"together-"+(dark?"dark":"light"));
   }
   Say("{\"t\":\"window\",\"s\":\"live\",\"name\":\"\"}");
  }
  static void Again(){
   int before=Lines("window"),told=Asked("window","colours").Count;
   Tell("line-cut");
   Check("连接断开后自己接上，并重新说明状态",Until(9000,()=>Lines("window")==before+1)&&Until(2000,()=>Asked("window","colours").Count==told+1));
   Tell("forged");Check("签名不对的消息不会被执行",Until(9000,()=>Lines("window")==before+2)&&Shape()==FormWindowState.Normal);
  }

  // ---- the ordinary process with the icon beside the clock ----
  sealed class News{internal string Title,Text;internal Action Go;}
  static void Owner(int port){
   string folder=Path.Combine(Files.Root,"tmp","下载 "+Guid.NewGuid().ToString("N").Substring(0,6),"Claude");
   var news=new List<News>();bool front=false,fetch=false;string shown=null;int claude=0;
   Func<News> last=()=>{lock(news)return news.LastOrDefault();};Func<int> many=()=>{lock(news)return news.Count;};
   var pair=Desktop.Pair();
   using(var a=new Arrivals(Door(port),pair,folder,()=>front,()=>fetch,(title,text,go)=>{lock(news)news.Add(new News{Title=title,Text=text,Go=go});},()=>claude++,path=>shown=path)){
    Check("托盘程序有自己的连接",Until(6000,()=>Lines("owner")==1));
    Tell("say owner {\"t\":\"note\",\"title\":\"任务完成\",\"text\":\"报告写好了\"}");
    bool told=Until(2000,()=>many()==1)&&last().Title=="任务完成"&&last().Text=="报告写好了";last().Go();
    front=true;Tell("say owner {\"t\":\"note\",\"title\":\"又一条\",\"text\":\"\"}");Thread.Sleep(400);
    Check("Claude 的通知变成 Windows 通知，点一下回到 Claude；窗口在前面时不重复",told&&claude==1&&many()==1);

    Tell("file 1 1500000 报告.docx");
    Check("保存了文件时先问，不自动写到电脑上",Until(2000,()=>many()==2)&&last().Title.Contains("报告.docx")&&Asked("owner","get").Count==0&&!Directory.Exists(folder));
    last().Go();string path=Path.Combine(folder,"报告.docx");
    Check("点一下就放到「下载\\Claude」，内容完整",Until(8000,()=>many()==3)&&last().Title.Contains("已放到")&&new FileInfo(path).Length==1500000&&Sum(path)==Digest(1));
    last().Go();Check("可以直接打开所在的文件夹",shown==path);
    Check("标记为来自网络",Zone(path).Contains("ZoneId=3"));
    fetch=true;Tell("file 2 70000 报告.docx");
    Check("允许自动存放后不再询问；同名文件不覆盖",Until(6000,()=>many()==4)&&File.Exists(Path.Combine(folder,"报告 (2).docx"))&&Sum(path)==Digest(1));
    Tell("file 3 5000 ..\\..\\CON.txt");
    Check("不安全的名字改成普通文件名，仍在这个文件夹里",Until(6000,()=>many()==5)&&File.Exists(Path.Combine(folder,"_CON.txt"))&&Directory.GetFiles(Path.GetDirectoryName(folder)).Length==0);
    int files=Directory.GetFiles(folder).Length;
    Tell("file 4 5000 坏.bin");bool bad=Until(6000,()=>many()==6)&&last().Title=="没有取回文件"&&last().Text.Contains("不完整");
    Tell("file 5 5000 大.bin");bool large=Until(6000,()=>many()==7)&&last().Text.Contains("500 MB");
    Tell("file 6 5000 多.bin");bool more=Until(6000,()=>many()==8)&&last().Title=="没有取回文件";
    Check("内容不对、太大或多出数据时不留下文件，并说明原因",bad&&large&&more&&Directory.GetFiles(folder).Length==files);
    Tell("push 7 5000 不请自来.exe");Thread.Sleep(700);
    Check("没有要过的文件不会写到电脑上",Directory.GetFiles(folder).Length==files&&many()==8);
    fetch=false;var again=a.Offers.First(o=>o.Name=="报告.docx");a.Fetch(again);
    Check("从菜单里可以再取一次",Until(6000,()=>many()==9)&&File.Exists(Path.Combine(folder,"报告 (3).docx")));files++;
    fetch=true;Tell("file 8 900000 半截.bin");
    Check("传到一半断线时不留下半个文件，并说明怎么办",Until(9000,()=>many()==10)&&last().Text.Contains("断开过")&&Directory.GetFiles(folder).Length==files);
    Tell("say owner {\"t\":\"file\",\"id\":2,\"name\":\"报告.docx\",\"size\":70000,\"old\":true}");
    Check("重新连上后，之前的文件仍在菜单里，不再弹通知",Until(3000,()=>a.Offers.Any(o=>o.Name=="报告.docx"))&&many()==10);
    foreach(int i in new[]{3,4,5,6})Tell("say owner {\"t\":\"file\",\"id\":"+i+",\"name\":\""+(i==6?"多":"x"+i)+".bin\",\"size\":5000,\"old\":true}");Until(2000,()=>a.Offers.Length>=5);
    Check("托盘菜单里可以再取",a.Offers.Length>=5&&a.Offers[0].Name=="多.bin");
   }
   foreach(var pairOfNames in new[]{Tuple.Create("a:b|c?.txt","a_b_c_.txt"),Tuple.Create("x. . ","x"),Tuple.Create("","文件"),Tuple.Create("nul.tar.gz","_nul.tar.gz"),Tuple.Create("报\u202Etxt.exe","报_txt.exe")})
    if(SavedFile.Plain(pairOfNames.Item1)!=pairOfNames.Item2)Check("文件名 "+pairOfNames.Item1+" → "+SavedFile.Plain(pairOfNames.Item1),false);
   Check("很长的名字保留扩展名",SavedFile.Plain(new string('长',300)+".xlsx").EndsWith("长.xlsx")&&SavedFile.Plain(new string('长',300)+".xlsx").Length==125);
   Check("真实的下载文件夹可以找到，测试没有写入",SavedFile.Folder().EndsWith("\\Claude"));
   try{Directory.Delete(Path.GetDirectoryName(folder),true);}catch(IOException){}
  }
  static string Digest(int id){return (string)Events("content").Last(e=>Convert.ToInt32(e["id"])==id)["sha"];}
  static string Sum(string path){using(var f=File.OpenRead(path))using(var h=SHA256.Create())return BitConverter.ToString(h.ComputeHash(f)).Replace("-","").ToLowerInvariant();}
  static string Zone(string path){
   var start=new ProcessStartInfo("cmd.exe","/d /c more < \""+path+":Zone.Identifier\""){UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true};
   using(var p=Process.Start(start)){string s=p.StandardOutput.ReadToEnd();p.WaitForExit(5000);return s;}
  }
 }
}
