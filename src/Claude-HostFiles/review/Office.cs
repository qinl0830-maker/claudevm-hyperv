using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml;
using System.Xml.Linq;

namespace ClaudeVM.Review {
 public sealed class Block {
  public string Area="", Where="", Text="", Style="";
  public string Key { get { return Area+"\n"+Text; } }
 }

 // Reads an Office file as a zip of XML parts. Office itself is not needed.
 // Files come from the virtual machine, so sizes are limited and external references are never followed.
 public sealed class Package : IDisposable {
  const long EntryLimit=96L<<20, TotalLimit=384L<<20;
  readonly FileStream stream;readonly ZipArchive zip;long used;
  Package(string file) {
   stream=new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete);
   try { zip=new ZipArchive(stream,ZipArchiveMode.Read);if(zip.Entries.Count>20000)throw new InvalidDataException(); }
   catch { stream.Dispose();throw; }
  }
  public static Package Open(string file) { return file==null?null:new Package(file); }
  public void Dispose() { zip.Dispose();stream.Dispose(); }
  static string Clean(ZipArchiveEntry entry) { return entry.FullName.Replace('\\','/').TrimStart('/'); }
  public IEnumerable<string> Names { get { return zip.Entries.Select(Clean); } }
  public bool Has(string piece) { return Names.Any(name=>("/"+name).Contains(piece)); }

  byte[] Bytes(ZipArchiveEntry entry) {
   using(var input=entry.Open())using(var output=new MemoryStream()) {
    var buffer=new byte[1<<16];int read;
    while((read=input.Read(buffer,0,buffer.Length))>0) {
     output.Write(buffer,0,read);used+=read;
     if(output.Length>EntryLimit||used>TotalLimit)throw new InvalidDataException();
    }
    return output.ToArray();
   }
  }

  public string Digest(string piece) {
   using(var sha=System.Security.Cryptography.SHA256.Create())
    return String.Join("|",zip.Entries.Where(entry=>("/"+Clean(entry)).Contains(piece)).OrderBy(entry=>Clean(entry),StringComparer.Ordinal)
     .Select(entry=>Clean(entry)+":"+BitConverter.ToString(sha.ComputeHash(Bytes(entry)))));
  }

  public XDocument Xml(string name) {
   var entry=zip.Entries.FirstOrDefault(item=>Clean(item).Equals(name,StringComparison.OrdinalIgnoreCase));
   if(entry==null)return null;
   var settings=new XmlReaderSettings{DtdProcessing=DtdProcessing.Prohibit,XmlResolver=null};
   using(var data=new MemoryStream(Bytes(entry)))using(var reader=XmlReader.Create(data,settings))return XDocument.Load(reader,LoadOptions.PreserveWhitespace);
  }

