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
  readonly string file; readonly byte[] entropy;
  internal Login(string folder,Guid machine){
   if(machine==Guid.Empty)throw new InvalidDataException();
   string sid=WindowsIdentity.GetCurrent().User.Value;
   file=Path.Combine(folder,"desktop-login-"+machine.ToString("D")+"-"+sid+".dpapi");Files.Local(file);
   entropy=Encoding.UTF8.GetBytes("ClaudeVM/desktop-login/v1/"+machine.ToString("D"));
  }
  internal static Guid Registered(){
   string folder=Files.Root+@"\state\WS.";Guid machine=ReadId(folder+"id");
   if(machine==Guid.Empty||machine!=ReadId(folder+"ready"))throw new InvalidDataException();return machine;
  }
  static Guid ReadId(string path){Files.Local(path);return Guid.ParseExact(File.ReadAllText(path).Trim(),"D");}
  static bool Valid(string user){return user!=null&&Regex.IsMatch(user,@"\A[a-z_][a-z0-9_-]{0,31}\z");}
  internal void Save(string user,SecureString secret){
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
  internal string Read(Action<string,SecureString> use){
   Files.Local(file);if(!File.Exists(file))return null;
   if(new FileInfo(file).Length>8192)throw new InvalidDataException();
   byte[] plain=ProtectedData.Unprotect(File.ReadAllBytes(file),entropy,DataProtectionScope.CurrentUser);
   try{if(plain.Length<4)throw new InvalidDataException();int start=1+plain[0],len=plain.Length-start;
    if(start>33||len<2||len>512||len%2!=0)throw new InvalidDataException();string user=Encoding.ASCII.GetString(plain,1,start-1);if(!Valid(user))throw new InvalidDataException();
    if(use!=null)using(var secret=new SecureString()){for(int index=start;index<plain.Length;index+=2)secret.AppendChar((char)(plain[index]|plain[index+1]<<8));secret.MakeReadOnly();use(user,secret);}return user;
   }finally{Array.Clear(plain,0,plain.Length);}
  }
  internal void Clear(){Files.Local(file);File.Delete(file);}
 }
}
