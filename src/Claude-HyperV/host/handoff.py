"""Offline filtered export. Never load project Git configuration or run project code."""
import collections
import ctypes
import datetime
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path

ROOT = Path(__file__).absolute().parents[1]
sys.path.append(str(ROOT.parent/"Claude-HostFiles"))
import access

OUT = ROOT / "shared/handoff"
LIMIT = 25 * 1024 * 1024
JUNK = set(".git node_modules .venv venv __pycache__ dist build target .next .cache out bin obj".split())
PROTECTED = ("profiles","state","vm","logs","tools","media","shared","app/runtime")
# Folders of the network programs and of keys. They are never a project and never part of a package.
PRIVATE = set("claude-cage claude-novproxy antigravity-novproxy".split()) | access.KEY_FOLDERS
PROMPT = "请手动打开 /mnt/CVMFILES/to-vm/ 中的 {name}，解压后阅读 HANDOFF.md 和源码包。完成后将成果、补丁和更新后的 HANDOFF.md 保存到 /mnt/CVMFILES/from-vm/ 的新批次目录。"


def excluded(name,directory=True):
    """Why something is left out when a whole project is packed, or None."""
    lower = name.casefold()
    if lower in PRIVATE:
        return "sensitive-name"
    if directory and lower in JUNK:
        return "excluded-directory"
    why = access.closed(name,directory)
    if why:
        return "unsafe-name" if why.code=="name" else "sensitive-name"
    return "unsafe-name" if access.scan(name) else None


def barred(name,directory=False):
    """The same for a file the owner picked. There a folder called build or a list of accounts is a decision, no accident."""
    why = access.closed(name,directory)
    return name.casefold() in PRIVATE or bool(why and why.code!="maybe-keys") or bool(access.scan(name))


def reserved(path):
    """Where Windows and other programs keep their own data. Decided by the place, a project may have a folder of the same name."""
    parts = [part.casefold() for part in path.parts[1:]]
    if parts[:1] in (["windows"],["programdata"]) or path.is_relative_to(os.environ.get("SystemRoot",r"C:\Windows")):
        return parts[0]
    if parts[:1]==["users"] and len(parts)>2 and parts[2] in ("appdata",".config",".claude",".codex"):
        return parts[2]
    return None


def local(raw,tool=False):
    path = Path(raw)
    if (not re.match(r"^[A-Za-z]:[\\/]",os.fspath(raw)) or len(path.parts)<2 or
            any(part.casefold() in PRIVATE or ":" in part or part.endswith((".", " ")) or
                re.search(r"~\d",part) or os.path.isreserved(part) for part in path.parts[1:]) or
            ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2,3) or
            reserved(path) and not (tool and reserved(path)!="programdata")):
        raise ValueError("path")
    for component in (*reversed(path.parents),path):
        if os.path.lexists(component) and component.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("link")
    return path


def source(raw):
    path = local(raw)
    if ((ROOT/"tmp").is_relative_to(path) or any(access.odd(part) or part.casefold()==".git" for part in path.parts[1:]) or
            any(path.is_relative_to(ROOT/name) for name in PROTECTED)
            or not path.is_dir()):
        raise ValueError("path")
    return path


