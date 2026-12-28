using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace ClaudeVM.Review {
 public enum Kind { Modified, Added, Deleted }

 // What a file looked like before Claude first changed it, until the owner keeps or undoes the change.
 public sealed class Entry {
  public const string None="-"; // there was no such file
  public string Path, Hash, Last; // Last: the content Claude left behind. The same as Hash when nothing is open
  public long Size, Time, Touched;
  public bool Stored, Mixed; // Mixed: somebody else edited the file between two of Claude's changes
  public bool Open { get { return Last!=Hash; } }
 }

 public sealed class Change {
  public Kind Kind;
  public string Path;
  public bool Mixed; // the current content is not only Claude's work
  public long Touched;
  public Entry Before, After;
  public bool CanUndo { get { return (Before==null||Before.Stored)&&(After==null||After.Size<=Store.MaxKeep); } }
 }

 // One file going from one content to another. An empty hash means "no file".
 public sealed class Step {
  public string Path, From="", To="";
  public long FromTime, ToTime;
  public Step Reverse() { return new Step{Path=Path,From=To,To=From,FromTime=ToTime,ToTime=FromTime}; }
 }

 public sealed class Operation {
  public string Id, Kind, Title;
  public long Time;
  public bool Undone;
  public List<Step> Steps=new List<Step>();
 }

 public class ReviewException : Exception {
  public ReviewException(string message) : base(message) {}
 }
 public sealed class BusyException : ReviewException {
  public BusyException(string message) : base(message) {}
 }

 // Reads the notes that changes.py leaves before every write, and keeps the version from before the first open change.
 // Nothing outside the files Claude touched is ever looked at, so there is no waiting and no false alarm.
 public sealed class Store : IDisposable {
  public const long MaxKeep=512L*1024*1024;
  const int MaxHistory=60;
  static readonly UTF8Encoding Utf=new UTF8Encoding(false,true);
  static readonly HashSet<string> Documents=new HashSet<string>(StringComparer.OrdinalIgnoreCase){
   ".doc",".docx",".docm",".xls",".xlsx",".xlsm",".ppt",".pptx",".pptm",".pdf",".png",".jpg",".jpeg",".gif",".webp",".wps",".et",".dps"};

  public readonly string Project, Home, Name;
  public readonly List<string> Warnings=new List<string>();
  public string Recovered="";
  // Test hook: called before each step is written.
  public static Action<int> BeforeStep;

  readonly string gates, objects, inbox, manifestFile, journalFile, historyFile;
  readonly FileStream guard;
  readonly ConcurrentDictionary<string,Entry> cache=new ConcurrentDictionary<string,Entry>(StringComparer.OrdinalIgnoreCase);
  Dictionary<string,Entry> baseline=new Dictionary<string,Entry>(StringComparer.OrdinalIgnoreCase);
  List<Operation> history=new List<Operation>();

  public IList<Operation> History { get { return history.AsReadOnly(); } }

  // ---------- opening ----------

  // Folders below <changes>: project.txt holds the name Claude uses and the real folder.
  public sealed class Place { public string Name, Folder, Home; public long Latest; }

  public static List<Place> Places(string changes) {
   var result=new List<Place>();
   if(!Directory.Exists(changes))return result;
   foreach(string home in Directory.GetDirectories(changes)) {
    string file=Path.Combine(home,"project.txt");
    if(!File.Exists(file))continue;
    try {
     var part=ReadLines(file).Single().Split('\t');
     if(!Directory.Exists(part[1]))continue; // moved, renamed or on a drive that is not connected
     string inbox=Path.Combine(home,"inbox"),known=Path.Combine(home,"baseline.tsv");
     long latest=Directory.Exists(inbox)?Directory.GetLastWriteTimeUtc(inbox).Ticks:0;
     if(File.Exists(known))latest=Math.Max(latest,File.GetLastWriteTimeUtc(known).Ticks);
     result.Add(new Place{Name=part[0],Folder=part[1],Home=home,Latest=latest});
    } catch(ReviewException) {} catch(InvalidOperationException) {} catch(IndexOutOfRangeException) {} catch(IOException) {} catch(UnauthorizedAccessException) {}
   }
   return result.OrderByDescending(place=>place.Latest).ToList();
  }

  // gates: the folder with the locks that the file service uses for the same purpose.
  public Store(Place place,string gates) {
   Project=Normal(place.Folder);Home=place.Home;Name=place.Name;this.gates=gates;
   if(!Directory.Exists(Project))throw new ReviewException("找不到这个文件夹，可能是移动硬盘没有接上："+Project);
   objects=Path.Combine(Home,"objects");inbox=Path.Combine(Home,"inbox");
   manifestFile=Path.Combine(Home,"baseline.tsv");
   journalFile=Path.Combine(Home,"journal.tsv");
   historyFile=Path.Combine(Home,"history.tsv");
   Directory.CreateDirectory(objects);Directory.CreateDirectory(inbox);
   try { guard=new FileStream(Path.Combine(Home,"lock"),FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None); }
   catch(IOException) { throw new BusyException("这个项目已经在另一个审阅窗口里打开了。"); }
   try {
    if(File.Exists(manifestFile)||File.Exists(manifestFile+".bak"))baseline=ReadManifest();
    if(File.Exists(historyFile)||File.Exists(historyFile+".bak"))history=ReadOperations(historyFile);
    if(File.Exists(journalFile))using(Turn(true))Recover();
   } catch { guard.Dispose(); throw; }
  }

  // The file service writes under the same lock, so Claude and this window never write at the same moment.
  // A command that runs in the project may touch any file, so undoing waits until it ends.
  IDisposable Turn(bool writes) {
   Directory.CreateDirectory(gates);
   var held=new Held();
   try {
    // Whoever holds owner.next is served before the next write of a session.
    const string busy="Claude 正在写文件。请过几秒再试，没有做任何改动。";
    using(var next=new Held()) {
     next.Take(Path.Combine(gates,"owner.next"),15000,busy);
     held.Take(Path.Combine(gates,"owner.lock"),15000,busy);
    }
    if(writes) {
     foreach(string run in Directory.GetFiles(gates,Path.GetFileName(Home)+"*.run"))held.Take(run,0,"这个项目正在运行命令。请等它结束后再撤销，没有做任何改动。");
    }
    return held;
   } catch { held.Dispose(); throw; }
  }

  sealed class Held : IDisposable {
   readonly List<FileStream> streams=new List<FileStream>();
   public void Take(string file,int wait,string busy) {
    var stream=new FileStream(file,FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.ReadWrite|FileShare.Delete);
    for(int spent=0;;spent+=15) {
     try { stream.Lock(0,1);streams.Add(stream);return; }
     catch(IOException) { if(spent>=wait) { stream.Dispose();throw new BusyException(busy); } }
     Thread.Sleep(15);
    }
   }
   public void Dispose() { foreach(var stream in streams) { try { stream.Unlock(0,1); } catch(IOException) {} stream.Dispose(); } streams.Clear(); }
  }

  public void Dispose() { guard.Dispose(); }

  static string Normal(string path) {
   string full=Path.GetFullPath(path);
   return full.Length>3?full.TrimEnd('\\'):full;
  }

  static long Free(string path) {
   try { return new DriveInfo(Path.GetPathRoot(path)).AvailableFreeSpace; }
   catch(ArgumentException) { return 0; }
   catch(IOException) { return 0; }
   catch(UnauthorizedAccessException) { return 0; }
  }

  // ---------- reading ----------

  static bool Expected(Exception error) { return error is IOException||error is UnauthorizedAccessException||error is System.Security.SecurityException; }
  // A project can be a whole disk. Its name already ends with the sign that others need in front of a file.
  string Inside { get { return Project.EndsWith("\\")?Project:Project+"\\"; } }
  string Relative(string full) { return full.Substring(Inside.Length); }

  Entry ReadEntry(string rel,string full,bool useCache) {
   for(int attempt=0;;attempt++) {
    var info=new FileInfo(full);long size=info.Length,time=info.LastWriteTimeUtc.Ticks;Entry known;
    if(useCache&&cache.TryGetValue(rel,out known)&&known.Size==size&&known.Time==time)return known;
    string hash=HashFile(full);
    info.Refresh();
    // A file still being written would give a hash that matches no real version.
    if(info.Exists&&info.Length==size&&info.LastWriteTimeUtc.Ticks==time) {
     var entry=new Entry{Path=rel,Hash=hash,Size=size,Time=time};
     cache[rel]=entry;return entry;
    }
    if(attempt>=2)throw new IOException("changing");
    Thread.Sleep(200);
   }
  }

  // ---------- what Claude changed ----------

  static string Mark(string hash) { return hash==""?Entry.None:hash; }

  // Takes in the notes of the file service. Safe to repeat when interrupted half way.
  void Ingest() {
   var notes=Directory.GetFiles(inbox,"*.tsv").OrderBy(file=>file,StringComparer.Ordinal).ToList();
   if(notes.Count==0)return;
   var next=new Dictionary<string,Entry>(baseline,StringComparer.OrdinalIgnoreCase);
   foreach(string note in notes) {
    string[] part;
    try { part=ReadLines(note).Single().Split('\t'); }
    catch(ReviewException) { damaged++;continue; }
    catch(InvalidOperationException) { damaged++;continue; }
    if(part.Length!=6) { damaged++;continue; }
    string path=part[5],from=Mark(part[0]),to=Mark(part[1]);Entry known;
    if(next.TryGetValue(path,out known)&&known.Open) {
     // Still the same open change. Keep the oldest version, and notice edits that were not Claude's.
     next[path]=new Entry{Path=known.Path,Hash=known.Hash,Size=known.Size,Time=known.Time,Stored=known.Stored,Last=to,Touched=Number(part[4]),Mixed=known.Mixed||(from!=known.Last&&to!=known.Last)};
    } else next[path]=new Entry{Path=path,Hash=from,Size=Number(part[2]),Time=Number(part[3]),Stored=from==Entry.None||File.Exists(Blob(from)),Last=to,Touched=Number(part[4])};
   }
   baseline=next;SaveManifest();
   foreach(string note in notes)File.Delete(note);
  }
  int damaged;

  public List<Change> Compare(bool full) {
   using(Turn(false)) { Ingest();Trim(); }
   var changes=new List<Change>();var unreadable=new List<string>();
   foreach(var entry in baseline.Values) {
    if(!entry.Open)continue;
    Entry now=null;
    try { string file=Full(entry.Path);if(File.Exists(file))now=ReadEntry(entry.Path,file,!full); }
    catch(FileNotFoundException) {}
    catch(DirectoryNotFoundException) {}
    catch(ReviewException) { unreadable.Add(entry.Path);continue; }
    catch(Exception error) { if(!Expected(error))throw;unreadable.Add(entry.Path);continue; }
    var before=entry.Hash==Entry.None?null:entry;
    if((before==null&&now==null)||(before!=null&&now!=null&&now.Hash==before.Hash))continue; // back to how it was
    changes.Add(new Change{Kind=before==null?Kind.Added:now==null?Kind.Deleted:Kind.Modified,Path=entry.Path,Before=before,After=now,
     Touched=entry.Touched,Mixed=entry.Mixed||(now==null?Entry.None:now.Hash)!=entry.Last});
   }
   lock(Warnings) {
    Warnings.Clear();
    if(unreadable.Count>0)Warnings.Add("有 "+unreadable.Count+" 个文件暂时读不到："+String.Join("、",unreadable.Take(3))+(unreadable.Count>3?" 等":""));
    if(damaged>0)Warnings.Add("有 "+damaged+" 条改动记录不完整，对应的文件可能没有列出");
   }
   return changes.OrderByDescending(c=>c.Touched).ThenBy(c=>c.Path,StringComparer.CurrentCultureIgnoreCase).ToList();
  }

  static List<Step> StepsBack(IEnumerable<Change> changes) {
   return changes.Select(change=>new Step{Path=change.Path,
    From=change.After==null?"":change.After.Hash,FromTime=change.After==null?0:change.After.Time,
    To=change.Before==null?"":change.Before.Hash,ToTime=change.Before==null?0:change.Before.Time}).ToList();
  }

  static string Title(string verb,IList<Change> changes) {
   string first=Path.GetFileName(changes[0].Path);
   return verb+(changes.Count==1?"「"+first+"」":"「"+first+"」等 "+changes.Count+" 个文件");
  }

  // Puts the selected files back. Either every file is restored or none is.
  public Operation Undo(IList<Change> changes) {
   if(changes.Count==0)throw new ReviewException("没有选择文件。");
   var stuck=changes.FirstOrDefault(change=>!change.CanUndo);
   if(stuck!=null)throw new ReviewException("「"+stuck.Path+"」没有保存下原来的版本，不能撤销。请取消勾选它后重试。");
   var op=new Operation{Id=Guid.NewGuid().ToString("N"),Kind="undo",Title=Title("撤销了",changes),Time=DateTime.UtcNow.Ticks,Steps=StepsBack(changes)};
   using(Turn(true)) { Execute(op);Settle(op.Steps);Remember(op); }
   return op;
  }

  // After files were written: which content now counts as the last known one.
  void Settle(IEnumerable<Step> steps) {
   var next=new Dictionary<string,Entry>(baseline,StringComparer.OrdinalIgnoreCase);
   foreach(var step in steps) {
    Entry known;string now=Mark(step.To);
    if(next.TryGetValue(step.Path,out known))
     next[step.Path]=new Entry{Path=known.Path,Hash=known.Hash,Size=known.Size,Time=known.Time,Stored=known.Stored,Last=now,Touched=known.Touched,Mixed=known.Mixed&&now!=known.Hash};
    else next[step.Path]=new Entry{Path=step.Path,Hash=Mark(step.From),Time=step.FromTime,Size=step.From==""?0:new FileInfo(Blob(step.From)).Length,Stored=true,Last=now,Touched=DateTime.UtcNow.Ticks};
   }
   baseline=next;SaveManifest();
  }

  // The owner is happy with these changes. The version from before stays available through the history.
  public Operation Accept(IList<Change> changes) {
   if(changes.Count==0)throw new ReviewException("没有选择文件。");
   var op=new Operation{Id=Guid.NewGuid().ToString("N"),Kind="accept",Title=Title("保留了",changes),Time=DateTime.UtcNow.Ticks,
    Steps=StepsBack(changes).Select(step=>step.Reverse()).ToList()};
   using(Turn(false)) {
    var next=new Dictionary<string,Entry>(baseline,StringComparer.OrdinalIgnoreCase);
    foreach(var step in op.Steps) {
     try { if(Current(Full(step.Path))!=step.To)throw Stale(step.Path); }
     catch(IOException) { throw new ReviewException("读不到「"+step.Path+"」，可能正在保存。请稍后重试。"); }
     next.Remove(step.Path);
    }
    baseline=next;SaveManifest();Remember(op);
   }
   return op;
  }

  static ReviewException Stale(string path) { return new ReviewException("「"+path+"」在你查看之后又变了。没有做任何改动，请看过最新内容再决定。"); }

  // Takes back an earlier undo or accept, or repeats it.
  public void Toggle(Operation op) {
   var steps=op.Undone?op.Steps:op.Steps.Select(step=>step.Reverse()).ToList();
   using(Turn(op.Kind=="undo")) {
    Ingest();
    if(op.Kind=="undo") { Execute(new Operation{Id=op.Id,Kind="undo",Title=op.Title,Time=op.Time,Steps=steps});Settle(steps); }
    else {
     var next=new Dictionary<string,Entry>(baseline,StringComparer.OrdinalIgnoreCase);
     foreach(var step in steps) {
      Entry known;bool open=next.TryGetValue(step.Path,out known)&&known.Open;
      if(open&&known.Hash!=Mark(step.From))throw new ReviewException("「"+step.Path+"」之后又有新的改动，不能再退回这一步。");
      if(op.Undone) {
       if(open&&known.Last!=Mark(step.To))throw new ReviewException("「"+step.Path+"」之后又有新的改动，请先看过再决定。");
       next.Remove(step.Path);continue; // kept again
      }
      if(step.To!=""&&!File.Exists(Blob(step.To)))throw new ReviewException("「"+step.Path+"」当时的版本没有保存，不能退回这一步。");
      next[step.Path]=new Entry{Path=step.Path,Hash=Mark(step.To),Time=step.ToTime,Size=step.To==""?0:new FileInfo(Blob(step.To)).Length,Stored=true,
       Last=open?known.Last:Mark(step.From),Touched=open?known.Touched:op.Time,Mixed=open&&known.Mixed};
     }
     baseline=next;SaveManifest();
    }
    op.Undone=!op.Undone;SaveHistory();
   }
  }

  // ---------- writing files ----------

  void Execute(Operation op) {
   if(File.Exists(journalFile))throw new ReviewException("上次中断的操作还没有恢复完。请关闭占用文件的程序，再重新打开审阅窗口。");
   var stamps=new Dictionary<string,long>(StringComparer.OrdinalIgnoreCase);
   // Check everything first. Nothing is written until every file is known to be safe to touch.
   foreach(var step in op.Steps) {
    string full=Full(step.Path);
    if(Directory.Exists(full))throw new ReviewException("「"+step.Path+"」现在是一个文件夹，不能写回文件。");
    if(File.Exists(full))CheckFree(full,step.Path);
    if(Current(full)!=step.From)throw Stale(step.Path);
    if(step.To!=""&&(!File.Exists(Blob(step.To))||HashFile(Blob(step.To))!=step.To))
     throw new ReviewException("「"+step.Path+"」保存的原始版本不完整。没有做任何改动。");
    if(step.From!=""&&Keep(full)!=step.From)throw Stale(step.Path);
    stamps[step.Path]=Stamp(full);
   }
   long need=op.Steps.Where(step=>step.To!="").Sum(step=>new FileInfo(Blob(step.To)).Length);
   if(Free(Project)<need+(64L<<20))throw new ReviewException("项目所在磁盘空间不够，没有做任何改动。");
   WriteOperations(journalFile,new[]{op});
   int done=0;
   try {
    foreach(var step in op.Steps) {
     if(BeforeStep!=null)BeforeStep(done);
     if(Stamp(Full(step.Path))!=stamps[step.Path])throw Stale(step.Path);
     Put(step);done++;
    }
   } catch(Exception error) {
    var failed=RollBack(op.Steps.Take(Math.Min(done+1,op.Steps.Count)).Reverse());
    if(failed.Count>0)throw new ReviewException("操作中断，这些文件没能自动恢复："+String.Join("、",failed)+"。关闭占用它们的程序后重新打开审阅窗口，会继续恢复。");
    File.Delete(journalFile);
    if(error is ReviewException||!Expected(error))throw;
    throw new ReviewException("操作没有完成，所有文件都已恢复到操作前的样子。原因："+error.Message);
   }
   File.Delete(journalFile);
  }

  static long Stamp(string full) { return File.Exists(full)?File.GetLastWriteTimeUtc(full).Ticks:0; }

  // Returns the paths that could not be brought back.
  List<string> RollBack(IEnumerable<Step> steps) {
   var failed=new List<string>();
   foreach(var step in steps) {
    try {
     string now=Current(Full(step.Path));
     if(now==step.From)continue;
     if(now==step.To)Put(step.Reverse());
     // Otherwise someone else wrote a newer version just now. Leave it alone.
    } catch(Exception error) {
     if(!Expected(error)&&!(error is ReviewException))throw;
     failed.Add(step.Path);
    }
   }
   return failed;
  }

  void Recover() {
   Operation op;
   try { op=ReadOperations(journalFile).FirstOrDefault(); }
   catch(ReviewException) {
    // The journal is complete before the first file is touched, so a damaged one is not trusted to change anything.
    File.Move(journalFile,journalFile+".bad-"+DateTime.UtcNow.Ticks);
    Recovered="上次操作的记录已损坏，没有自动改动任何文件。请核对下面的改动列表。";return;
   }
   var failed=new List<string>();var newer=new List<string>();
   if(op!=null)foreach(var step in Enumerable.Reverse(op.Steps)) {
    try {
     string full=Full(step.Path),now=Current(full);
     if(now==step.From)continue;
     if(now!=step.To) { newer.Add(step.Path);continue; } // edited since the interruption
     if(File.Exists(full))CheckFree(full,step.Path);
     Put(step.Reverse());
    } catch(Exception error) {
     if(!Expected(error)&&!(error is ReviewException))throw;
     failed.Add(step.Path);
    }
   }
   if(failed.Count>0) { Recovered="上次操作被中断，这些文件还没有恢复："+String.Join("、",failed)+"。请关闭占用它们的程序，再重新打开审阅窗口。";return; }
   Recovered="上次操作被意外中断，文件已恢复到操作前的样子。"+(newer.Count>0?"这些文件之后又有改动，保持原样："+String.Join("、",newer)+"。":"");
   File.Delete(journalFile);
  }

  void Put(Step step) {
   string full=Full(step.Path),folder=Path.GetDirectoryName(full);
   if(step.To=="") {
    if(File.Exists(full)) { Writable(full);Retry(()=>File.Delete(full)); }
    Prune(folder);return;
   }
   Directory.CreateDirectory(folder);
   string temp=Path.Combine(folder,".cvm-part-"+Guid.NewGuid().ToString("N"));
   try {
    using(var input=OpenRead(Blob(step.To)))using(var output=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None)) { input.CopyTo(output);output.Flush(true); }
    if(HashFile(temp)!=step.To)throw new IOException("写入后的校验没有通过");
    if(File.Exists(full)) {
     var attributes=File.GetAttributes(full);Writable(full);
     try { Retry(()=>File.Replace(temp,full,null,true)); }
     finally { if(File.Exists(full))File.SetAttributes(full,attributes); }
    } else Retry(()=>File.Move(temp,full));
    // Documents get their old date back. Code keeps a new one so build tools notice the change.
    if(step.ToTime>0&&Documents.Contains(Path.GetExtension(full)))SetTime(full,step.ToTime);
   } finally { if(File.Exists(temp))File.Delete(temp); }
   Entry ignored;cache.TryRemove(step.Path,out ignored);
  }

  static void SetTime(string full,long ticks) {
   var attributes=File.GetAttributes(full);Writable(full);
   try { File.SetLastWriteTimeUtc(full,new DateTime(ticks,DateTimeKind.Utc)); }
   finally { File.SetAttributes(full,attributes); }
  }

  // Removes folders left empty by taking back new files. Folders that held files before are kept.
  void Prune(string folder) {
   while(folder.Length>Project.Length&&Directory.Exists(folder)&&!Directory.EnumerateFileSystemEntries(folder).Any()) {
    string prefix=Relative(folder)+"\\";
    if(baseline.Values.Any(entry=>entry.Hash!=Entry.None&&entry.Path.StartsWith(prefix,StringComparison.OrdinalIgnoreCase)))return;
    try { Directory.Delete(folder,false); } catch(IOException) { return; }
    folder=Path.GetDirectoryName(folder);
   }
  }

  static void Writable(string full) {
   var attributes=File.GetAttributes(full);
   if((attributes&FileAttributes.ReadOnly)!=0)File.SetAttributes(full,attributes&~FileAttributes.ReadOnly);
  }

  // Virus scanners and the search indexer hold new files for a moment.
  static void Retry(Action action) {
   for(int attempt=0;;attempt++) {
    try { action();return; }
    catch(IOException) { if(attempt>=6)throw; }
    catch(UnauthorizedAccessException) { if(attempt>=6)throw; }
    Thread.Sleep(80*(attempt+1));
   }
  }

  static void CheckFree(string full,string shown) {
   for(int attempt=0;;attempt++) {
    try { using(new FileStream(full,FileMode.Open,FileAccess.Read,FileShare.None))return; }
    catch(IOException) {
     if(attempt>=4) {
      string folder=Path.GetDirectoryName(full),name=Path.GetFileName(full);
      bool office=File.Exists(Path.Combine(folder,"~$"+name))||(name.Length>2&&File.Exists(Path.Combine(folder,"~$"+name.Substring(2))));
      throw new ReviewException("「"+shown+"」正在"+(office?" Office ":"其他程序")+"里打开。请先关闭它再撤销，没有做任何改动。");
     }
    } catch(UnauthorizedAccessException) { throw new ReviewException("没有权限修改「"+shown+"」。没有做任何改动。"); }
    Thread.Sleep(120);
   }
  }

  // Resolves a stored relative path and refuses anything that would leave the project,
  // including through a link created inside it.
  string Full(string rel) {
   string full=Path.GetFullPath(Path.Combine(Project,rel));
   if(!full.StartsWith(Inside,StringComparison.OrdinalIgnoreCase))throw new ReviewException("路径超出了项目文件夹："+rel);
   for(string part=full;part.Length>Project.Length;part=Path.GetDirectoryName(part)) {
    try { if(Link(part))throw new ReviewException("「"+rel+"」经过了一个链接，不会写入。没有做任何改动。"); }
    catch(FileNotFoundException) {}
    catch(DirectoryNotFoundException) {}
   }
   return full;
  }

  [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]
  struct Found {
   public uint Attributes,A1,A2,B1,B2,C1,C2,High,Low,Tag,Other;
   [MarshalAs(UnmanagedType.ByValTStr,SizeConst=260)] public string Name;
   [MarshalAs(UnmanagedType.ByValTStr,SizeConst=14)] public string Short;
  }
  [DllImport("kernel32.dll",CharSet=CharSet.Unicode)] static extern IntPtr FindFirstFile(string path,out Found found);
  [DllImport("kernel32.dll")] static extern bool FindClose(IntPtr handle);

  // A link leads to another place. A file that OneDrive keeps in step, or that Windows stores in a packed form,
  // carries a mark of the same kind, but it is the file itself.
  static bool Link(string path) {
   if((File.GetAttributes(path)&FileAttributes.ReparsePoint)==0)return false;
   Found found;IntPtr handle=FindFirstFile(path,out found);
   if(handle==new IntPtr(-1))return true;
   FindClose(handle);
   return (found.Tag&0xFFFF0FFF)!=0x9000001A&&found.Tag!=0x80000013&&found.Tag!=0x80000017;
  }

  static string Current(string full) { return File.Exists(full)?HashFile(full):""; }

  // ---------- content store ----------

  public string Blob(string hash) { return Path.Combine(objects,hash.Substring(0,2),hash); }

  // Where to read a version from, or null when it was not kept.
  public string PathOf(Entry entry,bool current) {
   if(entry==null)return null;
   if(current)return Full(entry.Path);
   return entry.Stored&&File.Exists(Blob(entry.Hash))?Blob(entry.Hash):null;
  }

  static FileStream OpenRead(string file) { return new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete,1<<16,FileOptions.SequentialScan); }

  string Keep(string file) {
   string temp=Path.Combine(objects,"in-"+Guid.NewGuid().ToString("N"));
   try {
    string hash;
    using(var input=OpenRead(file))using(var output=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None,1<<16))using(var sha=SHA256.Create()) {
     var buffer=new byte[1<<16];int read;
     while((read=input.Read(buffer,0,buffer.Length))>0) { sha.TransformBlock(buffer,0,read,null,0);output.Write(buffer,0,read); }
     sha.TransformFinalBlock(buffer,0,0);hash=Hex(sha.Hash);output.Flush(true);
    }
    string blob=Blob(hash);
    if(File.Exists(blob)&&HashFile(blob)==hash)return hash;
    Directory.CreateDirectory(Path.GetDirectoryName(blob));
    if(File.Exists(blob))File.Delete(blob);
    try { File.Move(temp,blob); }
    catch(IOException) { if(!File.Exists(blob))throw; }
    return hash;
   } finally { if(File.Exists(temp))File.Delete(temp); }
  }

  static string Hex(byte[] data) { return BitConverter.ToString(data).Replace("-","").ToLowerInvariant(); }
  static string HashOf(byte[] data) { using(var sha=SHA256.Create())return Hex(sha.ComputeHash(data)); }
  public static string HashFile(string file) { using(var stream=OpenRead(file))using(var sha=SHA256.Create())return Hex(sha.ComputeHash(stream)); }

  // Drops kept versions that nothing refers to any more.
  bool trimmed;
  void Trim() {
   if(trimmed||Directory.GetFiles(inbox).Length>0)return; // notes may refer to anything
   trimmed=true;var limit=DateTime.UtcNow.AddHours(-12); // a running command may still need what it saved
   var used=new HashSet<string>(baseline.Values.Where(entry=>entry.Open).Select(entry=>entry.Hash));
   foreach(var step in history.SelectMany(op=>op.Steps)) { used.Add(step.From);used.Add(step.To); }
   foreach(string folder in Directory.GetDirectories(objects))foreach(string blob in Directory.GetFiles(folder)) {
    string name=Path.GetFileName(blob);
    if(!used.Contains(name)&&File.GetLastWriteTimeUtc(blob)<limit)try { File.Delete(blob); } catch(IOException) {} catch(UnauthorizedAccessException) {}
   }
  }

  public static string Readable(long bytes) {
   if(bytes<1024)return bytes+" 字节";
   if(bytes<1L<<20)return (bytes/1024.0).ToString("0.#")+" KB";
   if(bytes<1L<<30)return (bytes/1048576.0).ToString("0.#")+" MB";
   return (bytes/1073741824.0).ToString("0.##")+" GB";
  }

  // ---------- records ----------

  void Remember(Operation op) {
   history.Insert(0,op);
   if(history.Count>MaxHistory)history.RemoveRange(MaxHistory,history.Count-MaxHistory);
   SaveHistory();
  }
  void SaveHistory() { WriteOperations(historyFile,history); }

  static string Number(long value) { return value.ToString(CultureInfo.InvariantCulture); }
  static long Number(string value) { return Int64.Parse(value,CultureInfo.InvariantCulture); }

  void SaveManifest() {
   WriteLines(manifestFile,baseline.Values.Where(entry=>entry.Open).OrderBy(entry=>entry.Path,StringComparer.Ordinal).Select(entry=>
    String.Join("\t",entry.Hash,Number(entry.Size),Number(entry.Time),entry.Stored?"1":"0",entry.Last,Number(entry.Touched),entry.Mixed?"1":"0",entry.Path)));
  }

  Dictionary<string,Entry> ReadManifest() {
   var result=new Dictionary<string,Entry>(StringComparer.OrdinalIgnoreCase);
   foreach(string line in ReadLines(manifestFile)) {
    var part=line.Split('\t');
    result[part[7]]=new Entry{Hash=part[0],Size=Number(part[1]),Time=Number(part[2]),Stored=part[3]=="1",Last=part[4],Touched=Number(part[5]),Mixed=part[6]=="1",Path=part[7]};
   }
   return result;
  }

  static void WriteOperations(string file,IEnumerable<Operation> operations) {
   var lines=new List<string>();
   foreach(var op in operations) {
    lines.Add(String.Join("\t","O",op.Id,op.Kind,Number(op.Time),op.Undone?"1":"0",op.Title));
    foreach(var step in op.Steps)lines.Add(String.Join("\t","S",step.From,step.To,Number(step.FromTime),Number(step.ToTime),step.Path));
   }
   WriteLines(file,lines);
  }

  static List<Operation> ReadOperations(string file) {
   var result=new List<Operation>();
   foreach(string line in ReadLines(file)) {
    var part=line.Split('\t');
    if(part[0]=="O")result.Add(new Operation{Id=part[1],Kind=part[2],Time=Number(part[3]),Undone=part[4]=="1",Title=part[5]});
    else result[result.Count-1].Steps.Add(new Step{From=part[1],To=part[2],FromTime=Number(part[3]),ToTime=Number(part[4]),Path=part[5]});
   }
   return result;
  }

  // Every record file ends with its own checksum, so a half-written one is never trusted.
  static void WriteLines(string file,IEnumerable<string> lines) {
   var text=new StringBuilder();
   foreach(string line in lines)text.Append(line).Append('\n');
   string body=text.ToString();
   var bytes=Utf.GetBytes(body+"#"+HashOf(Utf.GetBytes(body))+"\n");
   string temp=file+".new";
   using(var output=new FileStream(temp,FileMode.Create,FileAccess.Write,FileShare.None)) { output.Write(bytes,0,bytes.Length);output.Flush(true); }
   if(File.Exists(file))Retry(()=>File.Replace(temp,file,file+".bak",true));else File.Move(temp,file);
  }

  static List<string> ReadLines(string file) {
   foreach(string candidate in new[]{file,file+".bak"}) {
    if(!File.Exists(candidate))continue;
    try {
     string text=Utf.GetString(File.ReadAllBytes(candidate));
     int mark=text.LastIndexOf('#');
     if(mark<0||(mark>0&&text[mark-1]!='\n'))continue;
     string body=text.Substring(0,mark);
     if(text.Substring(mark+1).Trim()!=HashOf(Utf.GetBytes(body)))continue;
     return body.Split(new[]{'\n'},StringSplitOptions.RemoveEmptyEntries).ToList();
    } catch(ArgumentException) {}
   }
   throw new ReviewException("审阅记录已损坏，无法确认原始版本。项目文件没有被改动。");
  }
 }
}
