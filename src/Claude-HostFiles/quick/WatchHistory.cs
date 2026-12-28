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
  internal static string Explain(string code){
   switch(code){
    case "healthy":return "校验通过";
    case "waiting":return "网络回应慢，正在再查一次";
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
   string last="",codeLast="none",whenLast="";
   foreach(string raw in text.Split('\n')){
    var line=raw.TrimEnd('\r');
    if(line.Length==0)continue;
    var match=Format.Match(line);
    DateTimeOffset when;
    if(!match.Success||!DateTimeOffset.TryParseExact(match.Groups[1].Value,"o",CultureInfo.InvariantCulture,DateTimeStyles.None,out when)){
     last="最新记录无法确认";codeLast="invalid";whenLast="";continue;
    }
    string code=match.Groups[2].Value;codeLast=code;whenLast=match.Groups[1].Value;
    last=when.ToLocalTime().ToString("MM-dd HH:mm:ss")+"    "+Explain(code);
    if(rows.Count==0||rows[0]!=last)rows.Insert(0,last);
    if(rows.Count>6)rows.RemoveAt(6);
   }
   if(rows.Count==0&&codeLast=="none")return new[]{"暂无监控记录","尚未记录运行状态变化。","none",""};
   return new[]{last,String.Join(Environment.NewLine,rows.ToArray()),codeLast,whenLast};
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
     if(partial){
      int next=body.IndexOf('\n');
      if(next<0||next==body.Length-1)return Parse("invalid");
      body=body.Substring(next+1);
     }
     return Parse(body);
    }
   }catch(Exception){return new[]{"监控记录暂不可读","稍后自动更新。","invalid",""};}
  }
  internal static string Lease(string raw){
   switch(raw){
    case "active":return "有效";
    case "closed":return "已关闭";
    default:return "未确认";
   }
  }
 }

 // A UI snapshot never participates in the authorization or routing decision.
 internal sealed class StatusReport {
  string workstation="",gateway="",lease="";
  DateTimeOffset? sampled;
  internal void Reset(){workstation=gateway=lease="";sampled=null;}
  internal void Update(string ws,string gw,string value,DateTimeOffset at){
   workstation=ws;gateway=gw;lease=value;sampled=at;
  }
  static string Recent(string[] history){
   if(history==null||history.Length<4||history[2]=="none")return "暂无记录";
   return WatchHistory.Explain(history[2]);
  }
  internal bool NeedsRefresh(DateTimeOffset now,string[] history){
   if(!sampled.HasValue)return true;
   double age=(now-sampled.Value).TotalSeconds;
   if(age<0||age>30)return true;
   if(history==null||history.Length<4||history[2]=="none")return false;
   DateTimeOffset at;
   if(!DateTimeOffset.TryParseExact(history[3],"o",CultureInfo.InvariantCulture,DateTimeStyles.None,out at)||at>now)return true;
   return at>=sampled.Value&&history[2]!="healthy";
  }
  static string VM(string state){
   switch(state){
    case "Running":return "运行中";case "Off":return "已关机";
    case "Starting":return "启动中";case "Stopping":return "关机中";
    case "Saved":return "已保存";case "Paused":return "已暂停";
    default:return "未确认";
   }
  }
  internal string Forward(DateTimeOffset now,string[] history){
   if(!sampled.HasValue)return "等待自动更新";
   if(NeedsRefresh(now,history))return "记录需刷新";
   if(workstation=="Off"||gateway=="Off")return "未运行";
   if(workstation!="Running"||gateway!="Running")return "未确认";
   if(String.IsNullOrEmpty(lease))return "等待自动更新";
   return WatchHistory.Lease(lease)+" · "+sampled.Value.ToLocalTime().ToString("HH:mm:ss");
  }
  internal string Summary(DateTimeOffset now,string[] history){
   string forward=Forward(now,history);
   string result=forward.StartsWith("有效")?"采样时有效":forward.StartsWith("已关闭")?"已关闭":forward.StartsWith("未确认")?"未确认":forward;
   bool expired=NeedsRefresh(now,history);
   string pair=expired?"状态未知或已过期":"网关 "+VM(gateway)+"    工作机 "+VM(workstation);
   string advice=result=="已关闭"?"检查 VPN 和代理，再点「重新校验并恢复」。":
     result=="未运行"?"点「打开 Claude」。":
     result=="采样时有效"?"联网许可只代表检查的那一刻。这份摘要没有访问公网或 DNS。":
     "等待自动更新。若仍未确认，请检查线路并重新校验。";
   return "ClaudeVM 1.6 · 本机状态摘要"+Environment.NewLine+pair+Environment.NewLine+
     "联网许可    "+result+Environment.NewLine+"各线路最近事件    "+Recent(history)+Environment.NewLine+advice;
  }
 }
}
