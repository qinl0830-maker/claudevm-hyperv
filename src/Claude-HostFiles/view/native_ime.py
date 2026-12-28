#!/usr/bin/python3
"""Finished text from the Windows input method, delivered to the focused Linux input box.

Speaks the ordinary Fcitx 5 application interface on this session's bus, so applications accept
the text exactly as from any Linux input method. The clipboard is never touched, no key is simulated,
and nothing typed is stored or logged. When Windows is not connected the original Fcitx 5 returns.

Every sentence belongs to the input box that had the focus when it was begun. Windows announces the
beginning, and the finished text is delivered only if the very same visit to the same box still
lasts. Otherwise nothing is typed and Windows is told why. Text is never kept here for a later try.
The answer waits until the application has shown that it took the text. Windows holds back keys and
clicks until then, so nothing the user does can overtake a sentence.
"""
import hmac,os,re,signal,socket,struct,subprocess,sys,threading,time
from pathlib import Path
from collections import namedtuple
PORT=50331
BASE=Path.home()/'.local/share/cvm-hostfiles'
NAMES=('org.fcitx.Fcitx5','org.freedesktop.portal.Fcitx')
ROOT='/org/freedesktop/portal/inputmethod'
LIMIT=8192
HIDDEN_BOX=(1<<3)|(1<<36)  # Fcitx Password | Sensitive
# Protocol 2 names the target of every text. A Windows side that cannot do that is not served.
PROTOCOL=b'\x02'
# An application reports a new caret or new text around it after it has taken a sentence.
SIGNS=('SetCursorRect','SetCursorRectV2','SetSurroundingText','SetSurroundingTextPosition')
XML='''<node><interface name="org.fcitx.Fcitx.InputMethod1">
<method name="CreateInputContext"><arg type="a(ss)" direction="in"/><arg type="o" direction="out"/><arg type="ay" direction="out"/></method>
<method name="Version"><arg type="u" direction="out"/></method></interface>
<interface name="org.fcitx.Fcitx.InputContext1">
<method name="FocusIn"/><method name="FocusOut"/><method name="Reset"/><method name="DestroyIC"/>
<method name="PrevPage"/><method name="NextPage"/><method name="ShowVirtualKeyboard"/><method name="HideVirtualKeyboard"/>
<method name="SetCursorRect"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="SetCursorRectV2"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="d" direction="in"/></method>
<method name="SetCapability"><arg type="t" direction="in"/></method>
<method name="SetSupportedCapability"><arg type="t" direction="in"/></method>
<method name="SetSurroundingText"><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="u" direction="in"/></method>
<method name="SetSurroundingTextPosition"><arg type="u" direction="in"/><arg type="u" direction="in"/></method>
<method name="SelectCandidate"><arg type="i" direction="in"/></method>
<method name="InvokeAction"><arg type="u" direction="in"/><arg type="i" direction="in"/></method>
<method name="IsVirtualKeyboardVisible"><arg type="b" direction="out"/></method>
<method name="ProcessKeyEvent"><arg type="u" direction="in"/><arg type="u" direction="in"/><arg type="u" direction="in"/><arg type="b" direction="in"/><arg type="u" direction="in"/><arg type="b" direction="out"/></method>
<method name="ProcessKeyEventBatch"><arg type="u" direction="in"/><arg type="u" direction="in"/><arg type="u" direction="in"/><arg type="b" direction="in"/><arg type="u" direction="in"/><arg type="a(uv)" direction="out"/><arg type="b" direction="out"/></method>
<signal name="CommitString"><arg type="s"/></signal>
<signal name="CurrentIM"><arg type="s"/><arg type="s"/><arg type="s"/></signal>
</interface></node>'''
def mac(k,b):return hmac.digest(k,b,'sha256')
def clean(text):
    # Line breaks and other control characters could submit a message. An input method never needs them.
    return 0<len(text)<=2000 and not re.search('[\\x00-\\x1f\\x7f-\\x9f\\u2028\\u2029\\u202a-\\u202e\\u2066-\\u2069]',text)
