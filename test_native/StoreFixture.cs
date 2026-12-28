using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;

namespace ClaudeVM.Review {
 // <changes> <gates> <project> <list|undo|keep|toggle|crash|text> [paths or number]
 // One action per start, so everything also has to survive closing and opening the window again.
 static class StoreFixture {
  static int Main(string[] args) {
   Console.OutputEncoding=new UTF8Encoding(false);
   var reply=new Dictionary<string,object>();
   try {
    var place=Store.Places(args[0]).FirstOrDefault(item=>item.Name==args[2]);
    if(place==null)throw new ReviewException("nothing recorded");
    using(var store=new Store(place,args[1])) {
     reply["recovered"]=store.Recovered;
     var changes=store.Compare(true);string verb=args[3];var names=args.Skip(4).ToList();
     var chosen=changes.Where(change=>names.Contains(change.Path)||names.Contains("*")).ToList();
     if(verb=="crash") { int stop=Int32.Parse(names[0]);Store.BeforeStep=step=>{if(step==stop)Environment.Exit(9);};store.Undo(chosen); }
     if(verb=="undo")store.Undo(chosen);
     if(verb=="keep")store.Accept(chosen);
     if(verb=="toggle")store.Toggle(store.History[Int32.Parse(names[0])]);
     if(verb=="text")reply["text"]=Differ.Build(chosen[0].Path,store.PathOf(chosen[0].Before,false),store.PathOf(chosen[0].After,true)).Rows.Select(row=>row.Mark+":"+row.Plain).ToList();
     if(verb!="list"&&verb!="text")changes=store.Compare(true);
     reply["changes"]=changes.Select(change=>new Dictionary<string,object>{{"path",change.Path},{"kind",change.Kind.ToString()},{"mixed",change.Mixed},{"can_undo",change.CanUndo}}).ToList();
     reply["warnings"]=store.Warnings;
     reply["history"]=store.History.Select(op=>op.Title+(op.Undone?" (back)":"")).ToList();
    }
   } catch(ReviewException error) { reply["error"]=error.Message; }
   Console.Write(new JavaScriptSerializer().Serialize(reply));return 0;
  }
 }
}
