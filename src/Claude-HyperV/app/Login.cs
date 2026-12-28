using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Security;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;

namespace ClaudeVM {
 internal sealed class Login {
  readonly string file,next; readonly byte[] entropy;
  internal Login(string folder,Guid machine){
   if(machine==Guid.Empty)throw new InvalidDataException();
   string sid=WindowsIdentity.GetCurrent().User.Value;
   file=Path.Combine(folder,"desktop-login-"+machine.ToString("D")+"-"+sid+".dpapi");next=file+".next";Files.Local(file);Files.Local(next);
   entropy=Encoding.UTF8.GetBytes("ClaudeVM/desktop-login/v1/"+machine.ToString("D"));
  }
  internal static Guid Registered(){
   string folder=Files.Root+@"\state\WS.";Guid machine=ReadId(folder+"id");
   if(machine==Guid.Empty||machine!=ReadId(folder+"ready"))throw new InvalidDataException();return machine;
  }
  static Guid ReadId(string path){Files.Local(path);return Guid.ParseExact(File.ReadAllText(path).Trim(),"D");}
  static bool Valid(string user){return user!=null&&Regex.IsMatch(user,@"\A[a-z_][a-z0-9_-]{0,31}\z");}
  // Nobody has to think of the password. 24 signs out of 32 are 120 random bits; signs that look alike are left out.
  static SecureString Fresh(){
   const string signs="abcdefghijkmnpqrstuvwxyz23456789";var raw=new byte[24];var made=new SecureString();
   using(var random=RandomNumberGenerator.Create())random.GetBytes(raw);
   for(int i=0;i<raw.Length;i++){if(i>0&&i%6==0)made.AppendChar('-');made.AppendChar(signs[raw[i]&31]);}
   Array.Clear(raw,0,raw.Length);made.MakeReadOnly();return made;
  }
  // What the workstation would refuse, or what cannot be typed in its login box.
  internal static string Fault(SecureString secret){
   if(secret==null||secret.Length<8||secret.Length>256)return "密码至少要 8 个字符。";
   IntPtr bstr=Marshal.SecureStringToBSTR(secret);
   try{for(int i=0;i<secret.Length;i++){int sign=Marshal.ReadInt16(bstr,2*i)&0xffff;if(sign<33||sign>126||sign==':')return "密码只能用英文字母、数字和常见符号，不能有空格、冒号和中文。";}}
   finally{Marshal.ZeroFreeBSTR(bstr);}
   return null;
  }
  // A new password waits here, encrypted in the same way, until the workstation has said yes. The saved one stays as it is until then.
  // null: nobody chose one, so a random one is made.
  internal void Stage(SecureString secret){
   if(secret!=null){if(Fault(secret)!=null)throw new ArgumentException();Write(next,"claude",secret);return;}
   using(var made=Fresh())Write(next,"claude",made);
  }
  internal bool Staged(){Files.Local(next);return File.Exists(next);}
  internal SecureString Waiting(){SecureString copy=null;Open(next,(user,secret)=>copy=secret.Copy());return copy;}
  internal void Adopt(){Files.Local(file);Files.Local(next);if(File.Exists(file))File.Replace(next,file,null);else File.Move(next,file);}
  internal void Drop(){Files.Local(next);File.Delete(next);}
  internal void Save(string user,SecureString secret){Write(file,user,secret);Drop();}
  void Write(string file,string user,SecureString secret){
   if(!Valid(user)||secret==null||secret.Length<1||secret.Length>256)throw new ArgumentException();
   byte[] name=Encoding.ASCII.GetBytes(user),plain=new byte[1+name.Length+2*secret.Length];
   IntPtr bstr=IntPtr.Zero;string temp=file+"."+Guid.NewGuid().ToString("N")+".tmp";
   try{plain[0]=(byte)name.Length;Buffer.BlockCopy(name,0,plain,1,name.Length);bstr=Marshal.SecureStringToBSTR(secret);
    Marshal.Copy(bstr,plain,1+name.Length,2*secret.Length);
    byte[] cipher=ProtectedData.Protect(plain,entropy,DataProtectionScope.CurrentUser);Files.Local(file);
    using(var stream=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None)){stream.Write(cipher,0,cipher.Length);stream.Flush(true);}
    if(File.Exists(file))File.Replace(temp,file,null);else File.Move(temp,file);
   }finally{Array.Clear(plain,0,plain.Length);if(bstr!=IntPtr.Zero)Marshal.ZeroFreeBSTR(bstr);File.Delete(temp);}
  }
  internal string Read(Action<string,SecureString> use){return Open(file,use);}
  string Open(string file,Action<string,SecureString> use){
   Files.Local(file);if(!File.Exists(file))return null;
   if(new FileInfo(file).Length>8192)throw new InvalidDataException();
   byte[] plain=ProtectedData.Unprotect(File.ReadAllBytes(file),entropy,DataProtectionScope.CurrentUser);
   try{if(plain.Length<4)throw new InvalidDataException();int start=1+plain[0],len=plain.Length-start;
    if(start>33||len<2||len>512||len%2!=0)throw new InvalidDataException();string user=Encoding.ASCII.GetString(plain,1,start-1);if(!Valid(user))throw new InvalidDataException();
    if(use!=null)using(var secret=new SecureString()){for(int index=start;index<plain.Length;index+=2)secret.AppendChar((char)(plain[index]|plain[index+1]<<8));secret.MakeReadOnly();use(user,secret);}return user;
   }finally{Array.Clear(plain,0,plain.Length);}
  }
  internal void Clear(){Files.Local(file);File.Delete(file);Drop();}
 }
}
