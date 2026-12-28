"""Several files of a project at once: all of them or none.

Used for the copy of a project in the workstation, and when Claude moves or removes files. Every original is kept before
anything changes. So the owner can take the step back in the review window, and Claude can with the backup number."""
import base64
import contextlib
import json
import os
import shutil
import stat
import threading
import time
import uuid
import zlib
from pathlib import Path

import changes
import copies
import files as f
import grants
import review_batches

fmt, access = f.fmt, f.access
FILES, ROOM = 20000, 1024**3  # what one copy in the workstation may hold
SECONDS = 7  # for one answer. What is left comes with the next one
ANSWER = 2_400_000
AWAY = access.BULK | {".git"}
_seen, _orders, _turn = {}, {}, threading.Lock()


def _inner(place):
    """project/folder as the requests write it, and the folder."""
    folder = f.check(f.PROJECTS, place, True)
    if folder == f.PROJECTS or not folder.is_dir():
        raise access.Refusal("missing", "找不到这个项目或文件夹。", "用 project_command(action='projects') 查看有哪些项目。")
    return f.rel(folder).as_posix(), folder


def _project(rel):
    name = rel.split("/")[0]
    return f.places.root(name) or f.PROJECTS/name


# ---------- handing out a whole project ----------
def look(place, folder, most=FILES, room=ROOM):
    """({inner name: stat}, [[inner name, why it stays on Windows]])"""
    found, left, total = {}, [], 0
    for base, dirs, names in os.walk(folder):
        inside = Path(base).relative_to(folder)
        above = (*place.split("/"), *inside.parts)
        made = any(changes.BUILDS.fullmatch(n) for n in names)
        keep = []
        for name in sorted(dirs):
            if name.casefold() in AWAY or made and name.casefold() in changes.BUILT:
                continue
            try:
                f.check(f.PROJECTS, "/".join((*above, name)), True)
                keep.append(name)
            except (OSError, ValueError) as refused:
                left.append([(inside/name).as_posix()+"/", _why(refused)])
        dirs[:] = keep
        for name in names:
            if name.startswith(("~$", ".cvm-")):
                continue
            path, inner = Path(base, name), (inside/name).as_posix()
            try:
                info = path.lstat()
            except OSError:
                continue
            refused = access.closed(name, False) or access.listed(above, name)
            if refused and not records().allowed(path) and not records().known(path, refused):
                left.append([inner, refused.reason])
            elif access.away(info) or not stat.S_ISREG(info.st_mode):
                left.append([inner, "链接，或还没有下载的云端文件"])
            elif info.st_nlink != 1:
                left.append([inner, "在磁盘上还有另一个名字"])
            elif info.st_size > fmt.MAX:
                left.append([inner, "超过 32 MB"])
            else:
                found[inner] = info
                total += info.st_size
                if len(found) > most or total > room:
                    raise access.Refusal("too-large", f"「{place}」的文件太多或太大（上限 {most} 个、{room >> 20} MB），不能作为一个整体处理。", "改为处理其中一个子文件夹，写成 项目名/子文件夹。")
    return found, left


def records():
    return f.records


def _why(error):
    return error.reason if isinstance(error, access.Refusal) else "没有读取权限" if isinstance(error, OSError) else str(error)


