using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml;

namespace ClaudeVM.Review {
 public enum Mark { Same, Add, Del, Edit, Note, Alert, Gap }

 public sealed class Part { public Mark Mark; public string Text; }

 public sealed class Row {
  public Mark Mark;
  public string Where="";
  public List<Part> Parts=new List<Part>();
  public string Plain { get { return String.Concat(Parts.Select(part=>part.Text)); } }
  public static Row Of(Mark mark,string where,string text) {
   var row=new Row{Mark=mark,Where=where};row.Parts.Add(new Part{Mark=mark,Text=text});return row;
  }
 }

 public sealed class Report {
  public string Type="文件", Summary="";
  public bool Image;
  public List<Row> Rows=new List<Row>();
  public int Count { get { return Rows.Count(row=>row.Mark==Mark.Add||row.Mark==Mark.Del||row.Mark==Mark.Edit); } }
 }

 public static class Differ {
  const long TextLimit=8L<<20;

  // Either path may be null: the file did not exist, or its content was not kept.
  public static Report Build(string name,string before,string after) {
   Report report;
   try {
    switch(Path.GetExtension(name).ToLowerInvariant()) {
     case ".docx":case ".docm":report=Office(Word.Read,"Word",before,after);break;
     case ".xlsx":case ".xlsm":report=Sheets(before,after);break;
     case ".pptx":case ".pptm":report=Office(Slides.Read,"PowerPoint",before,after);break;
     case ".png":case ".jpg":case ".jpeg":case ".gif":case ".bmp":report=new Report{Type="图片",Image=true,Summary="对比前后两张图"};break;
     default:report=Plain(before,after);break;
    }
   } catch(Exception error) {
    if(!(error is IOException||error is InvalidDataException||error is XmlException||error is FormatException||error is UnauthorizedAccessException))throw;
    report=new Report{Summary="读不出内容"};
    report.Rows.Add(Row.Of(Mark.Alert,"","这个文件的内容读不出来，可能已损坏或有密码。可以分别打开前后两个版本查看，也可以直接撤销。"));
   }
   if(report.Summary=="")report.Summary=report.Count==0?"内容没有变化":report.Count+" 处改动";
   return report;
  }

  // ---------- sequence comparison ----------

  public struct Pair { public int A,B; }

  // Myers comparison. A=-1 means only in b, B=-1 means only in a.
  public static List<Pair> Align(IList<string> a,IList<string> b,int limit) {
   int head=0,tailA=a.Count,tailB=b.Count;
   while(head<tailA&&head<tailB&&a[head]==b[head])head++;
   while(tailA>head&&tailB>head&&a[tailA-1]==b[tailB-1]) { tailA--;tailB--; }
   var result=new List<Pair>();
   for(int i=0;i<head;i++)result.Add(new Pair{A=i,B=i});
   int n=tailA-head,m=tailB-head;
   var middle=n==0||m==0?null:Middle(a,b,head,n,m,Math.Min(limit,n+m));
   if(middle!=null)result.AddRange(middle);
   else {
    for(int i=0;i<n;i++)result.Add(new Pair{A=head+i,B=-1});
    for(int j=0;j<m;j++)result.Add(new Pair{A=-1,B=head+j});
   }
   for(int i=0;i<a.Count-tailA;i++)result.Add(new Pair{A=tailA+i,B=tailB+i});
   return result;
  }

  static List<Pair> Middle(IList<string> a,IList<string> b,int head,int n,int m,int limit) {
   var trace=new List<int[]>();var v=new int[2*limit+3];int zero=limit+1;
   for(int d=0;d<=limit;d++) {
    bool found=false;
    for(int k=-d;k<=d&&!found;k+=2) {
     int x=k==-d||(k!=d&&v[zero+k-1]<v[zero+k+1])?v[zero+k+1]:v[zero+k-1]+1,y=x-k;
     while(x<n&&y<m&&x>=0&&y>=0&&a[head+x]==b[head+y]) { x++;y++; }
     v[zero+k]=x;found=x>=n&&y>=m;
    }
    var copy=new int[2*d+3];Array.Copy(v,zero-d-1,copy,0,copy.Length);trace.Add(copy);
    if(found)return Walk(trace,head,n,m);
   }
   return null; // too different to be worth aligning
  }

