"""Host-side operations. Run as the desktop user only."""
import os, sys, time, hashlib, tempfile, uuid, json, re, stat, ctypes, collections, threading, contextvars
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
BASE = Path(__file__).absolute().parent
PROJECTS = Path(r"@ROOT@\Projects")
VM = BASE.parent / "Claude-HyperV"
sys.path.append(str(VM/"host"))
import zipfile
import access
import handoff as policy
import formats as fmt
LIMIT = 256 * 1024
LOOK = 4 * 1024 * 1024 # text files up to this size are searched
_mode={}
def strict():
    """The owner's choice in 授权与工具. Looked up twice a second at most. What cannot be read counts as strict."""
    if os.environ.get("CVM_STRICT")=="1":return True
    now,kept=time.monotonic(),_mode.get("kept")
    if not kept or kept[0]!=BASE or now-kept[1]>.5:
        import grants
        kept=_mode["kept"]=(BASE,now,grants.strict())
    return kept[2]
access.strict=strict
def rel(path):
    """How a project file is called in requests and records, wherever its folder is."""
    return places.rel(path)
def name_of(folder):
    return places.name_of(folder)
TEXT = set(".md .txt .csv .tsv .json .tex .bib .rst .log .py .js .ts .css .html .xml .yaml .yml .r .sql .toml .java .cpp .c .h .rs .go .cs .xaml .vue .jsx .tsx .scss .ini .cfg .jsonl .ipynb .sh .ps1 .bat .cmd .rs .kt .swift .m .lua .php .rb .gradle .properties .srt .vtt .svg .pyw .pyi .mjs .cjs .less .sass .conf .mk .cmake .proto .graphql .dart .scala .pl .asm .lock .in .csproj .sln .props .targets .config .manifest .resx .plist .po .pub .diff .patch .template .example".split())
def deny(name, *, directory=True):
    """Left out when folders are listed, searched or copied as a whole. access.py has the rules."""
    return access.skipped(name, directory)
def digest(b):
    return hashlib.sha256(b).hexdigest()
_making=contextvars.ContextVar("making",default=False) # the request is about a new file
def _elsewhere(path,folder,once):
    """An ordinary place of this PC that is in no project. It can be looked at."""
    parts=path.parts[1:]
    for i,part in enumerate(parts):
        why=access.closed(part,folder or i<len(parts)-1)
        if why:raise access.Refusal(why.code,why.reason,"这类文件在项目以外一律不打开。需要的内容请用户直接提供。" if why.code=="keys" else why.go_on)
    why=places.zone(path)
    if why:raise why
    if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2,3):raise access.Refusal("place","这台电脑上没有这个本机磁盘。","用 search_files(query='*') 查看有哪些磁盘和文件夹。")
    try:path=access.reach(Path(path.anchor),parts,(BASE,VM))
    except access.Refusal as why:
        if why.code!="link" or once:raise
        return check(PROJECTS,str(access.followed(path)),folder,_once=True)
    if os.path.lexists(path):
        info=path.lstat()
        if stat.S_ISDIR(info.st_mode)!=folder:raise access.Refusal("kind",f"「{path.name}」是{'文件夹' if not folder else '文件'}，不是{'文件夹' if folder else '文件'}。","先用 search_files 查看它。")
        access.single(info,path.name)
    return path
