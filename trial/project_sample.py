"""One local request from the Windows preview. Never a Claude tool."""
import ctypes,json,re,sys
from pathlib import Path

APP=Path(__file__).absolute().parent
sys.path.insert(0,str(APP))
import files as f
import project_profile


def check_user_root(raw):
    if (not isinstance(raw,str) or len(raw)>1024 or not re.fullmatch(r"[A-Za-z]:[\\/][^:]+",raw)):
        raise ValueError("folder")
    parts=re.split(r"[\\/]",raw[3:])
    # Never normalize relative components before the check or probe a UNC/remote path.
    for i,name in enumerate(parts):
        if i==0 and len(parts)>1 and name.casefold()=="codex":
            continue
        if not name or f.deny(name):
            raise ValueError("scope")
    if ctypes.windll.kernel32.GetDriveTypeW(raw[:2]+"\\")!=3:
        raise ValueError("drive")
    return f.policy.local(raw)


def handle(request):
    if type(request)!=dict or set(request)!={"root","cwd"}:
        raise ValueError("request")
    raw=request["root"]
    root=f.policy.local(APP/"samples") if raw=="" else check_user_root(raw)
    return project_profile.details(root,request["cwd"],display=True)


if __name__=="__main__":
    if sys.argv[1:] or ctypes.windll.shell32.IsUserAnAdmin():
        raise SystemExit(2)
    try:
        item=json.loads(sys.stdin.buffer.read(8193))
        result=handle(item)
    except (ValueError,TypeError,OSError):
        raise SystemExit(3)
    sys.stdout.buffer.write(json.dumps(result,ensure_ascii=True,separators=(",",":")).encode("ascii"))