  static List<Pair> Walk(List<int[]> trace,int head,int n,int m) {
   var back=new List<Pair>();int x=n,y=m;
   for(int d=trace.Count-1;d>0;d--) {
    var v=trace[d-1];int zero=d,k=x-y; // trace[d-1] holds diagonals -d .. d
    bool down=k==-d||(k!=d&&v[zero+k-1]<v[zero+k+1]);
    int startK=down?k+1:k-1,startX=v[zero+startK],startY=startX-startK,midX=down?startX:startX+1;
    while(x>midX) { x--;y--;back.Add(new Pair{A=head+x,B=head+y}); }
    back.Add(down?new Pair{A=-1,B=head+startY}:new Pair{A=head+startX,B=-1});
    x=startX;y=startY;
   }
   while(x>0) { x--;y--;back.Add(new Pair{A=head+x,B=head+y}); }
   back.Reverse();return back;
  }

  // English words and numbers stay whole. Chinese is compared character by character.
  static readonly Regex Words=new Regex(@"[A-Za-z0-9_.,%]+|\s+|.",RegexOptions.Singleline|RegexOptions.Compiled);
  static List<string> Split(string text) { return Words.Matches(text).Cast<Match>().Select(match=>match.Value).ToList(); }

  public static double Alike(string a,string b) {
   if(a==b)return 1;
   var left=Split(a);var right=Split(b);
   if(left.Count==0||right.Count==0)return 0;
   var bag=new Dictionary<string,int>();int common=0,count;
   foreach(string word in left)bag[word]=(bag.TryGetValue(word,out count)?count:0)+1;
   foreach(string word in right)if(bag.TryGetValue(word,out count)&&count>0) { bag[word]=count-1;common++; }
   return 2.0*common/(left.Count+right.Count);
  }

  // A single line that shows what was taken out and what was put in.
  public static Row Inline(string where,string before,string after) {
   var a=Split(before);var b=Split(after);var row=new Row{Mark=Mark.Edit,Where=where};
   var gone=new StringBuilder();var come=new StringBuilder();
   Action flush=()=>{
    if(gone.Length>0)row.Parts.Add(new Part{Mark=Mark.Del,Text=gone.ToString()});
    if(come.Length>0)row.Parts.Add(new Part{Mark=Mark.Add,Text=come.ToString()});
    gone.Clear();come.Clear();};
   foreach(var pair in Align(a,b,600)) {
    if(pair.B<0)gone.Append(a[pair.A]);
    else if(pair.A<0)come.Append(b[pair.B]);
    else {
     flush();
     var last=row.Parts.LastOrDefault();
     if(last!=null&&last.Mark==Mark.Same)last.Text+=a[pair.A];else row.Parts.Add(new Part{Mark=Mark.Same,Text=a[pair.A]});
    }
   }
   flush();return row;
  }

  // Splits a comparison into unchanged items and blocks of removed and added items.
  static void Blocks(List<Pair> pairs,Action<Pair> same,Action<List<int>,List<int>> changed) {
   var gone=new List<int>();var come=new List<int>();
   foreach(var pair in pairs) {
    if(pair.A>=0&&pair.B>=0) {
     if(gone.Count+come.Count>0) { changed(gone,come);gone=new List<int>();come=new List<int>(); }
     same(pair);
    } else if(pair.B<0)gone.Add(pair.A);else come.Add(pair.B);
   }
   if(gone.Count+come.Count>0)changed(gone,come);
  }

