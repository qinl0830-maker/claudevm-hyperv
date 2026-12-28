"""GTK folder selection on an isolated display and actual editor saves in the Linux FUSE mount.

Run under private_display.sh as a normal user. Uses check_folders' in-memory Windows
fixture. This is not an interaction with Claude Desktop, a browser or a chat.
"""
import ctypes as C
import os
from pathlib import Path
import subprocess
import sys
import time
from check_folders import run


def choose(wanted):
    assert os.getuid() > 0 and os.environ.get("DISPLAY", "") not in ("",":0",":10",":10.0")
    assert os.environ.get("XDG_RUNTIME_DIR") and Path(os.environ["XDG_RUNTIME_DIR"]).parent==Path.home().parent
    gtk=C.CDLL("libgtk-3.so.0")
    glib=C.CDLL("libglib-2.0.so.0")
    ptr=C.c_void_p
    def api(lib, name, result, *args):
        fn=getattr(lib,name)
        fn.restype,fn.argtypes=result,args
        return fn
    assert api(gtk,"gtk_init_check",C.c_int,ptr,ptr)(None,None)
    window=api(gtk,"gtk_window_new",ptr,C.c_int)(0)
    widget=api(gtk,"gtk_file_chooser_widget_new",ptr,C.c_int)(2)  # SELECT_FOLDER
    assert widget and window
    try:
        api(gtk,"gtk_container_add",None,ptr,ptr)(window,widget)
        api(gtk,"gtk_widget_show_all",None,ptr)(window)
        pump=api(glib,"g_main_context_iteration",C.c_int,ptr,C.c_int)
        fetch=api(gtk,"gtk_file_chooser_get_filename",ptr,ptr)
        free=api(glib,"g_free",None,ptr)
        assert api(gtk,"gtk_file_chooser_set_filename",C.c_int,ptr,C.c_char_p)(widget,os.fsencode(wanted))
        stop=time.monotonic()+7
        while time.monotonic()<stop:
            for _ in range(80):
                if not pump(None,0):break
            path=fetch(widget)
            if path:
                try:result=Path(os.fsdecode(C.string_at(path)))
                finally:free(path)
                if result==wanted:
                    return result
            time.sleep(.02)
        raise AssertionError("folder not selected")
    finally:
        api(gtk,"gtk_widget_destroy",None,ptr)(window)


def picked(folder,data):
    source=choose(folder)
    assert source==folder and source.is_dir()
    print("PASS GTK selected the authorized folder",flush=True)
    body="""from pathlib import Path
src=Path("A.txt")
assert src.read_bytes()==b'original'
with Path("build.part").open("x", encoding="utf-8") as out:
    print("跨目录构建成功",file=out,end="")
Path("build.part").replace("产物.txt")
assert Path("产物.txt").read_text("utf-8")=="跨目录构建成功"
"""
    subprocess.run([sys.executable,"-I","-B","-c",body],cwd=source,timeout=10,check=True)
    assert data["/Documents/产物.txt"]=="跨目录构建成功".encode()
    assert (source/"A.txt").read_bytes()==b"original"
    print("PASS child process used selected cwd and saved through a temporary file",flush=True)
    (folder/"产物.txt").unlink()
    assert data=={"/Documents/A.txt":b"original"}
    print("PASS child artifact removed and original retained",flush=True)


if __name__=="__main__":
    run(picked)
    print("3 checks, 0 failed")