Location=namedtuple('Location','reader target visit owner path rect')
class DesktopCaret:
    """Optional screen coordinates for applications that only refresh GTK when a key arrives.

    Listen for focus/caret changes, never text changes. No tree walk, names, selected text,
    key synthesis, or accessibility settings. Only a focused editable in the same process
    as the Fcitx input context can supply geometry. This cannot select a target for typing.
    """
    EVENT='org.a11y.atspi.Event.Object'
    REGISTRY='org.a11y.atspi.Registry'
    def __init__(self,bus,Gio,GLib):
        self.bus,self.Gio,self.GLib=bus,Gio,GLib
        self.cancel=Gio.Cancellable()
        self.inset=self.link=self.target=self.resume=self.rejoined=None;self.tokens=[]
    def hint(self):
        # A one-use geometry hint. Only standard numeric D-Bus IDs may survive
        # a reconnect, never text, coordinates or a destination for committing.
        if not self.link or self.link.is_closed() or not self.target:return
        peer=self.target[0]
        if not re.fullmatch(r':[0-9]{1,10}\.[0-9]{1,10}',peer):return
        guid=self.link.get_guid()
        if guid:return guid,peer
    def start(self):
        if os.environ.get('NO_AT_BRIDGE')=='1':return
        # Nothing on the input or UI thread waits for the accessibility bus to start.
        try:
            self.bus.call('org.a11y.Bus','/org/a11y/bus','org.a11y.Bus','GetAddress',
                None,None,0,500,self.cancel,self.address)
        except (self.GLib.Error,TypeError):pass
    def address(self,bus,result):
        try:
            address=bus.call_finish(result).unpack()[0]
            if self.cancel.is_cancelled() or not re.fullmatch(r'unix:(path|abstract)=[^,;\s]+(?:,guid=[0-9a-fA-F]{32})?',address):return
            flags=self.Gio.DBusConnectionFlags
            self.Gio.DBusConnection.new_for_address(address,flags.AUTHENTICATION_CLIENT|flags.MESSAGE_BUS_CONNECTION,
                None,self.cancel,self.connected)
        except (self.GLib.Error,IndexError,TypeError):pass
    def connected(self,source,result):
        try:
            link=self.Gio.DBusConnection.new_for_address_finish(result)
            if self.cancel.is_cancelled():link.close(None,None);return
            self.link=link
            # An editor that stayed focused across reconnect emits no new focus
            # event. Keep only the local process's bus name on the same bus.
            # read() still verifies the active input PID, role and current focus.
            hint,self.resume=self.resume,None
            if hint and hint[0]==link.get_guid():self.target=(hint[1],None)
            for signal,detail,event in (('StateChanged','focused','state-changed:focused'),('TextCaretMoved',None,'text-caret-moved')):
                self.tokens.append(link.signal_subscribe(None,self.EVENT,signal,None,detail,0,self.changed,None))
                link.call(self.REGISTRY,'/org/a11y/atspi/registry',self.REGISTRY,'RegisterEvent',
                    self.GLib.Variant('(sass)',('object:'+event,[],'')),None,0,500,self.cancel,None)
        except (self.GLib.Error,TypeError):self.close()
    def changed(self,link,sender,path,iface,member,args,data):
        if link!=self.link or not sender or not sender.startswith(':'):return
        if member=='StateChanged':
            if args.get_type_string()!='(siiva{sv})':return
            self.inset=None
            if not args.get_child_value(1).get_int32():
                if self.target==(sender,path):self.target=None
                return
        self.target=(sender,path)
    def close(self):
        self.cancel.cancel()
        link=self.link;self.resume=self.target=self.link=self.rejoined=self.inset=None
        if link:
            for token in self.tokens:link.signal_unsubscribe(token)
            self.tokens.clear()
            if not link.is_closed():link.close(None,None)
    def read(self,owner,target,geometry=True):
        # This runs on the existing socket thread, never in the Fcitx/GLib event loop.
        link=self.link;V=self.GLib.Variant
        if link is None or not target:return
        until=time.monotonic()+.045
        def ask(con,to,path,iface,method,args=None):
            left=int(1000*(until-time.monotonic()))
            if left<1:raise TimeoutError()
            return con.call_sync(to,path,iface,method,args,None,self.Gio.DBusCallFlags.NO_AUTO_START,left,self.cancel).unpack()
        def pid(con,peer):
            return ask(con,'org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus',
                       'GetConnectionUnixProcessID',V('(s)',(peer,)))[0]
        def at(interface,method,args=None):
            return ask(link,*target,'org.a11y.atspi.'+interface,method,args)
        def prop(name):
            return ask(link,*target,'org.freedesktop.DBus.Properties','Get',
                       V('(ss)',('org.a11y.atspi.Text',name)))[0]
        try:
            if pid(link,target[0])!=pid(self.bus,owner):return
            required=(1<<7)|(1<<12)  # ATSPI_STATE_EDITABLE and ATSPI_STATE_FOCUSED
            if target[1] is None:
                # One state-filtered lookup on the already verified peer after
                # reconnect. Ask for at most two IDs so ambiguity fails closed.
                if self.rejoined is None:
                    self.rejoined=()
                    rule=([required,0],1,{},1,[0,0,0,0],1,[],1,False)
                    ids=ask(link,target[0],'/org/a11y/atspi/accessible/root',
                            'org.a11y.atspi.Collection','GetMatches',
                            V('((aiia{ss}iaiiasib)uib)',(rule,1,2,True)))[0]
                    if (len(ids)!=1 or len(ids[0])!=2 or ids[0][0]!=target[0] or
                            not re.fullmatch(r'/org/a11y/atspi/accessible/[0-9]{1,20}',ids[0][1])):return
                    self.rejoined=ids[0]
                if not self.rejoined:return
                target=self.rejoined
            state=at('Accessible','GetState')[0][0]
            if not state&(1<<7):return
            role=at('Accessible','GetRole')[0]
            if role==73:  # Chromium emits TextCaretMoved on the editable paragraph.
                # Only its direct, focused text entry can vouch for that paragraph.
                # Never enumerate children, read their text or follow another peer.
                parent=ask(link,*target,'org.freedesktop.DBus.Properties','Get',
                    V('(ss)',('org.a11y.atspi.Accessible','Parent')))[0]
                if (len(parent)!=2 or parent[0]!=target[0] or parent==target or
                        not re.fullmatch(r'/org/a11y/atspi/accessible/[0-9]{1,20}',parent[1])):return
                paragraph=target;target=parent
                state=at('Accessible','GetState')[0][0]
                role=at('Accessible','GetRole')[0]
                target=paragraph
            if state&required!=required:return
            # Chromium sometimes reports the same GTK capability flags for
            # an empty password field as for ordinary text. Veto before any
            # offset or text-interface query, even on the very first key.
            if role==40:
                self.inset=None
                return b'S'  # ATSPI_ROLE_PASSWORD_TEXT
            if not geometry or role not in (61,79):return  # TEXT or ENTRY
            here=prop('CaretOffset')
            if type(here) is not int or not 0<=here<2**31:return
            x,y,w,h=at('Text','GetCharacterExtents',V('(iu)',(here,0)))
            def empty_entry():
                count=prop('CharacterCount')
                return (type(count) is int and count==here and
                        (here==0 or at('Hypertext','GetLinkIndex',V('(i)',(0,)))[0]==0))
            previous=h<=0 and here>0
            if previous:
                x,y,w,h=at('Text','GetCharacterExtents',V('(iu)',(here-1,0)))
            if not all(type(n) is int for n in (x,y,w,h)):return
            # A placeholder can expose its own rectangle or a caret after it.
            # Never add its painted width to the position of the first letter.
            placeholder=here==1 and role==79 and h>0 and empty_entry()
            if placeholder and not previous:
                # Offset 1 can point past Chromium's painted placeholder.
                # Only use geometry, never fetch the string or its link.
                x,y,w,h=at('Text','GetCharacterExtents',V('(iu)',(0,0)))
                if not all(type(n) is int for n in (x,y,w,h)):return
            if previous and not placeholder:x+=w
            # Chromium may keep a nonzero glyph rectangle from an old layout
            # after the empty composer moves to the bottom of the conversation.
            missing=h==0 and w==0
            if role==79 and here<=1 and (missing or placeholder or (here==0 and h>0)):
                if missing and not empty_entry():return
                left,top,width,height=at('Component','GetExtents',V('(u)',(0,)))[0]
                if not all(type(n) is int for n in (left,top,width,height)):return
                if not (2<=width<=65535 and 2<=height<=65535):return
                outside=y+h<=top or y>=top+height or x>=left+width or x+max(w,1)<=left
                if missing or (outside and (placeholder or empty_entry())):
                    x,y,w,h=left,top,1,min(20,height)
                    if self.inset and self.inset[:4]==(owner,target,width,height):
                        dx,dy,h=self.inset[4:]
                        x+=dx;y+=dy
                elif here==0 and 0<=x-left<=min(48,width-1) and 0<=y-top<=min(48,height-h):
                    self.inset=owner,target,width,height,x-left,y-top,h
            if 0<=x<65536 and 0<=y<65536 and x+y>0 and 0<=w<=256 and 1<=h<=256:
                return x,y,1,h
        except (self.GLib.Error,TimeoutError,IndexError,ValueError,TypeError,OverflowError):pass