def tree(place):
    """Every file with its digest. Digests are remembered while size and time stay the same."""
    place, folder = _inner(place)
    found, left = look(place, folder)
    stop, more = time.monotonic()+SECONDS, False
    with _turn:
        known = _seen.setdefault(str(folder), {})
        while len(_seen) > 12:
            _seen.pop(next(iter(_seen)))
    files = {}

    def digest(item):
        inner, info = item
        row = known.get(inner)
        if row and row[:2] == (info.st_size, info.st_mtime_ns):
            return inner, row[2], info.st_size
        if time.monotonic() > stop:
            return inner, None, 0
        try:
            sha = f.digest(fmt.raw(folder/inner))
        except (OSError, ValueError) as error:
            return inner, error, 0
        if time.time_ns()-info.st_mtime_ns > 2_000_000_000:  # a change in the same moment would have the same time
            known[inner] = (info.st_size, info.st_mtime_ns, sha)
        return inner, sha, info.st_size
    for inner, sha, size in f.readers.map(digest, found.items()):
        if sha is None:
            more = True
        elif isinstance(sha, Exception):
            left.append([inner, "正被另一个程序占用，或没有读取权限"])
        else:
            files[inner] = dict(sha=sha, size=size)
    if more:
        return dict(more=True, done=len(files), all=len(found))
    pack = zlib.compress(json.dumps(dict(files=files, left=left), ensure_ascii=False).encode(), 6)
    return dict(pack=base64.b64encode(pack).decode())


def shown(target):
    """(content as Claude may have it, digest of the original, whether something is covered)."""
    data, ext = fmt.raw(target), target.suffix.lower()
    sha = f.digest(data)
    if ext in fmt.OFFICE or ext == ".pdf":
        copies.plain(data, ext, target.name)
    elif ext not in fmt.IMAGES and data:
        try:
            text, notes = access.mask(data.decode("utf8"), target.name) if access.readable(data) is not None else ("", None)
        except UnicodeError:
            notes = None
        if notes is None:
            access.whole_file(data, target.name)  # not UTF-8, so it goes as it is or not at all
        elif notes:
            return text.encode("utf8"), sha, True
    return data, sha, False


def many(place, names):
    """Many files in one answer, compressed. What did not fit is asked for again."""
    place, folder = _inner(place)
    if not isinstance(names, list) or not 0 < len(names) <= 1000:
        raise ValueError("invalid names")
    files, large, left, body, stop = {}, [], {}, [], time.monotonic()+SECONDS
    size = 0
    for name in names:
        if time.monotonic() > stop or size > ANSWER:
            break
        try:
            target = f.check(f.PROJECTS, place+"/"+name)
            with access.everything(records().allowed(target)):
                data, sha, covered = shown(target)
        except (OSError, ValueError) as error:
            left[name] = "文件已不在" if isinstance(error, FileNotFoundError) else _why(error)
            continue
        packed = zlib.compress(data, 6)
        if len(packed) > ANSWER:
            if covered:
                left[name] = "文件太大，而且有要遮住的密码"
            else:
                large.append(name)
            continue
        if size+len(packed) > ANSWER+500_000:
            break
        files[name] = dict(sha=sha, size=len(data), packed=len(packed), masked=covered)
        body.append(packed)
        size += len(packed)
    return dict(files=files, large=large, left=left, body=base64.b64encode(b"".join(body)).decode())


# ---------- one step for several files ----------
class Step:
    """before or after is None when the file does not exist then. A move keeps the file itself."""

    def __init__(self, rel, before, after, to=None):
        self.rel, self.before, self.after, self.to = rel, before, after, to

    def back(self):
        return Step(self.to, self.after, self.before, self.rel) if self.to else Step(self.rel, self.after, self.before)


@contextlib.contextmanager
def _making(new):
    """A new file may have a name an existing one could not be opened with, such as .env."""
    mark = f._making.set(new)
    try:
        yield
    finally:
        f._making.reset(mark)


def _taken(rel, now=None):
    with _making(now is None):
        path = f.check(f.PROJECTS, rel)
    if (fmt.raw(path) if os.path.lexists(path) else None) != now:
        raise access.Refusal("changed", f"内容冲突（conflict）：「{Path(rel).name}」刚刚被改过，这次没有动任何文件。", "重新读取，再在新内容上修改。")
    return path


def _room_for(rel):
    path = f.check(f.PROJECTS, str(Path(rel).parent.as_posix()), True)
    path.mkdir(parents=True, exist_ok=True)


