using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace ClaudeVM {
 // Decides when the drop layer may appear. It only looks at the mouse button and the window below the
 // pointer. A press that starts inside Claude never shows it, so selecting text is not affected.
 internal sealed class DragWatch {
  internal enum Step { None, Show, Hide }
  bool pressed,blocked,entered;
  double shown=-1,released=-1;
  internal void Entered(){entered=true;}
  internal void Left(){entered=false;shown=-1;}
  internal void Refuse(){entered=false;blocked=true;shown=-1;}
  internal Step Next(double now,bool button,IntPtr under,IntPtr viewer,IntPtr self){
   if(!button){
    pressed=blocked=false;
    if(shown<0)return Step.None;
    // The drop itself arrives shortly after the button is released.
    if(released<0)released=now;
    if(entered&&now-released<1)return Step.None;
    shown=-1;entered=false;return Step.Hide;
   }
   released=-1;
   if(!pressed){pressed=true;blocked=viewer==IntPtr.Zero||under==viewer||under==self;return Step.None;}
   if(blocked)return Step.None;
   if(shown>=0){
    if(entered||now-shown<.5)return Step.None;
    // Moving a window or marking text is not a file drag. Stay away until the button is released.
    blocked=true;shown=-1;return Step.Hide;
   }
   if(under!=viewer)return Step.None;
   shown=now;entered=false;return Step.Show;
  }
 }

 // Files can be dropped straight onto Claude. The Claude window itself is elevated and Windows does not
 // allow a drop from Explorer there, so this ordinary window lies above it only while files are dragged.
 internal sealed class DropOverlay : Form {
  [StructLayout(LayoutKind.Sequential)] struct Point32{public int X,Y;}
  [StructLayout(LayoutKind.Sequential)] struct Box{public int L,T,R,B;}
  [DllImport("user32.dll")] static extern short GetAsyncKeyState(int key);
  [DllImport("user32.dll")] static extern bool GetCursorPos(out Point32 at);
  [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point32 at);
  [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr window,int kind);
  [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr window,out Box box);
  [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr window,ref Point32 at);
  static readonly Color Paper=Color.FromArgb(250,249,245),Ink=Color.FromArgb(48,45,42),Soft=Color.FromArgb(98,92,84),
      Accent=Color.FromArgb(169,73,45),Line=Color.FromArgb(214,206,195);
  readonly Func<IntPtr> viewer;
  readonly Func<string[],Task<string>> submit;
  readonly Action<string> share;
  readonly Timer watch=new Timer{Interval=60},patience=new Timer{Interval=9000};
  readonly Stopwatch clock=Stopwatch.StartNew();
  readonly DragWatch plan=new DragWatch();
  double ui;
  readonly double start; // the scale that fonts in points are measured with
  Font big,small;
  string title="",detail="";
  bool good,sending;
  string[] waiting;
  string folder;
  internal DropOverlay(Func<IntPtr> viewer,Func<string[],Task<string>> submit,Action<string> share=null){
   this.viewer=viewer;this.submit=submit;this.share=share;
   using(var g=Graphics.FromHwnd(IntPtr.Zero))ui=start=Math.Max(1,g.DpiX/96.0);
   big=new Font("Microsoft YaHei UI",17);small=new Font("Microsoft YaHei UI",10.5f);
   Text="添加到 Claude";ShowInTaskbar=false;FormBorderStyle=FormBorderStyle.None;AutoScaleMode=AutoScaleMode.None;
   StartPosition=FormStartPosition.Manual;TopMost=true;Opacity=.95;BackColor=Paper;DoubleBuffered=true;AllowDrop=true;
   Click+=delegate{Again();};
   patience.Tick+=delegate{Dismiss();};
   watch.Tick+=delegate{Look();};
   // The window must exist before the first drag, otherwise Windows cannot offer it the files.
   IntPtr was=EveryScreen.On();try{CreateHandle();}finally{EveryScreen.Back(was);}
   watch.Start();
  }
  protected override bool ShowWithoutActivation{get{return true;}}
  protected override CreateParams CreateParams{get{var p=base.CreateParams;p.ExStyle|=0x08000000|0x80;return p;}}
  int Px(int value){return (int)Math.Round(value*ui);}

  void Look(){
   if(sending||waiting!=null)return;
   // Either button can drag files. Nothing about other keys or the pointer is kept.
   bool button=((GetAsyncKeyState(1)|GetAsyncKeyState(2))&0x8000)!=0;
   IntPtr under=IntPtr.Zero,target=IntPtr.Zero;
   if(button){
    Point32 at;
    if(GetCursorPos(out at))under=GetAncestor(WindowFromPoint(at),2);
    target=viewer();
   }
   switch(plan.Next(clock.Elapsed.TotalSeconds,button,under,target,Handle)){
    case DragWatch.Step.Show:
     title="拖到这里，添加到 Claude";detail="";good=true;
     if(!Cover(target))plan.Refuse();
     break;
    case DragWatch.Step.Hide:Hide();break;
   }
  }
  bool Cover(IntPtr target){
   // The same pixels as the Claude window, whatever the scale of its screen.
   IntPtr was=EveryScreen.On();
   try{
    double now=EveryScreen.Of(target,ui);
    if(now!=ui){ui=now;big=new Font("Microsoft YaHei UI",(float)(17*ui/start));small=new Font("Microsoft YaHei UI",(float)(10.5*ui/start));}
    return Lay(target);
   }finally{EveryScreen.Back(was);}
  }
  bool Lay(IntPtr target){
   Box b;var corner=new Point32();
   if(target==IntPtr.Zero||!GetClientRect(target,out b)||!ClientToScreen(target,ref corner)||b.R<80||b.B<80)return false;
   Bounds=new Rectangle(corner.X,corner.Y,b.R,b.B);
   Invalidate();
   if(!Visible)Show();
   return true;
  }
  void Describe(string name,string more,bool ok){title=name;detail=more;good=ok;Invalidate();}

  protected override void OnDragEnter(DragEventArgs e){
   base.OnDragEnter(e);
   e.Effect=DragDropEffects.None;
   if(sending||waiting!=null)return;
   string[] paths=null;
   try{if(e.Data.GetDataPresent(DataFormats.FileDrop,false))paths=e.Data.GetData(DataFormats.FileDrop,false) as string[];}
   catch(ExternalException){}
   if(paths==null||(e.AllowedEffect&DragDropEffects.Copy)==0){plan.Refuse();Hide();return;}
   plan.Entered();folder=null;
   if(share!=null&&paths.Length==1&&Directory.Exists(paths[0])){
    folder=paths[0];e.Effect=DragDropEffects.Copy;
    Describe("松开鼠标，让 Claude 使用这个文件夹","Claude 可以读取和修改「"+new DirectoryInfo(folder).Name+"」里的文件。文件夹留在原处，随时可以移除。",true);return;
   }
   long total;string problem=Attachments.Problem(paths,out total);
   if(problem.Length!=0){Describe("不能直接添加",problem,false);return;}
   e.Effect=DragDropEffects.Copy;
   Describe("松开鼠标，添加到 Claude",paths.Length+" 个文件，"+Attachments.Size(total)+"。不会替你发送消息。",true);
  }
  protected override void OnDragLeave(EventArgs e){base.OnDragLeave(e);plan.Left();if(!sending&&waiting==null)Hide();}
  protected override void OnDragDrop(DragEventArgs e){
   base.OnDragDrop(e);
   plan.Left();
   string[] paths=null;
   if(good&&!sending)try{paths=e.Data.GetData(DataFormats.FileDrop,false) as string[];}catch(ExternalException){}
   Hide();
   if(paths==null){e.Effect=DragDropEffects.None;return;}
   e.Effect=DragDropEffects.Copy;
   // Explorer waits for this call. The transfer starts after it has been released.
   if(folder!=null){string chosen=folder;folder=null;BeginInvoke((Action)(()=>share(chosen)));return;}
   BeginInvoke((Action)(()=>Send(paths,true)));
  }
  async void Send(string[] paths,bool first){
   if(sending)return;
   sending=true;
   string state="unknown";
   try{state=await submit(paths);}catch(Exception){/* The Claude window explains the result. */}
   sending=false;
   // Windows may keep Explorer in front after a drop. One click on Claude then settles it.
   if(state=="focus-lost"&&first&&!IsDisposed&&Cover(viewer())){
    waiting=paths;patience.Stop();patience.Start();
    Describe("点一下，完成添加",paths.Length+" 个文件已准备好。",true);
   }
  }
  void Again(){
   if(waiting==null)return;
   var paths=waiting;Dismiss();Send(paths,false);
  }
  void Dismiss(){patience.Stop();waiting=null;if(!IsDisposed)Hide();}

  protected override void OnPaint(PaintEventArgs e){
   base.OnPaint(e);
   var g=e.Graphics;g.SmoothingMode=SmoothingMode.AntiAlias;
   int inset=Px(18);
   var area=Rectangle.Inflate(ClientRectangle,-inset,-inset);
   if(area.Width<Px(60)||area.Height<Px(60))return;
   using(var path=Round(area,Px(14)))using(var pen=new Pen(good?Accent:Line,(float)(2*ui)){DashStyle=DashStyle.Dash})g.DrawPath(pen,path);
   int mid=ClientSize.Height/2,x=ClientSize.Width/2,r=Px(23);
   using(var fill=new SolidBrush(good?Accent:Color.FromArgb(150,142,132)))g.FillEllipse(fill,x-r,mid-Px(84),2*r,2*r);
   using(var pen=new Pen(Color.White,(float)(2.6*ui)){StartCap=LineCap.Round,EndCap=LineCap.Round}){
    int c=mid-Px(84)+r,a=Px(9);
    if(good){g.DrawLine(pen,x-a,c,x+a,c);g.DrawLine(pen,x,c-a,x,c+a);}
    else{g.DrawLine(pen,x,c-a,x,c+Px(3));g.DrawLine(pen,x,c+a,x,c+a+.1f);}
   }
   const TextFormatFlags centre=TextFormatFlags.HorizontalCenter|TextFormatFlags.WordBreak|TextFormatFlags.NoPrefix;
   TextRenderer.DrawText(g,title,big,new Rectangle(inset*2,mid-Px(18),ClientSize.Width-inset*4,Px(40)),Ink,centre);
   TextRenderer.DrawText(g,detail,small,new Rectangle(inset*2,mid+Px(28),ClientSize.Width-inset*4,Px(64)),Soft,centre);
  }
  static GraphicsPath Round(Rectangle r,int d){
   var p=new GraphicsPath();d*=2;
   p.AddArc(r.X,r.Y,d,d,180,90);p.AddArc(r.Right-d,r.Y,d,d,270,90);p.AddArc(r.Right-d,r.Bottom-d,d,d,0,90);p.AddArc(r.X,r.Bottom-d,d,d,90,90);
   p.CloseFigure();return p;
  }
  protected override void Dispose(bool disposing){
   if(disposing){watch.Dispose();patience.Dispose();big.Dispose();small.Dispose();}
   base.Dispose(disposing);
  }
 }
}
