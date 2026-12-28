"""Read-only video inspection for the local project toolbox. Input is a checked file, never a URL."""
import base64
import contextlib
import ctypes
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import threading
import time
from fractions import Fraction

from PIL import Image, ImageDraw, ImageFont

import files as f
import offline

FORMATS = {".mov": "mov", ".mp4": "mov", ".mkv": "matroska", ".webm": "matroska"}
MAX_IMAGE = 2_800_000  # room for base64, metadata and the authenticated message
MAX_PIXELS = 40_000_000
slots = threading.BoundedSemaphore(2)
Refusal = f.access.Refusal


def owner_file():
    # Only owner_desk reads or changes this setting. The MCP request has no executable field.
    return f.policy.local(f.BASE/"project-shell"/"permissions"/"video-player.v1")


def _owner_pair(path, stack):
    exe = Path(path)
    folder = exe.parent
    if exe.name.casefold() != "ffmpeg.exe" or not folder.name:
        raise ValueError("请选择可信安装目录里的 ffmpeg.exe。")
    f.access.ordinary(folder)
    if f.places.inside(folder) or any(folder.is_relative_to(r) for r in (f.BASE, f.VM)):
        raise ValueError("请选择共享项目和 ClaudeVM 目录以外的 FFmpeg。")
    in_programs=any(os.environ.get(name) and folder.is_relative_to(Path(os.environ[name]))
                    for name in ("ProgramFiles","ProgramFiles(x86)"))
    if (not in_programs and f.places.zone(folder)) or any(part.casefold() in f.access.KEY_FOLDERS for part in folder.parts):
        raise ValueError("此目录不能用于视频审阅。")
    pair = (exe, folder/"ffprobe.exe")
    fingerprints = []
    for program in pair:
        if not program.is_file():
            raise ValueError("同一目录里还需要 ffmpeg.exe 和 ffprobe.exe。")
        stack.enter_context(locked(program))
        with program.open("rb") as stream:
            if stream.read(2)!=b"MZ":
                raise ValueError("选择的文件不是 Windows 程序。")
            stream.seek(0)
            fingerprints.append(hashlib.file_digest(stream,"sha256").hexdigest())
    return pair, fingerprints


def select_on_windows(path):
    """Save one explicit owner choice, without executing the selection or changing PATH."""
    import grants
    if f.access.strict():
        raise ValueError("严格隔离模式不使用自选视频工具。")
    marker = owner_file()
    if path is None:
        marker.unlink(missing_ok=True)
        return
    with contextlib.ExitStack() as stack:
        pair, digests = _owner_pair(path,stack)
        if f.access.strict():
            raise ValueError("严格隔离模式已打开。")
        grants._put_mark(marker,json.dumps([str(pair[0]),digests]).encode("utf8"))


def _selected(stack):
    try:
        marker = owner_file()
        if marker.stat().st_size>32768:
            raise ValueError()
        path, digests = json.loads(marker.read_text("utf8"))
        pair, current = _owner_pair(path,stack)
        if current!=digests or f.access.strict():
            raise ValueError()
        return pair
    except (TypeError,ValueError,OSError) as exc:
        raise Refusal("video-tool-changed","已选择的视频工具发生变化或无法使用。",
                      "请机主在「文件夹权限和工具」中重新选择可信的 FFmpeg，或恢复自动查找。") from exc


def engines(stack=None):
    """Use a matched local pair, never CWD, a project executable or a path from a tool request."""
    strict = f.access.strict()
    if not strict and owner_file().exists():
        if stack is not None:
            return _selected(stack)
        with contextlib.ExitStack() as temporary:
            return _selected(temporary)
    dirs = []
    if not strict:
        dirs.append(os.environ.get("CVM_FFMPEG_DIR", ""))
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        if os.environ.get(key):
            dirs.append(Path(os.environ[key]) / "ffmpeg/bin")
    roots = offline._paths if strict else lambda: offline._everywhere(local_only=True)
    for supply in (lambda: dirs, roots):
        for directory in supply():
            try:
                p = Path(directory)
                if not p.is_absolute() or len(p.drive) != 2:
                    continue
                f.access.ordinary(p)
                if f.places.inside(p) or any(p.is_relative_to(root) for root in (f.VM, f.BASE)):
                    continue
                pair = p / "ffmpeg.exe", p / "ffprobe.exe"
                if all(e.is_file() and not f.access.linked(e.lstat()) for e in pair):
                    return pair
            except (OSError, ValueError):
                continue
    raise Refusal("video-tools", "找不到同目录的 FFmpeg 和 FFprobe。",
                  "标准模式可在「菜单 → 文件夹权限和工具 → 高级」选择 ffmpeg.exe。严格隔离模式需使用受信任安装目录。")