def check(root, rel, folder=False, opened=False, _once=False):
    """The real path of something in a project. opened: the question is only where it is, not whether it may be read."""
    if not isinstance(rel,str) or len(rel)>1024: raise access.Refusal("name","路径无效或太长。","使用 search_files 查到的相对路径。")
    wide=root==PROJECTS and not access.strict()
    full=places.full(rel) if wide else None
    if full is not None:
        known=places.rel(full)
        if known.is_absolute():return _elsewhere(full,folder,_once)
        rel="" if known==Path() else known.as_posix()
    parts = [] if rel=="" and folder else re.split(r"[/\\]",rel)
    refused=None
    for i,part in enumerate(parts):
        refused=access.closed(part,folder or i<len(parts)-1) or (None if folder or i<len(parts)-1 else access.listed(parts[:-1],part))
        if refused and (folder or i<len(parts)-1 or refused.code not in ("keys","maybe-keys")): raise refused
    if root in (BASE.parent,PROJECTS) and not folder and len(parts)<2: raise access.Refusal("name","这里只放项目文件夹，不能直接放文件。","路径以项目名开头，例如 合同/报价.xlsx。")
    base=places.root(parts[0]) if root==PROJECTS and parts else None
    try:path=access.reach(base,parts[1:],(BASE,VM)) if base else access.reach(root,parts,(BASE,VM) if root==PROJECTS else ())
    except access.Refusal as why:
        if not wide or why.code!="link" or _once:raise
        # The place behind the link decides. From here on it is used under its real name.
        return check(root,str(access.followed(base.joinpath(*parts[1:]) if base else root.joinpath(*parts))),folder,opened,True)
    if wide and places.zone(path) and not places.zone(base or root):raise places.zone(path)
    if refused and not opened and not records.allowed(path) and not (root==PROJECTS and records.known(path,refused,_making.get())): raise refused
    if os.path.lexists(path):
        info=path.lstat()
        if stat.S_ISDIR(info.st_mode)!=folder: raise access.Refusal("kind",f"「{path.name}」是{'文件夹' if not folder else '文件'}，不是{'文件夹' if folder else '文件'}。","先用 search_files 查看它。")
        access.single(info,path.name)
    return path
def may_change(path,folder=None,make=False):
    """Before something is written: its name in a project. In a new folder the owner is asked in place."""
    if any(part.casefold()==".git" for part in path.parts):raise access.Refusal("git-internal","「.git」里是 Git 的内部数据，直接改写会损坏历史。","用 project_command 运行 git 命令。")
    return places.need(path,folder,make)
def read(path,limit=None):
    """The bytes of a text file."""
    data=fmt.raw(path)
    if len(data)>(limit or LIMIT): raise access.Refusal("too-large",f"「{path.name}」有 {len(data)//1024} KB，超过直接改写文字的 256 KB 上限。","用 edit_file 改其中一处，或用 open_copy 和 save_copy 处理整份文件。")
    access.text_of(data,path.name)
    return data
class Words:
    """Places and texts of Office files, kept in memory until a file changes, so the next search is quick."""
    ROOM=8000000 # characters
    def __init__(self):self.kept,self.size,self.turn=collections.OrderedDict(),0,threading.Lock()
    def of(self,path,info):
        key=(str(path),info.st_size,info.st_mtime_ns)
        with self.turn:
            if key in self.kept:
                self.kept.move_to_end(key);return self.kept[key]
        with fmt.package(fmt.raw(path)) as z:rows=access.mask_rows((place,value) for place,value,*_ in fmt.office(z,path.suffix.lower()))[0]
        with self.turn:
            if key not in self.kept:
                self.kept[key]=rows;self.size+=sum(len(value) for _,value in rows)
            while self.size>self.ROOM and len(self.kept)>1:self.size-=sum(len(value) for _,value in self.kept.popitem(last=False)[1])
        return rows
words=Words()
def _around(text,query):
    at=max(0,text.casefold().find(query)-40)
    return ("…" if at else "")+text[at:at+160].strip()+("…" if at+160<len(text) else "")
def _inside(path,query):
    """(size, time, place, text around it) of the first hit. The folder has been checked, everything about the file is checked here."""
    ext=path.suffix.lower()
    if ext and ext not in TEXT|fmt.OFFICE:return None
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>(fmt.MAX if ext in fmt.OFFICE else LOOK):return None
    if ext in fmt.OFFICE:
        for place,value in words.of(path,info):
            if query in value.casefold():return info,place,_around(value,query)
        return None
    with path.open("rb") as stream:
        if not os.path.samestat(info,os.fstat(stream.fileno())):return None
        data=stream.read(LOOK+1)
    text=access.readable(data)
    if text is None or len(data)>LOOK or query not in text.casefold():return None
    text=access.mask(text,path.name)[0] # a search never tells whether a hidden value was guessed right
    if query not in text.casefold():return None
    for number,line in enumerate(text.splitlines(),1):
        if query in line.casefold():return info,"line "+str(number),_around(line,query)
    return info,"line 1",""