class Service:
    """Owned by one GLib main loop. All methods below run on that loop."""
    def __init__(self,bus,Gio,GLib):
        self.session,self.bus,self.Gio,self.GLib=bus,bus,Gio,GLib
        self.contexts={};self.focus=None;self.count=0;self.active=False;self.watches={}
        # One browser page uses a single context for all its boxes, so the context alone does not name a target.
        # visit goes up with every sign that the focus is somewhere else. bound is the sentence being composed.
        self.visit=0;self.bound=None;self.explained=0;self.landing=None
        info=Gio.DBusNodeInfo.new_for_xml(XML)
        self.method,self.context=info.interfaces
        self.root=self.position=self.resume=None
    def call(self,bus,sender,path,iface,name,args,reply):
        V=self.GLib.Variant
        if bus!=self.bus or not self.active:return reply.return_dbus_error('org.fcitx.Fcitx.Error','inactive input session')
        if name=='Version':reply.return_value(V('(u)',(1,)));return
        if len(self.contexts)>=400:reply.return_dbus_error('org.fcitx.Fcitx.Error','too many contexts');return
        self.count+=1;path='/org/freedesktop/portal/inputcontext/%d'%self.count
        reg=bus.register_object(path,self.context,self.use,None,None)
        self.contexts[path]=dict(sender=sender,reg=reg,rect=(0,0,0,0),cap=0,left=False,text=None,signs=0)
        if sender not in self.watches:
            self.watches[sender]=self.Gio.bus_watch_name_on_connection(bus,sender,0,None,lambda sender_bus,gone:self.gone(gone) if sender_bus==self.bus else None)
        reply.return_value(V('(oay)',(path,os.urandom(16))))
    def gone(self,sender):
        for path in [p for p,c in self.contexts.items() if c['sender']==sender]:self.drop(path)
        watch=self.watches.pop(sender,None)
        if watch:self.Gio.bus_unwatch_name(watch)
    def drop(self,path):
        c=self.contexts.pop(path,None)
        if c:self.bus.unregister_object(c['reg'])
        if self.focus==path:self.move(None)
    def move(self,path):
        self.focus=path;self.moved()
    def moved(self):
        self.visit+=1
        self.land(b'U')
    def land(self,state):
        """Ends the wait for the application. U: the focus moved before it showed that it had taken the text."""
        if self.landing:
            timer,then=self.landing;self.landing=None
            self.GLib.source_remove(timer);then(state)
    def landed(self,then):
        c=self.contexts[self.focus]
        def finish(state):
            # Sample when the application acknowledges, not before it processes CommitString.
            then((state,self.caret()[1] if state==b'Y' else (0,0,0,0)))
        def late():
            # An application that always answers and now does not is stuck. Others are given a short moment.
            stuck=c['signs']>2;c['signs']=0;self.landing=None;finish(b'U' if stuck else b'Y')
            return False
        self.landing=(self.GLib.timeout_add(2400 if c['signs']>2 else 150,late),finish)
    def key(self,path,c,released):
        # Some applications start with a key instead of FocusIn. A key that is let go after the focus left says nothing.
        self.explained=time.monotonic()
        if self.focus!=path and not released and not c['left']:self.move(path)
    def use(self,bus,sender,path,iface,name,args,reply):
        if bus!=self.bus:return reply.return_dbus_error('org.fcitx.Fcitx.Error','inactive input session')
        c=self.contexts.get(path);V=self.GLib.Variant
        if not c or c['sender']!=sender:reply.return_dbus_error('org.fcitx.Fcitx.Error','unknown context');return
        out=None
        if name=='FocusIn':
            c['left']=False;c['text']=None
            if self.focus!=path:self.move(path)
        elif name=='FocusOut':
            c['left']=True
            if self.focus==path:self.move(None)
        elif name in ('SetCursorRect','SetCursorRectV2'):c['rect']=tuple(args.unpack()[:4])
        elif name=='SetCapability':
            cap=args.unpack()[0]
            if (cap^c['cap'])&HIDDEN_BOX and self.focus==path:self.moved()
            c['cap']=cap
        elif name=='SetSurroundingText':
            # Other words around the caret although nobody typed: the application went to another box by itself.
            text=hash(args.unpack()[0])
            if self.focus==path and c['text'] not in (None,text) and time.monotonic()-self.explained>1.5:self.moved()
            c['text']=text
        elif name=='DestroyIC':reply.return_value(None);self.drop(path);return
        # Every key belongs to the application. This service only adds finished text.
        elif name=='ProcessKeyEvent':self.key(path,c,args.unpack()[3]);out=V('(b)',(False,))
        elif name=='ProcessKeyEventBatch':self.key(path,c,args.unpack()[3]);out=V('(a(uv)b)',([],False))
        elif name=='IsVirtualKeyboardVisible':out=V('(b)',(False,))
        reply.return_value(out)
        if self.landing and self.focus==path and name in SIGNS:c['signs']+=1;self.land(b'Y')
    def caret(self):
        c=self.contexts.get(self.focus)
        if not c:return b'N',(0,0,0,0)
        if c['cap']&HIDDEN_BOX or ('private' in c and
                (not self.position or not self.position.target or self.position.target==c['private'])):
            return b'S',(0,0,0,0)
        return b'Y',c['rect']
    def location(self):
        c=self.contexts.get(self.focus)
        if c and self.caret()[0]==b'Y' and self.position and self.position.target:
            return Location(self.position,self.position.target,self.visit,c['sender'],self.focus,c['rect'])
    def check(self,ticket,result):
        # Geometry is optional. A positive privacy signal can only veto input.
        # Rectangles may change while checking the role of the same field.
        current=self.location()
        if ticket is None:return current is None
        if not current or current[:-1]!=ticket[:-1]:return False
        if result==b'S':
            self.contexts[self.focus]['private']=ticket.target
            self.bound=None
            self.land(b'U')
            return False
        return True
    def refresh(self,ticket,rect):
        # A later focus visit or newer GTK report always wins.
        if rect==b'S':
            self.check(ticket,rect)
        elif rect and ticket==self.location() and ticket.target is self.position.target:
            self.contexts[self.focus]['rect']=rect
        return self.caret()
    def begin(self,ident):
        """A sentence starts now. N: no input box. S: a password box. Neither can be a target."""
        state=self.caret()[0];self.bound=(ident,self.focus,self.visit) if state==b'Y' else None
        return state
    def commit(self,ident,text):
        """Y: handed to the box where the sentence began. M: that box lost the focus. X: text refused. U: not certain."""
        if not clean(text):return b'X'
        state=self.caret()[0]
        if state!=b'Y' or self.bound!=(ident,self.focus,self.visit):
            # Once refused, the rest of this sentence is refused too, even if the focus comes back.
            lost=self.bound is not None and self.bound[0]==ident;self.bound=None
            return state if state==b'S' else b'M' if lost or state==b'Y' else state
        c=self.contexts[self.focus];self.explained=time.monotonic()
        try:
            if not self.bus.emit_signal(c['sender'],self.focus,'org.fcitx.Fcitx.InputContext1','CommitString',self.GLib.Variant('(s)',(text,))):return b'N'
            self.bus.flush_sync(None)
        except self.GLib.Error:self.bound=None;return b'U'
        # Y here means handed over. The caller then waits in landed() until the application has taken it.
        return b'Y'
    def settled(self,then):
        # What applications said before this moment is already on the bus. Its answer comes back behind those messages,
        # so a focus change that has happened is known before a target is chosen or used.
        def after(bus,result):
            try:bus.call_finish(result)
            except self.GLib.Error:pass
            self.GLib.idle_add(then,priority=self.GLib.PRIORITY_DEFAULT_IDLE)
        self.bus.call('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','GetId',None,None,0,1000,None,after)
    def own(self):
        # GTK watches the unique bus owner. Merely returning the two well-known names leaves
        # clients attached to the old owner and ordinary letters bypass both input methods.
        # Do not close the process-wide session connection used by other components.
        if self.active:return True
        G=self.Gio
        address=G.dbus_address_get_for_bus_sync(G.BusType.SESSION,None)
        flags=G.DBusConnectionFlags.AUTHENTICATION_CLIENT|G.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        self.bus=G.DBusConnection.new_for_address_sync(address,flags,None,None)
        try:
            self.root=self.bus.register_object(ROOT,self.method,self.call,None,None)
            for name in NAMES:
                result=self.bus.call_sync('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','RequestName',
                    self.GLib.Variant('(su)',(name,4)),None,0,1500,None).unpack()[0]
                if result not in (1,4):return False
            self.active=True
            if self.position and (not self.position.link or self.position.link.is_closed()):
                self.close_position()
            if not self.position:
                self.position=DesktopCaret(self.session,self.Gio,self.GLib)
                self.position.resume,self.resume=self.resume,None
                self.position.start()
            return True
        finally:
            if not self.active:self.release()
    def close_position(self):
        if self.position:
            self.position.close()
            self.position=None
    def release(self,keep_position=False):
        self.resume=self.position.hint() if not keep_position and self.location() else None
        self.active=False;self.bound=None;self.land(b'U')
        if not keep_position or not self.position or not self.position.link or self.position.link.is_closed():
            self.close_position()
        if self.bus==self.session:return
        previous=self.bus
        try:
            for token in self.watches.values():self.Gio.bus_unwatch_name(token)
            self.watches.clear()
            for path in list(self.contexts):self.drop(path)
            if self.root is not None:previous.unregister_object(self.root)
        finally:
            self.root=None;self.bus=self.session
            if not previous.is_closed():previous.close_sync(None)
