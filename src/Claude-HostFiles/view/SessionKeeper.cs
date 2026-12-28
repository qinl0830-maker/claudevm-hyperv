using System;
using System.Collections.Generic;
using System.Threading.Tasks;

namespace ClaudeVM {
 // Keeps one Claude window usable after a lost display link, a paused network or a wake-up.
 // Runs in the ordinary, non-elevated owner process. It can only repeat the original, complete "open"
 // request. The elevated side performs every check again before anything is connected.
 internal sealed class SessionKeeper {
  readonly Func<object,Task<Dictionary<string,object>>> send;
  readonly Func<string[]> history;
  readonly Func<double> clock;
  readonly Func<DateTimeOffset> today;
  readonly Func<Task> restored;
  readonly Action<string,string> tell;
  internal readonly RecoveryPlan Plan=new RecoveryPlan();
  DateTimeOffset admitted=DateTimeOffset.MaxValue;
  string profile="",resolution="",shown="";
  bool awaitingLive,told,halted,watchDisplay;
  int briefDrops;
  // Before the machines are switched off: nothing is opened any more, and only a check that has begun is waited for.
  internal bool Opening;
  internal void Halt(){halted=true;}
  volatile bool nudge,woke;
  // Seconds after which a look comes so late that the PC must have slept.
  const int Late=45;
  internal const string Waking="电脑刚唤醒，正在核对线路，通过后会自动恢复联网。";
  double since,pictureDeadline;
  DateTimeOffset beat=DateTimeOffset.MaxValue;
  internal SessionKeeper(Func<object,Task<Dictionary<string,object>>> send,Func<string[]> history,
    Func<double> clock,Func<DateTimeOffset> today,Func<Task> restored,Action<string,string> tell){
   this.send=send;this.history=history;this.clock=clock;this.today=today;this.restored=restored;this.tell=tell;
  }
  internal void Admitted(string name,string size){profile=name;resolution=size;admitted=today();}
  internal void Nudge(){nudge=true;}
  internal void Woke(){woke=true;}
  static bool OK(Dictionary<string,object> r){return r.ContainsKey("ok")&&true.Equals(r["ok"]);}
  internal static string CodeOf(Dictionary<string,object> r){return r.ContainsKey("code")?Convert.ToString(r["code"]):"Failed";}

  internal async Task Step(){
   if(halted||profile.Length==0||Opening)return;
   try{
    // Not every PC reports that it has slept.
    if(woke||beat<today().AddSeconds(-Late)){
     woke=false;since=clock();Plan.Woke(since,awaitingLive);shown=null;
     await send(new{op="view",act="woke"});
    }
    await Look();
   }finally{beat=today();}
  }
  // Right after waking up nothing is said for a few seconds, and then only that it is on its way.
  string Words(double now,bool lost){
   if(!Plan.Calm(now)||Plan.Manual)return (lost?"":"Claude 已暂停联网。")+Plan.Describe(now);
   return lost||now-since>=6?Waking:"";
  }
  async Task Look(){
   var reply=await send(new{op="view",poll=true});
   if(!OK(reply))return;
   var view=(Dictionary<string,object>)reply["data"];
   string state=(string)view["state"];
   if(state=="none"||state=="closing")return;
   var last=await Task.Run(history);
   bool paused=NetworkNotice.NeedsCheck(last[2],last[3],admitted),lost=state=="lost";
   double now=clock();
   if(halted)return;
   // A new refusal can arrive while the desktop is still drawing. It supersedes
   // the successful check, even if the previous picture has already returned.
   // One sample per successful re-admission, even if a short-lived frame fell
   // between polls. A network refusal or a replaced window takes priority.
   if(lost&&watchDisplay){
    watchDisplay=false;
    object brief;
    briefDrops=!paused&&view.TryGetValue("brief",out brief)&&true.Equals(brief)?briefDrops+1:0;
   }
   if(awaitingLive){
    if(lost||paused){awaitingLive=false;Plan.Failed(now,lost?"DesktopTransport":"Tunnel");}
    else if(state=="live"){awaitingLive=false;Plan.Succeeded();await restored();}
    else if(now>=pictureDeadline){awaitingLive=false;Plan.Hold("PictureWait");}
   }
   if(true.Equals(view["retry"])){awaitingLive=watchDisplay=false;briefDrops=0;Plan.Begin(now,true);}
   else if(lost&&true.Equals(view["replaced"])){awaitingLive=false;Plan.Hold("replaced");}
   else if(lost&&briefDrops>=2&&!Plan.Manual)Plan.Hold("ShortSession");
   else if((lost||paused)&&!awaitingLive)Plan.Begin(now);
   if(nudge){nudge=false;if(!awaitingLive)Plan.Nudge(now);}
   bool button=lost||!Plan.Calm(now)||Plan.Manual;
   if(halted)return;
   if(!awaitingLive&&Plan.Due(now)){
    // Drawing the notice must not consume the attempt. Re-read the view on
    // the next tick if the pipe went away before the request was made.
    await Say(Words(now,lost),false);
    if(halted)return;
    Plan.Started();Opening=true;
    try{
     var opened=await send(new{op="open",name=profile,resolution=resolution});
     if(OK(opened)){
      admitted=today();awaitingLive=watchDisplay=true;
      // The RDP connect timer and the guest's own first-frame wait are separate.
      pictureDeadline=clock()+150;
     }else Plan.Failed(clock(),CodeOf(opened));
    }catch(Exception){
     // We cannot know whether the peer acted. Do not queue a second open.
     Plan.Hold("Interrupted");
    }finally{Opening=false;shown=null;}
    return;
   }
   if(!Plan.Active)await Say("",false);
   else if(!awaitingLive)await Say(Words(now,lost),button);
   if(Plan.Manual!=told){
    told=Plan.Manual;
    if(told)tell("Claude 需要你看一下",RecoveryPlan.Explain(Plan.LastCode)+"。");
   }
  }
  async Task Say(string text,bool again){
   string key=text+(again?"|":"");
   if(key==shown)return;
   if(OK(await send(new{op="view",note=text,again=again})))shown=key;
  }
 }
}