def _do(step):
    if step.to:
        path, forget = _taken(step.rel, step.before), []
        _room_for(step.to)
        target = f.check(f.PROJECTS, step.to)
        same = target.exists() and path.samefile(target)  # only the spelling changes
        try:
            forget.append(changes.before(step.rel, path, step.before, None))
            forget.append(changes.before(step.to, target, None, step.after))
            access.settled(lambda: os.replace(path, target) if same else os.rename(path, target))
        except BaseException:
            for note in forget:
                note()
            raise
    elif step.after is None:
        path = f.check(f.PROJECTS, step.rel)
        forget = changes.before(step.rel, path, step.before, None)

        def remove():
            _taken(step.rel, step.before)
            path.unlink()
        try:
            access.settled(remove)
        except BaseException:
            forget()
            raise
    else:
        _room_for(step.rel)
        with _making(step.before is None):
            f._replace(f.PROJECTS, step.rel, step.after, step.before)


def _store(steps):
    number = uuid.uuid4().hex
    folder = f.policy.local(f.BASE/"backups"/number)
    folder.mkdir(parents=True)
    rows = []
    for i, step in enumerate(steps):
        for name, data in (("before", step.before), ("after", step.after)):
            if data is not None and (name == "before" or step.to):
                (folder/f"{i}.{name}").write_bytes(data)
        rows.append(dict(path=step.rel, to=step.to, before=None if step.before is None else f.digest(step.before), after=None if step.after is None else f.digest(step.after)))
    (folder/"record.json").write_text(json.dumps(dict(root=str(f.PROJECTS), files=rows), ensure_ascii=False), encoding="utf8")
    return number


def carry(steps):
    """Does all steps, or takes back what was done. Returns the backup number."""
    if not steps:
        return None
    with review_batches.exclusive():
        reserved = review_batches._reserved()
        for name in {rel for step in steps for rel in (step.rel, step.to) if rel}:
            if review_batches._key(f.PROJECTS/name) in reserved:
                raise ValueError(f"「{Path(name).name}」正在审阅。请机主先在 Windows「项目与改动」中处理。")
        for name in {(step.to or step.rel).split("/")[0] for step in steps}:
            if name != "工作台源码" and grants.review_only(_project(name)):
                raise ValueError("此项目要求先审阅，不能直接改动。请用 review_changes 提交已有文件的修改。")
        for step in steps:
            _taken(step.rel, step.before)
            if step.to and not (step.to.casefold() == step.rel.casefold()):
                _taken(step.to)
        own = [s for s in steps if s.after is not None and not s.to and f.records.sounds(s.rel) and (s.before is None or f.records.mine(f.PROJECTS/s.rel))]
        number, done = _store(steps), []
        try:
            for step in steps:
                _do(step)
                done.append(step)
        except BaseException as error:
            stuck = []
            for step in reversed(done):
                try:
                    _do(step.back())
                except (OSError, ValueError):
                    stuck.append(step.to or step.rel)
            if stuck:
                raise ValueError("中途失败，下面的文件没能自动还原，请用备份编号 "+number+" 还原："+"、".join(stuck[:10])) from error
            raise
        for step in own:
            with _making(True):
                f.records.made(f.PROJECTS/step.rel, f.digest(step.after))
    return number


def restore(number):
    """Takes one earlier step back as a whole. Files that were changed since then stop it."""
    folder = f.policy.local(f.BASE/"backups"/number)
    meta = json.loads(f.policy.local(folder/"record.json").read_bytes())
    if meta["root"] != str(f.PROJECTS):
        raise ValueError("backup mismatch")
    steps = []
    for i, row in enumerate(meta["files"]):
        def kept(name):
            data = fmt.raw(folder/f"{i}.{name}")
            if f.digest(data) != row[name]:
                raise ValueError("backup mismatch")
            return data
        now = None
        if row["after"] is not None:
            path = f.check(f.PROJECTS, row["to"] or row["path"])
            now = fmt.raw(path) if path.exists() else None
            if now is None or f.digest(now) != row["after"]:
                raise access.Refusal("changed", f"「{path.name}」后来又被改过，没有还原任何文件。", "先确认这个文件要保留哪一版。也可以请机主在「项目与改动」里逐个撤销。")
        steps.append(Step(row["path"], None if row["before"] is None else kept("before"), now, row["to"]).back())
    return dict(restored=len(steps), backup=carry(steps[::-1]))


