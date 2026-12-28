"""Remembers what a file looked like before Claude changed it, so the owner can compare and undo later.

One folder per project, outside all projects: objects/ holds original contents by their SHA-256, inbox/ holds one
small note per change. The review window collects the notes. Record lines match Store.cs: text, then "#" and a checksum."""
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

import files as f

EPOCH = 621355968000000000  # .NET ticks at 1970-01-01


def home(ref):
    return f.policy.local(f.BASE/"changes"/ref[:32])


def _write(path, data):
    temp = path.with_name("in-"+uuid.uuid4().hex)
    try:
        with temp.open("xb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        f.access.settled(lambda: os.replace(temp, path))
    finally:
        temp.unlink(missing_ok=True)


def _lines(path, *rows):
    body = "".join(row+"\n" for row in rows).encode()
    _write(path, body+b"#"+f.digest(body).encode()+b"\n")


def _keep(folder, data):
    name = f.digest(data)
    path = folder/"objects"/name[:2]/name
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.is_file() or path.stat().st_size != len(data) or f.digest(path.read_bytes()) != name:
        _write(path, data)
    else:
        os.utime(path)  # needed again, so the review window does not clean it up
    return name


def _folder(project, root):
    """The record folder of one project. A project folder that was replaced gets a new one."""
    import grants
    folder = home(grants.record(root).stem)
    (folder/"inbox").mkdir(parents=True, exist_ok=True)
    title = folder/"project.txt"
    if not title.is_file():
        _lines(title, project+"\t"+str(root))
    return folder


def _note(folder, inner, original, after, size, stamp):
    if any(c in inner for c in "\t\r\n"):
        raise ValueError("invalid path")
    note = folder/"inbox"/f"{time.time_ns():020d}-{uuid.uuid4().hex[:8]}.tsv"
    _lines(note, "\t".join((original, after, str(size), str(stamp//100+EPOCH if stamp else 0),
                            str(time.time_ns()//100+EPOCH), inner.replace("/", "\\"))))
    return note


def before(rel, path, old, new):
    """Call right before a file is replaced, created (old is None) or removed (new is None). Returns a function that takes the note back if nothing was written.

    Nothing may be written when the original cannot be kept, so errors are passed on."""
    project, _, inner = Path(rel).as_posix().partition("/")
    if not inner:
        raise ValueError("invalid path")
    folder, after = _folder(project, f.places.root(project) or f.PROJECTS/project), "" if new is None else f.digest(new)
    if old is None:
        note = _note(folder, inner, "", after, 0, 0)
    else:
        note = _note(folder, inner, _keep(folder, old), after, len(old), path.stat().st_mtime_ns)
    return lambda: note.unlink(missing_ok=True)


# ---------- commands the owner approved for Windows ----------
# A command may change any file, so the project is remembered before it runs. The first time takes a moment,
# later only files with a new size or time are read again.

SKIP = f.access.BULK | {".git"}
# Folders that a build makes anew. Only next to the file that describes the build, otherwise they are ordinary folders.
BUILT = {"dist", "build", "target", "out", "bin", "obj"}
BUILDS = re.compile(r"package\.json|.+\.(cs|vb|vcx|fs)proj|.+\.sln|cargo\.toml|pom\.xml|build\.gradle.*|cmakelists\.txt|makefile|pyproject\.toml|setup\.py", re.I)
FILES, BYTES, SECONDS = 6000, 300*1024*1024, 20
WIDE = 20000, 1024**3, 60  # for commands that run without a question, because then every original has to be kept
LARGE = "0"*64  # noticed, but its original is not kept


def _walk(root, stop, scope="", most=None, room=None):
    """Names are relative to the project, also when only one of its folders is looked at."""
    found, total, own = {}, 0, {os.path.normcase(str(p)) for p in (f.BASE, f.VM)}  # a whole disk may hold ClaudeVM as well
    for base, dirs, names in os.walk(root/scope):
        if time.monotonic() > stop:
            return None
        made = any(BUILDS.fullmatch(n) for n in names)
        dirs[:] = [d for d in dirs if d.lower() not in SKIP and not (made and d.lower() in BUILT)
                   and os.path.normcase(os.path.join(base, d)) not in own and not f.access.linked(os.lstat(os.path.join(base, d)))]
        for name in names:
            if name.startswith("~$"):
                continue
            path = Path(base)/name
            try:
                st = path.lstat()
            except OSError:
                continue
            if f.access.linked(st) or st.st_file_attributes & 0x400 and f.access.remote(st):
                continue
            found[path.relative_to(root).as_posix()] = (st.st_size, st.st_mtime_ns)
            total += st.st_size if st.st_size <= f.fmt.MAX else 0
            if len(found) > (FILES if most is None else most) or total > (BYTES if room is None else room):
                return None
    return found


def _spared(root, inner, size):
    """Noticed, but its original is not copied: too large, a file with keys, or one that also has another name on this disk."""
    *above, last = inner.split("/")
    if size > f.fmt.MAX or f.access.closed(last, False) or f.access.listed(above, last):
        return True
    try:
        return (root/inner).stat().st_nlink != 1
    except FileNotFoundError:
        return False


# Commands of one project may run at the same time, and a file may lie in the reach of several of them. Then all of them hold the
# same row for it: what it looked like before the first of them changed it. Whoever ends first leaves the note and moves the row
# on for the others. So the first note always names the true original, never something that was only half written, and no change
# is noted from a state that somebody else has already replaced.
_shared, _shared_lock = {}, threading.Lock()


class _Turn:
    """The running commands of one project."""
    def __init__(self):
        self.cond, self.rows = threading.Condition(), []


class Kept(dict):
    """{name: [content, size, time]} for everything one running command can reach."""
    def __init__(self, folder, scope="", job="", reads=False):
        super().__init__()
        self.folder, self.scope, self.job, self.reads = folder, scope, job, reads
        self.began, self.moved, self.near = {}, set(), []  # near: other commands that reach some of the same files
        self.ready = self.shared = self.over = False
        with _shared_lock:
            self.turn = _shared.setdefault(str(folder).casefold(), _Turn())

    def reaches(self, inner):
        return not self.scope or inner.casefold().startswith(self.scope.casefold()+"/")

    def save(self):
        """For a later run of the service. Only while nobody else can change the rows."""
        data = json.dumps(self, ensure_ascii=False).encode()
        if self.job:
            _write(self.folder/f"running-{self.job}.json", data)
        return data


def _named(root, scope):
    """The folder as it is really called. Windows does not mind capital letters, the lists here do."""
    if not scope:
        return ""
    name = os.path.relpath(os.path.realpath(root/scope), os.path.realpath(root)).replace("\\", "/")
    return name if name.casefold() == scope.replace("\\", "/").strip("/").casefold() else scope


def _meet(root, one, other):
    """Whether both look at the same files somewhere. A folder that _walk leaves out belongs only to a command that begins in it."""
    outer, inner = sorted((one.scope, other.scope), key=len)
    if outer and not (inner.casefold()+"/").startswith(outer.casefold()+"/"):
        return False
    at = outer
    for part in Path(inner).parts[len(Path(outer).parts):]:
        try:
            made = part.lower() in BUILT and any(BUILDS.fullmatch(n) for n in os.listdir(root/at))
        except OSError:
            made = False
        if made or part.lower() in SKIP:
            return False
        at = at+"/"+part if at else part
    return True


def _join(root, mine):
    """Takes its place among the running commands and gets the rows they already hold. Returns those that hold some."""
    with mine.turn.cond:
        for other in mine.turn.rows:
            if _meet(root, mine, other):
                mine.near.append(other)
                other.near.append(mine)
                mine.shared, other.shared = mine.shared or not other.reads, other.shared or not mine.reads
        mine.turn.rows.append(mine)
        earlier = list(mine.near)
        while any(not k.ready and not k.over for k in earlier):  # still looking at the files itself, and changes nothing before that
            mine.turn.cond.wait(1)
        earlier = [k for k in earlier if not k.over]
        for other in earlier:
            mine.update((inner, row) for inner, row in other.items() if mine.reaches(inner))
        return earlier


def let_go(mine):
    """The command has ended. Can be called again."""
    if mine is None or mine.over:
        return
    with mine.turn.cond:
        mine.over = True
        for other in mine.near:
            other.near = [k for k in other.near if k is not mine]
        mine.turn.rows = [k for k in mine.turn.rows if k is not mine]
        mine.turn.cond.notify_all()
    if mine.job:
        (mine.folder/f"running-{mine.job}.json").unlink(missing_ok=True)


def _index(folder, scope):
    """Commands in different folders of a project run side by side, so each folder has a list of its own."""
    return folder/("index.json" if not scope else f"index-{f.digest(scope.casefold().encode())[:16]}.json")


def remember(project, root, scope="", limits=None, job="", reads=False, verify=()):
    """What the project looks like now, or None when it is too large to remember in reasonable time. Pass it to collect or let_go."""
    scope = _named(root, scope)
    mine = Kept(_folder(project, root), scope, job, reads)
    try:
        earlier = _join(root, mine)
        result = _look(root, mine, earlier, limits or (FILES, BYTES, SECONDS), verify)
        if result is None:
            return None
        with mine.turn.cond:
            mine.update(result)
            data = mine.save()
            mine.ready = True
            mine.turn.cond.notify_all()
        _write(_index(mine.folder, scope), data)
        return mine
    finally:
        if not mine.ready:
            let_go(mine)


def _look(root, mine, earlier, limits, verify=()):
    """The rows of all files that no other command reaches at the moment."""
    most, room, seconds = limits
    stop, folder, scope = time.monotonic()+seconds, mine.folder, mine.scope
    found = _walk(root, stop, scope, most, room)
    if found is None:
        return None
    mine.began = found
    index = _index(folder, scope)
    try:
        known = json.loads(index.read_bytes())
    except (OSError, ValueError):
        known = {}
    result = {}
    for inner, (size, stamp) in found.items():
        if time.monotonic() > stop:
            return None
        if any(k.reaches(inner) for k in earlier):
            continue  # as it was before that command, also when it was not there
        row = known.get(inner)
        if _spared(root, inner, size):
            name = LARGE
        elif row and row[1:] == [size, stamp] and inner.casefold() not in verify and (folder/"objects"/row[0][:2]/row[0]).is_file():
            name = row[0]
            os.utime(folder/"objects"/name[:2]/name)  # still needed, so the review window does not clean it up
        else:
            try:
                name = _keep(folder, (root/inner).read_bytes())
            except FileNotFoundError:
                continue
            except OSError:
                name = LARGE  # in use by another program
        result[inner] = [name, size, stamp]
    return result


def unkept(root):
    """A quick look before the owner is asked: the files whose original cannot be kept, or None when the project is too large."""
    found = _walk(root, time.monotonic()+6)
    return None if found is None else [inner for inner, (size, _) in found.items() if _spared(root, inner, size)]


def remembered(project, root, scope="", job="", reads=False):
    """What remember() found for a command that outlived this service."""
    scope = _named(root, scope)
    folder = _folder(project, root)
    for path in (*([folder/f"running-{job}.json"] if job else []), _index(folder, scope)):  # up to 1.4.1 there was only the list
        try:
            rows = json.loads(path.read_bytes())
            began = {inner: (row[1], row[2]) for inner, row in rows.items()}
            break
        except (OSError, ValueError, AttributeError, IndexError):
            continue
    else:
        return None
    mine = Kept(folder, scope, job, reads)
    mine.began, mine.ready = began, True
    _join(root, mine)
    mine.update(rows)
    return mine


def _hash(path, keep):
    """(content, its bytes when they have to be kept as well)."""
    if keep:
        data = path.read_bytes()
        return f.digest(data), data
    import hashlib
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest(), None


def _changed(root, mine, inner, size, stamp, verify=False):
    """Notes a file that is not as the row says, and moves the row on for everybody who holds it. Returns the row from before, or None."""
    cond, path = mine.turn.cond, root/inner
    while True:
        with cond:
            row, near = mine.get(inner), [k for k in mine.near if k.reaches(inner)]
            known = {id(k) for k in near}
            if row and row[1:] == [size, stamp] and not verify:
                return None  # somebody else was faster
        spared = bool(near) and _spared(root, inner, size)
        after, data = _hash(path, bool(near) and not spared)
        with cond:
            if mine.get(inner) is not row or any(id(k) not in known for k in mine.near if k.reaches(inner)):
                continue  # it moved on while this was reading
            same = bool(row) and row[0] == after
            if not same:
                _note(mine.folder, inner, row[0] if row else "", after, row[1] if row else 0, row[2] if row else 0)
            fresh = [row[0] if same else _keep(mine.folder, data) if data is not None else LARGE if spared else after, size, stamp]
            mine[inner] = fresh
            for other in near:
                other[inner] = fresh
                if not same:
                    other.moved.add(inner)
            return None if same else row or ["", 0, 0]


def collect(project, root, earlier, lost=None, scope="", verify=()):
    """Leaves a note for every file the command changed, added or removed. Returns how many. lost gets those without an original.

    What others changed in the same files before this command began is noted as well, but does not count as its work."""
    mine, noted = earlier, {}
    try:
        found = _walk(root, time.monotonic()+WIDE[2], mine.scope, WIDE[0]*2, WIDE[1]*2)
        if found is None:
            return None
        for inner, (size, stamp) in found.items():
            row = mine.get(inner)
            # Copy-Item can preserve both length and last-write time while replacing every byte.
            exact = inner.casefold() in verify and row and row[0] != LARGE
            if row and row[1:] == [size, stamp] and not exact:
                continue
            try:
                row = _changed(root, mine, inner, size, stamp, exact)
            except OSError:
                continue
            if row:
                noted[inner] = row
        with mine.turn.cond:
            gone = [inner for inner in mine if inner not in found]
        for inner in gone:
            with mine.turn.cond:
                row = mine.get(inner)
                if row is None or os.path.lexists(root/inner):
                    continue
                _note(mine.folder, inner, row[0], "", row[1], row[2])
                noted[inner] = mine.pop(inner)
                for other in mine.near:
                    if other.pop(inner, None):
                        other.moved.add(inner)
        if noted:
            with mine.turn.cond:
                for other in mine.near:
                    if other.ready and any(inner in other.moved for inner in noted):
                        other.save()  # a later run of the service has to find the same rows
        own = {inner for inner in (*noted, *mine.moved)
               if mine.began.get(inner) != found.get(inner) or inner in noted and inner.casefold() in verify}
        if lost is not None:
            lost.extend(sorted(inner for inner in own if noted.get(inner, [""])[0] == LARGE))
        return len(own)
    finally:
        let_go(mine)
