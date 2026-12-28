"""What the Windows owner can look up and take back: single files that were opened for Claude, and what Claude did or
was refused. Kept on this PC only, outside all projects. Contents of files are never written here."""
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path

import files as f

access = f.access
LIMIT = 1024*1024  # one log file. The one before it is kept
KEEP = 400
SAME = 600  # seconds in which repeated reads of a file make one line
_turn, _recent, _asking = threading.Lock(), {}, {}
WORDS = {"read_file": "读取", "review_video": "审阅视频", "write_file": "写入", "edit_file": "修改", "restore_file": "还原", "search_files": "搜索", "create_directory": "新建文件夹",
         "copy_file": "整份文件", "organize_files": "移动或删除", "review_changes": "提交改动建议", "project_command": "运行命令", "project_task": "工作台任务", "ask_owner": "申请打开"}


def _home():
    folder = f.policy.local(f.BASE/"access")
    folder.mkdir(exist_ok=True)
    return folder


def _load():
    try:
        path = f.policy.local(f.BASE/"access/files.json")
        if path.stat().st_nlink != 1 or path.stat().st_size > LIMIT:
            return []
        rows = json.loads(path.read_bytes())["files"]
        return [r for r in rows if isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ("ref", "project", "path")) and isinstance(r.get("until"), (int, float))]
    except (OSError, ValueError, KeyError, TypeError):
        return []  # a damaged list opens nothing


def _save(rows):
    _store("files.json", dict(format=1, files=rows))


def _store(name, doc):
    with tempfile.NamedTemporaryFile(dir=_home(), delete=False, prefix="files-") as out:
        temp = Path(out.name)
        out.write(json.dumps(doc, ensure_ascii=False, indent=1).encode())
    try:
        access.settled(lambda: os.replace(temp, f.policy.local(f.BASE/"access"/name)))
    finally:
        temp.unlink(missing_ok=True)


def _key(path):
    import grants
    if not f.places.inside(path):
        raise ValueError("invalid path")
    project, _, inner = f.rel(path).as_posix().partition("/")
    return grants.record(f.places.root(project) or f.PROJECTS/project).stem, project, inner


def allowed(path):
    """Whether the owner opened this one file. Bound to the project folder itself, so a replaced folder inherits nothing."""
    rows = _load()
    if not rows:
        return False
    try:
        ref, _, inner = _key(path)
    except (OSError, ValueError):
        return False
    return any(r["ref"] == ref and r["path"].casefold() == inner.casefold() and r["until"] > time.time() for r in rows)


# ---------- names that sound like passwords ----------
# The name alone says nothing about the content. So Claude may create such a file and go on with what it wrote itself, and
# the owner can open this kind of document for a whole project. Places that look like a real password stay hidden in all of them.
NAMED, NAMED_DAYS = "*密码*、*账号* 等文档", 30  # no file can be called like this


def sounds(rel):
    """The reason lies in the name only: a document about accounts, or a file with settings for a program."""
    *above, last = re.split(r"[/\\]", rel)
    why = access.closed(last, False) or access.listed(above, last)
    return why if why and (why.code == "maybe-keys" or why.code == "keys" and re.fullmatch(r"\.env(\..+)?", last, re.I)) else None


def known(path, refused, making=False):
    """Whether a file may be used although its name sounds like passwords. Not for keys, sign-ins and their folders."""
    try:
        rel = f.rel(path).as_posix()
        if not sounds(rel):
            return False
        if making and not os.path.lexists(path):
            return True
        if refused.code == "maybe-keys":
            ref = _key(path)[0]
            if any(r["ref"] == ref and r["path"] == NAMED and r["until"] > time.time() for r in _load()):
                return True
    except (OSError, ValueError):
        return False
    return mine(path)


def name_all(ref, project):
    """The owner ticked the box: this kind of document in this project, for some days."""
    with _turn:
        rows = [r for r in _load() if r["until"] > time.time() and (r["ref"], r["path"]) != (ref, NAMED)]
        _save([*rows, dict(ref=ref, project=project, path=NAMED, until=time.time()+NAMED_DAYS*86400)][-200:])
    note("owner", project+"/"+NAMED, "允许打开", "")