  // Matches edited items inside a block in order, so an insertion does not shift everything after it.
  static List<Pair> Match(List<int> gone,List<int> come,Func<int,int,double> alike) {
   var result=new List<Pair>();int next=0;
   foreach(int a in gone) {
    int best=-1;double score=0.35;
    for(int j=next;j<come.Count&&j<next+40;j++) { double value=alike(a,come[j]);if(value>score) { score=value;best=j; } }
    if(best<0) { result.Add(new Pair{A=a,B=-1});continue; }
    for(;next<best;next++)result.Add(new Pair{A=-1,B=come[next]});
    result.Add(new Pair{A=a,B=come[next++]});
   }
   for(;next<come.Count;next++)result.Add(new Pair{A=-1,B=come[next]});
   return result;
  }

  // ---------- plain text ----------

  public static string ReadText(string file) {
   if(new FileInfo(file).Length>TextLimit)return null;
   byte[] data;
   using(var stream=new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete))using(var copy=new MemoryStream()) { stream.CopyTo(copy);data=copy.ToArray(); }
   if(data.Length>=3&&data[0]==0xEF&&data[1]==0xBB&&data[2]==0xBF)return Encoding.UTF8.GetString(data,3,data.Length-3);
   if(data.Length>=2&&data[0]==0xFF&&data[1]==0xFE)return Encoding.Unicode.GetString(data,2,data.Length-2);
   if(data.Length>=2&&data[0]==0xFE&&data[1]==0xFF)return Encoding.BigEndianUnicode.GetString(data,2,data.Length-2);
   if(data.Take(8192).Contains((byte)0))return null;
   try { return new UTF8Encoding(false,true).GetString(data); }
   catch(DecoderFallbackException) {}
   try { return Encoding.GetEncoding(54936,EncoderFallback.ExceptionFallback,DecoderFallback.ExceptionFallback).GetString(data); }
   catch(DecoderFallbackException) { return null; }
  }

  static Report Plain(string before,string after) {
   string left=before==null?"":ReadText(before),right=after==null?"":ReadText(after);
   if(left==null||right==null) {
    var binary=new Report{Summary="内容已改变"};
    binary.Rows.Add(Row.Of(Mark.Note,"","这种格式不能逐行对比。大小："+Size(before)+" → "+Size(after)+"。可以分别打开前后两个版本查看。"));
    return binary;
   }
   var report=new Report{Type="文本"};
   var a=Lines(left);var b=Lines(right);var all=new List<Row>();
   Blocks(Align(a,b,3000),
    pair=>all.Add(Row.Of(Mark.Same,(pair.B+1).ToString(),b[pair.B])),
    (gone,come)=>{
     foreach(int i in gone)all.Add(Row.Of(Mark.Del,(i+1).ToString(),a[i]));
     foreach(int j in come)all.Add(Row.Of(Mark.Add,(j+1).ToString(),b[j]));
    });
   Fold(all,report.Rows,3);
   int added=report.Rows.Count(row=>row.Mark==Mark.Add),removed=report.Rows.Count(row=>row.Mark==Mark.Del);
   if(added+removed>0)report.Summary="增加 "+added+" 行，删除 "+removed+" 行";
   else report.Rows.Add(Row.Of(Mark.Note,"",left==right?"文字没有变化，只是文件编码不同。":"只有换行方式不同，文字没有变化。"));
   return report;
  }

  static string Size(string file) { return file==null?"无":Store.Readable(new FileInfo(file).Length); }
  static List<string> Lines(string text) {
   if(text.Length==0)return new List<string>();
   var lines=text.Replace("\r\n","\n").Replace('\r','\n').Split('\n').ToList();
   if(lines[lines.Count-1]=="")lines.RemoveAt(lines.Count-1);
   return lines;
  }

  // Hides long unchanged stretches.
  static void Fold(List<Row> all,List<Row> output,int around) {
   var near=new bool[all.Count];
   for(int i=0;i<all.Count;i++)if(all[i].Mark!=Mark.Same)for(int j=Math.Max(0,i-around);j<=Math.Min(all.Count-1,i+around);j++)near[j]=true;
   int hidden=0;
   for(int i=0;i<all.Count;i++) {
    if(!near[i]) { hidden++;continue; }
    if(hidden>0)output.Add(Row.Of(Mark.Gap,"","⋯ "+hidden+" 段没有变化"));
    hidden=0;output.Add(all[i]);
   }
   if(hidden>0&&output.Count>0)output.Add(Row.Of(Mark.Gap,"","⋯ "+hidden+" 段没有变化"));
  }