# ---------- taking in from the workstation ----------
def _filled(old, new, name):
    """Puts the covered values of the original back. Every cover has to be there still, in the same order."""
    text, values, at = old.decode("utf8"), [], 0
    for start, end, *_ in access.scan(text, name):
        values += [access.HIDDEN]*text[at:start].count(access.HIDDEN)+[text[start:end]]
        at = end
    values += [access.HIDDEN]*text[at:].count(access.HIDDEN)
    parts = new.decode("utf8").split(access.HIDDEN)
    if len(parts) != len(values)+1:
        raise access.Refusal("hidden-part", "遮住的密码（●●●●●●）被删掉或多出来了。", "保留原来的每一处 ●●●●●●，写回时会换成原来的内容。密码本身请机主自己修改。")
    return "".join(x for pair in zip(parts, [*values, ""]) for x in pair).encode("utf8")


def apply(place, tickets, rows, remove=(), order=None):
    """The changed files of a copy. Checks every one first, then changes all of them or none."""
    place, folder = _inner(place)
    if not access.strict():
        place = f.may_change(folder, folder).as_posix()
    root = _project(place)
    if len(rows)+len(remove) > 5000:
        raise ValueError("一次最多写回 5000 个文件。请分成几个子文件夹处理。")
    if grants.review_only(root):
        raise ValueError("这个项目要求先审阅，不能整批写回。请用 save_copy(preview=true) 和 review_changes 提交。")
    bodies = [copies.body(t["id"], t["sha256"]) for t in tickets]
    steps, refused, changed, result, lost = [], {}, [], {}, {}
    for row in rows:
        name, new = row["path"], bodies[row["ticket"]][row["offset"]:row["offset"]+row["size"]]
        if f.digest(new) != row["sha256"]:
            raise ValueError("传输不完整，请重新保存。没有改动任何文件。")
        try:
            with _making(row["expected"] == "new"):
                target = f.check(f.PROJECTS, place+"/"+name)
            rel = f.rel(target).as_posix()
            with access.everything(records().allowed(target)):
                old = fmt.raw(target) if os.path.lexists(target) else None
                if old is not None and f.digest(old) == row["sha256"] and not row.get("masked"):
                    result[name] = row["sha256"]
                    continue
                if (f.digest(old) if old is not None else "new") != row["expected"]:
                    changed.append(name)
                    continue
                access.no_program(target.name)
                if row.get("masked") and old is not None:
                    new = _filled(old, new, target.name)
                if new or target.suffix.lower() in fmt.BINARY:
                    copies.examine(new, target.suffix.lower(), old, target.name)
                if old is not None and target.suffix.lower() in fmt.OFFICE:
                    missing = copies.compare(old, new, target.suffix.lower())["missing"]
                    if missing:
                        lost[name] = missing
            steps.append(Step(rel, old, new))
            result[name] = f.digest(new)
        except (OSError, ValueError) as error:
            refused[name] = _why(error)
    granted = grants.autonomous(root)
    for row in remove if granted else ():
        try:
            target = f.check(f.PROJECTS, place+"/"+row["path"])
            if not os.path.lexists(target):
                continue
            old = fmt.raw(target)
            if f.digest(old) != row["expected"]:
                changed.append(row["path"])
                continue
            steps.append(Step(f.rel(target).as_posix(), old, None))
        except (OSError, ValueError) as error:
            refused[row["path"]] = _why(error)
    if changed:
        return dict(state="changed", files=changed[:50])
    if refused:
        return dict(refused=dict(list(refused.items())[:200]))
    number = carry(steps)
    for t in tickets:
        copies.drop(t["id"])
    if not steps:
        return dict(files=result, removed=granted)
    return dict(files=result, removed=granted, backup=number, undo="机主可以在 Windows「项目与改动」里撤销。整批还原用 restore_file 和这个 backup。",
                **(dict(missing=lost, hint="这些 Office 文件比原件少了内容。如果用户没有要求删除，请用 restore_file 还原。") if lost else {}))