def _made():
    try:
        path = f.policy.local(f.BASE/"access/made.json")
        if path.stat().st_nlink != 1 or path.stat().st_size > LIMIT:
            return {}
        return {ref: {k: v for k, v in rows.items() if isinstance(v, str)} for ref, rows in json.loads(path.read_bytes())["files"].items() if isinstance(rows, dict)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def mine(path):
    """Claude wrote this file itself and nobody changed it since, so there is nothing in it Claude does not know."""
    try:
        ref, _, inner = _key(path)
        sha = _made().get(ref, {}).get(inner.casefold())
        return bool(sha) and f.digest(f.fmt.raw(path)) == sha
    except (OSError, ValueError):
        return False


def made(path, sha):
    try:
        ref, _, inner = _key(path)
        with _turn:
            doc = _made()
            rows = doc.pop(ref, {})
            rows.pop(inner.casefold(), None)
            rows[inner.casefold()] = sha
            doc[ref] = dict(list(rows.items())[-200:])
            _store("made.json", dict(format=1, files=dict(list(doc.items())[-200:])))
    except (OSError, ValueError):
        pass  # then the owner is asked as for any other file


def opened():
    return [dict(project=r["project"], path=r["path"], until=time.strftime("%m-%d %H:%M", time.localtime(r["until"]))) for r in _load() if r["until"] > time.time()]


def close(project, inner=None):
    """Takes the permission back, for one file or for a whole project."""
    with _turn:
        rows = _load()
        left = [r for r in rows if r["project"] != project or inner is not None and r["path"] != inner]
        if len(left) != len(rows):
            _save(left)
    if len(left) != len(rows):
        note("owner", project+("/"+inner if inner else ""), "收回", "")
    return len(rows)-len(left)


def ask(root, path, reason):
    """Shows the owner a window with the one file Claude needs. Returns at once, the owner may be busy."""
    if not isinstance(reason, str) or not 4 <= len(reason.strip()) <= 300 or not reason.isprintable():
        raise access.Refusal("reason", "需要写明为什么要打开这个文件（4 到 300 个字）。")
    target = f.check(root, path, opened=True)
    if root != f.PROJECTS or not target.is_file():
        raise access.Refusal("missing", "找不到这个文件。", "先用 search_files 查到准确的路径。")
    if not f.places.inside(target):
        raise access.Refusal("keys", "这个文件不在任何项目里。普通文件可以直接读取，专门存放密钥的文件在项目以外一律不打开。", "需要的内容请用户直接提供。")
    if allowed(target):
        return dict(state="allowed", hint="机主已经允许，直接重试原来的操作。")
    ref, project, inner = _key(target)
    key = (ref, inner.casefold())
    with _turn:
        state, at = _asking.get(key, (None, 0))
        if state == "asked":
            return dict(state="asked", hint="窗口还开着，正在等机主回答。")
        if state == "declined" and time.time()-at < 3600:
            return dict(state="declined", hint="机主没有同意。一小时内不会再次询问，请换一种不需要这个文件的做法。")
        _asking[key] = ("asked", time.time())
    why = sounds(f.rel(target).as_posix())
    threading.Thread(target=_question, args=(key, target, project, inner, reason.strip(), bool(why) and why.code == "maybe-keys"), daemon=True).start()
    return dict(state="asked", hint="已经在 Windows 上询问机主。先做别的事，过一会儿直接重试原来的操作。")


def _question(key, target, project, inner, reason, kind=False):
    answer = "declined"
    offer = (f"以后直接打开这个项目里名字带“密码”“账号”的文档（{NAMED_DAYS} 天）\n"
             "写成“密码：…”的内容仍会遮住。没有写明是密码的内容认不出来，会直接显示。"
             ".env、私钥等专门存放密钥的文件不包括在内。可以随时在「授权与工具」里收回。",
             lambda: name_all(key[0], project)) if kind else None
    try:
        data = f.fmt.raw(target)
        text = access.readable(data) if len(data) <= f.LIMIT else None
        shown = access.mask(text, target.name)[0][:6000] if text is not None else "（不是文字文件，没有预览）"
        from dev.review import confirm
        if confirm("允许 Claude 打开这个文件？",
                   f"文件  {project} / {inner}\n原因  {reason}\n允许后，Claude 可以看到完整内容，包括其中的密码或密钥。24 小时后自动失效，也可以随时在「授权与工具」里收回。",
                   "下面是预览，像密码的地方已经遮住。\n\n"+shown, offer):
            with _turn:
                rows = [r for r in _load() if r["until"] > time.time() and (r["ref"], r["path"].casefold()) != key]
                _save([*rows, dict(ref=key[0], project=project, path=inner, until=time.time()+86400)][-200:])
            answer = "allowed"
    except Exception:
        answer = "failed"
    with _turn:
        _asking[key] = (answer, time.time())
    note("owner", project+"/"+inner, "允许打开" if answer == "allowed" else "没有允许", "")


# ---------- two hours without a question for ordinary commands ----------
STANDING = 2*3600


def _standing():
    try:
        path = f.policy.local(f.BASE/"access/standing.json")
        if path.stat().st_nlink != 1 or path.stat().st_size > LIMIT:
            return {}
        now = time.time()
        # A clock that was set back gives nothing longer than two hours.
        return {ref: row for ref, row in json.loads(path.read_bytes())["projects"].items() if now < row["until"] <= now+STANDING+5 and isinstance(row["project"], str)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def trust(ref, project):
    """The owner ticked the box in the question. Bound to the project folder itself."""
    with _turn:
        _store("standing.json", dict(format=1, projects={**_standing(), ref: dict(project=project, until=time.time()+STANDING)}))
    note("owner", project, "两小时内不逐条询问", "")


def trusted(ref):
    row = _standing().get(ref)
    return time.strftime("%H:%M", time.localtime(row["until"])) if row else ""


def distrust(project):
    with _turn:
        rows = _standing()
        left = {ref: row for ref, row in rows.items() if row["project"] != project}
        if len(left) != len(rows):
            _store("standing.json", dict(format=1, projects=left))
    if len(left) != len(rows):
        note("owner", project, "恢复逐条询问", "")


# ---------- log ----------
def note(operation, path, outcome, code):
    """One line per event. Never raises, a full disk must not stop the work."""
    now = time.time()
    path = access.shown(str(path))
    with _turn:
        key = (operation, path, outcome, code)
        if outcome == "完成" and now-_recent.get(key, 0) < SAME:
            return
        if len(_recent) > 2000:
            _recent.clear()
        _recent[key] = now
        try:
            log = _home()/"log.jsonl"
            if log.is_file() and log.stat().st_size > LIMIT:
                os.replace(log, log.with_name("log-before.jsonl"))
            with log.open("ab") as out:
                out.write(json.dumps([round(now), operation, path, outcome, code], ensure_ascii=False).encode()+b"\n")
        except (OSError, ValueError):
            pass


def told(name, args, error=None):
    """Called for every request of Claude after it was answered."""
    if name == "copy_file" and args.get("step") == "part" or name in ("project_command", "project_task") and args.get("action") != "run" and not error:
        return
    where = args.get("path") or args.get("project") or args.get("folder") or ""
    if name == "review_changes" and isinstance(args.get("edits"), list) and args["edits"]:
        first = args["edits"][0]
        where = first.get("path", "") if isinstance(first, dict) else ""
    if name == "search_files" and not where:
        return
    note(name, where, "拒绝" if error else "完成", getattr(error, "code", type(error).__name__) if error else "")


def lines(most=KEEP):
    """Newest first, for the owner's window."""
    rows = []
    for name in ("log.jsonl", "log-before.jsonl"):
        try:
            text = (f.policy.local(f.BASE/"access")/name).read_text("utf8", "replace").splitlines()
        except (OSError, ValueError):
            continue
        for line in reversed(text):
            try:
                at, operation, path, outcome, code = json.loads(line)
                rows.append(dict(at=time.strftime("%m-%d %H:%M", time.localtime(at)), what="你" if operation == "owner" else WORDS.get(operation, str(operation)),
                                 path=str(path), outcome=str(outcome), why=reason_of(code)))
            except (ValueError, TypeError):
                continue
            if len(rows) >= most:
                return rows
    return rows


REASONS = {"keys": "专门存放密钥或登录信息", "maybe-keys": "名字像是记着账号或密码", "hidden-part": "涉及被遮住的密码或密钥", "real-key": "要写入真实密钥", "link": "链接或未下载的云端文件",
           "elsewhere": "实际位置在授权范围外", "hard-link": "磁盘上还有另一个名字", "program": "ClaudeVM 自己的程序目录", "system": "系统或虚拟机磁盘", "git-internal": "Git 内部数据", "name": "名称写法特殊",
           "network-settings": "会改动网络设置", "virtual-machine": "会操作虚拟机", "administrator": "需要管理员权限", "own-program": "会停掉 ClaudeVM", "windows": "Windows 权限不足", "changed": "文件被别处改过", "review-first": "这个项目要求先审阅",
           "needs-work": "还没有允许自主开发", "needs-folder": "还没有允许修改这个文件夹", "private": "程序的登录信息和设置", "person": "另一个用户的文件夹", "place": "不是本机磁盘", "cannot-keep": "有内容不能保存原版", "taken": "目标位置已有内容", "starts": "双击就会运行的文件"}


def reason_of(code):
    return REASONS.get(code, "" if not code else "没有完成" if re.fullmatch(r"\w*(Error|Refusal|Replaced)", str(code)) else str(code))
