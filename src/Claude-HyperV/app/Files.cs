using System;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

namespace ClaudeVM {
 public static class Files {
  public const string Root = @"@ROOT@\Claude-HyperV";
  public static void Local(string path) {
   if(path!=null && path.Split('\\','/').Any(part=>part.Equals("Claude-NovProxy",StringComparison.OrdinalIgnoreCase)))throw new IOException("path-refused");
   if (String.IsNullOrEmpty(path) || !Regex.IsMatch(path,@"^[A-Za-z]:\\") || path.IndexOf(':',2)>=0 || path.Contains("/") || path.Substring(3).Split('\\').Any(part=>part.EndsWith(".") || part.EndsWith(" ") || part.Equals("Claude-Cage",StringComparison.OrdinalIgnoreCase)) || !String.Equals(Path.GetFullPath(path),path,StringComparison.OrdinalIgnoreCase) || !new[]{DriveType.Fixed,DriveType.Removable}.Contains(new DriveInfo(path.Substring(0,3)).DriveType)) throw new IOException("path-refused");
   for(string entry=path;entry!=null;entry=Path.GetDirectoryName(entry)) {
    if(Regex.IsMatch(Path.GetFileName(entry)??"",@"~[0-9]+(?:\.|$)"))throw new IOException("path-refused");
    try { if((File.GetAttributes(entry)&FileAttributes.ReparsePoint)!=0) throw new IOException("link-refused"); }
    catch(FileNotFoundException){} catch(DirectoryNotFoundException){}
   }
  }
  static void Name(string name) {
   if(name.Length==0 || name.EndsWith(".") || name.EndsWith(" ") || name.IndexOfAny(Path.GetInvalidFileNameChars())>=0 || Regex.IsMatch(name,@"^(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³])(?:\.|$)",RegexOptions.IgnoreCase)) throw new IOException("path-refused");
  }
  public static string Box(string parent,string name) {
   Name(name);var path=Path.Combine(parent,name);Local(path);Directory.CreateDirectory(path);return path;
  }
  static string Hash(Stream stream) {using(var sha=SHA256.Create())return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-","");}
  public static void Review(string path){
   Local(path);var start=new System.Diagnostics.ProcessStartInfo(File.ReadAllText(Root+@"\state\python.txt").Trim(),"-I -B -X utf8 \""+Root+@"\host\handoff_review.py"""){
    WorkingDirectory=Root,CreateNoWindow=true,UseShellExecute=false};
   start.EnvironmentVariables["CVM_REVIEW_FILE"]=path;
   using(var process=System.Diagnostics.Process.Start(start)){if(!process.WaitForExit(120000)){process.Kill();throw new IOException("handoff-policy");}if(process.ExitCode!=0)throw new IOException("handoff-policy");}
  }
  static bool Copy(string src,string dir,Action<string> review) {
   Local(src);var name=Path.GetFileName(src);Name(name);var dst=Path.Combine(dir,name);Local(dst);
   if(String.Equals(src,dst,StringComparison.OrdinalIgnoreCase))throw new IOException("path-refused");
   using(var input=new FileStream(src,FileMode.Open,FileAccess.Read,FileShare.Read)) {
    if(review!=null)review(src);
    string digest=Hash(input);input.Position=0;
    if(File.Exists(dst)) {using(var existing=File.OpenRead(dst)){if(Hash(existing)==digest)return false;}throw new IOException("name-conflict");}
    var temp=Path.Combine(dir,".cvm-part-"+Guid.NewGuid().ToString("N"));
    using(var output=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
     try {input.CopyTo(output);output.Flush(true);}catch{output.Dispose();File.Delete(temp);throw;}
    }
    try {using(var copy=File.OpenRead(temp)){if(Hash(copy)!=digest)throw new IOException("hash-failed");}File.Move(temp,dst);}
    finally {File.Delete(temp);}return true;
   }
  }
  static int[] Batch(IEnumerable<string> sources,string dir,Action<string> review) {
   var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);int count=0,added=0;
   foreach(var src in sources){if(!seen.Add(Path.GetFileName(src)))throw new IOException("name-conflict");if(Copy(src,dir,review))added++;count++;}return new[]{count,added};
  }
  public static int[] Send(string volume,string[] paths) {return Send(volume,paths,false);}
  public static int[] Send(string volume,string[] paths,bool review) {if(paths==null || paths.Length<1)throw new IOException("no-files");var inbox=Box(volume,"to-vm");Box(volume,"from-vm");return Batch(paths,inbox,review?(Action<string>)Review:null);}
  static void Walk(string src,string dst,int depth,int[] counts,Action<string> review) {
   if(depth>48)throw new IOException("path-refused");
   foreach(var entry in Directory.EnumerateFileSystemEntries(src)) {
    Local(entry);var name=Path.GetFileName(entry);Name(name);
    if((File.GetAttributes(entry)&FileAttributes.Directory)!=0){if(review!=null)review(entry);Walk(entry,Box(dst,name),depth+1,counts,review);continue;}
    if(Copy(entry,dst,review))counts[1]++;counts[0]++;
   }
  }
  public static int[] Receive(string volume,string target) {return Receive(volume,target,false);}
  public static int[] Receive(string volume,string target,bool review) {Box(volume,"to-vm");var outbox=Box(volume,"from-vm");var counts=new int[2];Local(target);Directory.CreateDirectory(target);Walk(outbox,target,0,counts,review?(Action<string>)Review:null);return counts;}
  [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern SafeFileHandle CreateFile(string path,uint access,uint share,IntPtr security,uint disposition,uint flags,IntPtr template);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool DeviceIoControl(SafeFileHandle handle,uint code,IntPtr input,int inputSize,IntPtr output,int outputSize,out uint returned,IntPtr overlapped);
  public static SafeFileHandle LockVolume(string volume) {
   if(!Regex.IsMatch(volume,@"^[A-Za-z]:\\$"))throw new IOException("volume-identity");
   var handle=CreateFile(@"\\.\"+volume.Substring(0,2),0xC0000000,3,IntPtr.Zero,3,0,IntPtr.Zero);uint returned;
   if(handle.IsInvalid || !DeviceIoControl(handle,0x00090018,IntPtr.Zero,0,IntPtr.Zero,0,out returned,IntPtr.Zero)){handle.Dispose();throw new IOException("volume-busy");}return handle;
  }
 }
}
