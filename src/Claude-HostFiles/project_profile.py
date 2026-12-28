"""Read-only metadata shared by local preview and the registered-project service."""
from pathlib import Path
import os
import re
import stat
import files as f

MAX_INSPECT_ENTRIES = 20000
_PRIVATE = stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM
_LANGUAGES = (
    ("Python", {"pyproject.toml", "requirements.txt", "setup.py"}, (".py",)),
    ("JavaScript / TypeScript", {"package.json", "tsconfig.json"}, (".js",".ts",".jsx",".tsx")),
    ("C#", set(), (".csproj",".cs",".sln")),
    ("Rust", {"cargo.toml"}, (".rs",)),
    ("Go", {"go.mod"}, (".go",)),
)
_MARKERS = frozenset().union(*(names for _, names, _ in _LANGUAGES))


def _visible_entries(folder, limit):
    # Bound the raw scan, including excluded entries, and never fetch file bodies.
    with os.scandir(folder) as entries:
        for i, entry in enumerate(entries):
            if i >= limit:
                raise ValueError("目录条目过多，请选择更具体的子目录。未返回不完整的统计。")
            try:
                if entry.name.startswith(".") or f.deny(entry.name, directory=False) or re.search(r"[\ud800-\udfff\u202a-\u202e\u2066-\u2069]",entry.name):
                    continue
                info = entry.stat(follow_symlinks=False)
                if f.access.away(info) or info.st_file_attributes & _PRIVATE:
                    continue
                if stat.S_ISDIR(info.st_mode):
                    if not f.deny(entry.name):
                        yield entry.name, None
                elif stat.S_ISREG(info.st_mode):
                    # DirEntry.stat() on Windows does not supply a reliable link count.
                    info = os.stat(entry.path, follow_symlinks=False)
                    if (info.st_nlink == 1 and stat.S_ISREG(info.st_mode)
                            and not f.access.away(info)):
                        yield entry.name, info.st_size
            except FileNotFoundError:
                raise ValueError("目录内容已变化，请重新查询。") from None


def profile(root):
    """Bounded hints only. Do not parse or execute project configuration."""
    # Entries below a blocked directory must not appear, even as language hints.
    pending = [""]
    markers = []
    kinds = set()
    limited = False
    for rel in pending:
        try:
            folder = _directory(root, rel)
            for name, size in _visible_entries(folder, 256):
                key = name.casefold()
                child = (rel + "/" + name).lstrip("/")
                if size is None:
                    if ((not rel and key in ("src","resources","app","packages","frontend","backend"))
                            or (rel.casefold()=="resources" and key=="app")
                            or rel.casefold()=="packages"):
                        if len(pending) < 18:
                            pending.append(child)
                        else:
                            limited = True
                    continue
                if key in _MARKERS or key.endswith((".csproj",".sln")):
                    if len(markers) < 24:
                        markers.append(child)
                    else:
                        limited = True
                for kind, names, ext in _LANGUAGES:
                    if key in names or key.endswith(ext):
                        kinds.add(kind)
        except (ValueError, OSError):
            limited = True
    return dict(kind="、".join(kind for kind,_,_ in _LANGUAGES if kind in kinds) or "普通项目",
                markers=sorted(markers,key=str.casefold), hints_limited=limited)


def _directory(root,rel):
    # Validate each component before walking into it. No placeholders or junctions.
    folder=f.access.ordinary(root)
    for part in [""] + (rel.split("/") if rel else []):
        if part:
            folder=f.check(folder,part,True)
        try:info=folder.lstat()
        except FileNotFoundError:raise f.access.Refusal("missing",f"找不到文件夹「{rel}」。","用 search_files 查到准确的名称。") from None
        strict=f.access.strict()
        if (not stat.S_ISDIR(info.st_mode) or (f.access.away if strict else f.access.linked)(info)
                or (part or strict) and info.st_file_attributes & _PRIVATE):
            raise ValueError("请使用普通本地文件夹。")
    return folder


def details(root,cwd=None,extension=None,*,display=False):
    if extension is not None:
        if not isinstance(extension,str) or not re.fullmatch(r"\.?[a-zA-Z0-9][a-zA-Z0-9_+-]{0,23}",extension):
            raise ValueError("扩展名只需一个后缀，如 js 或 .js。")
        extension = "." + extension.lstrip(".").lower()
    if cwd is None:
        cwd = ""
    if not isinstance(cwd,str) or len(cwd)>512:
        raise ValueError("需要相对项目路径。")
    cwd = cwd.replace("\\","/")
    if cwd and any(not p or ":" in p or p.endswith((".", " ")) for p in cwd.split("/")):
        raise ValueError("需要相对项目路径。")
    folder = _directory(root, cwd)
    stamp = folder.stat()
    count = size = 0
    folders, groups = [], {}
    for name, length in _visible_entries(folder, MAX_INSPECT_ENTRIES):
        if length is None:
            if display:
                folders.append(name)
            continue
        suffix = Path(name).suffix.casefold()
        if extension and suffix != extension:
            continue
        count += 1
        size += length
        if display:
            key = suffix if re.fullmatch(r"\.[a-z0-9][a-z0-9+_-]{0,18}",suffix) else ("其他" if suffix else "无后缀")
            item = groups.setdefault(key,dict(name=key,count=0,bytes=0))
            item["count"] += 1
            item["bytes"] += length
    result = dict(cwd=cwd,**profile(root),
                  files=dict(extension=extension, recursive=False, count=count, bytes=size))
    if display:
        types = sorted(groups.values(),key=lambda it:(-it["bytes"],it["name"]))
        result.update(folders=sorted(folders,key=str.casefold)[:300], folder_count=len(folders),
                      types=types[:128], type_count=len(types))
    after = _directory(root,cwd).stat()
    if not os.path.samestat(stamp,after) or stamp.st_mtime_ns != after.st_mtime_ns:
        raise ValueError("文件夹已变化，请刷新后再试。")
    return result
