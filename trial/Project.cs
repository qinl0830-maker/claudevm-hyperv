using System;
using System.IO;
using System.Globalization;
using System.Diagnostics;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Markup;

namespace ClaudeVM {
 internal sealed class ProjectView {
  public sealed class Group {
   public string name { get; set; }
   public int count { get; set; }
   public long bytes { get; set; }
  }
  public sealed class Data {
   public string cwd { get; set; }
   public string kind { get; set; }
   public bool hints_limited { get; set; }
   public string[] markers { get; set; }
   public Group files { get; set; }
   public string[] folders { get; set; }
   public Group[] types { get; set; }
   public int folder_count { get; set; }
   public int type_count { get; set; }
  }
  readonly string directory;
  string root="", cwd="";
  Window win;
  bool busy,ready;
  internal ProjectView(string directory){this.directory=directory;}
  T Get<T>(string name) where T:FrameworkElement{return (T)win.FindName(name);}
  static string Count(long value){return value.ToString("N0",CultureInfo.InvariantCulture);}
  static string Size(long n){
   double d=n;int i=0;
   string[] units={"B","KiB","MiB","GiB","TiB","PiB"};
   while(d>=1024&&i<units.Length-1){d/=1024;i++;}
   return d.ToString(i==0?"N0":"0.##",CultureInfo.InvariantCulture)+" "+units[i];
  }
  internal Data Query(string project,string relative) {
   var json=new JavaScriptSerializer();
   string runner=Path.Combine(directory,@"审阅程序\project_sample.py");
   string temp=Path.Combine(directory,@"runtime\tmp");
   var info=new ProcessStartInfo(Path.Combine(directory,@"runtime\python.exe"),"-I -B -X utf8 \""+runner+"\""){
    WorkingDirectory=directory, UseShellExecute=false, RedirectStandardInput=true,RedirectStandardOutput=true,CreateNoWindow=true
   };
   foreach(var key in new[]{"TEMP","TMP","APPDATA","LOCALAPPDATA"})info.EnvironmentVariables[key]=temp;
   using(var p=Process.Start(info)){
    var output=p.StandardOutput.ReadToEndAsync();
    var raw=Encoding.UTF8.GetBytes(json.Serialize(new{root=project,cwd=relative}));
    if(raw.Length>8192){p.StandardInput.Close();throw new IOException();}
    using(var input=p.StandardInput.BaseStream)input.Write(raw,0,raw.Length);
    if(!p.WaitForExit(17000)){
     if(!p.HasExited)p.Kill();
     throw new TimeoutException();
    }
    if(p.ExitCode!=0)throw new IOException();
    var r=json.Deserialize<Data>(output.Result);
    if(r==null||r.cwd!=relative||r.files==null||r.types==null||r.folders==null||r.markers==null)throw new IOException();
    return r;
   }
  }
  void Status(string message,bool error){
   var t=Get<TextBlock>("Note");t.Text=message;
   t.Foreground=(Brush)new BrushConverter().ConvertFromString(error?"#913C26":"#675F55");
  }
  void Label(string key,string text){
   var t=Get<TextBlock>(key);t.Text=text;t.ToolTip=text;
  }
  TextBlock Text(string value){
   return new TextBlock{Text=value,TextTrimming=TextTrimming.CharacterEllipsis,VerticalAlignment=VerticalAlignment.Center};
  }
  void Enabled(){
   Get<Button>("Samples").IsEnabled=!busy;
   Get<Button>("Open").IsEnabled=!busy;
   Get<Button>("Refresh").IsEnabled=!busy&&ready;
   Get<Button>("Up").IsEnabled=!busy&&cwd.Length>0&&ready;
   Get<Grid>("Contents").IsEnabled=!busy;
  }
  internal void Paint(string project,Data data){
   root=project;cwd=data.cwd;
   string name=root==""?"会议材料样本":Path.GetFileName(root);
   Label("Name",name);
   string hints=data.markers.Length==0?"":("    ·    "+String.Join("、",data.markers));
   Label("Kind",(root==""?"Word、Excel、PowerPoint":data.kind)+hints);
   Label("Totals",Count(data.files.count)+" 个文件    ·    "+Size(data.files.bytes));
   Label("Bytes","仅本层    /    "+Count(data.files.bytes)+" 字节");
   Label("Location",name+(cwd==""?"   /   根目录":"   /   "+cwd.Replace("/","   /   ")));
   Label("DirectoryLabel","子文件夹   "+Count(data.folder_count)+(data.folder_count>data.folders.Length?"    显示前 300 个":""));
   Label("TypeLabel","本层文件   ·   "+Count(data.type_count)+" 种类型"+(data.type_count>data.types.Length?"    显示前 128 种":""));
   var dirs=Get<StackPanel>("Folders");
   dirs.Children.Clear();
   foreach(string folder in data.folders){
    var next=cwd==""?folder:cwd+"/"+folder;
    var title=Text(folder);title.Width=Math.Max(100,dirs.ActualWidth-46);
    var item=new Button{Content=title,ToolTip=folder,HorizontalAlignment=HorizontalAlignment.Stretch,
     Margin=new Thickness(0,1,4,5),Padding=new Thickness(5,7,5,7)};
    item.Click+=delegate {Read(root,next);};
    item.SizeChanged+=delegate {title.Width=Math.Max(70,item.ActualWidth-30);};
    dirs.Children.Add(item);
   }
   if(data.folders.Length==0)dirs.Children.Add(Text("没有可展开的子文件夹"));
   var types=Get<StackPanel>("Types");
   types.Children.Clear();
   foreach(Group g in data.types){
    var row=new Grid{Height=41,Margin=new Thickness(0,0,2,2)};
    row.ColumnDefinitions.Add(new ColumnDefinition());
    row.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(66)});
    row.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(130)});
    var bar=new Border{Height=27,CornerRadius=new CornerRadius(4),Background=new SolidColorBrush(Color.FromRgb(246,232,218)),
     HorizontalAlignment=HorizontalAlignment.Left,IsHitTestVisible=false};
    int pct=(int)Math.Round((100.0*g.bytes)/Math.Max(1,data.files.bytes));
    double share=(double)g.bytes/Math.Max(1,data.files.bytes);
    row.SizeChanged+=delegate {bar.Width=Math.Max(0,(row.ActualWidth-206)*share);};
    row.Children.Add(bar);
    int col=0;
    foreach(var value in new[]{g.name,Count(g.count),Count(g.bytes)}){
     var t=Text(value);
     if(col==0)t.Margin=new Thickness(8,0,4,0);
     else{t.TextAlignment=TextAlignment.Right;t.ToolTip=value;}
     Grid.SetColumn(t,col++);row.Children.Add(t);
    }
    row.ToolTip=g.name+"    "+Size(g.bytes)+"    "+pct+"%";
    types.Children.Add(row);
   }
   if(data.types.Length==0)types.Children.Add(Text("本层没有可统计的文件。可进入左侧的子文件夹。"));
   Get<ScrollViewer>("Tree").ScrollToTop();Get<ScrollViewer>("Groups").ScrollToTop();
   ready=true;Enabled();
   Status("只统计本层可见的普通文件，跳过敏感项、链接和云端占位文件。"+(data.hints_limited?"项目类型仅根据部分目录判断。":""),false);
  }
  internal async void Read(string project,string relative){
   if(busy)return;
   busy=true;Enabled();Status("正在读取文件名和大小…",false);
   try{
    var data=await Task.Run(()=>Query(project,relative));
    Paint(project,data);
   }catch(Exception){
    Status((ready?"上次结果已保留。":"")+"无法统计该目录。请选择较小的本地项目子目录，避开敏感、链接或云端路径。",true);
    if(!ready)Label("Name","请选择本地文件夹");
   }finally{busy=false;Enabled();}
  }
  internal Window Load(){
   using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("Project.xaml"))
    win=(Window)XamlReader.Load(stream);
   win.MaxHeight=SystemParameters.WorkArea.Height;win.MaxWidth=SystemParameters.WorkArea.Width;
   Get<Button>("Samples").Click+=delegate{Read("","");};
   Get<Button>("Open").Click+=delegate{
    using(var dlg=new System.Windows.Forms.FolderBrowserDialog{
      Description="选择普通项目文件夹，仅查看目录结构和文件大小",ShowNewFolderButton=false}){
     if(dlg.ShowDialog()==System.Windows.Forms.DialogResult.OK)Read(dlg.SelectedPath,"");
    }
   };
   Get<Button>("Up").Click+=delegate{
    int i=cwd.LastIndexOf('/');Read(root,i<0?"":cwd.Substring(0,i));
   };
   Get<Button>("Refresh").Click+=delegate{Read(root,cwd);};
   win.PreviewDragOver+=delegate(object s,DragEventArgs e){
    e.Effects=!busy&&e.Data.GetDataPresent(DataFormats.FileDrop,false)?DragDropEffects.Copy:DragDropEffects.None;
    e.Handled=true;
   };
   win.PreviewDrop+=delegate(object s,DragEventArgs e){
    e.Handled=true;e.Effects=DragDropEffects.None;
    if(busy)return;
    try{
     var paths=e.Data.GetData(DataFormats.FileDrop,false) as string[];
     if(paths==null||paths.Length!=1)throw new IOException();
     Read(paths[0],"");
    }catch{Status("请一次拖入一个本地项目文件夹。",true);}
   };
   win.Closing+=delegate(object sender,System.ComponentModel.CancelEventArgs e){if(busy)e.Cancel=true;};
   Enabled();
   return win;
  }
  internal static void Open(string root){
   var app=new Application();
   var preview=new ProjectView(root);
   Window w=preview.Load();
   w.ContentRendered+=delegate{preview.Read("","");};
   app.Run(w);
  }
 }
}
