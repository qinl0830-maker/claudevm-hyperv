using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace ClaudeVM {
 // The word 菜单 in the title bar of the Claude window, beside the minimise button.
 // It belongs to the elevated window and does nothing itself. The ordinary program shows the menu.
 internal sealed class TitleButton : Form {
  [StructLayout(LayoutKind.Sequential)] struct Box{public int L,T,R,B;}
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr window,out Box box);
  [DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(IntPtr window,int kind,out Box value,int size);
  internal const string Caption="ClaudeVM 菜单";
  readonly Form host;
  double ui;
  readonly Action click;
  readonly ToolTip tip=new ToolTip();
  bool hot,down,dark,news;
  readonly bool draft;
  internal TitleButton(Form window,double scale,Action pressed,bool pending=false){
   draft=pending;
   host=window;ui=scale;click=pressed;
   Text=draft?"待确认的输入":Caption;FormBorderStyle=FormBorderStyle.None;ShowInTaskbar=false;StartPosition=FormStartPosition.Manual;
   AutoScaleMode=AutoScaleMode.None;DoubleBuffered=true;Font=new Font("Microsoft YaHei UI",9);
   AccessibleName=Text;AccessibleRole=AccessibleRole.PushButton;
   tip.SetToolTip(this,draft?"查看未确认的输入":"添加附件和文件夹、查看改动、设置");
  }
  protected override bool ShowWithoutActivation{get{return true;}}
  // Never takes the keyboard away from Claude.
  protected override CreateParams CreateParams{get{var p=base.CreateParams;p.ExStyle|=0x08000000|0x80;return p;}}
  protected override void WndProc(ref Message m){
   if(m.Msg==0x21){m.Result=(IntPtr)3;return;}
   base.WndProc(ref m);
  }
  internal void Rescale(double scale,Font words){ui=scale;Font=words;Invalidate();}
  internal void Dress(bool night){dark=night;Invalidate();}
  internal bool News{get{return news;}set{if(news!=value){news=value;Invalidate();}}}
  // Asks Windows where its own three buttons are, so scaling and a maximised window need no special rules.
  internal static Rectangle Place(IntPtr window,double ui){
   Box all,own;int wide=(int)Math.Round(74*ui);
   if(!GetWindowRect(window,out all))return Rectangle.Empty;
   try{
    if(DwmGetWindowAttribute(window,5,out own,Marshal.SizeOf(typeof(Box)))==0&&own.R>own.L&&own.B>own.T){
     int edge=own.T==0?1:0; // the thin border of a window that is not maximised stays visible
     return new Rectangle(all.L+own.L-wide,all.T+own.T+edge,wide,own.B-own.T-edge);
    }
   }catch(DllNotFoundException){}catch(EntryPointNotFoundException){}
   return new Rectangle(all.R-(int)Math.Round(146*ui)-wide,all.T+(int)Math.Round(1*ui),wide,(int)Math.Round(29*ui));
  }
  internal void Follow(bool wanted){
   if(IsDisposed)return;
   if(!wanted||!host.Visible||host.WindowState==FormWindowState.Minimized){if(Visible)Hide();return;}
   var place=Place(host.Handle,ui);
   if(place.IsEmpty)return;
   if(draft){
    int width=(int)Math.Round(94*ui);
    place=new Rectangle(place.Left-width,place.Top,width,place.Height);
   }
   if(Bounds!=place)Bounds=place;
   if(!Visible)Show(host);
  }
  protected override void OnMouseEnter(EventArgs e){base.OnMouseEnter(e);hot=true;Invalidate();}
  protected override void OnMouseLeave(EventArgs e){base.OnMouseLeave(e);hot=down=false;Invalidate();}
  protected override void OnMouseDown(MouseEventArgs e){base.OnMouseDown(e);if(e.Button==MouseButtons.Left){down=true;Invalidate();}}
  protected override void OnMouseUp(MouseEventArgs e){
   base.OnMouseUp(e);
   bool pressed=down&&ClientRectangle.Contains(e.Location);
   down=false;Invalidate();
   if(pressed){tip.Hide(this);click();}
  }
  protected override void OnPaintBackground(PaintEventArgs e){}
  protected override void OnPaint(PaintEventArgs e){
   Color back=dark?Color.FromArgb(25,25,25):Color.White,ink=dark?Color.FromArgb(230,226,218):Color.FromArgb(48,45,42);
   if(hot)back=dark?Color.FromArgb(down?62:48,down?60:47,down?57:45):Color.FromArgb(down?222:236,down?218:233,down?210:227);
   var g=e.Graphics;g.Clear(back);
   if(draft){
    Color label=dark?Color.FromArgb(255,196,157):Color.FromArgb(157,64,33);
    int r=Math.Max(4,(int)Math.Round(6*ui));
    g.SmoothingMode=SmoothingMode.AntiAlias;
    using(var mark=new SolidBrush(label))g.FillEllipse(mark,r,(Height-r)/2,r,r);
    TextRenderer.DrawText(g,"待确认",Font,new Rectangle(r*3,0,Width-r*3,Height),label,TextFormatFlags.VerticalCenter|TextFormatFlags.HorizontalCenter|TextFormatFlags.NoPadding);
    return;
   }
   int mid=Height/2,left=(int)(13*ui),line=(int)Math.Round(11*ui),gap=(int)Math.Round(4*ui);
   using(var pen=new Pen(ink,(float)Math.Max(1,Math.Round(ui))))for(int i=-1;i<2;i++)g.DrawLine(pen,left,mid+i*gap,left+line,mid+i*gap);
   TextRenderer.DrawText(g,"菜单",Font,new Rectangle(left+line+(int)(5*ui),0,Width-left-line-(int)(5*ui),Height),ink,TextFormatFlags.VerticalCenter|TextFormatFlags.Left|TextFormatFlags.NoPadding);
   if(!news)return;
   g.SmoothingMode=SmoothingMode.AntiAlias;int dot=(int)Math.Round(6*ui);
   using(var mark=new SolidBrush(Color.FromArgb(201,100,66)))g.FillEllipse(mark,left+line-dot/2,mid-gap-dot+(int)ui,dot,dot);
  }
  protected override void Dispose(bool disposing){if(disposing)tip.Dispose();base.Dispose(disposing);}
 }
}