def search(root, query, content=False, folder="",offset=0,seconds=12):
    began=time.monotonic();found=_search(root,query,content,folder,offset,seconds,began)
    if found["next_offset"] is not None and time.monotonic()-began>=.9*seconds and not access.strict():found["hint"]="范围很大，还没有找完。把 folder 写得更具体会快得多，也可以用 next_offset 继续。"
    return found
def _search(root, query, content, folder, offset, seconds, began):
    if not isinstance(query,str) or not query.strip() or not 0<=offset<=500000 or type(seconds) is not int or not 1<=seconds<=12: raise ValueError("query")
    if root in (BASE.parent,PROJECTS) and not content and not folder and re.sub(r"[-_ ]","",query.casefold()) in {"claude虚拟机","claudevm","claudehyperv","虚拟机工作台","claude工作台"}:
        query="工作台源码"
    start=check(root,folder,True)
    if not start.is_dir(): raise ValueError("missing folder")
    end=began+seconds;wanted=query.casefold()
    hits=[]; count=0
    wide=root==PROJECTS and not access.strict();top=root==PROJECTS and start==PROJECTS
    added=places.names() if top else {}
    usual=places.common() if wide and top and not content else []
    twice={os.path.normcase(str(p)) for p in added.values()} if wide else set() # shared by themselves, so they have their own turn
    name=rel if root==PROJECTS else lambda p:p.relative_to(root)
    def shut(above,path):
        # A name that sounds like passwords is shown. What is inside is searched only when it may be opened.
        why=access.closed(path.name,False) or access.listed(above,path.name)
        return why is not None and not (root==PROJECTS and (why.code=="maybe-keys" and not content or records.known(path,why)))
    def walk():
        yield from os.walk(start)
        for path in added.values():yield from os.walk(path)
        if query!="*":
            for _,path in usual:yield from os.walk(path)
    for project in added:
        if not content and (query=="*" or query.casefold() in project.casefold()):
            count+=1
            if count>offset:hits.append(dict(path=project,type="directory",hint="List files with folder set to this path and query='*'."))
    for words,path in [*usual,*((f"{p.drive} 盘",p) for p in (places.drives() if wide and top and not content else ()))]:
        if query=="*" or wanted in words.casefold() or wanted in path.name.casefold():
            count+=1
            if count>offset:hits.append(dict(path=path.as_posix(),type="directory",hint=words+"。不在项目里，可以直接查看。"))
    for base,dirs,files in walk():
        try:above=name(Path(base)).parts
        except ValueError:above=()
        def safe(n, directory=False):
            try:
                if deny(n) if directory else shut(above,Path(base)/n):return False
                info=os.lstat(os.path.join(base,n))
                if not wide:return not info.st_file_attributes & (0x400|0x1000|0x40000|0x400000)
                if directory and (places.zone(os.path.join(base,n)) or os.path.normcase(os.path.join(base,n)) in twice):return False
                return not (access.away(info) if content else directory and access.linked(info))
            except OSError: return False
        links=[] if content or not wide else [n for n in dirs if not deny(n) and _link(base,n)]
        dirs[:]=sorted(n for n in dirs if safe(n,True))
        if not content:
            for n in sorted(dirs+links):
                count+=1
                if count<=offset: continue
                if len(hits)>=60 or time.monotonic()>end:
                    return dict(matches=hits,next_offset=count-1)
                if query=="*" or query.casefold() in n.casefold():
                    hits.append(dict(path=name(Path(base)/n).as_posix(),type="directory",hint="List files with folder set to this path and query='*'."))
            if hits and Path(base)==start and offset==0 and query!="*" and any(n.casefold()==query.casefold() for n in dirs):
                return dict(matches=hits,next_offset=count)
        if Path(base) in (BASE.parent,PROJECTS): continue
        if content:
            first=count;names=sorted(files);count+=len(names)
            if count<=offset:continue
            try:folder=check(root,"" if Path(base)==root else name(Path(base)).as_posix(),True)
            except (OSError,ValueError):continue
            def look(item):
                if time.monotonic()>end:return "later"
                if not safe(item[1]):return None
                try:return _inside(folder/item[1],wanted)
                except (OSError,ValueError,KeyError,IndexError,zipfile.BadZipFile,fmt.ET.XMLSyntaxError):return None
            # A few at a time: Windows checks every file that is opened, and that waiting can overlap.
            todo=[(first+i,n) for i,n in enumerate(names) if first+i>=offset]
            for number,n,found in ((x[0],x[1],y) for at in range(0,len(todo),16) for x,y in zip(todo[at:at+16],readers.map(look,todo[at:at+16]))):
                if found=="later" or (found and len(hits)>=60):return dict(matches=hits,next_offset=number)
                if found:hits.append(dict(path=name(Path(base)/n).as_posix(),size=found[0].st_size,modified=time.strftime("%Y-%m-%d %H:%M:%S",time.localtime(found[0].st_mtime)),at=found[1],text=found[2]))
            continue
        for n in sorted(files):
            count+=1
            if count<=offset: continue
            if len(hits)>=60 or time.monotonic()>end:
                return dict(matches=hits,next_offset=count-1)
            if not safe(n) or (query!="*" and query.casefold() not in n.casefold()): continue
            p=Path(base)/n
            try:
                info=p.stat()
                if info.st_nlink!=1: continue
                shown=name(p).as_posix()
                hits.append(dict(path=shown,size=info.st_size,modified=time.strftime("%Y-%m-%d %H:%M:%S",time.localtime(info.st_mtime))))
            except (OSError,ValueError): continue
    return dict(matches=hits,next_offset=None)