def plain(data,name=""):
    """Text without control characters and without anything that looks like a real key or password."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError:
        return False
    return not re.search(r"[\x00-\x08\x0b\x0e-\x1f]",text) and not access.scan(text,name)


def read_file(path,limit=LIMIT):
    info = local(path).lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>limit:
        return None
    with path.open("rb") as stream:
        if not os.path.samestat(info,os.fstat(stream.fileno())):
            raise ValueError("changed")
        data = stream.read(limit+1)
    return data if len(data)<=limit and plain(data,path.name) else None


def mirror(folder,dest,skipped,git=None,tracked=None):
    names = set()
    candidates = []
    def visit(current):
        for entry in local(current).iterdir():
            reason = "project-private" if any(entry==ROOT/name for name in PROTECTED) else excluded(entry.name,entry.is_dir())
            if tracked and tracked.get(entry.relative_to(folder).as_posix(),"100644") not in ("100644","100755"):
                reason="git-link"
            if not reason:
                info = entry.lstat()
                if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    reason = "reparse-point"
                elif entry.is_dir():
                    visit(entry)
                    continue
                elif info.st_size>LIMIT:
                    if git and entry.name==".gitignore":
                        raise ValueError("oversize ignore policy")
                    reason = "over-25-MiB"
                else:
                    candidates.append(entry.relative_to(folder).as_posix())
            if reason:
                skipped[reason] += 1
    visit(folder)
    def publish(name,data):
        target=dest/name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(data)
        names.add(name)
    ignored=set()
    if git:
        for name in candidates:
            if Path(name).name==".gitignore":
                data=read_file(folder/name)
                if data is None:
                    raise ValueError("unsafe ignore policy")
                publish(name,data)
        pending=set(candidates)-set(tracked)
        if pending:
            result=git.run("check-ignore","--no-index","-z","--stdin",data=b"".join(
                name.encode()+b"\0" for name in pending),check=False)
            if result.returncode not in (0,1):
                raise ValueError("ignore policy")
            ignored={row.decode() for row in result.stdout.split(b"\0") if row}
    for name in candidates:
        if name in ignored:
            names.discard(name)
            skipped["git-ignored"]+=1
        elif name not in names:
            data=read_file(folder/name)
            if data is None:
                skipped["secret-opaque-or-linked"]+=1
            else:
                publish(name,data)
    return names


def zip_files(archive,folder,names):
    with zipfile.ZipFile(archive,"x",zipfile.ZIP_DEFLATED) as output:
        for name in sorted(names):
            output.write(folder/name,name)


def git_exe():
    candidates = [Path(os.environ["ProgramFiles"])/"Git/cmd/git.exe"]
    candidates += [Path(part)/"git.exe" for part in os.get_exec_path() if Path(part).is_absolute()]
    for path in candidates:
        try:
            local(path,tool=True)
        except (ValueError,OSError):
            continue
        if path.is_file():
            return str(path)
    return None


class Git:
    def __init__(self,executable,scratch,work):
        self.exe = executable
        self.cwd = work
        self.env = {key:os.environ[key] for key in ("SYSTEMROOT","WINDIR") if key in os.environ}
        self.env["PATH"]=os.pathsep.join(map(str,(Path(executable).parent,Path(os.environ["SystemRoot"])/"System32",Path(os.environ["SystemRoot"]))))
        self.env.update(HOME=str(scratch),TEMP=str(scratch),TMP=str(scratch),GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL=os.devnull,GIT_ATTR_NOSYSTEM="1",GIT_TERMINAL_PROMPT="0",
                        GIT_ALLOW_PROTOCOL="",GIT_NO_LAZY_FETCH="1",GIT_NO_REPLACE_OBJECTS="1",
                        GIT_AUTHOR_NAME="Handoff",GIT_COMMITTER_NAME="Handoff",
                        GIT_AUTHOR_EMAIL="handoff@invalid",GIT_COMMITTER_EMAIL="handoff@invalid",
                        GIT_DIR=str(scratch/"repo"),GIT_WORK_TREE=str(work))
        self.run("init","-q","--template=")

    def run(self,*args,data=None,check=True):
        proc = subprocess.run([self.exe,"-c","core.hooksPath=NUL","-c","core.autocrlf=false",
                               "-c","core.fsmonitor=false","-c","gc.auto=0",*args],
                              cwd=self.cwd,env=self.env,input=data or b"",capture_output=True,timeout=120)
        if check and proc.returncode:
            raise ValueError("git")
        return proc.stdout if check else proc

    def files(self,*args):
        return [row.decode("utf-8") for row in self.run(*args).split(b"\0") if row]


def meta_read(path,limit):
    info = local(path).stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>limit:
        raise ValueError("metadata")
    return path.read_bytes()


def git_inputs(repo,git):
    meta = local(repo/".git")
    if not meta.is_dir():
        raise ValueError("external gitdir")
    head = meta_read(meta/"HEAD",4096).decode().strip()
    branch = "detached"
    if head.startswith("ref: "):
        ref = head[5:]
        if not ref.startswith("refs/heads/") or any(access.odd(part) for part in ref.split("/")):
            raise ValueError("ref")
        branch = ref[11:]
        if local(meta/ref).is_file():
            head = meta_read(meta/ref,128).decode().strip()
        else:
            refs = meta_read(meta/"packed-refs",LIMIT).decode().splitlines()
            head = next(row.split(" ")[0] for row in refs if row.endswith(" "+ref))
    if not re.fullmatch("[0-9a-f]{40}",head):
        raise ValueError("unsupported commit")
    objects = local(meta/"objects")
    for folder,dirs,files in os.walk(objects):
        for name in dirs+files:
            local(Path(folder)/name)
    if any(os.path.lexists(objects/"info"/name) for name in ("alternates","http-alternates")):
        raise ValueError("external objects")
    git.env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = str(objects)
    index = Path(git.env["GIT_DIR"])/"index"
    git.env["GIT_INDEX_FILE"] = str(local(meta/"index"))
    git.env["GIT_OPTIONAL_LOCKS"] = "0"
    tracked = {}
    for row in git.files("ls-files","--stage","-z"):
        header,name=row.split("\t",1)
        mode,_,stage=header.split()
        if stage!="0":
            raise ValueError("unmerged index")
        tracked[name]=mode
    del git.env["GIT_INDEX_FILE"]
    ignore = local(meta/"info/exclude")
    if ignore.exists():
        contents = read_file(ignore)
        if contents is None:
            raise ValueError("exclude")
        (index.parent/"info").mkdir(exist_ok=True)
        (index.parent/"info/exclude").write_bytes(contents)
    return head,branch,tracked


def git_pack(repo,work,scratch,payload,skipped,executable):
    git = Git(executable,scratch,work)
    head,branch,tracked = git_inputs(repo,git)
    names=mirror(repo,work,skipped,git,tracked)
    checked = {}
    def tree(commit,collect=False):
        clean = True
        entries = {}
        for row in git.files("ls-tree","-r","-z",commit):
            header,name = row.split("\t",1)
            mode,kind,oid = header.split()
            *above,last = name.split("/")
            reason = next(filter(None,(*map(excluded,above),excluded(last,False))),None)
            if not reason and (kind!="blob" or mode not in ("100644","100755")):
                reason = "git-link"
            if not reason:
                if (oid,name) not in checked:
                    size = int(git.run("cat-file","-s",oid))
                    checked[oid,name] = ("over-25-MiB" if size>LIMIT else
                                    None if plain(git.run("cat-file","blob",oid),last) else "secret-opaque-or-linked")
                reason = checked[oid,name]
            if reason:
                clean = False
                if collect:
                    skipped[reason] += 1
            else:
                entries[name] = (mode,oid)
        return clean,entries

    clean,baseline = tree(head,True)
    commits = git.run("rev-list","--max-count=257",head).decode().splitlines()
    clean = clean and len(commits)<=256 and all(plain(git.run("cat-file","commit",commit),"commit.md") and
            (commit==head or tree(commit)[0]) for commit in commits)
    def set_index(entries):
        git.run("read-tree","--empty")
        if entries:
            git.run("update-index","-z","--index-info",data=b"".join(
                (mode+" "+oid+"\t"+name+"\0").encode() for name,(mode,oid) in entries.items()))
    set_index(baseline)
    base = head
    if not clean:
        skipped["history-omitted"] += 1
        base = git.run("commit-tree",git.run("write-tree").decode().strip(),"-m","Filtered HEAD snapshot").decode().strip()
    git.run("update-ref","refs/heads/handoff",base)
    git.run("symbolic-ref","HEAD","refs/heads/handoff")
    git.run("bundle","create",str(payload/"project.bundle"),"HEAD","refs/heads/handoff")
    current = {}
    for name in tracked.keys() & names:
        oid = git.run("hash-object","-w","--stdin",data=(work/name).read_bytes()).decode().strip()
        current[name] = (tracked[name],oid)
    for name in (baseline.keys() & tracked) - names:
        try:
            present=os.path.lexists(local(repo/name))
        except ValueError:
            present=True
        if present:
            current[name] = baseline[name]
    set_index(current)
    diff = git.run("diff","--cached","--no-ext-diff","--no-textconv","--no-renames","--binary",base)
    if diff:
        (payload/"working-tree.patch").write_bytes(diff)
    untracked = set(git.files("ls-files","--others","--exclude-standard","-z")) & (names-tracked.keys())
    skipped["git-ignored"] += len(names-tracked.keys()-untracked)
    if untracked:
        zip_files(payload/"untracked.zip",work,untracked)
    return head,branch,("original HEAD" if clean else "filtered HEAD snapshot; original history excluded")


def push(req,scratch):
    repo = source(req["projectPath"])
    fields = [req.get(key) or "" for key in ("task","notes")]
    if any(len(value)>65536 or not plain(value.encode(),"note.md") for value in fields):
        raise ValueError("unsafe description")
    supplied = ""
    if req.get("handoffFile"):
        path = local(req["handoffFile"])
        if barred(path.name) or any(path.is_relative_to(ROOT/name) for name in ("profiles","state","logs","vm")):
            raise ValueError("unsafe instructions")
        data = read_file(path,65536)
        if data is None:
            raise ValueError("unsafe instructions")
        supplied = data.decode("utf-8-sig")
    work = scratch/"work";work.mkdir()
    payload = scratch/"payload";payload.mkdir()
    skipped = collections.Counter()
    head,branch,mode = "-","-","filtered source"
    executable = git_exe() if os.path.lexists(repo/".git") else None
    if executable:
        head,branch,mode = git_pack(repo,work,scratch,payload,skipped,executable)
    else:
        names=mirror(repo,work,skipped)
        zip_files(payload/"source.zip",work,names)
    stamp = datetime.datetime.now().astimezone()
    safe = re.sub(r"[^\w.-]","_",repo.name)[:58]
    directory = local(OUT);directory.mkdir(exist_ok=True,parents=True)
    name = f"{safe}-handoff-{stamp:%Y%m%d-%H%M%S}.zip"
    if os.path.lexists(directory/name):
        name = f"{safe}-{uuid.uuid4().hex}-handoff-{stamp:%Y%m%d-%H%M%S}.zip"
    prompt = PROMPT.format(name=name)
    report = (f"# 项目交接：{safe}\n\n时间：{stamp.isoformat()}\n\nGit：{branch} / {head}\n\n归档模式：{mode}\n\n"
              f"归档内容：{', '.join(sorted(path.name for path in payload.iterdir()))}\n\n"
              f"跳过项目数（目录以一个项目计）：{json.dumps(skipped,sort_keys=True)}\n\n"
              f"## 任务目标\n{fields[0] or '参见手动提供的任务。'}\n\n## 约束与备注\n{fields[1]}\n\n"
              "仅离线处理静态文件。请将成果、补丁、摘要和更新后的 HANDOFF.md 放入 /mnt/CVMFILES/from-vm/ 的新批次目录。\n")
    (payload/"HANDOFF.md").write_text((supplied+"\n\n" if supplied else "")+report,encoding="utf-8")
    (payload/"PROMPT_FOR_CLAUDE.txt").write_text(prompt,encoding="utf-8")
    archive = scratch/name
    zip_files(archive,payload,[path.name for path in payload.iterdir()])
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream,"sha256").hexdigest()
    try:
        archive.rename(directory/name)
    except FileExistsError:
        archive.unlink()
        name = f"{safe}-{uuid.uuid4().hex}-handoff-{stamp:%Y%m%d-%H%M%S}.zip"
        prompt = PROMPT.format(name=name)
        (payload/"PROMPT_FOR_CLAUDE.txt").write_text(prompt,encoding="utf-8")
        zip_files(archive,payload,[path.name for path in payload.iterdir()])
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream,"sha256").hexdigest()
        archive.rename(directory/name)
    return dict(archivePath=str(directory/name),sha256=digest,sent=False,skipped=dict(skipped),promptText=prompt)


def pull(req,scratch):
    repo = source(req["projectPath"]) if req.get("projectPath") else None
    inbox = local(ROOT/"shared/from-vm")
    summaries,artifacts,previews = [],[],[]
    git = None
    if inbox.exists():
        for folder,dirs,files in os.walk(inbox):
            dirs[:] = [name for name in dirs if not excluded(name) and not (Path(folder)/name).lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT]
            for name in sorted(files):
                if excluded(name,False):
                    continue
                path = Path(folder)/name
                if path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    continue
                rel = path.relative_to(inbox).as_posix()
                if name.lower()=="handoff.md":
                    value = read_file(path,65536)
                    summaries.append(dict(file=rel,summary=value.decode("utf-8-sig") if value is not None else "[withheld]"))
                if path.suffix.lower() not in (".zip",".bundle",".patch",".diff"):
                    continue
                artifacts.append(rel)
                if repo and path.suffix.lower() in (".patch",".diff"):
                    data = read_file(path)
                    status,stats = "withheld",""
                    if data is not None and git_exe():
                        if not git:
                            work = scratch/"preview";work.mkdir()
                            mirror(repo,work,collections.Counter())
                            git = Git(git_exe(),scratch,work)
                        proc = git.run("apply","--check","--stat","-",data=data,check=False)
                        status = "applicable" if proc.returncode==0 else "not-applicable"
                        lines = proc.stdout.decode("utf-8","replace").splitlines()
                        if lines and re.fullmatch(r"\s*\d+ files? changed(?:, \d+ (?:insertions?\(\+\)|deletions?\(-\)))*",lines[-1]):
                            stats = lines[-1].strip()
                    elif data is not None:
                        status = "git-unavailable"
                    previews.append(dict(file=rel,status=status,stat=stats))
    return dict(receivePath=str(inbox),summaries=summaries,artifacts=artifacts,previews=previews)


def main():
    req = json.load(sys.stdin)
    if req["action"]=="Validate":
        source(req["projectPath"])
        print('{"ok":true}')
        return
    with tempfile.TemporaryDirectory(dir=local(ROOT/"tmp"),prefix="handoff-") as folder:
        result = (push if req["action"]=="Push" else pull)(req,Path(folder))
    print(json.dumps(result,ensure_ascii=True))


if __name__=="__main__":
    try:
        main()
    except Exception:
        sys.exit("Handoff refused: check local paths, Git metadata and input policy.")
