using System;
using System.IO;
using System.Text;
using ClaudeVM;
class StatusFixture{
 static void Must(bool ok,string message){if(!ok)throw new Exception(message);}
 static int Main(){
  var t=new DateTimeOffset(2026,12,22,16,0,0,TimeSpan.FromHours(8));
  var ev=WatchHistory.Parse(t.AddMinutes(-2).ToString("o")+" healthy\n");
  var state=new StatusReport();
  string secret=Guid.NewGuid().ToString("N")+"-203.0.113.73";
  string text=state.Summary(t,ev);
  Must(text.Contains("等待自动更新")&&!text.Contains("授权有效"),"history alone is insufficient");
  state.Update("Running","Running","active",t);
  Must(state.Forward(t.AddSeconds(1),ev).Contains("有效"),"fresh");
  Must(state.Forward(t.AddSeconds(-2),ev).Contains("需刷新"),"backwards clock");
  Must(state.Forward(t.AddSeconds(31),ev).Contains("需刷新"),"stale receipt");
  Must(!state.Summary(t.AddSeconds(31),ev).Contains("授权有效"),"expired success");
  var failed=WatchHistory.Parse(t.AddSeconds(1).ToString("o")+" recovery-error exit-mismatch\n");
  Must(state.Forward(t.AddSeconds(2),failed).Contains("需刷新"),"later alarm");
  Must(state.Summary(t.AddSeconds(2),failed).Contains("出口与预期不符"),"actionable event");
  var broken=WatchHistory.Parse(t.ToString("o")+" healthy\n"+secret);
  Must(!state.Summary(t,broken).Contains(secret)&&!state.Forward(t,broken).Contains("有效"),"malformed newest");
  state.Update("Running","Running","closed",t);
  Must(state.Summary(t,ev).Contains("已关闭"),"closed");
  state.Update(secret,secret,secret,t);
  Must(!state.Summary(t,broken).Contains(secret),"strict enums only");
  state.Update("Off","Running","active",t);
  Must(state.Forward(t,ev)=="未运行","off takes precedence");
  state.Reset();
  Must(!state.Summary(t,ev).Contains("运行中"),"old state invalidated");
  Console.WriteLine("PASS status summaries: no historical trust, stale and future times, later alert, malformed and redacted inputs, closed + off, reset");
  return 0;
 }
}