def _link(base,name):
    try:return access.linked(os.lstat(os.path.join(base,name)))
    except OSError:return False
def commit(root,rel,data,expected,*,edited=False,whole=False):
    if root==PROJECTS:
        import review_batches
        if not access.strict():rel=may_change(check(root,rel)).as_posix()
        with review_batches.direct(check(root,rel)):
            return _commit(root,rel,data,expected,edited=edited,whole=whole)
    return _commit(root,rel,data,expected,edited=edited,whole=whole)


def _commit(root,rel,data,expected,*,edited=False,whole=False):
    p=check(root,rel)
    ext=p.suffix.lower()
    mine=root==PROJECTS and records.sounds(rel) and (expected=="new" or records.mine(p))
    # whole: copies.py has examined the complete new version, or it is a kept original that goes back
    access.no_program(p.name)
    if ext in fmt.BINARY and not whole and (not edited or ext not in fmt.OFFICE or expected=="new"):raise access.Refusal("kind",f"「{p.name}」不是文字文件，不能直接写入。","改已有的 Office 文件用 edit_file，其他情况用 open_copy 和 save_copy。")
    if len(data)>(fmt.MAX if edited else LIMIT):raise access.Refusal("too-large","内容超过 256 KB，不能一次直接写入。","在工作机里写成文件，再用 save_copy 交回。")
    if ext not in fmt.BINARY and not whole:access.text_of(data,p.name)
    if not edited:access.accept(data.decode("utf8"),p.name)
    backup=None
    if expected!="new":
        old=fmt.raw(p)
        if expected!=digest(old): raise access.Refusal("changed","内容冲突（conflict）：文件在读取之后被改过，这次没有写入，别处的改动都在。","重新读取，再在新内容上修改。")
        if not edited:access.whole_file(old,p.name)
        backup=uuid.uuid4().hex
        dest=BASE/"backups"/backup
        policy.local(dest)
        dest.mkdir(parents=True)
        (dest/"original.bin").write_bytes(old)
        (dest/"record.json").write_text(json.dumps(dict(root=str(root),path=rel,after=digest(data),before=expected)),encoding="utf8")
    _replace(root,rel,data,None if expected=="new" else old)
    if mine:records.made(p,digest(data))
    return dict(sha256=digest(data),backup=backup)