def ordered(order, work):
    """A long step goes on while the workstation asks again with the same number, also after a broken connection."""
    if not isinstance(order, str) or not copies.TICKET.fullmatch(order):
        raise ValueError("无效的传输编号。")
    with _turn:
        job = _orders.get(order)
        if job is None:
            job = _orders[order] = dict(done=threading.Event())
            while len(_orders) > 200 and next(iter(_orders.values()))["done"].is_set():
                _orders.pop(next(iter(_orders)))

            def run():
                try:
                    job["result"] = work()
                except BaseException as error:
                    job["error"] = error
                finally:
                    job["done"].set()
            threading.Thread(target=run, daemon=True).start()
    if not job["done"].wait(20):
        return dict(more=True)
    if "error" in job:
        raise job["error"]
    return job["result"]


# ---------- moving and removing ----------
def _spot(rel, folder=None):
    path = f.check(f.PROJECTS, rel, folder) if folder is not None else None
    if path is None:
        try:
            path = f.check(f.PROJECTS, rel)
        except access.Refusal as refused:
            if refused.code != "kind":
                raise
            path = f.check(f.PROJECTS, rel, True)
    if not access.strict():
        f.may_change(path)
    parts = f.rel(path).parts
    if len(parts) < 2:
        raise access.Refusal("project", "项目文件夹本身不能改名或删除。", "请机主在 Windows 上处理整个项目。")
    return path


def _content(rel, path):
    """Every file of a folder that is moved or removed. All of them have to be kept, otherwise nothing happens."""
    found, left = look(rel, path, 2000, 300*1024*1024)
    if left:
        raise access.Refusal("cannot-keep", f"「{path.name}」里有不能保存原版的内容："+"、".join(f"{n}（{why}）" for n, why in left[:3])+"。", "只处理其他文件，或请机主在 Windows 上处理这个文件夹。")
    for base, dirs, _ in os.walk(path):
        if any(d.casefold() == ".git" for d in dirs):
            raise access.Refusal("git-internal", f"「{path.name}」里有 Git 历史，不能整个移动或删除。", "只处理里面的文件，或请机主在 Windows 上处理。")
        dirs[:] = [d for d in dirs if d.casefold() not in access.BULK]
    return found