class Switch:
    """Exactly one input method answers at a time: Windows while connected, otherwise Fcitx 5."""
    def __init__(self,service,stop,start,verify=None):
        self.service,self.stop,self.start,self.verify=service,stop,start,verify
    def windows(self):
        if self.service.active:return b'Y'
        self.stop()
        try:
            return b'Y' if self.service.own() else b'N'
        finally:
            if not self.service.active:self.start()
    def linux(self,selected=False):
        if self.service.active:
            # During a live toggle remember only the focus event's object ID.
            # No geometry is queried in Linux mode. Close the subscription on
            # disconnect, including when the client last selected Linux.
            try:
                if selected:self.service.release(keep_position=True)
                else:self.service.release()
            finally:self.start()
        elif selected and self.verify:self.start()
        elif not selected:self.service.close_position()
        # A lost channel should restore the daemon, never change the user's language.
        if selected and self.verify:return self.verify()
        return b'Y'
def readn(s,n):
    b=bytearray()
    while len(b)<n:
        part=s.recv(n-len(b))
        if not part:raise EOFError()
        b.extend(part)
    return bytes(b)
def serve_one(s,k,act,quiet=45):
    s.settimeout(5)
    a=readn(s,32);b=os.urandom(32);session=a+b
    s.sendall(b+mac(k,b'ime-guest'+session))
    seq=0
    # Windows asks for the caret at least every 15 seconds. Silence means it is gone, asleep or frozen.
    while True:
        s.settimeout(quiet)
        head=readn(s,3);s.settimeout(5);size=struct.unpack('!H',head[1:])[0]
        if size>LIMIT:raise ValueError()
        body=readn(s,size);seq+=1;stamp=struct.pack('!I',seq)
        if not hmac.compare_digest(readn(s,32),mac(k,b'ime-host'+session+stamp+head+body)):raise ValueError()
        status,rect=act(head[:1],body)
        reply=status+struct.pack('!4i',*rect)
        s.sendall(reply+mac(k,b'ime-done'+session+stamp+reply))
