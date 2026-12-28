"""No real clipboard, guest, user session or network required."""
import sys, tempfile, unittest, uuid, runpy, time, types
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent
HF=ROOT/"src/Claude-HostFiles"
sys.path.insert(0,str(HF))


class Paste(unittest.TestCase):
    def setUp(self):
        self.temp=Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        self.target=self.temp/"Claude-HostFiles/clipboard/paste_host.py"
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes((HF/"clipboard/paste_host.py").read_bytes())
        identity=self.temp/"Claude-HyperV/state/WS.id"
        identity.parent.mkdir(parents=True)
        identity.write_text(str(uuid.uuid4()))
        self.app=types.SimpleNamespace(**runpy.run_path(str(self.target)))

    def test_window_activation_wakes_only_the_bound_helper_and_never_requests_content(self):
        import ctypes as c
        from ctypes import wintypes as t
        from unittest.mock import Mock
        kernel=self.app.k
        kernel.CreateEventW.restype=kernel.OpenEventW.restype=t.HANDLE
        stopped=t.HANDLE(kernel.CreateEventW(None,True,False,None))
        self.assertTrue(stopped)
        self.addCleanup(kernel.CloseHandle,stopped)
        # Isolate our named events from any running viewer.
        viewer=0x40000000 | (uuid.uuid4().int & 0x3fffffff)
        api=Mock()
        api.GetClipboardData.side_effect=AssertionError('no data without Ctrl+V')
        with patch.dict(self.app.focus_pulse.__globals__,u=api):
            with self.app.focus_pulse(viewer) as pulse:
                self.assertTrue(pulse)
                opened=t.HANDLE(kernel.OpenEventW(2,False,'Local\\CvmPasteFocus-'+str(viewer)))
                self.assertTrue(opened)
                try:
                    self.assertTrue(kernel.SetEvent(opened))
                    self.assertTrue(self.app.await_route(stopped,pulse))
                    self.assertEqual(258,kernel.WaitForSingleObject(pulse,0))
                    self.assertTrue(kernel.SetEvent(opened))
                    self.assertTrue(kernel.SetEvent(stopped))
                    self.assertFalse(self.app.await_route(stopped,pulse))
                finally:kernel.CloseHandle(opened)
            self.assertFalse(kernel.OpenEventW(2,False,'Local\\CvmPasteFocus-'+str(viewer)))
            self.assertFalse(self.app.await_route(stopped,None))
            self.assertEqual([],api.mock_calls)

    def test_format_decision(self):
        for formats,expected in (([13],"text"),([13,8,17],"mixed-text"),([15,13,8],"files"),
                                 ([17],"image"),([8],"image"),([self.app.PNG],"image"),([],"none")):
            with self.subTest(formats=formats):
                self.assertEqual(expected,self.app.select_format(set(formats).__contains__))

    def test_mixed_web_choice_has_no_payload_access_until_a_valid_paste(self):
        from unittest.mock import Mock
        app=self.app
        typeset={13,app.PNG,app.HTML}
        with patch.object(app.u,"GetClipboardData",side_effect=AssertionError("early read")):
            self.assertEqual("web-mixed",app.select_format(typeset.__contains__))
            for item in app.OFFICE:
                self.assertEqual("mixed-text",app.select_format((typeset|{item}).__contains__))
            self.assertEqual("files",app.select_format((typeset|{15}).__contains__))
            self.assertEqual("web-mixed",app.hotkey_route("web-mixed",True,True,True,6,6))
            self.assertIsNone(app.hotkey_route("web-mixed",True,True,True,6,7))
            self.assertIsNone(app.clipboard_frame(lambda:False))

    def test_fragment_uses_utf8_offsets_and_no_active_content(self):
        fn=self.app.web_image
        def html(x):
            return ("前文<!--StartFragment-->"+x+"<!--EndFragment-->后文").encode()
        img='<img alt="图片" src="https://example.invalid/photo.png">'
        self.assertTrue(fn(html("<a>"+img+"</a>")))
        self.assertTrue(fn(html("<p>  "+img+" </p>")))
        for part in ["<script>"+img+"</script>",img+"标题",img+img,
                     "<table><td>"+img+"</td></table>", "<img", "<img>","<svg>"+img+"</svg>","",img+"\0"]:
            with self.subTest(part=part):self.assertFalse(fn(html(part)))
        header=b"Version:1.0\r\nStartFragment:%010d\r\nEndFragment:%010d\r\n"
        lead="段落".encode()
        pos=len(header%(0,0))+len(lead)
        self.assertTrue(fn(header%(pos,pos+len(img.encode()))+lead+img.encode()+lead))
        self.assertFalse(fn(header%(842,1)+html(img)))
        self.assertFalse(fn(b"x"*(self.app.MAX_HTML+1)+html(img)))
        self.assertFalse(fn(b"<!--StartFragment-->\xff<!--EndFragment-->"))

    def test_mixed_web_reads_one_selected_payload_under_same_lock(self):
        import ctypes,io
        from PIL import Image
        from unittest.mock import Mock
        app=self.app
        guest=types.SimpleNamespace(**runpy.run_path(str(HF/"clipboard/ctrl_v.py")))
        p=io.BytesIO()
        Image.new('RGB',(3,2)).save(p,format='PNG')
        for image in (True,False):
            markup=b'<img src="file:///never-read">' if image else b'<p>text</p>'
            payloads={app.HTML:b"<!--StartFragment-->"+markup+b"<!--EndFragment-->\0",
                      app.PNG:p.getvalue(),13:"活动安排\r\n周三\0".encode("utf-16-le")}
            buffers={k:ctypes.create_string_buffer(v) for k,v in payloads.items()}
            user,kernel=Mock(),Mock()
            user.IsClipboardFormatAvailable.side_effect=payloads.__contains__
            user.GetClipboardData.side_effect=lambda key:key
            kernel.GlobalSize.side_effect=lambda h:len(payloads[h.value])
            kernel.GlobalLock.side_effect=lambda h:ctypes.addressof(buffers[h.value])
            with patch.dict(app.clipboard_frame.__globals__,u=user,k=kernel):
                packet=app.clipboard_frame(lambda:True)
            self.assertEqual([app.HTML,app.PNG if image else 13],[x.args[0] for x in user.GetClipboardData.call_args_list])
            user.CloseClipboard.assert_called_once()
            data,files=guest.unpack(packet)
            self.assertFalse(files)
            if image:self.assertTrue(data.startswith(b'\x89PNG'))
            else:self.assertEqual(data,"活动安排\n周三")
        for bad in (b'T',b'T\x80',b'Tabc\x00def',b'T'+b'a'*262145):
            with self.assertRaises(ValueError):guest.unpack(bad)

    def test_active_probe_retries_empty_only(self):
        probe=self.app.probe_receiver
        packets=[]
        def ping(body):
            packets.append(body)
            return "ready" if len(packets)==3 else "unavailable"
        self.assertEqual("ready",probe(ping,lambda:True,lambda delay:False))
        self.assertEqual([None]*3,packets)
        self.assertEqual("stopped",probe(ping,lambda:False,lambda delay:False))
        self.assertEqual(3,len(packets))
        blocked=[]
        self.assertEqual("unavailable",probe(lambda body: blocked.append(body) or "unavailable",lambda:True,lambda delay:False))
        self.assertTrue(1<len(blocked)<=10)

    def test_only_bound_hotkey_one_path(self):
        route=self.app.hotkey_route
        self.assertEqual("files",route("files",True,True,True,33,33))
        self.assertEqual("image",route("image",True,True,True,33,33))
        for values in (("files",False,True,True,33,33),("image",True,False,True,33,33),
                       ("files",True,True,False,33,33),("files",True,True,True,33,42),
                       ("mixed-text",True,True,True,33,33),("text",True,True,True,33,33)):
            self.assertIsNone(route(*values))

    def test_busy_then_ready_text_reads_only_once_after_same_sequence(self):
        import ctypes
        from unittest.mock import Mock
        body=("中文试粘\r\n下一行\0").encode("utf-16-le")
        buf=ctypes.create_string_buffer(body)
        user=Mock()
        user.GetClipboardSequenceNumber.return_value=14
        user.IsClipboardFormatAvailable.side_effect=lambda kind:kind==13
        user.OpenClipboard.side_effect=[0,0,1]
        user.GetClipboardData.return_value=19
        kernel=Mock()
        kernel.GlobalSize.return_value=len(body)
        kernel.GlobalLock.return_value=ctypes.addressof(buf)
        with patch.dict(self.app.text_once.__globals__,u=user,k=kernel,foreground=lambda pid:True):
            got=self.app.text_once(17)
        self.assertEqual("中文试粘\n下一行".encode(),got)
        user.GetClipboardData.assert_called_once_with(13)
        user.CloseClipboard.assert_called_once()

    def test_busy_clipboard_changing_or_losing_focus_must_not_read_next_item(self):
        from unittest.mock import Mock
        for lose_focus in (False,True):
            user=Mock()
            status=dict(focused=True,seq=41)
            def busy(_):
                if lose_focus:status["focused"]=False
                else:status["seq"]+=1
                return False
            user.GetClipboardSequenceNumber.side_effect=lambda:status["seq"]
            user.IsClipboardFormatAvailable.side_effect=lambda kind:kind==13
            user.OpenClipboard.side_effect=busy
            with patch.dict(self.app.text_once.__globals__,u=user,foreground=lambda pid:status["focused"]):
                self.assertIsNone(self.app.text_once(17))
            self.assertEqual(1,user.OpenClipboard.call_count)
            user.GetClipboardData.assert_not_called()

    def test_attachments_one_press_busy_then_ready_stays_bound_to_original_focus(self):
        import os,ctypes,contextlib
        from unittest.mock import Mock
        from PIL import Image
        import io
        fixture=io.BytesIO()
        Image.new("RGB",(2,3),color=(200,120,64)).save(fixture,format="PNG")
        payload=fixture.getvalue()
        buf=ctypes.create_string_buffer(payload)
        (self.target.parent.parent/"pair.bin").write_bytes(os.urandom(32))
        for race in ("available","changed","focus","busy","failed-ack"):
            with self.subTest(race=race):
                user=Mock()
                kernel=Mock()
                # The loop turns once, then the viewer has closed. A longer pause between two sends does not end it.
                turns=iter((258,0))
                kernel.WaitForSingleObject.side_effect=lambda process,ms:258 if ms>=100 else next(turns)
                kernel.CreateMutexW.return_value=1
                kernel.CreateEventW.return_value=0  # exercise the original timer path
                kernel.GlobalSize.return_value=len(payload)
                kernel.GlobalLock.return_value=ctypes.addressof(buf)
                state={"focus":True,"seq":14,"attempts":0,"registered":False}
                user.GetClipboardSequenceNumber.side_effect=lambda:state["seq"]
                user.IsClipboardFormatAvailable.side_effect=lambda k:k==self.app.PNG
                def register(*args):
                    state["registered"]=True
                    return True
                def unregister(*args):state["registered"]=False
                user.RegisterHotKey.side_effect=register
                user.UnregisterHotKey.side_effect=unregister
                def attempt(_):
                    state["attempts"]+=1
                    if race=="changed":state["seq"]=15
                    if race=="focus":state["focus"]=False
                    return race!="busy" and state["attempts"]>1
                user.OpenClipboard.side_effect=attempt
                user.GetClipboardData.return_value=5
                def message(pointer,*args):
                    if pointer._obj.wParam:return False
                    pointer._obj.wParam=74
                    return True
                user.PeekMessageW.side_effect=message
                user.GetAsyncKeyState.return_value=0
                frames=[];calls=[]
                def send(key,get):
                    calls.append(state["registered"])
                    # The answers of attach_send: "unavailable" only means that no content was asked for yet.
                    try:body=get()
                    except OSError:return "unreadable"
                    if body is None:return "changed"
                    frames.append(body)
                    return "failed" if race=="failed-ack" else "paste-key"
                ctypes.set_last_error(0)
                with patch.dict(self.app.attachments.__globals__,k=kernel,u=user,probe_thread=lambda *a:None,
                                normal_access=contextlib.nullcontext,foreground=lambda pid:state["focus"],attach_send=send):
                    self.app.attachments(17,1)
                self.assertEqual([False],calls,"release foreground shortcut before waiting for a reply")
                self.assertFalse(state["registered"])
                self.assertLessEqual(state["attempts"],7)
                if race in ("available","failed-ack"):
                    self.assertEqual(1,len(frames))
                    self.assertTrue(frames[0].startswith(b"I\x89PNG"))
                    self.assertEqual(1,user.GetClipboardData.call_count)
                else:
                    self.assertFalse(frames)
                    user.GetClipboardData.assert_not_called()
                self.assertNotIn("中文",self.target.with_name("paste-route.txt").read_text())

    def test_explicit_drop_to_foreground_viewer_original_bytes_no_clipboard(self):
        import os,queue,threading
        from unittest.mock import Mock
        guest=types.SimpleNamespace(**runpy.run_path(str(HF/"clipboard/ctrl_v.py")))
        pair=os.urandom(32)
        (self.target.parent.parent/"pair.bin").write_bytes(pair)
        files={"统计 01.pdf":b"%PDF-1.4\nsynthetic content","星月.svg":b'<svg xmlns="http://www.w3.org/2000/svg"/>'}
        paths=[]
        for name,body in files.items():
            item=self.temp/name
            item.write_bytes(body)
            paths.append(str(item))
        calls=[];received=[]
        class End:
            def __init__(self):self.inbox=queue.Queue()
            def sendall(self,b):
                for n in b:self.other.inbox.put(bytes([n]))
            def recv(self,n):return self.inbox.get(timeout=2)
        def wire(key,get):
            a=End();b=End();a.other=b;b.other=a
            secret=guest.tag(pair,b"cvm/attachment/1")
            def accept(pid,info):
                received.append((pid,info))
                return b"K"
            t=threading.Thread(target=guest.receive_attachment,args=(b,secret,lambda:228,accept))
            t.start()
            try:return self.app.attachment_exchange(a,key,get)
            finally:t.join(3)
        never=Mock(side_effect=AssertionError("must not read the clipboard"))
        with patch.dict(self.app.file_frame.__globals__,foreground=lambda p:p==34,
                        clipboard_frame=never,attach_send=wire):
            self.assertEqual("focus-lost",self.app.drop_once(35,paths))
            self.assertFalse(received)
            self.assertEqual("paste-key",self.app.drop_once(34,paths))
        self.assertEqual([(228,(None,list(files.items())))],received)
        never.assert_not_called()
        # One authenticated delivery, including the mixed-web text path.
        msg="中文文字与图标"
        self.assertEqual("paste-key",wire(guest.tag(pair,b"cvm/attachment/1"),lambda:b"T"+msg.encode("utf8")))
        self.assertEqual(received[-1],(228,(msg,[])))
        self.assertEqual(len(received),2)

    def test_guest_mixed_text_mime_types_and_only_expire_owned_selection(self):
        from unittest.mock import Mock
        guest=types.SimpleNamespace(**runpy.run_path(str(HF/"clipboard/ctrl_v.py")))
        selection=guest.Selection.__new__(guest.Selection)
        selection.g=Mock()
        selection.clip=selection.get=selection.clear=None
        body="中文测试".encode()
        first=selection.publish(b"UTF8_STRING",body)
        self.assertEqual([x.target for x in first[1]],[b"UTF8_STRING",b"text/plain;charset=utf-8",b"text/plain"])
        self.assertEqual(body,first[0])
        second=selection.publish(b"image/png",b"second")
        self.assertEqual(len(second[1]),1)
        selection.expire(first)
        selection.g.gtk_clipboard_clear.assert_not_called()
        selection.expire(second)
        selection.g.gtk_clipboard_clear.assert_called_once()

    def test_manual_attachment_channel_rejects_arbitrary_parent_and_elevated_ui(self):
        import io
        from unittest.mock import Mock
        for elevated,bad_owner,caller in ((True,False,25),(False,True,25),(False,False,44)):
            shell=Mock()
            shell.IsUserAnAdmin.return_value=elevated
            identity=Mock(side_effect=ValueError() if bad_owner else lambda pid:pid)
            send=Mock(return_value='paste-key')
            with patch.dict(self.app.drop_once.__globals__,owner=identity,shell=shell,drop_once=send,k=Mock()):
                stream=io.BytesIO(b'["sample.pdf"]')
                self.assertEqual("refused",self.app.drop_request(44,caller,stream))
                self.assertEqual(0,stream.tell())
                send.assert_not_called()
    def test_changed_between_two_polls_cannot_deliver_a_different_file(self):
        import ctypes, os
        from unittest.mock import Mock
        (self.target.parent.parent/"pair.bin").write_bytes(os.urandom(32))
        user=Mock()
        kernel=Mock()
        kernel.WaitForSingleObject.side_effect=[258,258,0]
        kernel.CreateEventW.return_value=0
        kernel.CreateMutexW.return_value=1
        state={"seq":22,"pass":0}
        user.GetClipboardSequenceNumber.side_effect=lambda:state["seq"]
        user.IsClipboardFormatAvailable.side_effect=lambda k:k==15
        user.GetAsyncKeyState.return_value=0
        def peek(pointer,*args):
            state["pass"]+=1
            if state["pass"]==1:
                state["seq"]=23
                return False
            if state["pass"]==2:
                pointer._obj.wParam=74
                return True
            return False
        user.PeekMessageW.side_effect=peek
        send=Mock(return_value="failed")
        ctypes.set_last_error(0)
        with patch.dict(self.app.attachments.__globals__,k=kernel,u=user,probe_thread=lambda *a:None,
                        foreground=lambda pid:True,attach_send=send):
            self.app.attachments(17,1)
        send.assert_not_called()
        user.OpenClipboard.assert_not_called()
        self.assertIn("changed",self.target.with_name("paste-route.txt").read_text())

    def test_query_handle_closed_on_path_mismatch(self):
        from unittest.mock import Mock
        kernel=Mock()
        kernel.OpenProcess.return_value=101
        kernel.QueryFullProcessImageNameW.return_value=False
        with patch.dict(self.app.owner.__globals__,k=kernel):
            with self.assertRaises(ValueError):
                self.app.owner(77,wait=False)
        kernel.OpenProcess.assert_called_once_with(0x1000,False,77)
        kernel.CloseHandle.assert_called_once()

    def test_picker_explicit_request_accepts_one_list_only(self):
        import io
        from unittest.mock import Mock
        send=Mock(return_value='paste-key')
        shell=Mock();shell.IsUserAnAdmin.return_value=False
        with patch.dict(self.app.drop_once.__globals__,owner=lambda p,wait:p,shell=shell,drop_once=send,k=Mock()):
            self.assertEqual("paste-key",self.app.drop_request(44,25,io.BytesIO(b'["file.pdf"]')))
            send.assert_called_once_with(44,["file.pdf"])
            self.assertEqual("refused",self.app.drop_request(44,25,io.BytesIO(b'["file.pdf"][]')))
            self.assertEqual("refused",self.app.drop_request(44,25,io.BytesIO(b' '*66000+b'["file.pdf"]')))
            self.assertEqual(1,send.call_count)