  // ---------- Office ----------

  static Report Office(Func<Package,List<Block>> read,string type,string before,string after) {
   var report=new Report{Type=type};
   using(var left=Package.Open(before))using(var right=Package.Open(after)) {
    var a=left==null?new List<Block>():read(left);var b=right==null?new List<Block>():read(right);var all=new List<Row>();int styled=0;
    Blocks(Align(a.Select(item=>item.Key).ToList(),b.Select(item=>item.Key).ToList(),3000),
     pair=>{
      if(a[pair.A].Style!=b[pair.B].Style&&b[pair.B].Text.Trim().Length>0) { styled++;all.Add(Row.Of(Mark.Note,b[pair.B].Where,"格式有变化："+Short(b[pair.B].Text))); }
      else all.Add(Row.Of(Mark.Same,b[pair.B].Where,b[pair.B].Text));
     },
     (gone,come)=>{
      // A table cell that kept its place is the same cell, even when its whole text was replaced.
      foreach(var pair in Match(gone,come,(i,j)=>a[i].Area!=b[j].Area?0:Math.Max(Alike(a[i].Text,b[j].Text),a[i].Where==b[j].Where&&a[i].Where.StartsWith("表")?0.5:0))) {
       if(pair.B<0)all.Add(Row.Of(Mark.Del,a[pair.A].Where,a[pair.A].Text));
       else if(pair.A<0)all.Add(Row.Of(Mark.Add,b[pair.B].Where,b[pair.B].Text));
       else all.Add(Inline(b[pair.B].Where,a[pair.A].Text,b[pair.B].Text));
      }
     });
    Fold(all.Where(row=>row.Plain.Trim().Length>0).ToList(),report.Rows,1);
    Extras(left,right,report);
    if(styled>0)report.Summary=(report.Count>0?report.Count+" 处文字改动，":"")+styled+" 处格式变化";
   }
   return report;
  }

  static string Short(string text) { return text.Length<=40?text:text.Substring(0,40)+"…"; }

  // Things a text comparison cannot show, reported so nothing changes silently.
  static void Extras(Package left,Package right,Report report) {
   const string macro="vbaProject.bin";
   bool had=left!=null&&left.Has(macro),has=right!=null&&right.Has(macro);
   if(has&&!had)report.Rows.Insert(0,Row.Of(Mark.Alert,"","新增了宏代码。确认来源后再启用。"));
   else if(has&&left.Digest(macro)!=right.Digest(macro))report.Rows.Insert(0,Row.Of(Mark.Alert,"","宏代码有改动。确认来源后再启用。"));
   if(left==null||right==null)return;
   var notes=new List<string>();
   foreach(var pair in new[]{new[]{"/media/","图片"},new[]{"/charts/","图表"},new[]{"/embeddings/","嵌入的文件"},new[]{"/styles.xml","样式"},new[]{"/theme/","主题"},new[]{"/slideMasters/","母版"},new[]{"/drawings/","图形位置"}})
    if(left.Digest(pair[0])!=right.Digest(pair[0]))notes.Add(pair[1]);
   if(notes.Count>0)report.Rows.Add(Row.Of(Mark.Note,"","这些内容也变了："+String.Join("、",notes)+"。需要细看时，请打开前后两个版本。"));
   else if(report.Rows.All(row=>row.Mark==Mark.Same||row.Mark==Mark.Gap))
    report.Rows.Add(Row.Of(Mark.Note,"","文字没有变化，只是重新保存过，或改了页面设置等细节。"));
  }