def actions(service,switch,run):
    here=lambda state:(state,service.caret()[1])
    def act(cmd,body):
        # Changing over waits for the other input method to leave, so it may take a few seconds.
        if cmd==b'W':
            if body!=PROTOCOL:return b'N',(0,0,0,0)
            return run(lambda:(b'2' if switch.windows()==b'Y' else b'N',(0,0,0,0)),12)
        if cmd==b'L':return run(lambda:(switch.linux(True),(0,0,0,0)),12)
        if cmd==b'C':
            # Only a position request asks for geometry.
            def snapshot():
                return service.location() or service.caret()
            ticket=run(snapshot)
            if not isinstance(ticket,Location):return ticket
            rect=ticket.reader.read(ticket.owner,ticket.target)
            return run(lambda:service.refresh(ticket,rect))
        if (cmd==b'B' and len(body)==4) or (cmd==b'T' and len(body)>4):
            # A first composition can precede the next caret poll. Check only
            # the role on the socket thread. Never infer a destination or an
            # acknowledgement here, and never retry a commit.
            ticket=run(service.location,settled=service.settled)
            if ticket is not None and not isinstance(ticket,Location):return ticket
            result=ticket.reader.read(ticket.owner,ticket.target,False) if ticket else None
            text=body[4:].decode('utf8')
            def deliver():
                if not service.check(ticket,result):
                    service.bound=None
                    return here(b'S' if service.caret()[0]==b'S' else b'M')
                return here(service.begin(body) if cmd==b'B' else service.commit(body[:4],text))
            return run(deliver,settled=service.settled,landed=service.landed if cmd==b'T' else None)
        raise ValueError()
    return act