def _replace(root,rel,data,old,displaced=None):
    p=check(root,rel)
    if not p.parent.is_dir(): raise access.Refusal("missing","上级文件夹不存在。","先用 create_directory 建好文件夹。")
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False,prefix=".cvm-") as f:
        temp=Path(f.name)
        try:
            f.write(data);f.flush();os.fsync(f.fileno())
        except Exception:
            f.close();temp.unlink(missing_ok=True);raise
    forget=None
    try:
        check(root,rel)
        if root==PROJECTS:
            import changes
            forget=changes.before(rel,p,old,data)
        if old is None: access.settled(lambda:os.rename(temp,p)) # Windows never replaces an existing file here
        else:
            def swap():
                if fmt.raw(p)!=old: raise access.Refusal("changed","内容冲突（conflict）：写入前的一刻文件被改过，这次没有写入，别处的改动都在。","重新读取，再在新内容上修改。")
                if not ctypes.windll.kernel32.ReplaceFileW(str(p),str(temp),displaced,0,None,None):
                    raise ctypes.WinError()
            access.settled(swap)
    except BaseException:
        if forget:forget()
        raise
    finally: temp.unlink(missing_ok=True)


def perform(root,name,a):
    if root==BASE.parent:
        a=dict(a)
        scope=a.pop("workspace","projects")
        if scope=="projects":
            root=policy.local(PROJECTS)
            if not root.is_dir():raise ValueError("project workspace offline")
            if name=="review_changes":
                import review_batches
                return review_batches.guest(**a)
            if name=="review_video":
                import video_review
                return video_review.inspect(root, **a)
            if name=="project_command":
                # The process owns its jobs for its entire lifetime. Upgrade only on restart.
                import project_shell
                return project_shell.dispatch(**a)
            if name=="create_directory":
                path=check(root,a["path"],True)
                if path==root or len(places.rel(path).parts)>16:raise ValueError("invalid directory")
                import review_batches
                if not access.strict():
                    if path.is_dir() and not places.inside(path):return dict(path=path.as_posix(),workspace=scope)
                    may_change(path,path,True)
                with review_batches.direct(path):
                    path.mkdir(parents=True,exist_ok=True)
                return dict(path=places.rel(check(root,a["path"],True)).as_posix(),workspace=scope)
            if name=="ask_owner":return records.ask(root,a["path"],a.get("reason"))
            if name=="organize_files":
                import together
                return together.organize(a.get("steps"))
            if name=="copy_file" and a.get("step") in ("tree","many","apply"):
                import together
                if a["step"]=="tree":return together.tree(a["path"])
                if a["step"]=="many":return together.many(a["path"],a["names"])
                return together.ordered(a["order"],lambda:together.apply(a["path"],a["tickets"],a["changes"],a.get("remove") or ()))
            if name=="project_task":
                import workbench
                return workbench.task(**a)
        else:raise ValueError("unknown workspace")
    if name=="search_files": return search(root,**a)
    if name=="read_file" and "paths" in a:
        import together
        return together.read(root,a["paths"])
    if name=="restore_file":
        bid=a["backup"]
        if not re.fullmatch("[a-f0-9]{32}",bid): raise ValueError("backup")
        dest=policy.local(BASE/"backups"/bid)
        meta=json.loads(policy.local(dest/"record.json").read_bytes())
        if "files" in meta and root==PROJECTS:
            import together
            return together.restore(bid)
        original=fmt.raw(dest/"original.bin")
        if meta["root"]!=str(root) or digest(original)!=meta["before"]: raise ValueError("backup mismatch")
        return commit(root,meta["path"],original,meta["after"],edited=True,whole=True)
    if name in ("copy_file","read_file","edit_file","write_file") and "path" in a:
        mark=_making.set(name in ("write_file","copy_file") and a.get("expected")=="new")
        try:
            p=check(root,a["path"])
            with access.everything(records.allowed(p)):return one_file(root,name,a)
        finally:_making.reset(mark)
    return one_file(root,name,a)