def _regular(path):
    f.access.ordinary(path)
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or f.access.linked(s):
        raise Refusal("video-path", "请选择本机的普通视频文件。")
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns


@contextlib.contextmanager
def locked(path):
    # On Windows allow other readers, but prevent replacement of the file while FFmpeg is using it.
    ident = _regular(path)
    if os.name != "nt":
        yield ident
        return
    from ctypes import wintypes as w
    dll = ctypes.WinDLL("kernel32", use_last_error=True)
    create = dll.CreateFileW
    create.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    create.restype = w.HANDLE
    final = dll.GetFinalPathNameByHandleW
    final.argtypes = [w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD]
    final.restype = w.DWORD
    dll.CloseHandle.argtypes = [w.HANDLE]
    handle = create(str(path), 0x80000000, 1, None, 3, 0x00200000, None)
    if handle == w.HANDLE(-1).value:
        raise PermissionError()
    try:
        buf = ctypes.create_unicode_buffer(32768)
        if (not 0 < final(handle, buf, len(buf), 0) < len(buf)
                or Path(buf.value.removeprefix("\\\\?\\")) != path or _regular(path) != ident):
            raise Refusal("video-path", "视频的实际位置发生了变化。")
        yield ident
    finally:
        dll.CloseHandle(handle)