  static Report Sheets(string before,string after) {
   var report=new Report{Type="Excel"};int cached=0;
   using(var left=Package.Open(before))using(var right=Package.Open(after)) {
    var a=left==null?new List<Sheet>():Workbook.Read(left);var b=right==null?new List<Sheet>():Workbook.Read(right);
    foreach(var gone in a.Where(sheet=>b.All(other=>other.Name!=sheet.Name)))report.Rows.Add(Row.Of(Mark.Del,gone.Name,"删除了整张工作表，共 "+gone.Rows.Count+" 行"));
    foreach(var sheet in b) {
     var old=a.FirstOrDefault(other=>other.Name==sheet.Name);
     if(old==null&&left!=null)report.Rows.Add(Row.Of(Mark.Add,sheet.Name,"新增了工作表，共 "+sheet.Rows.Count+" 行"));
     cached+=Compare(old??new Sheet{Name=sheet.Name},sheet,report.Rows);
    }
    if(cached>0)report.Rows.Add(Row.Of(Mark.Note,"","另有 "+cached+" 个公式没有改动，但计算结果随之变化。"));
    Extras(left,right,report);
   }
   return report;
  }

  // Aligns whole rows first, so inserting one row is shown as one insertion.
  static int Compare(Sheet a,Sheet b,List<Row> output) {
   int cached=0;
   Action<SheetRow,SheetRow> cells=(x,y)=>{
    foreach(int column in x.Cells.Keys.Union(y.Cells.Keys).OrderBy(value=>value)) {
     Cell p,q;x.Cells.TryGetValue(column,out p);y.Cells.TryGetValue(column,out q);
     string left=p==null?"":p.Shown,right=q==null?"":q.Shown;
     if(p!=null&&q!=null&&p.Formula.Length>0&&q.Formula.Length>0) {
      // Rows above may have been added or removed, which moves the references too.
      if(p.Formula==q.Formula||Workbook.Shifted(p.Formula,x.Number,q.Formula,y.Number)) { if(p.Value!=q.Value)cached++;continue; }
     } else if(left==right)continue;
     var row=new Row{Mark=Mark.Edit,Where=b.Name+"!"+Workbook.Letters(column)+y.Number};
     row.Parts.Add(new Part{Mark=left==""?Mark.Same:Mark.Del,Text=left==""?"（空）":left});
     row.Parts.Add(new Part{Mark=Mark.Same,Text=" → "});
     row.Parts.Add(new Part{Mark=right==""?Mark.Same:Mark.Add,Text=right==""?"（空）":right});
     output.Add(row);
    }
   };
   Func<SheetRow,string> text=row=>String.Join("  |  ",row.Cells.OrderBy(cell=>cell.Key).Select(cell=>cell.Value.Shown));
   Blocks(Align(a.Rows.Select(row=>row.Key).ToList(),b.Rows.Select(row=>row.Key).ToList(),3000),
    pair=>cells(a.Rows[pair.A],b.Rows[pair.B]),
    (gone,come)=>{
     // Rows that kept their place are the same row, however much was edited.
     bool inPlace=gone.Count==come.Count&&gone.Zip(come,(i,j)=>a.Rows[i].Number==b.Rows[j].Number).All(value=>value);
     var pairs=inPlace?gone.Zip(come,(i,j)=>new Pair{A=i,B=j}).ToList():Match(gone,come,(i,j)=>RowAlike(a.Rows[i],b.Rows[j]));
     foreach(var pair in pairs) {
      if(pair.B<0)output.Add(Row.Of(Mark.Del,a.Name+" 第 "+a.Rows[pair.A].Number+" 行",text(a.Rows[pair.A])));
      else if(pair.A<0)output.Add(Row.Of(Mark.Add,b.Name+" 第 "+b.Rows[pair.B].Number+" 行",text(b.Rows[pair.B])));
      else cells(a.Rows[pair.A],b.Rows[pair.B]);
     }
    });
   return cached;
  }

  static double RowAlike(SheetRow a,SheetRow b) {
   int same=a.Cells.Count(cell=>b.Cells.ContainsKey(cell.Key)&&b.Cells[cell.Key].Key==cell.Value.Key);
   return 2.0*same/Math.Max(1,a.Cells.Count+b.Cells.Count);
  }
 }
}