def runner(GLib):
    """Runs one step on the main loop. N means it did not happen. U means nobody can tell."""
    def run(fn,limit=3,settled=None,landed=None):
        lock=threading.Lock();done=threading.Event();out=[];state=['waiting']
        def step():
            with lock:
                if state[0]!='waiting':return False
                state[0]='begun'
            try:result=fn()
            except Exception:result=(b'N',(0,0,0,0)) if landed is None else (b'U',(0,0,0,0))
            def finish(reply):out.append(reply);done.set()
            if landed and result[0]==b'Y':landed(finish)
            else:finish(result)
            return False
        GLib.idle_add((lambda:settled(step) and False) if settled else step,priority=GLib.PRIORITY_HIGH)
        done.wait(limit)
        with lock:
            if out:return out[0]
            begun=state[0]=='begun';state[0]='given up'
        return (b'U' if begun else b'N'),(0,0,0,0)
    return run
def listen(server,k,act,lost):
    while True:
        s,_=server.accept()
        with s:
            try:serve_one(s,k,act)
            except Exception:pass
        # Whatever was being composed belongs to the lost connection. It is not picked up again.
        lost()
def pairing():
    q=re.search(rb'KEY=bytes.fromhex\("([0-9a-f]{64})"\)',(BASE/'bridge.py').read_bytes())
    if not q:raise ValueError('pair')
    return mac(bytes.fromhex(q[1].decode()),b'cvm/ime/1')
