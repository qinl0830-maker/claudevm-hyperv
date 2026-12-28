using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace ClaudeVM {
 // The look that all small windows of ClaudeVM share: warm paper, white cards with a fine line, one terracotta button.
 // Everything is drawn by Windows itself, sizes follow the resolution of the screen.
 internal static class Look {
  internal static readonly Color Paper=Color.FromArgb(250,249,245),Card=Color.White,Line=Color.FromArgb(229,223,213),Accent=Color.FromArgb(178,79,48),AccentOver=Color.FromArgb(160,68,40),AccentDown=Color.FromArgb(142,59,34),
   Ink=Color.FromArgb(40,39,36),Muted=Color.FromArgb(107,104,96),Pale=Color.FromArgb(243,240,232),Good=Color.FromArgb(38,102,70),GoodBack=Color.FromArgb(234,244,237),Bad=Color.FromArgb(163,42,38),BadBack=Color.FromArgb(252,238,235),
   Busy=Color.FromArgb(122,84,24),BusyBack=Color.FromArgb(251,244,229);
  internal static int Px(Graphics g,int value){return (int)Math.Round(value*g.DpiX/96f);}
  internal static GraphicsPath Round(Rectangle r,int radius){
   var path=new GraphicsPath();int d=Math.Max(2,Math.Min(radius*2,Math.Min(r.Width,r.Height)));
   path.AddArc(r.X,r.Y,d,d,180,90);path.AddArc(r.Right-d,r.Y,d,d,270,90);path.AddArc(r.Right-d,r.Bottom-d,d,d,0,90);path.AddArc(r.X,r.Bottom-d,d,d,90,90);
   path.CloseFigure();return path;
  }
  internal static void Box(Graphics g,Rectangle r,int radius,Color fill,Color line,float width){
   g.SmoothingMode=SmoothingMode.AntiAlias;r.Width--;r.Height--;
   using(var path=Round(r,radius)){using(var brush=new SolidBrush(fill))g.FillPath(brush,path);if(line!=Color.Empty)using(var pen=new Pen(line,width))g.DrawPath(pen,path);}
  }
  internal static Color Behind(Control c){return c.Parent==null?Paper:c.Parent is SoftCard?Card:c.Parent.BackColor;}
 }

 internal sealed class SoftButton:Button {
  bool main,over,down;
  internal bool Main{get{return main;}set{main=value;Invalidate();}}
  internal SoftButton(){SetStyle(ControlStyles.UserPaint|ControlStyles.AllPaintingInWmPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.ResizeRedraw,true);FlatStyle=FlatStyle.Flat;FlatAppearance.BorderSize=0;Cursor=Cursors.Hand;}
  protected override void OnMouseEnter(EventArgs e){over=true;Invalidate();base.OnMouseEnter(e);}
  protected override void OnMouseLeave(EventArgs e){over=down=false;Invalidate();base.OnMouseLeave(e);}
  protected override void OnMouseDown(MouseEventArgs e){down=true;Invalidate();base.OnMouseDown(e);}
  protected override void OnMouseUp(MouseEventArgs e){down=false;Invalidate();base.OnMouseUp(e);}
  protected override void OnTextChanged(EventArgs e){Invalidate();base.OnTextChanged(e);}
  protected override void OnPaint(PaintEventArgs e){
   var g=e.Graphics;g.Clear(Look.Behind(this));
   Color fill=main?!Enabled?Color.FromArgb(222,205,196):down?Look.AccentDown:over?Look.AccentOver:Look.Accent:!Enabled?Look.Paper:down?Look.Line:over?Look.Pale:Look.Card;
   Color ink=main?Color.White:Enabled?ForeColor:Color.FromArgb(168,163,153);
   Look.Box(g,ClientRectangle,Look.Px(g,8),fill,main?Color.Empty:Look.Line,1);
   if(Focused&&ShowFocusCues){var r=ClientRectangle;r.Inflate(-Look.Px(g,3),-Look.Px(g,3));r.Width--;r.Height--;using(var path=Look.Round(r,Look.Px(g,6)))using(var pen=new Pen(main?Color.White:Look.Accent,1)){g.SmoothingMode=SmoothingMode.AntiAlias;g.DrawPath(pen,path);}}
   TextRenderer.DrawText(g,Text,Font,ClientRectangle,ink,TextFormatFlags.HorizontalCenter|TextFormatFlags.VerticalCenter|TextFormatFlags.SingleLine|TextFormatFlags.EndEllipsis);
  }
 }

 internal sealed class SoftCard:Panel {
  internal SoftCard(){SetStyle(ControlStyles.UserPaint|ControlStyles.AllPaintingInWmPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.ResizeRedraw,true);BackColor=Look.Card;}
  protected override void OnPaintBackground(PaintEventArgs e){
   e.Graphics.Clear(Parent==null?Look.Paper:Parent.BackColor);Look.Box(e.Graphics,ClientRectangle,Look.Px(e.Graphics,12),Look.Card,Look.Line,1);
  }
 }

 // One line that says how it stands: nothing yet, going on, good or bad. The dot and the colour only repeat what the words say.
 internal sealed class SoftNote:Control {
  internal enum Kind {Quiet,Busy,Good,Bad}
  Kind kind;
  internal Kind State{get{return kind;}}
  internal SoftNote(){SetStyle(ControlStyles.UserPaint|ControlStyles.AllPaintingInWmPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.ResizeRedraw|ControlStyles.SupportsTransparentBackColor,true);SetStyle(ControlStyles.Selectable,false);AccessibleRole=AccessibleRole.StatusBar;}
  internal void Say(Kind now,string text){kind=now;Text=text??"";AccessibleName=Text;Invalidate();if(IsHandleCreated)AccessibilityNotifyClients(AccessibleEvents.NameChange,-1);}
  Rectangle Words(Graphics g){int left=Look.Px(g,kind==Kind.Quiet?14:32);return new Rectangle(left,Look.Px(g,8),Math.Max(10,Width-left-Look.Px(g,14)),Math.Max(10,Height-Look.Px(g,16)));}
  const TextFormatFlags How=TextFormatFlags.WordBreak|TextFormatFlags.NoPrefix|TextFormatFlags.TextBoxControl;
  internal int Needs(){using(var g=CreateGraphics())return TextRenderer.MeasureText(g,Text.Length==0?"字":Text,Font,new Size(Words(g).Width,0),How).Height+Look.Px(g,18);}
  protected override void OnPaint(PaintEventArgs e){
   var g=e.Graphics;g.Clear(Look.Behind(this));
   Color back=kind==Kind.Good?Look.GoodBack:kind==Kind.Bad?Look.BadBack:kind==Kind.Busy?Look.BusyBack:Look.Pale,ink=kind==Kind.Good?Look.Good:kind==Kind.Bad?Look.Bad:kind==Kind.Busy?Look.Busy:Look.Muted;
   Look.Box(g,ClientRectangle,Look.Px(g,9),back,Color.Empty,1);
   var words=Words(g);int tall=Math.Min(words.Height,TextRenderer.MeasureText(g,Text,Font,new Size(words.Width,0),How).Height);
   if(tall<words.Height){words.Y+=(words.Height-tall)/2;words.Height=tall+1;}
   if(kind!=Kind.Quiet){int d=Look.Px(g,9),line=TextRenderer.MeasureText(g,"字",Font).Height;using(var brush=new SolidBrush(ink))g.FillEllipse(brush,Look.Px(g,14),words.Y+(line-d)/2,d,d);}
   TextRenderer.DrawText(g,Text,Font,words,ink,How);
  }
 }

 internal sealed class SoftBar:Control {
  int part=-1;
  internal int Value{get{return part;}set{part=Math.Max(-1,Math.Min(100,value));Invalidate();}}
  internal SoftBar(){SetStyle(ControlStyles.UserPaint|ControlStyles.AllPaintingInWmPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.ResizeRedraw,true);SetStyle(ControlStyles.Selectable,false);AccessibleRole=AccessibleRole.ProgressBar;AccessibleName="进度";}
  protected override void OnPaint(PaintEventArgs e){
   var g=e.Graphics;g.Clear(Look.Behind(this));Look.Box(g,ClientRectangle,Height/2,Look.Line,Color.Empty,1);
   if(part>0)Look.Box(g,new Rectangle(0,0,Math.Max(Height,Width*part/100),Height),Height/2,Look.Accent,Color.Empty,1);
  }
 }

 // A few choices side by side, exactly one is on. Works with the arrow keys as well.
 internal sealed class SoftTabs:Control {
  readonly string[] names;int on,over=-1;
  internal event EventHandler Changed;
  internal SoftTabs(params string[] choices){names=choices;SetStyle(ControlStyles.UserPaint|ControlStyles.AllPaintingInWmPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.ResizeRedraw|ControlStyles.Selectable,true);TabStop=true;Cursor=Cursors.Hand;AccessibleRole=AccessibleRole.PageTabList;AccessibleName=choices[0];}
  internal int Selected{get{return on;}set{if(value<0||value>=names.Length||value==on)return;on=value;AccessibleName=names[on];Invalidate();if(Changed!=null)Changed(this,EventArgs.Empty);}}
  Rectangle Part(int i){int inset=Math.Max(3,Height/12),w=(Width-2*inset)/names.Length;return new Rectangle(inset+i*w,inset,i==names.Length-1?Width-2*inset-i*w:w,Height-2*inset);}
  int At(Point p){for(int i=0;i<names.Length;i++)if(Part(i).Contains(p))return i;return -1;}
  protected override void OnMouseMove(MouseEventArgs e){int now=At(e.Location);if(now!=over){over=now;Invalidate();}base.OnMouseMove(e);}
  protected override void OnMouseLeave(EventArgs e){over=-1;Invalidate();base.OnMouseLeave(e);}
  protected override void OnMouseDown(MouseEventArgs e){if(Enabled){Focus();int now=At(e.Location);if(now>=0)Selected=now;}base.OnMouseDown(e);}
  protected override void OnGotFocus(EventArgs e){Invalidate();base.OnGotFocus(e);}
  protected override void OnLostFocus(EventArgs e){Invalidate();base.OnLostFocus(e);}
  protected override void OnEnabledChanged(EventArgs e){Invalidate();base.OnEnabledChanged(e);}
  protected override bool IsInputKey(Keys key){return key==Keys.Left||key==Keys.Right||base.IsInputKey(key);}
  protected override void OnKeyDown(KeyEventArgs e){if(e.KeyCode==Keys.Left)Selected=on-1;else if(e.KeyCode==Keys.Right)Selected=on+1;base.OnKeyDown(e);}
  protected override void OnPaint(PaintEventArgs e){
   var g=e.Graphics;g.Clear(Look.Behind(this));Look.Box(g,ClientRectangle,Look.Px(g,10),Look.Pale,Focused&&ShowFocusCues?Look.Accent:Look.Line,1);
   for(int i=0;i<names.Length;i++){
    var r=Part(i);if(i==on)Look.Box(g,r,Look.Px(g,8),Look.Card,Look.Line,1);
    TextRenderer.DrawText(g,names[i],Font,r,!Enabled?Color.FromArgb(168,163,153):i==on?Look.Ink:i==over?Look.Accent:Look.Muted,TextFormatFlags.HorizontalCenter|TextFormatFlags.VerticalCenter|TextFormatFlags.SingleLine|TextFormatFlags.EndEllipsis);
   }
  }
 }

 // An ordinary text field in a rounded frame. Text, selection, input methods and screen readers are those of Windows.
 internal sealed class SoftField:Panel {
  internal readonly TextBox Box=new TextBox{BorderStyle=BorderStyle.None};
  internal SoftField(){
   SetStyle(ControlStyles.UserPaint|ControlStyles.AllPaintingInWmPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.ResizeRedraw,true);Controls.Add(Box);Cursor=Cursors.IBeam;
   Box.GotFocus+=delegate{Invalidate();};Box.LostFocus+=delegate{Invalidate();};Click+=delegate{Box.Focus();};
  }
  protected override void OnLayout(LayoutEventArgs e){base.OnLayout(e);if(Box==null)return;using(var g=CreateGraphics()){int side=Look.Px(g,11);if(Box.Multiline)Box.SetBounds(side,Look.Px(g,8),Width-2*side,Height-Look.Px(g,16));else Box.SetBounds(side,(Height-Box.PreferredHeight)/2+1,Width-2*side,Box.PreferredHeight);}}
  protected override void OnEnabledChanged(EventArgs e){Box.BackColor=Enabled?Look.Card:Look.Paper;Invalidate();base.OnEnabledChanged(e);}
  protected override void OnPaintBackground(PaintEventArgs e){var g=e.Graphics;g.Clear(Look.Behind(this));Look.Box(g,ClientRectangle,Look.Px(g,8),Enabled?Look.Card:Look.Paper,Box.Focused?Look.Accent:Color.FromArgb(214,207,195),Box.Focused?1.6f:1);}
 }
}