def one_file(root,name,a):
    if name=="copy_file":
        import copies
        step=a.get("step")
        if step=="fetch":return copies.fetch(root,a["path"],a.get("offset",0),a.get("expected"))
        if step=="part":return copies.part(a["ticket"],a["offset"],a["data"])
        if step=="save":return copies.save(root,a["path"],a["expected"],a["ticket"],a["sha256"],a.get("preview") is True)
        raise ValueError("unknown step")
    rel=a["path"];p=check(root,rel)
    if name=="read_file":
        data=fmt.raw(p)
        ext=p.suffix.lower()
        if ext not in fmt.BINARY and len(data)<=LIMIT and not a.get("offset"):
            access.text_of(data,p.name)
            text,notes=access.mask(data.decode("utf8"),p.name)
            return dict(text=text,sha256=digest(data),**access.covered(notes))
        return dict(sha256=digest(data),**fmt.read(data,ext,a.get("offset",0),a.get("page",1),p.name))
    if name=="edit_file":
        data=fmt.raw(p);ext=p.suffix.lower()
        if digest(data)!=a["expected"]:raise access.Refusal("changed","内容冲突（conflict）：文件在读取之后被改过，这次没有写入，别处的改动都在。","重新读取，再在新内容上修改。")
        old,new=a["old"],a["new"]
        if ext in fmt.OFFICE:result=fmt.replace(data,ext,a["target"],old,new)
        elif ext not in fmt.BINARY:
            access.text_of(data,p.name)
            result=access.edited(data.decode("utf8"),old,new,p.name).encode("utf8")
        else:raise access.Refusal("kind",f"「{p.name}」不能按文字修改。","用 open_copy 取副本，改好后用 save_copy 交回。")
        return commit(root,rel,result,a["expected"],edited=True)
    if name=="write_file":
        return commit(root,rel,a["text"].encode("utf8"),a["expected"])
    raise ValueError("unknown tool")
import places, records # need the names above
readers=ThreadPoolExecutor(6,thread_name_prefix="search")
# Short messages for programs, and what they mean for people. The short one stays at the end.
MEANING=[(r"missing folder|directory|cwd|invalid path|Invalid project","找不到这个文件夹，或路径写法不对。","用 search_files 或 project_command(action='projects') 查到准确的名称。"),
 (r"^query|offset|invalid part","查询内容或位置无效。","查询不能为空，继续读取时使用上次返回的 next_offset。"),
 (r"backup","找不到这份备份，或它属于别的位置。","备份编号来自 write_file 或 edit_file 的回答。也可以请机主在「项目与改动」里撤销。"),
 (r"old must occur|unknown target","这个位置没有找到唯一匹配的原文。","重新读取文件，使用返回的位置标记和完整原文。"),
 (r"workspace offline","项目目录现在不可用。","请机主确认磁盘已连接。"),
 (r"encrypted PDF","PDF 已加密，或没有这一页。","请用户提供没有密码的版本，或核对页码。"),
 (r"image too large","图片超过 2400 万像素，没有预览。","用 open_copy 取副本，在工作机里缩小后查看。"),
 (r"verification failed","改动后的核对没有通过，原文件没有改动。","换一小段文字再试，或用 open_copy 处理整份文件。"),
 (r"job not found|job_id|not currently running","没有这个任务，或它已经结束。","用 project_command(action='jobs') 查看全部任务。")]
def explain(name,a,e):
    """What was refused, why, where, and how to go on. Nobody should have to guess."""
    if isinstance(e,PermissionError):return "文件正被另一个程序占用，或没有读写权限。原文件没有改动，请关闭占用它的程序后重试。"
    if isinstance(e,FileNotFoundError):e=access.Refusal("missing","找不到这个文件或文件夹。","用 search_files 查到准确的路径。")
    if type(e) is ValueError and str(e).isascii():
        found=next((x for x in MEANING if re.search(x[0],str(e))),None)
        if found:e=access.Refusal(str(e),*found[1:])
    if isinstance(e,access.Refusal):
        where=a.get("path") or a.get("folder") or a.get("project") or ""
        if not isinstance(where,str) or name=="review_changes":where=""
        return f"没有{records.WORDS.get(name,'执行')}{'「'+access.shown(where)+'」' if where else ''}。原因：{e.reason}{'可以这样继续：'+e.go_on if e.go_on else ''}（{e.code}）"
    return str(e) if type(e) in (ValueError,fmt.Replaced) else type(e).__name__
def reply(root,msg):
    name,a=msg["name"],msg["arguments"];note=records.told if root==BASE.parent else lambda *_:None
    try:
        result=perform(root,name,a)
        note(name,a);return dict(ok=True,result=result)
    except Exception as e:
        note(name,a,e);return dict(ok=False,error=explain(name,a,e))
