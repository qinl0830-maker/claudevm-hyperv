"""Host-side operations. Run as the desktop user only."""
import os, sys, time, hashlib, tempfile, uuid, json, re, stat, ctypes
from pathlib import Path
BASE = Path(__file__).absolute().parent
PROJECTS = Path(r"@ROOT@\Projects")
VM = BASE.parent / "Claude-HyperV"
sys.path.append(str(VM/"host"))
import handoff as policy
import formats as fmt
LIMIT = 256 * 1024
TEXT = set(".md .txt .csv .tsv .json .tex .bib .rst .log .py .js .ts .css .html .xml .yaml .yml .r .sql .toml .java .cpp .c .h .rs .go .cs .xaml .vue .jsx .tsx .scss .ini .cfg .jsonl .ipynb .sh .ps1 .bat .cmd .rs .kt .swift .m .lua .php .rb .gradle .properties .srt .vtt .svg".split())
BLOCK = re.compile(r"^(antigravity|cvm|mihomo|clash|vpn|novproxy|proxy|torbrowser|chrome|firefox|edge|system volume information|recovery|program files|windows|users|appdata|programdata|onedrive|tools|runtime|python\d*|node_modules|venv|__pycache__)|password|cookie|credential|id_rsa|token|secret|密钥|密码|代理配置|账号|凭据",re.I)
EXTRA = re.compile(r"^(android|apps|cache|codex|dependencies|downloads|handoffs|install-records|settings|skill|tmp|temp|toolchains|vendor|bin|profiles?|secrets?|config|auth|keys?|gateways?|rdp|tunnel|vpn|ssh|hyper-v|vmware|virtualbox|vm$)|[-_]profile|platform-tools|runtime|agent-skills|微信桥接|虚拟机|代理|订阅|证书|浏览器|登录|私钥|凭证|账号|节点|clash|proxy|mihomo|vpn|hyperv|agents\.md|^desktop\.ini$",re.I)
def deny(name, *, directory=True):
    if "claude" in name.casefold():
        if directory or name.casefold()=="claude.md" or Path(name).suffix.lower() not in {".txt",".md",".csv",".tsv",".tex",".bib",".rst"}:
            return True
    return name.startswith(('.', '$')) or EXTRA.search(name) or BLOCK.search(name) or policy.excluded(name)
def digest(b):
    return hashlib.sha256(b).hexdigest()
def check(root, rel, folder=False):
    if not isinstance(rel,str) or len(rel)>1024: raise ValueError("invalid path")
    parts = [] if rel=="" and folder else re.split(r"[/\\]",rel)
    if any(not part or deny(part,directory=folder or i<len(parts)-1) for i,part in enumerate(parts)):
        raise ValueError("blocked path")
    if root in (BASE.parent,PROJECTS) and not folder and len(parts)<2: raise ValueError("project files only")
    path=policy.local(root.joinpath(*parts))
    if not folder and path.suffix.lower() not in TEXT|fmt.BINARY: raise ValueError("unsupported extension")
    if path.exists() and (path.is_dir()!=folder or (not folder and path.stat().st_nlink!=1)):
        raise ValueError("invalid type or hard link")
    return path
def read(path):
    data=policy.read_file(path,LIMIT)
    if data is None: raise ValueError("sensitive, binary or too large")
    return data
def search(root, query, content=False, folder="",offset=0):
    if not isinstance(query,str) or not query.strip() or not 0<=offset<=500000: raise ValueError("query")
    if root in (BASE.parent,PROJECTS) and not content and not folder and re.sub(r"[-_ ]","",query.casefold()) in {"claude虚拟机","claudevm","claudehyperv","虚拟机工作台","claude工作台"}:
        query="工作台源码"
    start=check(root,folder,True)
    if not start.is_dir(): raise ValueError("missing folder")
    end=time.monotonic()+12
    hits=[]; count=0
    for base,dirs,files in os.walk(start):
        def safe(n, directory=False):
            try:
                return not deny(n,directory=directory) and not (os.lstat(os.path.join(base,n)).st_file_attributes & (0x400|0x1000|0x40000|0x400000))
            except OSError: return False
        dirs[:]=sorted(n for n in dirs if safe(n,True))
        if not content:
            for n in dirs:
                count+=1
                if count<=offset: continue
                if len(hits)>=60 or time.monotonic()>end:
                    return dict(matches=hits,next_offset=count-1)
                if query=="*" or query.casefold() in n.casefold():
                    hits.append(dict(path=(Path(base)/n).relative_to(root).as_posix(),type="directory",hint="List files with folder set to this path and query='*'."))
            if hits and Path(base)==start and offset==0 and query!="*" and any(n.casefold()==query.casefold() for n in dirs):
                return dict(matches=hits,next_offset=count)
        if Path(base) in (BASE.parent,PROJECTS): continue
        for n in sorted(files):
            count+=1
            if count<=offset: continue
            if len(hits)>=60 or time.monotonic()>end:
                return dict(matches=hits,next_offset=count-1)
            if not safe(n) or (not content and query!="*" and query.casefold() not in n.casefold()): continue
            p=Path(base)/n
            try:
                info=p.stat()
                if info.st_nlink!=1: continue
                rel=p.relative_to(root).as_posix()
                if content and query.casefold() not in read(check(root,rel)).decode("utf-8-sig").casefold(): continue
                hits.append(dict(path=rel,size=info.st_size,modified=time.strftime("%Y-%m-%d %H:%M:%S",time.localtime(info.st_mtime))))
            except (OSError,ValueError): continue
    return dict(matches=hits,next_offset=None)
