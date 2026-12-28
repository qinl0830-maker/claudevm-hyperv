"""Decode generated test patterns only. An optional local FFmpeg pair exercises all four containers."""
import base64
import io
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from test_collab import Base, ROOT, f, HF
import video_review as video
import wire


class Video(Base):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, CVM_STRICT="0"))
        self.enterContext(patch.dict(f._mode,clear=True))
        self.src=self.projects/"片子"
        self.src.mkdir()

    def ask(self,file="片子/demo.mp4",**opts):
        return self.call("review_video",path=file,**opts)

    def test_rejects_links_sensitive_and_nonlocal_before_decoder(self):
        with patch.object(video, "engines", side_effect=AssertionError):
            for loc in ("https://invalid.invalid/sample.mp4",r"\\invalid.invalid\demo\test.mkv",
                        "片子/../demo.mp4","片子/.ssh/a.mp4","片子/Cookies","片子/foo.m3u8",
                        str(self.base/"internal.mp4"), str(f.VM/"x.webm"), str(self.src/"x.mp4:stream")):
                with self.subTest(loc=loc), self.assertRaises((ValueError,OSError)):
                    self.ask(loc)
            p=self.src/"track.mkv"; p.write_bytes(b"foo")
            os.link(p,self.src/"alias.mkv")
            with self.assertRaises((ValueError,OSError)):
                self.ask("片子/alias.mkv")

    def test_strict_rejects_unshared(self):
        other = self.outside/"片子.mov"
        other.write_bytes(b"video")
        with patch.dict(os.environ,CVM_STRICT="1"),patch.object(video, "engines", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                self.ask(str(other))

    def test_never_starts_tools_from_the_project(self):
        for exe in ("ffmpeg.exe","ffprobe.exe"):
            (self.src/exe).write_bytes(b"fixture")
        with patch.dict(os.environ,CVM_FFMPEG_DIR=str(self.src),ProgramFiles="", **{"ProgramFiles(x86)":""}), \
                patch.object(video.offline,"_everywhere",return_value=[str(self.src),"."]):
            with self.assertRaisesRegex(ValueError,"FFmpeg"):
                video.engines()

    def test_owner_can_choose_clear_and_detect_same_size_replacement(self):
        import owner_desk
        tool,probe=self.outside/"ffmpeg.exe",self.outside/"ffprobe.exe"
        tool.write_bytes(b"MZ mock")
        with patch.object(video,"run",side_effect=AssertionError("settings must never execute a selection")):
            with self.assertRaises(ValueError):
                owner_desk.handle(dict(action="video-pick",path=str(tool)))
            probe.write_bytes(b"MZ test")
            for invalid in (self.src/"ffmpeg.exe",probe,self.base/"ffmpeg.exe"):
                with self.assertRaises(ValueError):
                    owner_desk.handle(dict(action="video-pick",path=str(invalid)))
            self.assertTrue(owner_desk.handle(dict(action="video-pick",path=str(tool)))["video_set"])
            self.assertEqual((tool,probe),video.engines())
            ns=probe.stat().st_mtime_ns
            probe.write_bytes(b"MZ edit")
            os.utime(probe,ns=(ns,ns))
            with self.assertRaises(f.access.Refusal) as refusal:
                video.engines()
            self.assertEqual("video-tool-changed",refusal.exception.code)
            self.assertFalse(owner_desk.handle(dict(action="video-reset"))["video_set"])
            self.assertFalse(video.owner_file().exists())

    def test_strict_mode_ignores_owner_choice(self):
        tool,probe=self.outside/"ffmpeg.exe",self.outside/"ffprobe.exe"
        for p in (tool,probe):p.write_bytes(b"MZ test")
        video.select_on_windows(tool)
        with patch.dict(os.environ,CVM_STRICT="1",ProgramFiles="",**{"ProgramFiles(x86)":""}), \
                patch.dict(f._mode,clear=True),patch.object(video.offline,"_paths",return_value=[]):
            with self.assertRaises(ValueError):
                video.select_on_windows(tool)
            with self.assertRaises(f.access.Refusal):
                video.engines()

    def test_limits_and_options(self):
        for value in (-1,float("nan"),float("inf"),"0",True,None):
            with self.subTest(value=value),self.assertRaises(ValueError):
                video.number(value)
        for options in (dict(count=20),dict(count=-1),dict(count=True),dict(action="exec")):
            with self.assertRaises(ValueError):
                self.ask(**options)
        for ext in video.FORMATS:
            opts=video.source(Path("sample"+ext))
            self.assertEqual("file",opts[opts.index("-protocol_whitelist")+1])
            self.assertIn(opts[opts.index("-f")+1],("matroska","mov"))
        self.assertAlmostEqual(29.97003,video.rate(dict(avg_frame_rate="30000/1001")))
        self.assertEqual(24,video.rate(dict(avg_frame_rate="0/0",r_frame_rate="24/1")))

    def test_timeout(self):
        with self.assertRaisesRegex(ValueError,"超时"):
            video.run(Path("nowhere"),[],time.monotonic()-1)

    def test_montage_places_a_label_on_each_frame(self):
        tile=Image.new("RGB",(640,360),(170,170,170))
        table=video.montage([(tile,i/2,b"") for i in range(4)])
        self.assertEqual((1295,735),table.size)
        for x in (5,650):
            for y in (5,370):
                stamp=table.crop((x+6,y+6,x+116,y+38)).convert("L")
                self.assertLess(stamp.getextrema()[0],60)
                self.assertGreater(stamp.getextrema()[1],218)
                self.assertEqual(tile.getpixel((1,1)),table.getpixel((x+20,y+200)))


class Decode(Base):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ,CVM_STRICT="0"))
        self.enterContext(patch.dict(f._mode,clear=True))
        self.src=self.projects/"视频样片"
        self.src.mkdir()
        try:self.ffmpeg,self.probe=video.engines()
        except f.access.Refusal:
            if os.environ.get("CVM_FFMPEG_DIR"):raise
            self.skipTest("needs a local FFmpeg and FFprobe pair")

    def clip(self,ext,audio=False,size="640x360"):
        p=self.src/("账号 试片"+ext)
        opts=["-nostdin","-v","error","-f","lavfi","-i","testsrc2=size="+size+":rate=10:duration=2"]
        if audio:
            opts+=["-f","lavfi","-i","sine=frequency=800:duration=2","-c:a","aac"]
        if ext==".webm":opts+=["-c:v","libvpx-vp9","-deadline","realtime","-cpu-used","8"]
        else:opts+=["-c:v","mpeg4","-q:v","3"]
        opts+=["-threads","2",str(p)]
        video.run(self.ffmpeg,opts,time.monotonic()+20)
        return p

    def read(self,p,**a):
        return self.call("review_video",path=p.relative_to(self.projects).as_posix(),**a)

    def test_real_owner_selection_without_environment(self):
        import owner_desk
        clip=self.clip(".mp4")
        with patch.dict(os.environ,CVM_FFMPEG_DIR=""),patch.object(video.offline,"_everywhere",return_value=[]):
            self.assertTrue(owner_desk.handle(dict(action="video-pick",path=str(self.ffmpeg)))["video_set"])
            self.assertEqual((self.ffmpeg,self.probe),video.engines())
            row=self.read(clip,action="frame",time_sec=.5)
            self.assertEqual((640,360),(row["image_width"],row["image_height"]))
            self.assertFalse(owner_desk.handle(dict(action="video-reset"))["video_set"])

    def test_metadata_and_first_frame_for_all_containers(self):
        for ext in (".mp4",".mov",".webm",".mkv"):
            with self.subTest(ext=ext):
                p=self.clip(ext,ext==".mp4")
                raw=p.read_bytes()
                meta=self.read(p)
                self.assertAlmostEqual(meta["duration_sec"],2,delta=.1)
                self.assertEqual((640,360,10),(meta["width"],meta["height"],meta["fps"]))
                if ext==".mp4":
                    self.assertEqual(1,len(meta["audio"]))
                    self.assertTrue(-22<meta["peak_dbfs"]<-12)
                else:
                    self.assertEqual([],meta["audio"])
                    self.assertIsNone(meta["peak_dbfs"])
                item=self.read(p,action="frame",time_sec=.681)
                self.assertAlmostEqual(.7,item["frames_sec"][0],places=2)
                with Image.open(io.BytesIO(base64.b64decode(item["image"]))) as image:
                    self.assertEqual((640,360),image.size)
                self.assertEqual(p.read_bytes(),raw)

    def test_segment_and_single_frame(self):
        p=self.clip(".mov",size="1920x1080")
        data=self.read(p,action="sheet",count=6,start_sec=.2,end_sec=1.4)
        self.assertEqual([.3,.5,.7,.9,1.1,1.3],data["frames_sec"])
        self.assertLess(len(json.dumps(data)),4*1024*1024)
        full=self.read(p,action="frame",time_sec=.9)
        self.assertEqual((1920,1080),(full["image_width"],full["image_height"]))
        self.assertEqual([.9],full["frames_sec"])
        for n,report in (("contact",data),("frame",full)):
            buf=base64.b64decode(report["image"])
            if dest:=os.environ.get("CVM_VIDEO_TEST_OUT"):
                out=Path(dest)
                if out.is_absolute() and out==Path(os.environ["TMP"]).resolve().parent:
                    with (out/("video_"+n+".jpg")).open("xb") as writer:writer.write(buf)
        for args in (dict(action="frame"),dict(action="frame",time_sec=20),
                     dict(action="sheet",start_sec=1,end_sec=0),dict(action="sheet",end_sec=3)):
            with self.assertRaises(ValueError):self.read(p,**args)

    def test_renamed_nonvideo_is_not_a_playlist(self):
        item=self.src/"bad.mp4"
        item.write_bytes(b"#EXTM3U\nnot-a-video\n")
        with self.assertRaisesRegex(ValueError,"视频"):
            self.read(item)

    def test_portrait_multiple_audio_tracks_and_large_local_source(self):
        p=self.src/"竖屏.mkv"
        video.run(self.ffmpeg,["-nostdin","-v","error","-f","lavfi","-i","testsrc2=size=1080x1920:rate=5:duration=3",
                                "-f","lavfi","-i","sine=duration=3","-f","lavfi","-i","sine=duration=3,volume=0.5",
                                "-map","0:v","-map","1:a","-map","2:a","-c:a","pcm_s16le","-c:v","rawvideo","-threads","1",str(p)],
                  time.monotonic()+20)
        self.assertGreater(p.stat().st_size,32*1024*1024)
        meta=self.read(p)
        self.assertEqual((1080,1920),(meta["width"],meta["height"]))
        self.assertEqual(2,len(meta["audio"]))
        self.assertAlmostEqual(6,meta["peak_dbfs"]-meta["audio"][1]["peak_dbfs"],delta=.25)
        self.assertEqual([2.8],self.read(p,action="frame",time_sec=2.95)["frames_sec"])

    def test_lost_permission_withholds_result(self):
        p=self.clip(".mkv")
        probe=video.describe
        def revoke(*args):
            meta=probe(*args)
            self.denied=patch.object(video.f,"check",side_effect=PermissionError())
            self.enterContext(self.denied)
            return meta
        with patch.object(video,"describe",side_effect=revoke), self.assertRaises(PermissionError):
            self.read(p)

    def test_returns_mcp_image_over_service(self):
        sample=self.clip(".mkv")
        with tempfile.TemporaryDirectory(dir=self.root) as t, wire.Lab(t,ROOT,HF/"dev/client.in") as lab:
            project=lab.projects/"Video"
            project.mkdir()
            shutil.copyfile(sample,project/"test.mkv")
            s=lab.session()
            s.send("review_video",path="Video/test.mkv",action="sheet",count=4)
            reply=json.loads(s.p.stdout.readline())["result"]
            self.assertFalse(reply["isError"],reply["content"][0]["text"][:280])
            row,pic=reply["content"]
            self.assertEqual(4,len(json.loads(row["text"])["frames_sec"]))
            self.assertEqual(("image","image/jpeg"),(pic["type"],pic["mimeType"]))
            self.assertTrue(base64.b64decode(pic["data"]).startswith(b"\xff\xd8"))