def run(exe, args, until, cap=512*1024):
    remaining = until-time.monotonic()
    if remaining <= 0:
        raise Refusal("video-time", "视频解码超时。", "请缩短片段或减少帧数。")
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP") if k in os.environ}
    env["PATH"] = str(exe.parent)
    buffers = [bytearray(), bytearray()]
    overflow = threading.Event()
    def receive(s, out, limit):
        with s:
            while data := s.read(65536):
                if len(out)+len(data)>limit:
                    overflow.set()
                    with contextlib.suppress(OSError):
                        proc.kill()
                    return
                out.extend(data)
    with subprocess.Popen([str(exe), "-hide_banner", *args], cwd=exe.parent, env=env,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        threads = [threading.Thread(target=receive, args=(s, dst, n), daemon=True)
                   for s, dst, n in zip((proc.stdout, proc.stderr), buffers, (cap, 384*1024))]
        for t in threads:
            t.start()
        try:
            proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise Refusal("video-time", "视频解码超时。", "请缩短片段或减少帧数。") from None
        finally:
            for t in threads:
                t.join()
    if overflow.is_set():
        raise Refusal("video-large", "视频输出超出安全上限。")
    if proc.returncode:
        raise Refusal("video-decode", "无法解码这段本地视频。", "请检查文件是否完整，或换用支持该编码的 FFmpeg。")
    return bytes(buffers[0]), buffers[1].decode("utf-8", "replace")


def source(p):
    kind = FORMATS[p.suffix.lower()]
    opts = ["-protocol_whitelist", "file", "-probesize", "12000000", "-analyzeduration", "10000000",
            "-threads", "2", "-f", kind]
    if kind == "mov":
        opts += ["-enable_drefs", "0", "-use_absolute_path", "0"]
    return opts + ["-i", str(p)]


def number(value):
    if type(value) not in (int, float) or not 0 <= value <= 31_536_000:
        raise Refusal("video-range", "时间必须是非负的有限秒数。")
    return float(value)


def rate(stream):
    for key in ("avg_frame_rate", "r_frame_rate"):
        try:
            r = Fraction(stream[key])
            if 0 < r <= 10000:
                return round(float(r), 6)
        except (ValueError, TypeError, KeyError, ZeroDivisionError, OverflowError):
            pass
    return None


def describe(p, probe, until):
    fields = "format=duration:stream=index,codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate,duration,sample_rate,channels:stream_disposition=attached_pic:stream_side_data=rotation"
    raw, _ = run(probe, ["-v", "error", *source(p), "-show_entries", fields, "-of", "json"], until)
    try:
        info = json.loads(raw)
        streams = info["streams"]
        stream = next(s for s in streams if s["codec_type"]=="video" and not s.get("disposition",{}).get("attached_pic"))
        width, height = int(stream["width"]), int(stream["height"])
        if min(width,height)<1 or width*height>MAX_PIXELS or max(width,height)>16384:
            raise Refusal("video-size", "画面尺寸超过可审阅范围。")
        duration = number(float(info.get("format",{}).get("duration") or stream["duration"]))
        if not duration:
            raise KeyError()
        if any(int(d.get("rotation",0))%180==90 for d in stream.get("side_data_list",[])):
            width, height = height, width
        audio = [dict(index=int(s["index"]), codec=s.get("codec_name"), channels=s.get("channels"),
                      sample_rate_hz=int(s.get("sample_rate") or 0)) for s in streams if s["codec_type"]=="audio"]
        if len(audio)>24:
            raise Refusal("video-tracks","音轨超过 24 条。")
        return dict(duration_sec=duration, width=width, height=height, fps=rate(stream), video_codec=stream.get("codec_name"),
                    audio=audio), int(stream["index"])
    except Refusal:
        raise
    except (StopIteration, KeyError, TypeError, ValueError, OverflowError):
        raise Refusal("video-decode", "未读到有效的视频画面、尺寸或时长。") from None


def peak(p, ffmpeg, track, until):
    _, text = run(ffmpeg, ["-nostdin","-nostats","-v","info",*source(p),"-map","0:%d"%track,
                           "-vn","-sn","-dn","-af","volumedetect","-f","null","-"], until)
    match = re.search(r"\bmax_volume:\s*([+-]?\d+(?:\.\d+)?) dB",text)
    if not match:
        raise Refusal("video-audio","无法确认这条音轨的音量峰值。")
    return float(match[1])


def frame(p, exe, track, when, until, small):
    filters = "showinfo"
    if small:
        filters = "scale=640:420:force_original_aspect_ratio=decrease:force_divisible_by=2,showinfo"
    raw, text = run(exe, ["-nostdin","-nostats","-v","info","-filter_threads","1","-copyts","-start_at_zero",
                          "-ss","%.6f"%when,*source(p),"-map","0:%d"%track,"-sn","-an","-dn","-vf",filters,
                          "-frames:v","1","-fps_mode","passthrough","-threads","2","-c:v","mjpeg",
                          "-q:v","2","-f","image2pipe","pipe:1"],until,48*1024*1024)
    if not raw:
        return None
    # Use the decoded frame's presentation timestamp. FFmpeg's short pts_time text loses digits on long videos.
    tb = re.search(r"config in time_base:\s*(\d+)/(\d+)", text)
    stamp = re.search(r"\bn:\s*0\s+pts:\s*(-?\d+)\s+pts_time:", text)
    if not tb or not stamp or int(tb[2])<=0:
        raise Refusal("video-pts","未能读取帧的实际时间。")
    seconds = round(int(stamp[1])*int(tb[1])/int(tb[2]), 6)
    with Image.open(io.BytesIO(raw)) as im:
        if im.format!="JPEG" or im.width*im.height>MAX_PIXELS:
            raise Refusal("video-size","画面尺寸超过可审阅范围。")
        return im.convert("RGB"),seconds,raw


def sample(p, exe, track, when, until, small, fps, duration):
    try:
        item = frame(p,exe,track,when,until,small)
    except Refusal as error:
        # Some builds return a failure for a valid seek inside the last frame's display interval.
        if error.code!="video-decode" or duration-when>1/(fps or 1) or not when:
            raise
        item = None
    if item is None and when>0:
        item = frame(p,exe,track,max(0,when-1/(fps or 1)),until,small)
    if item is None:
        raise Refusal("video-range","该时刻没有可读取的画面。")
    return item


def montage(tiles):
    frame_size = tiles[0][0].size
    width, height = max(180, frame_size[0]), max(54, frame_size[1])
    cols = min(len(tiles), max(1, math.ceil(math.sqrt(len(tiles)*height/width*1.6))))
    rows = math.ceil(len(tiles)/cols)
    gutter = 5
    board = Image.new("RGB",(cols*(width+gutter)+gutter, rows*(height+gutter)+gutter),(32,33,35))
    draw = ImageDraw.Draw(board)
    size = max(12,min(22, width//11, height//7))
    try:
        font = ImageFont.truetype(str(Path(os.environ["SystemRoot"])/"Fonts/segoeuib.ttf"), size)
    except (OSError,KeyError):
        font = ImageFont.load_default(size=size)
    for i,(pic,sec,_) in enumerate(tiles):
        x = gutter+i%cols*(width+gutter)
        y = gutter+i//cols*(height+gutter)
        if pic.size!=frame_size:
            raise Refusal("video-size","同一视频的画面尺寸发生了变化。", "请单独提取所需帧。")
        board.paste(pic,(x+(width-pic.width)//2,y+(height-pic.height)//2))
        title = "%.3f s"%sec
        box = draw.textbbox((0,0),title,font=font)
        draw.rounded_rectangle((x+7,y+7,x+23+box[2],y+17+box[3]-box[1]),4,fill=(17,19,22))
        draw.text((x+15,y+12-box[1]),title,font=font,fill="white")
    return board


def jpeg(image, native=None):
    if native and len(native)<=MAX_IMAGE:
        return native
    for quality in (94,88,80,70,58):
        data = io.BytesIO()
        image.save(data,"JPEG",quality=quality)
        if data.tell()<=MAX_IMAGE:
            return data.getvalue()
    raise Refusal("video-large","图片超过文件通道容量。","请减少接触表的帧数或选取较小的片段。")


def inspect(root, path, action="info", count=9, start_sec=0, end_sec=None, time_sec=None):
    if action not in ("info","sheet","frame") or type(count) is not int or not 1<=count<=16:
        raise Refusal("video-args","请选择视频信息、接触表或单帧。接触表可选 1 至 16 帧。")
    file = f.check(root,path)
    if file.suffix.lower() not in FORMATS:
        raise Refusal("video-type","支持 MP4、MOV、WebM 和 MKV 本机文件。")
    if f.places.zone(file) or f.access.closed(file.name, False) or f.access.listed(file.parts[:-1],file.name):
        raise Refusal("video-path","这个位置不能用于视频审阅。")
    if not slots.acquire(False):
        raise Refusal("video-busy","已有两个视频正在解码。","稍后再试，其他项目文件仍可读取。")
    try:
        with locked(file) as before, contextlib.ExitStack() as handles:
            exe, probe = engines(handles)
            until = time.monotonic()+115
            meta, track = describe(file, probe, until)
            length = meta["duration_sec"]
            result = dict(action=action, **meta)
            if action=="info":
                for row in meta["audio"]:
                    row["peak_dbfs"] = peak(file,exe,row["index"],until)
                result["peak_dbfs"] = max((t["peak_dbfs"] for t in meta["audio"]), default=None)
            else:
                if action=="frame":
                    when = number(time_sec)
                    if when>=length:
                        raise Refusal("video-range","指定时间超出视频时长。")
                    times=[when]
                else:
                    start, end = number(start_sec), length if end_sec is None else number(end_sec)
                    if not start<end<=length:
                        raise Refusal("video-range","抽帧区间需要在视频时长内，终点应晚于起点。")
                    times=[start+(end-start)*(i+.5)/count for i in range(count)]
                tiles=[sample(file,exe,track,t,until,action=="sheet",meta["fps"],length) for t in times]
                img = tiles[0][0] if action=="frame" else montage(tiles)
                raw = jpeg(img, tiles[0][2] if action=="frame" else None)
                result.update(image_width=img.width,image_height=img.height,
                              image=base64.b64encode(raw).decode("ascii"),
                              frames_sec=[tile[1] for tile in tiles])
            if f.check(root,path)!=file or _regular(file)!=before:
                raise Refusal("changed","文件或授权已变动，本次不返回画面。")
            return result
    finally:
        slots.release()
