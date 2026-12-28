using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;

namespace ClaudeVM {
 // Tells the owner, once things are quiet, that Claude changed files. It only reads the small notes changes.py
 // leaves for the review window, never a project file. Notes the review window has taken are old news.
 internal sealed class ChangeNews {
  internal const double Quiet=20,Longest=240,Pause=120;
  sealed class Row {
   internal readonly HashSet<string> Files=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
   internal string Last="";internal double First,Latest,Told=-Pause;
  }
  internal sealed class News {
   internal string Project,Title;
  }
  readonly string home;
  readonly Dictionary<string,Row> rows=new Dictionary<string,Row>();
  internal ChangeNews(string home){
   this.home=home;
   // What happened before this start waits in the window. It is not announced again.
   foreach(string folder in Folders()){var notes=Notes(folder);if(notes.Length>0)rows[folder]=new Row{Last=notes[notes.Length-1]};}
  }
  string[] Folders(){
   try{return Directory.Exists(home)?Directory.GetDirectories(home):new string[0];}
   catch(IOException){}catch(UnauthorizedAccessException){}
   return new string[0];
  }
  static string[] Notes(string folder){
   try{
    string inbox=Path.Combine(folder,"inbox");
    if(!Directory.Exists(inbox))return new string[0];
    var names=Directory.GetFiles(inbox,"*.tsv").Select(Path.GetFileName).ToArray();
    Array.Sort(names,StringComparer.Ordinal);return names;
   }catch(IOException){}catch(UnauthorizedAccessException){}
   return new string[0];
  }
  static string[] Fields(string file){
   try{
    var info=new FileInfo(file);
    if(!info.Exists||info.Length>8192)return new string[0];
    return File.ReadAllText(file,new UTF8Encoding(false)).Split('\n')[0].Split('\t');
   }catch(IOException){}catch(UnauthorizedAccessException){}
   return new string[0];
  }
  internal bool Waiting(){return Folders().Any(f=>Notes(f).Length>0);}
  // At most one message for each call. Time is in seconds and only moves forward.
  internal News Next(double now){
   News news=null;
   foreach(string folder in Folders()){
    Row row;if(!rows.TryGetValue(folder,out row))rows[folder]=row=new Row();
    var notes=Notes(folder);
    if(notes.Length==0){row.Files.Clear();continue;}
    foreach(string name in notes.Where(n=>String.CompareOrdinal(n,row.Last)>0).Take(500).ToArray()){
     var fields=Fields(Path.Combine(folder,"inbox",name));
     row.Last=name;
     if(fields.Length!=6)continue;
     if(row.Files.Count==0)row.First=now;
     row.Files.Add(fields[5]);row.Latest=now;
    }
    if(news!=null||row.Files.Count==0||now-row.Told<Pause||(now-row.Latest<Quiet&&now-row.First<Longest))continue;
    string project=Fields(Path.Combine(folder,"project.txt")).FirstOrDefault();
    int count=row.Files.Count;string file=row.Files.First();
    row.Files.Clear();row.Told=now;
    if(String.IsNullOrEmpty(project))continue;
    news=new News{Project=project,Title=count==1?"Claude 改了「"+project+"」里的 "+Short(file.Substring(file.LastIndexOf('\\')+1)):"Claude 改了「"+project+"」里的 "+count+" 个文件"};
   }
   return news;
  }
  static string Short(string name){return name.Length>28?name.Substring(0,18)+"…"+name.Substring(name.Length-8):name;}
 }
}
