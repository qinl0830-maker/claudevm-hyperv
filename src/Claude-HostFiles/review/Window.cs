using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Data;
using System.Windows.Documents;
using System.Windows.Input;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace ClaudeVM.Review {
 static class Ink {
  public static Brush Of(string hex) { var brush=(Brush)new BrushConverter().ConvertFromString(hex);brush.Freeze();return brush; }
  public static readonly Brush Text=Of("#1A1915"), Soft=Of("#6B6860"), Gone=Of("#A23629"), GoneBack=Of("#FBEDE8"), Come=Of("#1F5A8C"), ComeBack=Of("#EAF2F9"), Note=Of("#F6F4EE"), Warn=Of("#FFF1CF"), None=Brushes.Transparent;
 }

 public sealed class Item : INotifyPropertyChanged {
  public Change Change;bool picked;
  public event PropertyChangedEventHandler PropertyChanged;
  public bool Picked { get { return picked; } set { if(picked==value)return;picked=value;if(PropertyChanged!=null)PropertyChanged(this,new PropertyChangedEventArgs("Picked")); } }
  public string Name { get { return Path.GetFileName(Change.Path); } }
  public string FullPath { get { return Change.Path; } }
  public string Folder { get {
   string folder=Path.GetDirectoryName(Change.Path);return (folder.Length==0?"":folder+" · ")+When(Change.Touched)+(Change.Mixed?" · 还有别的改动":""); } }
  static string When(long ticks) {
   var at=new DateTime(ticks,DateTimeKind.Utc).ToLocalTime();var today=DateTime.Today;
   return (at.Date==today?"今天 ":at.Date==today.AddDays(-1)?"昨天 ":at.ToString("M 月 d 日 "))+at.ToString("HH:mm");
  }
  public string Label { get { return Change.Kind==Kind.Added?"新增":Change.Kind==Kind.Deleted?"不见了":"修改"; } }
  public Brush Tint { get { return Change.Kind==Kind.Added?Ink.Come:Change.Kind==Kind.Deleted?Ink.Gone:Ink.Soft; } }
 }

 // One line of a comparison.
 public sealed class RowView : Border {
  public static readonly DependencyProperty RowProperty=DependencyProperty.Register("Row",typeof(Row),typeof(RowView),new PropertyMetadata(null,(sender,change)=>((RowView)sender).Show()));
  public Row Row { get { return (Row)GetValue(RowProperty); } set { SetValue(RowProperty,value); } }
  readonly TextBlock where=new TextBlock{FontSize=12,Foreground=Ink.Soft,TextTrimming=TextTrimming.CharacterEllipsis,Margin=new Thickness(0,2,14,0)};
  readonly TextBlock text=new TextBlock{TextWrapping=TextWrapping.Wrap,LineHeight=22};
  public RowView() {
   Padding=new Thickness(18,4,18,4);
   var grid=new Grid();grid.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(132)});grid.ColumnDefinitions.Add(new ColumnDefinition());
   Grid.SetColumn(text,1);grid.Children.Add(where);grid.Children.Add(text);Child=grid;
  }
  void Show() {
   text.Inlines.Clear();var row=Row;
   if(row==null)return;
   where.Text=row.Where;where.ToolTip=row.Where.Length>14?row.Where:null;
   Background=row.Mark==Mark.Add?Ink.ComeBack:row.Mark==Mark.Del?Ink.GoneBack:row.Mark==Mark.Note?Ink.Note:row.Mark==Mark.Alert?Ink.Warn:Ink.None;
   text.Foreground=row.Mark==Mark.Same||row.Mark==Mark.Gap||row.Mark==Mark.Note?Ink.Soft:Ink.Text;
   text.FontWeight=row.Mark==Mark.Alert?FontWeights.SemiBold:FontWeights.Normal;
   // Meaning never depends on colour alone: removed text is struck out, added text is underlined.
   var last=Mark.Same;
   foreach(var part in row.Parts) {
    if(last==Mark.Del&&part.Mark==Mark.Add)text.Inlines.Add(new Run("  ")); // otherwise 10 changed to 12 reads as 1012
    last=part.Mark;
    var run=new Run(part.Text);
    if(part.Mark==Mark.Del) { run.Foreground=Ink.Gone;run.TextDecorations=TextDecorations.Strikethrough;if(row.Mark==Mark.Edit)run.Background=Ink.GoneBack; }
    else if(part.Mark==Mark.Add) { run.Foreground=Ink.Come;if(row.Mark==Mark.Edit) { run.Background=Ink.ComeBack;run.TextDecorations=TextDecorations.Underline; } }
    text.Inlines.Add(run);
   }
  }
 }

 sealed class ReviewWindow {
  static readonly HashSet<string> Viewable=new HashSet<string>(StringComparer.OrdinalIgnoreCase){
   ".doc",".docx",".xls",".xlsx",".ppt",".pptx",".wps",".et",".dps",".pdf",".png",".jpg",".jpeg",".gif",".bmp",".webp",".txt",".md",".csv",".log",".json"};
  public readonly Window Win;
  readonly DispatcherTimer settle=new DispatcherTimer{Interval=TimeSpan.FromSeconds(1.2)};
  public sealed class Project { public string name {get;set;} public string folder {get;set;} public bool added {get;set;} }
  // Written by review_local.py. The window itself never decides which folders Claude may use.
  public sealed class Given {
   public string changes {get;set;} public string gates {get;set;} public string python {get;set;} public string tool {get;set;}
   public string select {get;set;} public int pending {get;set;} public Project[] projects {get;set;}
  }
  public string Answer; // what the caller should do after the window closed
  readonly Given given;Project project;
  Store store;FileSystemWatcher watcher;List<Item> items=new List<Item>();Operation last;
  bool busy,writing,filling;string shown="";

  T Get<T>(string name) where T:FrameworkElement { return (T)Win.FindName(name); }

  public ReviewWindow(Given given) {
   this.given=given;
   using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("Window.xaml"))Win=(Window)XamlReader.Load(stream);
   var line=new FrameworkElementFactory(typeof(RowView));line.SetBinding(RowView.RowProperty,new Binding());
   Get<ListBox>("Rows").ItemTemplate=new DataTemplate{VisualTree=line};
   Click("AddFolder",()=>Add());Click("EmptyAdd",()=>Add());Click("More",()=>{More();return Done;});Click("Pending",()=>{Answer="batches";Win.Close();return Done;});
   Click("Undo",()=>Apply(false));Click("Keep",()=>Apply(true));Click("Regret",()=>Toggle(last));
   Click("OpenBefore",()=>{Open(false);return Done;});Click("OpenAfter",()=>{Open(true);return Done;});
   Get<ComboBox>("Folders").SelectionChanged+=async delegate{var item=Get<ComboBox>("Folders").SelectedItem as ComboBoxItem;if(!filling&&item!=null)await Use((Project)item.Tag);};
   Get<ListBox>("Files").SelectionChanged+=async delegate{if(!filling)await ShowFile();};
   Get<ListBox>("Files").PreviewKeyDown+=(sender,args)=>{var item=Get<ListBox>("Files").SelectedItem as Item;if(args.Key==Key.Space&&item!=null) { item.Picked=!item.Picked;args.Handled=true; }};
   Get<CheckBox>("All").Click+=delegate{bool on=Get<CheckBox>("All").IsChecked==true;foreach(var item in items)item.Picked=on;};
   Win.PreviewKeyDown+=async (sender,args)=>{if(args.Key==Key.F5) { args.Handled=true;await Reload(true); }};
   settle.Tick+=async delegate{if(busy)return;settle.Stop();Badges();if(store==null&&project!=null&&Find(project)!=null)await Use(project);else await Reload(false);};
   Win.Activated+=delegate{if(store!=null&&!settle.IsEnabled)settle.Start();}; // later, so it never gets in the way of an answer just given
   Win.DragOver+=(sender,args)=>{args.Effects=Dropped(args)==null?DragDropEffects.None:DragDropEffects.Link;args.Handled=true;};
   Win.Drop+=async (sender,args)=>{string path=Dropped(args);args.Handled=true;if(path!=null)await Add(path);};
   Win.Closing+=(sender,args)=>{if(writing) { args.Cancel=true;Say("正在写入文件，马上就好。",false); }};
   Win.Closed+=delegate{settle.Stop();if(watcher!=null)watcher.Dispose();Leave();};
   Get<StackPanel>("PendingBar").Visibility=given.pending>0?Visibility.Visible:Visibility.Collapsed;
   Get<TextBlock>("PendingText").Text="有 "+given.pending+" 批修改在等你确认，确认前不会写进文件。";
   Welcome();Toggle();
  }

  static readonly Task Done=Task.FromResult(0);
  void Click(string name,Func<Task> action) { Get<Button>(name).Click+=async delegate{await action();}; }
  void Say(string text,bool bad) { var notice=Get<TextBlock>("Notice");notice.Text=text;notice.Foreground=bad?Ink.Gone:Ink.Text;if(text.Length>0)Get<Button>("Regret").Visibility=Visibility.Collapsed; }
  void Panel(string title,string text,bool add) {
   Get<Grid>("Work").Visibility=Visibility.Collapsed;Get<StackPanel>("Empty").Visibility=Visibility.Visible;
   Get<TextBlock>("EmptyTitle").Text=title;Get<TextBlock>("EmptyText").Text=text;Get<Button>("EmptyAdd").Visibility=add?Visibility.Visible:Visibility.Collapsed;
  }
  void Welcome() { Panel("选一个文件夹，交给 Claude 处理","文件留在原来的位置，不用复制。Claude 改了哪几个字、哪一格，这里都能看到，也能随时退回。\n把文件夹直接拖进来也可以。",true); }

  // Every action goes through here, so two of them can never touch the files at the same time.
  async Task Run(Func<Task> action) {
   if(busy)return;
   busy=true;Toggle();
   try { await action(); }
   catch(ReviewException error) { Say(error.Message,true);settle.Stop();settle.Start(); }
   catch(IOException error) { Say("没有完成："+error.Message,true); }
   catch(UnauthorizedAccessException error) { Say("没有权限："+error.Message,true); }
   finally { busy=false;writing=false;Toggle(); }
  }

  void Toggle() {
   foreach(string name in new[]{"AddFolder","EmptyAdd","Folders","Undo","Keep","Regret"})Get<FrameworkElement>(name).IsEnabled=!busy;
   Get<Button>("More").IsEnabled=!busy&&project!=null;
   var target=Target();string text=target.Count==0?"":target.Count==1&&!items.Any(item=>item.Picked)?"这个文件":" "+target.Count+" 个文件";
   Get<Button>("Undo").Content="撤销"+text;Get<Button>("Keep").Content="保留"+text;
   Get<Button>("Undo").Visibility=Get<Button>("Keep").Visibility=items.Count==0?Visibility.Collapsed:Visibility.Visible;
   if(target.Count==0)Get<Button>("Undo").IsEnabled=Get<Button>("Keep").IsEnabled=false;
   Get<CheckBox>("All").IsChecked=items.Count>0&&items.All(item=>item.Picked);
  }

  // Ticked files, or the one being looked at when nothing is ticked.
  List<Change> Target() {
   var picked=items.Where(item=>item.Picked).Select(item=>item.Change).ToList();
   var current=Get<ListBox>("Files").SelectedItem as Item;
   if(picked.Count==0&&current!=null)picked.Add(current.Change);
   return picked;
  }

  // ---------- folders ----------

  public async Task Start() {
   Fill(given.projects,null);Watch();
   var places=await Task.Run(()=>Store.Places(given.changes));
   var first=Pick(given.select)??places.Select(place=>Pick(place.Name)).FirstOrDefault(item=>item!=null)??given.projects.FirstOrDefault();
   if(first!=null) { Choose(first);await Use(first); }
  }

  Project Pick(string name) { return name==null?null:given.projects.FirstOrDefault(item=>String.Equals(item.name,name,StringComparison.OrdinalIgnoreCase)); }
  Store.Place Find(Project item) { return Store.Places(given.changes).FirstOrDefault(place=>String.Equals(place.Name,item.name,StringComparison.OrdinalIgnoreCase)&&String.Equals(place.Folder,item.folder,StringComparison.OrdinalIgnoreCase)); }

  void Fill(Project[] projects,string select) {
   given.projects=projects??new Project[0];
   var box=Get<ComboBox>("Folders");filling=true;box.Items.Clear();
   foreach(var item in given.projects)box.Items.Add(new ComboBoxItem{Content=item.name,Tag=item,ToolTip=item.folder,Padding=new Thickness(9,6,9,6)});
   filling=false;box.Visibility=given.projects.Length>0?Visibility.Visible:Visibility.Hidden;
   var chosen=Pick(select);if(chosen!=null)Choose(chosen);
  }
  void Choose(Project item) {
   var box=Get<ComboBox>("Folders");filling=true;
   box.SelectedItem=box.Items.Cast<ComboBoxItem>().FirstOrDefault(row=>row.Tag==item);filling=false;
  }

  // Marks other projects that Claude changed while this window was open.
  readonly Dictionary<string,long> looked=new Dictionary<string,long>(StringComparer.OrdinalIgnoreCase);
  void Badges() {
   var places=Store.Places(given.changes);
   foreach(ComboBoxItem row in Get<ComboBox>("Folders").Items) {
    var item=(Project)row.Tag;var place=places.FirstOrDefault(known=>String.Equals(known.Name,item.name,StringComparison.OrdinalIgnoreCase));
    long before;looked.TryGetValue(item.name,out before);
    row.Content=item.name+(item!=project&&place!=null&&place.Latest>Math.Max(before,opened)?"　· 有新改动":"");
   }
  }
  readonly long opened=DateTime.UtcNow.Ticks;

  static string Dropped(DragEventArgs args) {
   var paths=args.Data.GetDataPresent(DataFormats.FileDrop)?args.Data.GetData(DataFormats.FileDrop) as string[]:null;
   return paths!=null&&paths.Length==1&&Directory.Exists(paths[0])?paths[0]:null;
  }

  async Task Add() {
   string path=null;
   using(var dialog=new System.Windows.Forms.FolderBrowserDialog{Description="选择要交给 Claude 处理的文件夹。文件留在原处，不会复制。",ShowNewFolderButton=true})
    if(dialog.ShowDialog()==System.Windows.Forms.DialogResult.OK)path=dialog.SelectedPath;
   if(path!=null)await Add(path);
  }
  Task Add(string path) { return Ask("--add",path); }

  // The list of folders belongs to places.py. It checks the folder and answers with the new list or a plain reason.
  Task Ask(string action,string value) {
   return Run(async ()=>{
    Say(action=="--add"?"正在添加…":"正在移除…",false);
    string text=await Task.Run(()=>{
     var start=new ProcessStartInfo(given.python,"-I -B -X utf8 \""+given.tool+"\" "+action){UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,StandardOutputEncoding=Encoding.UTF8};
     using(var tool=Process.Start(start)) {
      var bytes=Encoding.UTF8.GetBytes(value);tool.StandardInput.BaseStream.Write(bytes,0,bytes.Length);tool.StandardInput.Close();
      string answer=tool.StandardOutput.ReadToEnd();tool.WaitForExit();return answer;
     }
    });
    var reply=new JavaScriptSerializer().Deserialize<Reply>(text);
    if(reply==null||reply.error!=null)throw new ReviewException(reply==null?"没有完成，请重试。":reply.error);
    if(action=="--add") {
     Fill(reply.projects,reply.name);await Show(Pick(reply.name));
     Say("已把「"+reply.name+"」交给 Claude。在对话里直接说这个名字就行。",false);
    } else {
     Fill(reply.projects,null);var next=given.projects.FirstOrDefault();Leave();project=null;
     if(next==null)Welcome();else { Choose(next);await Show(next); }
     Say("Claude 不能再读写「"+value+"」。文件夹和里面的文件都没有动。",false);
    }
   });
  }
  public sealed class Reply { public string error {get;set;} public string name {get;set;} public Project[] projects {get;set;} }

  void More() {
   var menu=new ContextMenu{PlacementTarget=Get<Button>("More"),Placement=System.Windows.Controls.Primitives.PlacementMode.Bottom};
   Action<string,bool,Action> row=(text,enabled,action)=>{var item=new MenuItem{Header=text,IsEnabled=enabled,Padding=new Thickness(8,6,18,6)};item.Click+=delegate{action();};menu.Items.Add(item);};
   row("打开项目文件夹",true,()=>{if(Directory.Exists(project.folder))Process.Start(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),"explorer.exe"),"\""+project.folder+"\"");});
   row("操作记录",store!=null,ShowHistory);
   row("重新核对（F5）",store!=null,async ()=>await Reload(true));
   if(project.added)row("不再交给 Claude",true,async ()=>{
    if(MessageBox.Show(Win,"Claude 将不能再读写「"+project.name+"」。文件夹和里面的文件不会动。","不再交给 Claude",MessageBoxButton.OKCancel)==MessageBoxResult.OK)await Ask("--remove",project.name);});
   menu.IsOpen=true;
  }

  void Leave() {
   if(store!=null) { store.Dispose();store=null; }
   items=new List<Item>();last=null;shown="";
  }

  Task Use(Project item) { return Run(()=>Show(item)); }

  async Task Show(Project item) {
   Leave();project=item;looked[item.name]=DateTime.UtcNow.Ticks;Say("",false);filling=true;Get<ListBox>("Files").ItemsSource=null;filling=false;Panel("正在打开…","",false);
   try {
    var place=await Task.Run(()=>Find(item));
    if(place==null) { Panel("还没有改动","Claude 一改「"+item.name+"」里的文件，这里就会列出来。\n原来的版本会先保存好，随时可以退回。",false);return; }
    store=await Task.Run(()=>new Store(place,given.gates));
    string said=store.Recovered;await Fill(true);Badges();
    if(said!="")Say(said,true);
   } catch { if(store==null)Panel("暂时打不开","",false);throw; }
  }

  void Watch() {
   Directory.CreateDirectory(given.changes);
   watcher=new FileSystemWatcher(given.changes,"*.tsv"){IncludeSubdirectories=true,InternalBufferSize=65536,NotifyFilter=NotifyFilters.FileName};
   FileSystemEventHandler touched=(sender,args)=>{if(args.FullPath.IndexOf("\\inbox\\",StringComparison.OrdinalIgnoreCase)>0)Win.Dispatcher.BeginInvoke(new Action(()=>{settle.Stop();settle.Start();}));};
   watcher.Created+=touched;watcher.Renamed+=(sender,args)=>touched(sender,args);
   watcher.Error+=delegate{Win.Dispatcher.BeginInvoke(new Action(()=>{settle.Stop();settle.Start();}));};
   try { watcher.EnableRaisingEvents=true; } catch(IOException) { Say("不能自动发现新的改动，请按 F5 查看。",true); }
  }

  // ---------- changes ----------

  Task Reload(bool full) { return store==null?Done:Run(()=>Fill(full)); }

  async Task Fill(bool full) {
   var changes=await Task.Run(()=>store.Compare(full));
   var picked=new HashSet<string>(items.Where(item=>item.Picked).Select(item=>item.Change.Path));
   var box=Get<ListBox>("Files");var before=box.SelectedItem as Item;
   items=changes.Select(change=>new Item{Change=change,Picked=picked.Contains(change.Path)}).ToList();
   foreach(var item in items)item.PropertyChanged+=delegate{Toggle();};
   filling=true;box.ItemsSource=items;
   box.SelectedItem=(before==null?null:items.FirstOrDefault(item=>item.Change.Path==before.Change.Path))??items.FirstOrDefault();filling=false;
   Get<TextBlock>("Count").Text=items.Count+" 个文件有改动";
   List<string> warnings;lock(store.Warnings)warnings=store.Warnings.ToList();
   if(items.Count==0)Panel("都处理好了","Claude 再改「"+project.name+"」里的文件，会自动出现在这里。",false);
   else { Get<StackPanel>("Empty").Visibility=Visibility.Collapsed;Get<Grid>("Work").Visibility=Visibility.Visible;await ShowFile(); }
   if(warnings.Count>0)Say(String.Join("；",warnings)+"。",true);
  }

  async Task ShowFile() {
   Toggle();
   var item=Get<ListBox>("Files").SelectedItem as Item;
   if(item==null) { shown="";return; }
   var change=item.Change;string key=change.Path+"|"+(change.Before==null?"":change.Before.Hash)+"|"+(change.After==null?"":change.After.Hash);
   if(key==shown)return;
   shown=key;var current=store;
   Get<TextBlock>("FileName").Text=item.Name;Get<TextBlock>("FileInfo").Text="正在对比…";
   Get<Button>("OpenBefore").IsEnabled=change.Before!=null&&change.Before.Stored;Get<Button>("OpenAfter").IsEnabled=change.After!=null;
   string before=null,after=null;
   var report=await Task.Run(()=>{
    try {
     before=current.PathOf(change.Before,false);after=current.PathOf(change.After,true);
     if(change.Before!=null&&before==null) { var large=new Report{Summary="没有保存原始版本"};large.Rows.Add(Row.Of(Mark.Alert,"","没有找到这个文件原来的版本，不能对比或撤销。"));return large; }
     return Differ.Build(change.Path,before,after);
    } catch(ReviewException error) { var failed=new Report{Summary="不能对比"};failed.Rows.Add(Row.Of(Mark.Alert,"",error.Message));return failed; }
   });
   if(shown!=key)return; // another file was chosen meanwhile
   if(change.Mixed)report.Rows.Insert(0,Row.Of(Mark.Alert,"","Claude 改完之后，这个文件又被改过。撤销会把那些改动一起退回。"));
   Get<TextBlock>("FileInfo").Text=report.Type+" · "+report.Summary;
   var rows=Get<ListBox>("Rows");rows.FontFamily=new FontFamily(report.Type=="文本"?"Consolas, Microsoft YaHei UI":"Microsoft YaHei UI");rows.FontSize=report.Type=="文本"?13:14;
   rows.ItemsSource=report.Rows;if(report.Rows.Count>0)rows.ScrollIntoView(report.Rows[0]);
   rows.Visibility=report.Image?Visibility.Collapsed:Visibility.Visible;Get<Grid>("Pictures").Visibility=report.Image?Visibility.Visible:Visibility.Collapsed;
   Get<Image>("PictureBefore").Source=report.Image?Picture(before):null;Get<Image>("PictureAfter").Source=report.Image?Picture(after):null;
  }

  static BitmapSource Picture(string file) {
   if(file==null)return null;
   try {
    using(var stream=new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete)) {
     var image=new BitmapImage();image.BeginInit();image.CacheOption=BitmapCacheOption.OnLoad;image.DecodePixelWidth=1400;image.StreamSource=stream;image.EndInit();image.Freeze();return image;
    }
   } catch(NotSupportedException) { return null; } catch(IOException) { return null; } catch(ArgumentException) { return null; } catch(FileFormatException) { return null; }
  }

  // ---------- decisions ----------

  Task Apply(bool keep) {
   var target=Target();var mixed=target.Where(change=>change.Mixed).ToList();
   if(!keep&&mixed.Count>0&&Win.IsVisible&&MessageBox.Show(Win,"「"+Path.GetFileName(mixed[0].Path)+"」"+(mixed.Count>1?"等 "+mixed.Count+" 个文件":"")+"在 Claude 改完之后又被改过，撤销会把那些改动一起退回。\n\n撤销后还可以点「反悔」。","一起撤销吗",MessageBoxButton.OKCancel)!=MessageBoxResult.OK)return Done;
   return Run(async ()=>{
    writing=true;var op=await Task.Run(()=>keep?store.Accept(target):store.Undo(target));writing=false;
    foreach(var item in items)item.Picked=false;
    await Fill(false);last=op;Say(op.Title+"。",false);Get<Button>("Regret").Visibility=Visibility.Visible;
   });
  }

  Task Toggle(Operation op) {
   return op==null?Done:Run(async ()=>{
    writing=true;await Task.Run(()=>store.Toggle(op));writing=false;
    await Fill(false);Say((op.Undone?"已退回：":"已重新执行：")+op.Title+"。",false);
   });
  }

  void ShowHistory() {
   var list=new StackPanel{Margin=new Thickness(22,16,22,18)};
   var window=new Window{Title="操作记录",Owner=Win.IsVisible?Win:null,Width=560,Height=460,WindowStartupLocation=WindowStartupLocation.CenterOwner,ShowInTaskbar=false,Background=Win.Background,FontFamily=Win.FontFamily,FontSize=14,Resources=Win.Resources,
    Content=new ScrollViewer{Content=list,VerticalScrollBarVisibility=ScrollBarVisibility.Auto}};
   if(store.History.Count==0)list.Children.Add(new TextBlock{Text="还没有撤销或保留过改动。",Foreground=Ink.Soft});
   foreach(var item in store.History) {
    var op=item;var line=new DockPanel{Margin=new Thickness(0,0,0,12)};
    var button=new Button{Content=op.Undone?"重新执行":"退回这一步",VerticalAlignment=VerticalAlignment.Center};DockPanel.SetDock(button,Dock.Right);
    button.Click+=async delegate{window.Close();await Toggle(op);};line.Children.Add(button);
    var text=new StackPanel{Margin=new Thickness(0,0,12,0)};text.Children.Add(new TextBlock{Text=op.Title+(op.Undone?"（已退回）":""),TextWrapping=TextWrapping.Wrap});
    text.Children.Add(new TextBlock{Text=new DateTime(op.Time,DateTimeKind.Utc).ToLocalTime().ToString("M 月 d 日 HH:mm"),Foreground=Ink.Soft,FontSize=12.5});line.Children.Add(text);list.Children.Add(line);
   }
   window.ShowDialog();
  }

  // Only plain documents are opened. Scripts, programs and macro files are shown in their folder instead.
  void Open(bool now) {
   var item=Get<ListBox>("Files").SelectedItem as Item;
   if(item==null||store==null)return;
   try {
    string source=store.PathOf(now?item.Change.After:item.Change.Before,now),ext=Path.GetExtension(item.Name);
    if(source==null)return;
    if(!now) {
     string folder=Path.Combine(Path.GetTempPath(),"ClaudeVM-Review",Guid.NewGuid().ToString("N").Substring(0,8));Directory.CreateDirectory(folder);
     string copy=Path.Combine(folder,Path.GetFileNameWithoutExtension(item.Name)+"（原来的版本）"+ext);File.Copy(source,copy);File.SetAttributes(copy,FileAttributes.ReadOnly);source=copy;
    }
    if(Viewable.Contains(ext))Process.Start(new ProcessStartInfo(source){UseShellExecute=true});
    else Process.Start(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),"explorer.exe"),"/select,\""+source+"\"");
   } catch(Exception error) { if(!(error is IOException||error is Win32Exception||error is ReviewException||error is UnauthorizedAccessException))throw;Say("打不开这个文件："+error.Message,true); }
  }

  // Draws the window to a picture without showing it. Used by the tests.
  public void Render(string file,int width,int height) { Draw(Win,file,width,height); }
  public static void Draw(Window Win,string file,int width,int height) {
   var view=(FrameworkElement)Win.Content;Win.Content=null;
   var frame=new Border{Child=view,Background=Win.Background,Width=width,Height=height,Resources=Win.Resources};
   TextElement.SetFontFamily(frame,Win.FontFamily);TextElement.SetFontSize(frame,14);TextElement.SetForeground(frame,Ink.Text);
   frame.Measure(new Size(width,height));frame.Arrange(new Rect(0,0,width,height));frame.UpdateLayout();
   Win.Dispatcher.Invoke(new Action(()=>{}),DispatcherPriority.ApplicationIdle);frame.UpdateLayout();
   var bitmap=new RenderTargetBitmap(width,height,96,96,PixelFormats.Pbgra32);bitmap.Render(frame);
   var encoder=new PngBitmapEncoder();encoder.Frames.Add(BitmapFrame.Create(bitmap));using(var output=File.Create(file))encoder.Save(output);
  }
  public void Look(string name) { var box=Get<ListBox>("Files");box.SelectedItem=items.FirstOrDefault(item=>item.Name==name); }
 }

 static class Program {
  static readonly JavaScriptSerializer Json=new JavaScriptSerializer{MaxJsonLength=4194304};
  [STAThread]static int Main(string[] args) {
   ReviewWindow.Given given;
   using(var input=new StreamReader(Console.OpenStandardInput(),new UTF8Encoding(false)))given=Json.Deserialize<ReviewWindow.Given>(input.ReadToEnd());
   if(given==null)return 2;
   var app=new Application();
   app.DispatcherUnhandledException+=(sender,problem)=>{problem.Handled=true;MessageBox.Show("出现意外问题，没有继续处理文件。\n\n"+problem.Exception.Message,"ClaudeVM · 项目与改动");};
   if(args.Length>=2&&args[0]=="--render") { // --render <png> [file name]
    app.ShutdownMode=ShutdownMode.OnExplicitShutdown;int code=1;
    app.Startup+=async delegate{
     try { var view=new ReviewWindow(given);await view.Start();if(args.Length>2) { view.Look(args[2]);await Task.Delay(1200); } view.Render(args[1],1180,760);code=0; }
     finally { app.Shutdown(); }
    };
    app.Run();return code;
   }
   var window=new ReviewWindow(given);
   window.Win.ContentRendered+=async delegate{await window.Start();};
   app.Run(window.Win);
   if(window.Answer!=null)using(var output=Console.OpenStandardOutput()) { var bytes=Encoding.UTF8.GetBytes(window.Answer);output.Write(bytes,0,bytes.Length); }
   return 0;
  }
 }
}
