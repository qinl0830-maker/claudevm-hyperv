using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace ClaudeVM {
 // What the user sees between the double click and the Claude window. It stays until Claude is really there.
 // A question is answered here as well, so nothing sends the user to another program first.
 internal sealed class StartPage : Panel {
  [DllImport("user32.dll")] static extern bool ReleaseCapture();
  [DllImport("user32.dll")] static extern IntPtr SendMessageW(IntPtr window,int message,IntPtr a,IntPtr b);
  internal const int Wide=460,High=276;
  static readonly double[] Marks={.03,.16,.40,.70,.88,1};
  readonly double ui;
  readonly bool dark;
  readonly Label brand=new Label(),heading=new Label(),words=new Label(),foot=new Label(),close=new Label();
  readonly List<Button> answers=new List<Button>();
  readonly Timer clock=new Timer{Interval=40};
  double done=.0;int step;bool busy=true,over;string rest=Usual;
  TaskCompletionSource<int> asked;
  internal event Action Cancelled;
  internal string Heading{get{return heading.Text;}}
  internal string Words{get{return words.Text;}}
  internal IList<Button> Answers{get{return answers;}}
  internal double Done{get{return done;}}
  const string Usual="固定出口核对通过之前，Claude 不会联网。";
  internal string Foot{get{return foot.Text;}}

  internal StartPage(double scale,bool night){
   ui=scale;dark=night;DoubleBuffered=true;ResizeRedraw=true;
   BackColor=night?Color.FromArgb(38,37,34):Color.FromArgb(250,249,245);
   Color ink=night?Color.FromArgb(240,236,228):Color.FromArgb(48,45,42),soft=night?Color.FromArgb(160,154,144):Color.FromArgb(128,121,111);
   Put(brand,"Claude",new Font("Georgia",25),night?Color.FromArgb(217,119,87):Color.FromArgb(178,79,48),ContentAlignment.MiddleCenter);
   Put(heading,"",new Font("Microsoft YaHei UI",12.5f,FontStyle.Bold),ink,ContentAlignment.MiddleCenter);
   Put(words,"正在准备…",new Font("Microsoft YaHei UI",10),ink,ContentAlignment.TopCenter);
   Put(foot,Usual,new Font("Microsoft YaHei UI",9),soft,ContentAlignment.MiddleCenter);
   Put(close,"×",new Font("Segoe UI",13),soft,ContentAlignment.MiddleCenter);
   close.Cursor=Cursors.Hand;close.AccessibleName="取消";close.Click+=delegate{if(Cancelled!=null)Cancelled();};
   foreach(Control c in new Control[]{this,brand,heading,words,foot})c.MouseDown+=Drag;
   clock.Tick+=delegate{Advance();};clock.Start();
   Arrange();
  }
  int Px(double value){return (int)Math.Round(value*ui);}
  void Put(Label label,string text,Font font,Color colour,ContentAlignment align){
   label.Text=text;label.Font=font;label.ForeColor=colour;label.TextAlign=align;label.BackColor=Color.Transparent;label.UseMnemonic=false;Controls.Add(label);
  }
  void Drag(object sender,MouseEventArgs e){
   var form=FindForm();
   if(e.Button==MouseButtons.Left&&form!=null){ReleaseCapture();SendMessageW(form.Handle,0xA1,(IntPtr)2,IntPtr.Zero);}
  }
  internal static int Step(string code){
   switch(code){
    case "GWStart":case "SerialWait":case "Release":return 1;
    case "Seal":case "WSOffline":case "Probing":case "StopWS":return 2;
    case "Admitted":case "WSStart":case "WSExit":case "TransferCheck":case "FinalExit":case "StopGW":return 3;
    default:return -1;
   }
  }
  internal void Busy(int at,string text){
   busy=true;over=false;if(at>=0)step=Math.Min(at,Marks.Length-2);
   words.Text=text;foot.Text=rest;Clear();Arrange();
  }
  // Another way begins, with its own line at the bottom. Without one the line about the network stands there.
  internal void Begin(string line=null){step=0;done=0;rest=line??Usual;}
  internal void Finished(string text){Busy(Marks.Length-2,text);done=1;over=true;foot.Text="";}
  int cancelIndex;
  internal bool Decline(){if(answers.Count==0)return false;answers[cancelIndex].PerformClick();return true;}
  internal Task<int> ConfirmStop(string line){
   var answer=AskWith(line,"关机并重新打开？","未完成的任务会中断。\n如果还没保存工作，请返回并选择「再试一次」。","返回","确定关机");
   cancelIndex=0;
   return answer;
  }
  // Creeps towards the next mark, so a long check still looks alive. Only a finished step goes past its mark.
  void Advance(){
   if(!busy||over)return;
   double from=Marks[step],to=Marks[step+1];
   done=done<from?Math.Min(from,done+.03):done+(from+(to-from)*.85-done)*.006;
   Invalidate(Track());
  }
  Rectangle Track(){int wide=Px(236);return new Rectangle((Width-wide)/2,Px(122),wide,Math.Max(3,Px(4)));}
  // Returns the number of the button. The first one is the usual answer.
  internal Task<int> Ask(string title,string text,params string[] choices){return AskWith("",title,text,choices);}
  internal Task<int> AskWith(string line,string title,string text,params string[] choices){
   busy=false;heading.Text=title;words.Text=text;foot.Text=line;Clear();
   cancelIndex=choices.Length-1;
   var answer=asked=new TaskCompletionSource<int>();
   for(int i=0;i<choices.Length;i++){
    int number=i;bool main=i==0;
    var b=new Button{Text=choices[i],FlatStyle=FlatStyle.Flat,Font=new Font("Microsoft YaHei UI",10),Cursor=Cursors.Hand,TabIndex=i,UseMnemonic=false};
    b.BackColor=main?Color.FromArgb(169,73,45):dark?Color.FromArgb(56,54,50):Color.White;
    b.ForeColor=main?Color.White:heading.ForeColor;
    b.FlatAppearance.BorderColor=main?b.BackColor:dark?Color.FromArgb(82,79,73):Color.FromArgb(222,217,208);
    b.Click+=delegate{if(answer==asked){asked=null;Busy(-1,"请稍候…");answer.TrySetResult(number);}};
    answers.Add(b);Controls.Add(b);
   }
   Arrange();
   if(answers.Count>0)answers[0].Select();
   return answer.Task;
  }
  void Clear(){
   foreach(var b in answers){Controls.Remove(b);b.Dispose();}
   answers.Clear();if(busy){asked=null;heading.Text="";}
  }
  void Arrange(){
   SuspendLayout();
   int w=Width,side=Px(34);
   close.SetBounds(w-Px(42),Px(8),Px(34),Px(30));
   heading.Visible=!busy;foot.Visible=foot.Text.Length!=0;
   if(busy){
    brand.SetBounds(0,Px(48),w,Px(54));words.SetBounds(side,Px(142),w-2*side,Px(48));foot.SetBounds(side,Px(214),w-2*side,Px(24));
   }else{
    foot.SetBounds(side,Px(242),w-2*side,Px(24));
    brand.SetBounds(0,Px(20),w,Px(46));heading.SetBounds(side,Px(72),w-2*side,Px(30));words.SetBounds(side,Px(106),w-2*side,Px(72));
    int gap=Px(10),total=-gap,x;var wide=new int[answers.Count];
    for(int i=0;i<wide.Length;i++){wide[i]=Math.Max(Px(92),TextRenderer.MeasureText(answers[i].Text,answers[i].Font).Width+Px(30));total+=wide[i]+gap;}
    x=(w-total)/2;
    for(int i=0;i<wide.Length;i++){answers[i].SetBounds(x,Px(196),wide[i],Px(38));x+=wide[i]+gap;}
   }
   ResumeLayout();Invalidate();
  }
  protected override void OnSizeChanged(EventArgs e){base.OnSizeChanged(e);if(brand.Parent!=null)Arrange();}
  protected override void OnPaint(PaintEventArgs e){
   base.OnPaint(e);
   using(var edge=new Pen(dark?Color.FromArgb(70,67,62):Color.FromArgb(222,217,208)))e.Graphics.DrawRectangle(edge,0,0,Width-1,Height-1);
   if(!busy)return;
   var bar=Track();
   using(var rest=new SolidBrush(dark?Color.FromArgb(66,63,58):Color.FromArgb(232,228,220)))e.Graphics.FillRectangle(rest,bar);
   using(var full=new SolidBrush(brand.ForeColor))e.Graphics.FillRectangle(full,bar.X,bar.Y,(int)(bar.Width*done),bar.Height);
  }
  protected override void Dispose(bool disposing){if(disposing)clock.Dispose();base.Dispose(disposing);}
 }
}