  public Dictionary<string,string> Links(string part) {
   int slash=part.LastIndexOf('/');string folder=part.Substring(0,slash+1);
   var xml=Xml(folder+"_rels/"+part.Substring(slash+1)+".rels");var result=new Dictionary<string,string>();
   if(xml==null)return result;
   foreach(var item in xml.Root.Elements()) {
    string id=(string)item.Attribute("Id"),target=(string)item.Attribute("Target");
    if(id==null||target==null||(string)item.Attribute("TargetMode")=="External")continue;
    var path=new List<string>();
    foreach(string piece in (target.StartsWith("/")?target.Substring(1):folder+target).Split('/')) {
     if(piece==".."&&path.Count>0)path.RemoveAt(path.Count-1);else if(piece!="."&&piece!="")path.Add(piece);
    }
    result[id]=String.Join("/",path);
   }
   return result;
  }
 }

 static class Word {
  static readonly XNamespace W="http://schemas.openxmlformats.org/wordprocessingml/2006/main";
  static readonly XNamespace Mc="http://schemas.openxmlformats.org/markup-compatibility/2006";
  static readonly HashSet<string> Noise=new HashSet<string>{"lang","rPrChange","pPrChange","sectPr","proofErr","noProof"};

  public static List<Block> Read(Package file) {
   var result=new List<Block>();
   Add(file,"word/document.xml","",result);
   foreach(string name in file.Names.Where(name=>Regex.IsMatch(name,@"^word/(header|footer|footnotes|endnotes|comments)\d*\.xml$")).OrderBy(name=>name,StringComparer.Ordinal))
    Add(file,name,name.Contains("header")?"页眉":name.Contains("footer")?"页脚":name.Contains("comments")?"批注":"脚注",result);
   return result;
  }

  static void Add(Package file,string part,string area,List<Block> result) {
   var xml=file.Xml(part);
   if(xml==null) { if(area=="")throw new InvalidDataException();return; }
   var tables=new Dictionary<XElement,int>();
   foreach(var table in xml.Descendants(W+"tbl"))tables[table]=tables.Count+1;
   int number=0;
   foreach(var paragraph in xml.Descendants(W+"p")) {
    if(paragraph.Ancestors(Mc+"Fallback").Any())continue;
    var text=new StringBuilder();
    foreach(var node in paragraph.Descendants()) {
     if(node.Name!=W+"t"&&node.Name!=W+"tab"&&node.Name!=W+"br")continue;
     if(node.Parent.Name==W+"tabs"||node.Ancestors(W+"p").First()!=paragraph)continue; // text boxes are read on their own
     text.Append(node.Name==W+"t"?node.Value:node.Name==W+"tab"?"\t":" ");
    }
    string where=area,zone=area;var cell=paragraph.Ancestors(W+"tc").FirstOrDefault();
    if(cell!=null) {
     var row=cell.Ancestors(W+"tr").First();
     where="表 "+tables[row.Ancestors(W+"tbl").First()]+" 第 "+(row.ElementsBeforeSelf(W+"tr").Count()+1)+" 行第 "+(cell.ElementsBeforeSelf(W+"tc").Count()+1)+" 列";zone=area+"表格";
    } else if(area==""&&text.ToString().Trim().Length>0)where="第 "+(++number)+" 段";
    result.Add(new Block{Area=zone,Where=where,Text=text.ToString(),Style=Look(paragraph)});
   }
  }

  // Formatting without the random editing marks Word adds on every save.
  // Equal neighbouring runs are merged because Word splits text freely.
  static string Look(XElement paragraph) {
   var own=paragraph.Element(W+"pPr");string last=null;
   var parts=new List<string>{own==null?"":Plain(own.Elements().Where(item=>item.Name!=W+"rPr"))};
   foreach(var run in paragraph.Descendants(W+"r").Where(item=>item.Elements(W+"t").Any()&&item.Ancestors(W+"p").First()==paragraph)) {
    var look=run.Element(W+"rPr");string value=look==null?"":Plain(look.Elements());
    if(value!=last)parts.Add(value);
    last=value;
   }
   return String.Join(";",parts);
  }

  static string Plain(IEnumerable<XElement> items) {
   var parts=new List<string>();
   foreach(var item in items.SelectMany(item=>item.DescendantsAndSelf())) {
    if(item.AncestorsAndSelf().Any(up=>Noise.Contains(up.Name.LocalName)))continue;
    var values=item.Attributes().Where(value=>!value.Name.LocalName.StartsWith("rsid")&&value.Name.LocalName!="hint").Select(value=>value.Value).ToList();
    if(item.Name.LocalName=="rFonts"&&values.Count==0)continue;
    parts.Add(item.Name.LocalName+"="+String.Join("/",values));
   }
   return String.Join(",",parts);
  }
 }

 static class Slides {
  static readonly XNamespace P="http://schemas.openxmlformats.org/presentationml/2006/main";
  static readonly XNamespace A="http://schemas.openxmlformats.org/drawingml/2006/main";
  static readonly XNamespace R="http://schemas.openxmlformats.org/officeDocument/2006/relationships";
  static readonly HashSet<string> Noise=new HashSet<string>{"lang","altLang","dirty","err","smtClean"};

  public static List<Block> Read(Package file) {
   var result=new List<Block>();var deck=file.Xml("ppt/presentation.xml");
   if(deck==null)throw new InvalidDataException();
   var links=file.Links("ppt/presentation.xml");int number=0;
   foreach(var id in deck.Descendants(P+"sldId")) {
    string part;number++;
    if(!links.TryGetValue((string)id.Attribute(R+"id")??"",out part))continue;
    Add(file.Xml(part),"第 "+number+" 页","",result);
    foreach(string note in file.Links(part).Values.Where(value=>value.Contains("notesSlide")))Add(file.Xml(note),"第 "+number+" 页备注","备注",result);
   }
   return result;
  }

  static void Add(XDocument xml,string where,string area,List<Block> result) {
   if(xml==null)return;
   foreach(var paragraph in xml.Descendants(A+"p")) {
    var text=String.Concat(paragraph.Elements().Where(item=>item.Name==A+"r"||item.Name==A+"br").Select(item=>item.Name==A+"br"?" ":(string)item.Element(A+"t")??""));
    if(text.Length==0)continue;
    var look=String.Join(";",paragraph.Descendants(A+"rPr").Select(item=>
     String.Join(",",item.Attributes().Where(value=>!Noise.Contains(value.Name.LocalName)).Select(value=>value.Name.LocalName+"="+value.Value))+
     String.Concat(item.Descendants().Select(child=>child.Name.LocalName+(string)child.Attribute("val")))).Distinct());
    result.Add(new Block{Area=area,Where=where,Text=text,Style=look});
   }
  }
 }

 public sealed class Cell {
  public string Value="", Formula="";
  public string Shown { get { return Formula.Length>0?"="+Formula:Value; } }
  // Formula cells are matched by position, not by their result.
  public string Key { get { return Formula.Length>0?"=":Value; } }
 }
 public sealed class SheetRow {
  public int Number;public Dictionary<int,Cell> Cells=new Dictionary<int,Cell>();
  string key;
  public string Key { get { return key??(key=String.Join("\n",Cells.OrderBy(cell=>cell.Key).Select(cell=>cell.Key+"\t"+cell.Value.Key))); } }
 }
 public sealed class Sheet { public string Name;public List<SheetRow> Rows=new List<SheetRow>(); }

 static class Workbook {
  static readonly XNamespace S="http://schemas.openxmlformats.org/spreadsheetml/2006/main";
  static readonly XNamespace R="http://schemas.openxmlformats.org/officeDocument/2006/relationships";
  static readonly Regex Reference=new Regex(@"(?<![A-Za-z0-9_.])(\$?[A-Z]{1,3})(\$?)(\d+)(?![A-Za-z0-9_(])",RegexOptions.Compiled);

  public static string Letters(int column) {
   string text="";
   for(;column>0;column=(column-1)/26)text=(char)('A'+(column-1)%26)+text;
   return text;
  }

  static string Move(string formula,int rows) {
   return Reference.Replace(formula,match=>match.Groups[2].Value=="$"?match.Value:match.Groups[1].Value+(Int64.Parse(match.Groups[3].Value)+rows));
  }
  // True when b is a with its relative row references moved by the same distance the row moved.
  public static bool Shifted(string a,int rowA,string b,int rowB) { return rowA!=rowB&&Move(a,rowB-rowA)==b; }

  public static List<Sheet> Read(Package file) {
   var book=file.Xml("xl/workbook.xml");
   if(book==null)throw new InvalidDataException();
   var links=file.Links("xl/workbook.xml");var shared=new List<string>();
   var strings=file.Xml("xl/sharedStrings.xml");
   if(strings!=null)foreach(var item in strings.Root.Elements(S+"si"))
    shared.Add(String.Concat(item.Descendants(S+"t").Where(text=>!text.Ancestors(S+"rPh").Any()).Select(text=>text.Value)));
   bool old=book.Descendants(S+"workbookPr").Any(item=>(string)item.Attribute("date1904")=="1"||(string)item.Attribute("date1904")=="true");
   var dates=DateStyles(file.Xml("xl/styles.xml"));var result=new List<Sheet>();
   foreach(var item in book.Descendants(S+"sheet")) {
    string part;var sheet=new Sheet{Name=(string)item.Attribute("name")??""};result.Add(sheet);
    if(!links.TryGetValue((string)item.Attribute(R+"id")??"",out part))continue;
    var xml=file.Xml(part);
    if(xml==null)continue;
    int last=0;var master=new Dictionary<string,Tuple<string,int>>();
    foreach(var row in xml.Descendants(S+"row")) {
     int number;if(!Int32.TryParse((string)row.Attribute("r"),out number))number=last+1;
     last=number;var data=new SheetRow{Number=number};int column=0;
     foreach(var cell in row.Elements(S+"c")) {
      string address=(string)cell.Attribute("r");
      column=address==null?column+1:address.TakeWhile(Char.IsLetter).Aggregate(0,(sum,letter)=>sum*26+(letter-'A'+1));
      var value=ReadCell(cell,shared,dates,old,number,master);
      if(value.Shown.Length>0)data.Cells[column]=value;
     }
     if(data.Cells.Count>0)sheet.Rows.Add(data);
    }
   }
   return result;
  }

  static Cell ReadCell(XElement cell,List<string> shared,HashSet<int> dates,bool old,int row,Dictionary<string,Tuple<string,int>> master) {
   string type=(string)cell.Attribute("t")??"n",raw=(string)cell.Element(S+"v")??"";var result=new Cell();
   var formula=cell.Element(S+"f");
   if(formula!=null) {
    string id=(string)formula.Attribute("si");result.Formula=formula.Value;
    if((string)formula.Attribute("t")=="shared"&&id!=null) {
     Tuple<string,int> first;
     if(result.Formula.Length>0)master[id]=Tuple.Create(result.Formula,row);
     else result.Formula=master.TryGetValue(id,out first)?Move(first.Item1,row-first.Item2):"（共享公式）";
    }
   }
   int index;double number;
   if(type=="s")result.Value=Int32.TryParse(raw,out index)&&index>=0&&index<shared.Count?shared[index]:raw;
   else if(type=="inlineStr")result.Value=String.Concat(cell.Descendants(S+"t").Select(text=>text.Value));
   else if(type=="b")result.Value=raw=="1"?"TRUE":"FALSE";
   else if(type=="n"&&Double.TryParse(raw,NumberStyles.Float,CultureInfo.InvariantCulture,out number)) {
    int style;
    if(Int32.TryParse((string)cell.Attribute("s"),out style)&&dates.Contains(style)&&number>=0&&number<2958465) {
     var date=DateTime.FromOADate(number+(old?1462:0));
     result.Value=date.ToString(number<1?"HH:mm:ss":date.TimeOfDay.Ticks==0?"yyyy-MM-dd":"yyyy-MM-dd HH:mm",CultureInfo.InvariantCulture);
    } else result.Value=number.ToString("G15",CultureInfo.InvariantCulture);
   } else result.Value=raw;
   return result;
  }

  static HashSet<int> DateStyles(XDocument styles) {
   var result=new HashSet<int>();
   if(styles==null)return result;
   var custom=new HashSet<int>();
   foreach(var format in styles.Descendants(S+"numFmt")) {
    string code=Regex.Replace((string)format.Attribute("formatCode")??"","\"[^\"]*\"|\\[[^\\]]*\\]|\\\\.","");
    if(Regex.IsMatch(code,"[ymdhs]",RegexOptions.IgnoreCase))custom.Add((int)format.Attribute("numFmtId"));
   }
   var list=styles.Descendants(S+"cellXfs").Elements(S+"xf").ToList();
   for(int i=0;i<list.Count;i++) {
    int id=(int?)list[i].Attribute("numFmtId")??0;
    if((id>=14&&id<=22)||(id>=27&&id<=36)||(id>=45&&id<=47)||(id>=50&&id<=58)||custom.Contains(id))result.Add(i);
   }
   return result;
  }
 }
}