def fcitx(*args):
    try:subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=6)
    except (OSError,subprocess.SubprocessError):pass
def activate_fcitx(control,limit=2.5):
    """Activate the configured input method only after the application has a focus context."""
    until=time.monotonic()+limit
    asked=False
    while time.monotonic()<until:
        state=control('State')
        if state==2:return b'F'
        if state==1 and not asked:
            control('Activate');asked=True
        time.sleep(.05)
    return b'N'
def system_switch(service):
    bus,Gio,GLib=service.session,service.Gio,service.GLib
    def running():
        return bus.call_sync('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','NameHasOwner',
            GLib.Variant('(s)',(NAMES[0],)),None,0,500,None).unpack()[0]
    def stop():
        if not running():return
        fcitx('fcitx5-remote','--check','-e')
        for _ in range(30):
            if not running():return
            GLib.usleep(50000)
    def start():
        if not running():fcitx('fcitx5','-d')
    def control(op):
        try:
            result=bus.call_sync(NAMES[0],'/controller','org.fcitx.Fcitx.Controller1',op,None,None,
                Gio.DBusCallFlags.NO_AUTO_START,400,None).unpack()
            if op=='State':return result[0]
        except GLib.Error:return None
    return Switch(service,stop,start,lambda:activate_fcitx(control))
def main():
    if os.getuid()==0:return
    from gi.repository import Gio,GLib
    bus=Gio.bus_get_sync(Gio.BusType.SESSION,None)
    service=Service(bus,Gio,GLib)
    switch=system_switch(service)
    run=runner(GLib)
    pair=pairing()
    server=socket.socket(socket.AF_VSOCK,socket.SOCK_STREAM)
    server.bind((socket.VMADDR_CID_ANY,PORT));server.listen(1)
    threading.Thread(target=listen,args=(server,pair,actions(service,switch,run),
        lambda:run(lambda:(switch.linux(),(0,0,0,0)),12)),daemon=True).start()
    loop=GLib.MainLoop()
    for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):GLib.unix_signal_add(GLib.PRIORITY_HIGH,sig,lambda *_:loop.quit())
    try:loop.run()
    finally:switch.linux()
if __name__=='__main__' and sys.argv[1:]==['--start']:main()