def organize(steps):
    """Moves, renames and removals that belong together."""
    if not isinstance(steps, list) or not 1 <= len(steps) <= 100 or not all(isinstance(x, dict) for x in steps):
        raise ValueError("steps 需要 1 到 100 项，每项写明 do、path，移动时还要 to。")
    roots = {_project(f.rel(_spot(x.get("path"))).as_posix()) for x in steps}
    for root in roots:
        grants.need_work(root)
    todo, empty, answer = [], [], dict(moved=[], removed=[])
    for x in steps:
        path = _spot(x["path"])
        rel = f.rel(path).as_posix()
        if not os.path.lexists(path):
            raise access.Refusal("missing", f"找不到「{rel}」，没有动任何文件。", "用 search_files 查到准确的路径。")
        folder = path.is_dir()
        inner = {"": path.lstat()} if not folder else _content(rel, path)
        if x.get("do") == "move":
            goal = x.get("to")
            if not isinstance(goal, str):
                raise ValueError("移动或改名要在 to 里写明新的位置。")
            target = f.check(f.PROJECTS, goal, folder)
            if not access.strict():
                f.may_change(target, target.parent, True)
            to = f.rel(target).as_posix()
            if target.exists() and not target.samefile(path) or folder and to.casefold().startswith(rel.casefold()+"/"):
                raise access.Refusal("taken", f"「{to}」已经有内容，没有动任何文件。", "换一个名字，或先处理那里的文件。")
            grants.need_work(_project(to))
            if not folder:
                access.no_program(target.name) if path.suffix.casefold() != target.suffix.casefold() else None
            for name in inner:
                data = fmt.raw(path/name if name else path)
                todo.append(Step(rel+("/"+name if name else ""), data, data, to+("/"+name if name else "")))
            answer["moved"].append([rel, to])
            goals = target
        elif x.get("do") == "delete":
            for name in inner:
                data = fmt.raw(path/name if name else path)
                if x.get("expected") and not name and f.digest(data) != x["expected"]:
                    raise access.Refusal("changed", f"内容冲突（conflict）：「{rel}」在读取之后被改过，没有动任何文件。", "重新读取，确认后再删除。")
                todo.append(Step(rel+("/"+name if name else ""), data, None))
            answer["removed"].append(rel)
            goals = None
        else:
            raise ValueError("do 只能是 move 或 delete。")
        if folder:
            empty.append((path, goals))
    if len(todo) > 2000:
        raise access.Refusal("too-large", "一次最多移动或删除 2000 个文件。", "分成几次处理。")
    number = carry(todo)
    rest = [f.rel(path).as_posix() for path, goal in empty if not (_along(path, goal) if goal else _clear(path))]
    return dict({k: v for k, v in answer.items() if v}, files=len(todo),
                **(dict(rest=rest, note="这些文件夹里还有构建产物或正在使用的文件，没有动。确定不要时用 project_command(execution='offline') 删除。") if rest else {}), **(dict(backup=number, undo="整批还原用 restore_file 和这个 backup，机主也可以在「项目与改动」里撤销。") if number else {}))


def _along(path, goal):
    """Packages, build results and empty folders go along with the files that were moved. Returns whether nothing is left."""
    with contextlib.suppress(OSError):
        for base, dirs, names in os.walk(path):
            there = goal/Path(base).relative_to(path)
            there.mkdir(parents=True, exist_ok=True)
            for name in [*dirs, *names]:
                if not os.path.lexists(there/name):
                    os.rename(Path(base, name), there/name)
                    if name in dirs:
                        dirs.remove(name)
        for base, dirs, names in os.walk(path, topdown=False):
            os.rmdir(base)
    return not path.exists()


def _clear(path):
    """What is left of a folder whose files are gone: empty folders, and packages or caches that are made again."""
    with contextlib.suppress(OSError):
        for base, dirs, names in os.walk(path):
            for name in [d for d in dirs if d.casefold() in access.BULK]:
                shutil.rmtree(Path(base, name))
                dirs.remove(name)
        for base, dirs, names in os.walk(path, topdown=False):
            os.rmdir(base)
    return not path.exists()


# ---------- several files in one answer ----------
def read(root, paths):
    if not isinstance(paths, list) or not 1 <= len(paths) <= 60 or not all(isinstance(x, str) for x in paths):
        raise ValueError("paths 需要 1 到 60 个文件路径。")
    rows, size = [], 0
    for path in dict.fromkeys(paths):
        if size > 600_000:
            rows.append(dict(path=path, later=True))
            continue
        try:
            row = f.perform(root, "read_file", dict(path=path))
            row.pop("image", None)
        except Exception as error:
            row = dict(error=f.explain("read_file", dict(path=path), error))
        size += len(json.dumps(row, ensure_ascii=False))
        rows.append(dict(path=path, **row))
    more = [r["path"] for r in rows if r.get("later")]
    return dict(files=[r for r in rows if not r.get("later")], **(dict(next_paths=more) if more else {}))