def commit(root,rel,data,expected,*,edited=False):
    p=check(root,rel)
    ext=p.suffix.lower()
    if ext in fmt.BINARY and (not edited or ext not in fmt.OFFICE or expected=="new"):raise ValueError("use edit_file on existing Office documents")
    if len(data)>(fmt.MAX if edited else LIMIT) or (ext not in fmt.OFFICE and not policy.plain(data)): raise ValueError("invalid content")
    backup=None
    if expected!="new":
        old=fmt.raw(p) if edited else read(p)
        if ext in TEXT and not policy.plain(old):raise ValueError("sensitive original")
        if expected!=digest(old): raise ValueError("conflict: read again")
        backup=uuid.uuid4().hex
        dest=BASE/"backups"/backup
        policy.local(dest)
        dest.mkdir(parents=True)
        (dest/"original.bin").write_bytes(old)
        (dest/"record.json").write_text(json.dumps(dict(root=str(root),path=rel,after=digest(data),before=expected)),encoding="utf8")
    if not p.parent.is_dir(): raise ValueError("missing parent")
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False,prefix=".cvm-") as f:
        temp=Path(f.name)
        try:
            f.write(data);f.flush();os.fsync(f.fileno())
        except Exception:
            f.close();temp.unlink(missing_ok=True);raise
    try:
        check(root,rel)
        if expected=="new": os.rename(temp,p) # Windows never replaces an existing file here
        else:
            if fmt.raw(p)!=old: raise ValueError("conflict: read again")
            if not ctypes.windll.kernel32.ReplaceFileW(str(p),str(temp),None,0,None,None):
                raise ctypes.WinError()
    finally: temp.unlink(missing_ok=True)
    return dict(sha256=digest(data),backup=backup)
def perform(root,name,a):
    if root==BASE.parent:
        a=dict(a)
        scope=a.pop("workspace","projects")
        if scope=="projects":
            root=policy.local(PROJECTS)
            if not root.is_dir():raise ValueError("project workspace offline")
            if name=="project_command":
                import importlib, project_shell
                ps_path=BASE/"project_shell.py"
                mtime=ps_path.stat().st_mtime_ns
                if getattr(project_shell,"_loaded_mtime",None)!=mtime and not getattr(project_shell,"_active",None):
                    project_shell=importlib.reload(project_shell)
                    project_shell._loaded_mtime=mtime
                elif getattr(project_shell,"_loaded_mtime",None) is None:
                    project_shell._loaded_mtime=mtime
                return project_shell.dispatch(**a)
            if name=="create_directory":
                path=check(root,a["path"],True)
                if path==root or len(path.relative_to(root).parts)>16:raise ValueError("invalid directory")
                path.mkdir(parents=True,exist_ok=True)
                return dict(path=check(root,a["path"],True).relative_to(root).as_posix(),workspace=scope)
            if name=="project_task":
                import workbench
                return workbench.task(**a)
        else:raise ValueError("unknown workspace")
    if name=="search_files": return search(root,**a)
    if name=="restore_file":
        bid=a["backup"]
        if not re.fullmatch("[a-f0-9]{32}",bid): raise ValueError("backup")
        dest=policy.local(BASE/"backups"/bid)
        meta=json.loads(policy.local(dest/"record.json").read_bytes())
        original=fmt.raw(dest/"original.bin")
        if meta["root"]!=str(root) or digest(original)!=meta["before"]: raise ValueError("backup mismatch")
        return commit(root,meta["path"],original,meta["after"],edited=True)
    rel=a["path"];p=check(root,rel)
    if name=="read_file":
        data=fmt.raw(p)
        ext=p.suffix.lower()
        if ext in TEXT and len(data)<=LIMIT and not a.get("offset"):
            if not policy.plain(data): raise ValueError("sensitive or binary")
            return dict(text=data.decode("utf8"),sha256=digest(data))
        return dict(sha256=digest(data),**fmt.read(data,ext,a.get("offset",0),a.get("page",1)))
    if name=="edit_file":
        data=fmt.raw(p);ext=p.suffix.lower()
        if digest(data)!=a["expected"]:raise ValueError("conflict: read again")
        old,new=a["old"],a["new"]
        if ext in fmt.OFFICE:result=fmt.replace(data,ext,a["target"],old,new)
        elif ext in TEXT:
            if not policy.plain(data) or not old or old==new or data.count(old.encode())!=1:raise ValueError("select unique text in a non-sensitive file")
            result=data.replace(old.encode(),new.encode(),1)
        else:raise ValueError("read only")
        return commit(root,rel,result,a["expected"],edited=True)
    if name=="write_file":
        return commit(root,rel,a["text"].encode("utf8"),a["expected"])
    raise ValueError("unknown tool")
def reply(root,msg):
    try:
        result=perform(root,msg["name"],msg["arguments"])
        return dict(ok=True,result=result)
    except Exception as e:
        return dict(ok=False,error=str(e) if type(e)==ValueError else type(e).__name__)
