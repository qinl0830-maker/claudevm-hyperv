using System;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Collections.Generic;
using System.Globalization;

namespace ClaudeVM {
 // State transitions are global history, not a heartbeat or an authorization source.
 internal static class WatchHistory {
  const int Limit=32768;
  static readonly Regex Format=new Regex(
    @"\A(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{7}[+-]\d\d:\d\d) (healthy|waiting|ended|manual-check-required|recovery-error (?:exit-mismatch|lease|network-probe|serial|validation))\z",RegexOptions.CultureInvariant);
  static string Explain(string code){
   switch(code){
    case "healthy":return "校验通过";
    case "waiting":return "等待下一次检查";
    case "ended":return "监控会话结束";
    case "manual-check-required":return "需要重新校验";
    case "recovery-error exit-mismatch":return "出口与预期不符";
    case "recovery-error lease":return "转发授权异常";
    case "recovery-error network-probe":return "DNS 或出口探测失败";
    case "recovery-error serial":return "网关通信暂时不可用";
    case "recovery-error validation":return "运行校验未通过";
    default:return "记录不可识别";
   }
  }
  internal static string[] Parse(string text){
   var rows=new List<string>();
   string last="";
   foreach(string raw in text.Split('\n')){
    var line=raw.TrimEnd('\r');
    if(line.Length==0)continue;
    var match=Format.Match(line);
    DateTimeOffset when;
    if(!match.Success||!DateTimeOffset.TryParseExact(match.Groups[1].Value,"o",CultureInfo.InvariantCulture,DateTimeStyles.None,out when)){
     last="最新记录无法确认";continue;
    }
    string code=match.Groups[2].Value;
    last=when.ToLocalTime().ToString("MM-dd HH:mm:ss")+"    "+Explain(code);
    if(rows.Count==0||rows[0]!=last)rows.Insert(0,last);
    if(rows.Count>6)rows.RemoveAt(6);
   }
   if(rows.Count==0)return new[]{"暂无监控记录","尚未记录运行状态变化。"};
   return new[]{last,String.Join(Environment.NewLine,rows.ToArray())};
  }
  internal static string[] Read(string path){
   try{
    Files.Local(path);
    if(!File.Exists(path))return Parse("");
    using(var stream=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete)){
     bool partial=stream.Length>Limit;
     if(partial)stream.Seek(-Limit,SeekOrigin.End);
     var bytes=new byte[Limit];
     int count=stream.Read(bytes,0,Limit);
     string body=Encoding.UTF8.GetString(bytes,0,count).TrimStart('\uFEFF');
     if(partial)body=body.Substring(body.IndexOf('\n')+1);
     return Parse(body);
    }
   }catch(Exception){return new[]{"监控记录暂不可读","请稍后刷新。"};}
  }
  internal static string Lease(string raw){
   switch(raw){
    case "active":return "有效";
    case "closed":return "已关闭";
    default:return "未确认";
   }
  }
 }
}

