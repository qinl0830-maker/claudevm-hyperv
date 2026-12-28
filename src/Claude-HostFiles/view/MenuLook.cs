using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace ClaudeVM {
 // Quiet colours for the one menu of the program, light or dark like the window.
 internal sealed class MenuLook : ToolStripProfessionalRenderer {
  [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr window,int kind,ref int value,int size);
  readonly Color paper,ink,soft,hover,edge;
  internal MenuLook(bool dark){
   paper=dark?Color.FromArgb(44,43,40):Color.White;ink=dark?Color.FromArgb(240,236,228):Color.FromArgb(40,38,35);
   soft=dark?Color.FromArgb(140,135,126):Color.FromArgb(150,144,134);hover=dark?Color.FromArgb(62,60,56):Color.FromArgb(241,238,232);
   edge=dark?Color.FromArgb(76,73,68):Color.FromArgb(224,220,212);RoundedEdges=false;
  }
  // Rounded corners exist since Windows 11. Earlier versions ignore the request.
  internal static void Corners(IntPtr window){
   int round=2;
   try{DwmSetWindowAttribute(window,33,ref round,4);}catch(DllNotFoundException){}catch(EntryPointNotFoundException){}
  }
  internal static void Style(ToolStripDropDownMenu menu,double ui,bool checks){
   menu.ShowImageMargin=false;menu.ShowCheckMargin=checks;menu.Padding=new Padding(0,(int)(5*ui),0,(int)(5*ui));
   foreach(ToolStripItem item in menu.Items){
    if(item is ToolStripSeparator)continue;
    item.Padding=new Padding((int)(3*ui),(int)(4*ui),(int)(3*ui),(int)(4*ui));
   }
  }
  protected override void OnRenderToolStripBackground(ToolStripRenderEventArgs e){using(var b=new SolidBrush(paper))e.Graphics.FillRectangle(b,e.AffectedBounds);}
  protected override void OnRenderImageMargin(ToolStripRenderEventArgs e){}
  protected override void OnRenderToolStripBorder(ToolStripRenderEventArgs e){
   using(var p=new Pen(edge))e.Graphics.DrawRectangle(p,0,0,e.ToolStrip.Width-1,e.ToolStrip.Height-1);
  }
  protected override void OnRenderMenuItemBackground(ToolStripItemRenderEventArgs e){
   if(!e.Item.Selected||!e.Item.Enabled)return;
   using(var b=new SolidBrush(hover))e.Graphics.FillRectangle(b,5,1,e.Item.Width-10,e.Item.Height-2);
  }
  protected override void OnRenderSeparator(ToolStripSeparatorRenderEventArgs e){
   int y=e.Item.Height/2;using(var p=new Pen(edge))e.Graphics.DrawLine(p,12,y,e.Item.Width-12,y);
  }
  protected override void OnRenderItemText(ToolStripItemTextRenderEventArgs e){e.TextColor=e.Item.Enabled?ink:soft;base.OnRenderItemText(e);}
  protected override void OnRenderArrow(ToolStripArrowRenderEventArgs e){e.ArrowColor=ink;base.OnRenderArrow(e);}
  protected override void OnRenderItemCheck(ToolStripItemImageRenderEventArgs e){
   var r=e.ImageRectangle;var g=e.Graphics;g.SmoothingMode=SmoothingMode.AntiAlias;
   float x=r.X+r.Width/2f,y=r.Y+r.Height/2f,s=Math.Max(4,Math.Min(r.Width,r.Height)*.28f);
   using(var p=new Pen(Color.FromArgb(201,100,66),Math.Max(1.6f,s*.38f)){StartCap=LineCap.Round,EndCap=LineCap.Round,LineJoin=LineJoin.Round})
    g.DrawLines(p,new[]{new PointF(x-s,y),new PointF(x-s*.25f,y+s*.75f),new PointF(x+s,y-s*.8f)});
   g.SmoothingMode=SmoothingMode.Default;
  }
 }

 // The folder window that people know from other programs. The older one stays as a second way.
 internal static class FolderPicker {
  [ComImport,Guid("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7")] class Dialog{}
  [ComImport,Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)] interface Item {
   void BindToHandler(IntPtr a,ref Guid b,ref Guid c,out IntPtr d);
   void GetParent(out Item parent);
   void GetDisplayName(uint kind,[MarshalAs(UnmanagedType.LPWStr)] out string name);
  }
  [ComImport,Guid("B63EA76D-1F85-456F-A19C-48159EFA858B"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)] interface Items {
   void BindToHandler();void GetPropertyStore();void GetPropertyDescriptionList();void GetAttributes();
   void GetCount(out uint n);
   void GetItemAt(uint index,out Item value);
  }
  [ComImport,Guid("D57C7288-D4AD-4768-BE02-9D969532D960"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)] interface Picker {
   [PreserveSig] int Show(IntPtr owner);
   void SetFileTypes(uint count,IntPtr types);
   void SetFileTypeIndex(uint index);
   void GetFileTypeIndex(out uint index);
   void Advise(IntPtr events,out uint cookie);
   void Unadvise(uint cookie);
   void SetOptions(uint options);
   void GetOptions(out uint options);
   void SetDefaultFolder(Item folder);
   void SetFolder(Item folder);
   void GetFolder(out Item folder);
   void GetCurrentSelection(out Item item);
   void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string name);
   void GetFileName([MarshalAs(UnmanagedType.LPWStr)] out string name);
   void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string title);
   void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string text);
   void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string text);
   void GetResult(out Item item);
   void AddPlace();void SetDefaultExtension();void Close();void SetClientGuid();void ClearClientData();void SetFilter();
   void GetResults(out Items result);
  }
  internal const string Title="选择要交给 Claude 的文件夹",Button="交给 Claude";
  [DllImport("user32.dll")]static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")]static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")]static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")]static extern uint GetWindowThreadProcessId(IntPtr h,out int pid);
  internal static IntPtr ParentWindow(){
   IntPtr front=GetForegroundWindow(),best=IntPtr.Zero;
   int pid;GetWindowThreadProcessId(front,out pid);
   using(var self=System.Diagnostics.Process.GetCurrentProcess()){
    foreach(var p in System.Diagnostics.Process.GetProcessesByName(self.ProcessName))using(p){
     try{
      if(p.Id==self.Id||p.SessionId!=self.SessionId||!String.Equals(p.MainModule.FileName,self.MainModule.FileName,StringComparison.OrdinalIgnoreCase))continue;
      if(p.Id==pid)return front;
      if(IsWindowVisible(p.MainWindowHandle))best=p.MainWindowHandle;
     }catch(InvalidOperationException){}catch(System.ComponentModel.Win32Exception){}
    }
   }
   return best;
  }
  static string PathOf(Item item){
   try{string path;item.GetDisplayName(0x80058000,out path);return path;}
   finally{Marshal.ReleaseComObject(item);}
  }
  internal static string[] Select(string kind,IntPtr parent,bool grant){
   bool folder=kind=="folder",multi=kind=="files";
   string title=folder?(grant?"选择文件夹，允许 Claude 读写其中的文件":Title):"为 Claude 选择附件";
   if(parent!=IntPtr.Zero)SetForegroundWindow(parent);
   try{
    var picker=(Picker)new Dialog();
    try{
     uint options;picker.GetOptions(out options);
     // File system only. Do not follow shortcuts, change cwd or add to Recent.
     picker.SetOptions(options|0x02100848u|(folder?0x20u:0x1000u)|(multi?0x200u:0u));
     picker.SetTitle(title);picker.SetOkButtonLabel(folder?(grant?"允许读写":Button):"添加附件");
     int hr=picker.Show(parent);
     if(hr==unchecked((int)0x800704C7))return new string[0];
     Marshal.ThrowExceptionForHR(hr);
     if(!multi){Item item;picker.GetResult(out item);return new[]{PathOf(item)};}
     Items all;picker.GetResults(out all);
     try{
      uint n;all.GetCount(out n);
      if(n>10)throw new InvalidDataException("一次最多选择 10 个文件。");
      var paths=new string[n];
      for(uint i=0;i<n;i++){Item item;all.GetItemAt(i,out item);paths[i]=PathOf(item);}
      return paths;
     }finally{Marshal.ReleaseComObject(all);}
    }finally{Marshal.FinalReleaseComObject(picker);}
   }catch(COMException){}catch(InvalidCastException){}
   if(folder)using(var old=new FolderBrowserDialog{Description=title,ShowNewFolderButton=true})
    return old.ShowDialog()==DialogResult.OK?new[]{old.SelectedPath}:new string[0];
   using(var old=new OpenFileDialog{Title=title,Multiselect=multi,DereferenceLinks=false,RestoreDirectory=true})
    return old.ShowDialog()==DialogResult.OK?old.FileNames:new string[0];
  }
  internal static string Choose(){
   var paths=Select("folder",Form.ActiveForm==null?IntPtr.Zero:Form.ActiveForm.Handle,false);
   return paths.Length==1?paths[0]:null;
  }
 }
}
