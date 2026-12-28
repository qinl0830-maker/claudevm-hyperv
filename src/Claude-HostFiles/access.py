"""What Claude may do with a file, decided by where the file really is and what is in it, not by how it is called.

Three rules, the same for reading, searching, writing, working copies and sandbox snapshots:
1. Where a file really is decides, not the way to it. A link counts as the place it leads to.
2. Files that exist to hold keys or sign-ins stay closed. The owner can open a single one.
3. In every other file only the few characters that look like a real password or key are hidden. The rest stays usable.

The owner can choose the strict mode instead. Then only shared folders can be seen, links do not count at all, and
documents whose name sounds like accounts stay closed as well.

Every refusal says what was refused, why, and how to go on."""
import collections
import contextlib
import contextvars
import ctypes
import os
import re
import stat
import time
from pathlib import Path

HIDDEN = "●●●●●●"


class Refusal(ValueError):
    """code is stable for programs. The text is for people."""

    def __init__(self, code, reason, go_on=""):
        super().__init__(reason)
        self.code, self.reason, self.go_on = code, reason, go_on

    def __str__(self):
        return self.reason+(self.go_on and "可以这样继续："+self.go_on)


def strict():
    """Whether the owner chose the strict mode. files.py puts the real answer here, a program that only uses this file stays strict."""
    return True


OWNER = "用 ask_owner 请机主允许这一个文件，或者请用户去掉其中的敏感内容。"

# ---------- names ----------
# Folders and files whose only purpose is to keep keys, sign-ins or whole machines.
KEY_FOLDERS = {".env", ".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker", ".password-store"}
KEY_FILES = re.compile(
    r"(\.env(\..+)?|.+\.(pem|key|p12|pfx|jks|keystore|kdbx?|ppk|dpapi|ovpn)|id_(rsa|dsa|ecdsa|ed25519)[^.]*|\.netrc|_netrc|\.npmrc|\.pypirc"
    r"|\.git-credentials|\.htpasswd|login data( for account)?(-journal)?|cookies(-journal|\.sqlite.*)?|web data|key[34]\.db|logins\.json|wallet\.dat|.+\.wallet|utc--\d{4}-.+"
    r"|\.credentials(\.json)?|\.claude\.json|rclone\.conf|\.?pgpass(\.conf)?|ntuser\.(dat|ini|pol).*)", re.I)
KEY_EXAMPLES = re.compile(r"\.env\.(example|sample|template|dist)|.+\.pub", re.I)
MACHINES = re.compile(r".+\.(vhdx?|avhdx?|iso|vmdk|vmcx|vmrs)", re.I)
SYSTEM = {"$recycle.bin", "system volume information", "recovery"}
# Documents people keep passwords in. Their content often has no pattern a program could recognise.
LISTS = re.compile(r"密码|口令|账号|帐号|凭据|私钥|助记词|password|passwd|credential|recovery.?code", re.I)
LIST_FOLDER = re.compile(r"(^|[\s_.-])(passwords?|passwd|credentials?)$|(密码|口令|账号|帐号|凭据|私钥|助记词)$", re.I)
DOCUMENTS = {".txt", ".csv", ".tsv", ".md", ".docx", ".xlsx", ".pptx", ".pdf", ".png", ".jpg", ".jpeg", ".rst", ".json", ".log"}
# Results of tools. Nothing secret, but thousands of files nobody searches for.
BULK = {"node_modules", "__pycache__", ".venv", "venv", ".next", ".cache", ".gradle", ".vs", ".idea", ".svn", ".hg", ".tox", ".mypy_cache", ".pytest_cache"}


def odd(name):
    """Names Windows itself reads as something else: streams, devices, short names, invisible characters."""
    return (not name or name in (".", "..") or name.endswith((" ", ".")) or len(name) > 255 or os.path.isreserved(name)
            or bool(re.search(r'[<>:"/\\|?*\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]|~\d', name)))


def closed(name, directory):
    """Why nothing with this name is opened, or None."""
    lower = name.casefold()
    if odd(name):
        return Refusal("name", f"名称「{shown(name)}」含有特殊写法，Windows 可能把它当成别的位置。", "使用普通的文件名和相对路径。")
    if lower in SYSTEM or not directory and MACHINES.fullmatch(name):
        return Refusal("system", f"「{name}」是系统或虚拟机磁盘内容，不对 Claude 开放。")
    if directory and lower == ".git" and strict():
        return Refusal("git-internal", "「.git」里是 Git 的内部数据，可能含有远程仓库的登录信息。", "用 project_command 运行 git status、git log、git diff 等命令。")
    if directory and lower in KEY_FOLDERS or not directory and KEY_FILES.fullmatch(name) and not KEY_EXAMPLES.fullmatch(name):
        return Refusal("keys", f"「{name}」是专门存放密钥或登录信息的{'文件夹' if directory else '文件'}。", "" if directory else OWNER)
    if not directory and strict() and LISTS.search(name) and Path(name).suffix.lower() in DOCUMENTS:
        return Refusal("maybe-keys", f"从名字看，「{name}」可能记着账号或密码，没有直接打开。", OWNER)
    return None


def listed(folders, name):
    """Why a document stays closed because of the folder it is in, or None. Program code is not meant."""
    folder = next((p for p in folders if LIST_FOLDER.search(p)), None) if strict() else None
    if folder and Path(name).suffix.lower() in DOCUMENTS:
        return Refusal("maybe-keys", f"从名字看，「{shown(folder)}」文件夹专门存放账号或密码，里面的文档没有直接打开。", OWNER)
    return None


def skipped(name, directory):
    """Left out when a folder is searched or listed as a whole. Asking for the exact place still works."""
    return directory and (name.casefold() in BULK or name.casefold() == ".git") or closed(name, directory) is not None


# Files Windows starts when somebody opens them. Claude may look at copies, but never puts one into a project.
STARTS = set(".exe .dll .scr .com .msi .msp .lnk .url .hta .vbs .vbe .jse .wsf .wsh .reg .cpl .pif .appx .msix .jar .chm .sys".split())
# Some of them are what a build makes. Lying in a folder they do nothing, and the original is kept like that of every file.
RESULTS = set(".exe .dll .com .lnk .url .msi .msp .msix .appx .jar".split())


def no_program(name):
    suffix = Path(name).suffix.casefold()
    if suffix in STARTS and (strict() or suffix not in RESULTS):
        raise Refusal("starts", f"「{name}」是双击就会运行或改动系统的文件类型，不能由 Claude 放进项目。", "保存源码或脚本，由机主自己生成程序。")


def shown(name):
    return "".join(c if c.isprintable() else "?" for c in str(name))[:120]


# ---------- places ----------
def linked(info):
    """Whether a name only stands for another place. A file that OneDrive keeps in step, or that Windows stores in a packed
    form, carries a mark of the same kind, but it is the file itself."""
    if not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    tag = info.st_reparse_tag
    return strict() or not (tag & 0xFFFF0FFF == 0x9000001A or tag in (0x80000013, 0x80000017))


def remote(info):
    """Known by name, but the content still has to be fetched from the cloud."""
    return bool(info.st_file_attributes & (0x1000 | 0x40000 | 0x400000))


def away(info):
    """Left out when many files are taken at once."""
    return linked(info) or remote(info)


def _final(path, follow=False):
    """Where Windows really ends up when it opens this path."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = ctypes.c_void_p
    k.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    k.GetFinalPathNameByHandleW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    # No access to the content, sharing everything, folders allowed, links not followed at the last step unless asked for.
    handle = k.CreateFileW(str(path), 0, 7, None, 3, 0x02000000 if follow else 0x02200000, None)
    if handle in (None, ctypes.c_void_p(-1).value):
        return None
    try:
        text = ctypes.create_unicode_buffer(32768)
        size = k.GetFinalPathNameByHandleW(handle, text, 32768, 0)
        return text.value.removeprefix("\\\\?\\") if 0 < size < 32768 else None
    finally:
        k.CloseHandle(handle)


def followed(path):
    """The real place of a path with links on the way. What does not exist yet belongs to the real place of its folder."""
    step, rest = Path(path), []
    while True:
        real = _final(step, True)
        if real:
            break
        if os.path.lexists(step) or step == step.parent:
            raise Refusal("link", f"「{step.name}」是一个链接，它指向的位置不存在或打不开。", "使用真正的文件夹。")
        rest.append(step.name)
        step = step.parent
    if not re.match(r"[A-Za-z]:\\", real):
        raise Refusal("link", f"「{step.name}」是一个链接，通到这台电脑以外的位置。", "先把需要的文件复制到本机磁盘。")
    return Path(real, *reversed(rest))


def settled(step):
    """Does a step that puts a file in place. Other programs often hold a new file for a moment. Only then it is tried again."""
    for pause in (.03, .06, .12, .25, .4):
        try:
            return step()
        except PermissionError:
            time.sleep(pause)
    return step()


def ordinary(raw):
    """A folder or file the owner chose: on a disk of this PC and without links on the way. Its names do not matter."""
    path = Path(raw)
    if (not re.match(r"[A-Za-z]:[\\/]", str(raw)) or len(path.parts) < (2 if strict() else 1) or any(odd(part) for part in path.parts[1:])
            or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3)):
        raise Refusal("place", "这个位置不能使用。", "请选择本机磁盘上的普通文件夹。")
    for step in (*reversed(path.parents), path):
        if os.path.lexists(step) and linked(os.lstat(step)):
            raise Refusal("link", f"「{step.name}」是指向别处的链接或云端占位文件。", "请选择真正的文件夹。")
    return path


def identity(path):
    info = os.stat(path, follow_symlinks=False)
    return info.st_dev, info.st_ino


def reach(base, parts, guarded=()):
    """base/parts as an ordinary path, checked step by step. base was shared by the owner and is trusted as it is."""
    # A file that is being replaced at this very moment is missing or has another name for an instant.
    # Everything is checked again then, and what does not settle is refused as before. On a busy PC the instant can last
    # longer than a tenth of a second.
    for wait in (.002, .01, .03, .1, .3, .6):
        try:
            return _reach(base, parts, guarded)
        except FileNotFoundError:
            pass
        except Refusal as problem:
            if problem.code != "elsewhere":
                raise
        time.sleep(wait)
    return _reach(base, parts, guarded)


def _reach(base, parts, guarded):
    path = Path(base)
    try:
        inside = {identity(p) for p in guarded if os.path.lexists(p)}
        steps = [path, *(path := path/part for part in parts)]
        for step in steps:
            if not os.path.lexists(step):
                break
            info = os.lstat(step)
            if linked(info):
                raise Refusal("link", f"「{step.name}」是指向别处的链接或尚未下载的云端文件，可能通到授权范围之外。",
                              "使用真正的文件夹，或者请机主把目标文件夹添加为项目。云端文件请先在 Windows 里打开一次。")
            if (info.st_dev, info.st_ino) in inside:
                raise Refusal("program", f"「{step.name}」是 ClaudeVM 自己正在使用的程序目录，不对 Claude 开放。", "如果要改源码，请使用另外存放的开发副本。")
        last = next((s for s in reversed(steps) if os.path.lexists(s)), None)
        if last is not None:
            real = _final(last)
            expected = _final(base)
            wanted = Path(expected or base, *last.relative_to(base).parts)
            if real is None or os.path.normcase(real) != os.path.normcase(wanted):
                raise Refusal("elsewhere", f"「{last.name}」实际指向别的位置，不在授权范围内。", "请使用它在项目里的真实名称。")
    except PermissionError:
        raise Refusal("windows", "Windows 不允许当前用户打开这个位置。", "请机主检查这个文件夹的权限。") from None
    return path


def single(info, name):
    if stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
        raise Refusal("hard-link", f"「{name}」在磁盘上还有另一个名字（硬链接），改动会同时影响另一处，另一处可能在授权范围之外。",
                      "把它复制成一份独立的文件后再使用。")


# ---------- content ----------
_WORD = r"(?:pass(?:word|wd|phrase|code)|pwd|secret|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret|token|credential|密码|口令|密钥|授权码|令牌)"
_MAYBE = re.compile(_WORD+r"|begin [a-z ]*private key|gh[pousr]_|github_pat_|sk-|xox[baprs]-|AKIA|AIza|glpat-|npm_|eyJ|://[^/\s]*@|authorization", re.I)
_BLOCK = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY[A-Z ]*-----\s*((?:[A-Za-z0-9+/=:, -]{16,}\s*)+)")
_FORMATS = re.compile(
    r"(?<![A-Za-z0-9])(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_\w{40,}|sk-(?:ant-|proj-)[\w-]{24,}|sk-[A-Za-z0-9]{32,}|xox[baprs]-[\w-]{20,}"
    r"|AKIA[0-9A-Z]{16}|AIza[\w-]{35}|glpat-[\w-]{20,}|npm_[A-Za-z0-9]{36}|eyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{20,})")
_HEADER = re.compile(r"authorization[\"']?\s*[:=,]\s*[\"']?(?:bearer|basic|token)\s+([\w.+/=~-]{12,})", re.I)
_LOGIN = re.compile(r"\b[a-z][a-z0-9+.-]{1,20}://[^\s/@:\"'<>]*:([^\s/@\"'<>]{3,})@([\w.-]+)", re.I)
_QUOTED = re.compile(r"(?<![A-Za-z])[\w.-]{0,40}?"+_WORD+r"[\w-]{0,24}[\"'\])]{0,3}\s*(?::\s*[\w.\[\]<>| ]{1,40}=|:=|=>|[:=,(])\s*[bBrRuUfF@$]{0,2}([\"'])((?:(?!\1)[^\\\r\n]|\\.){4,400})\1", re.I)
_BARE = re.compile(r"(?m)(?:^|[\s,;{(\[|])[\"']?[\w. -]{0,40}?"+_WORD+r"[\w-]{0,24}[\"']?[ \t]*(?:[:=：]|为|是)[ \t]*[\"']?([^\s\"',;，。；、)）}\]|]{4,200})", re.I)
CODE = set(".py .js .ts .jsx .tsx .cs .java .cpp .c .h .rs .go .kt .swift .m .lua .php .rb .r .vue .html .css .scss .sh .ps1 .bat .cmd .sql .gradle .ipynb .in .xaml .tex .bib".split())
_FAKE = re.compile(
    r"x{4,}|\*{3,}|\.{3,}|…|●|<[^>]*>|\$[{(]|\{\{|%\(|\{\w*\}|^[%@$#]\w+[%@]?$|your|example|sample|change.?me|placeholder|dummy|fake|redacted|hidden|insert|replace|enter"
    r"|^(test|demo|mock|foo|bar|abc|qwerty|null|none|true|false|undefined|optional|required|string|password|passwd|secret|token|admin|root|user|guest|1234|0000)", re.I)
_TESTS = re.compile(r"(^|[/\\._-])(tests?|spec|specs|fixtures?|mocks?|samples?|examples?|demo)([/\\._-]|$)", re.I)


def _mixed(value):
    """Random looking: letters with digits or signs, and hardly any repetition."""
    kinds = sum(bool(re.search(p, value)) for p in ("[a-z]", "[A-Z]", "[0-9]", r"[^A-Za-z0-9]"))
    return len(value) >= 8 and kinds >= 2 and bool(re.search("[0-9]", value) or kinds >= 3) and len(set(value)) >= max(6, min(len(value)*.35, 14))


def _expression(value):
    """A name, path, address, pattern, sentence or format instead of a value somebody made up."""
    return bool(re.fullmatch(r"[a-z_]+([ ._/-][a-z_]+)*|[A-Za-z_-]+([ ./:][A-Za-z_-]+)+|[A-Z][A-Z_]*|[a-z]+([A-Z][a-z]+)+|([A-Z][a-z]+)+", value)
                or re.search(r"[\u4e00-\u9fff]|\s\S+\s|[\\^$][dwsbnrt({\[*+]|\(\?|\]\)|^[./~]|^\w+://|^\w+\(|\)$|^[A-Za-z]:[\\/]|^[\w-]+(\.[\w-]+)+$|=>|\|\|", value))


_open = contextvars.ContextVar("open", default=False)


@contextlib.contextmanager
def everything(yes):
    """Inside, nothing is hidden: the owner opened this one file."""
    mark = _open.set(bool(yes))
    try:
        yield
    finally:
        _open.reset(mark)


def scan(text, name=""):
    """[(start, end, what, sure)] of the places that look like a real key or password."""
    if _open.get() or not _MAYBE.search(text):
        return []
    suffix, found = Path(name).suffix.lower(), []
    code, tests = suffix in CODE, bool(_TESTS.search(str(name)))

    def add(match, group, what, sure):
        found.append((match.start(group), match.end(group), what, sure))

    for m in _BLOCK.finditer(text):
        body = re.sub(r"\s", "", m[1])
        if len(body) >= 64 and len(set(body)) >= 20:
            add(m, 1, "私钥", True)
    for m in _FORMATS.finditer(text):
        if len(set(m[1][8:])) >= 9 and not _FAKE.search(m[1]):
            add(m, 1, "访问令牌", True)
    for m in _HEADER.finditer(text):
        if _mixed(m[1]) and not _FAKE.search(m[1]):
            add(m, 1, "访问令牌", not (code or tests))
    for m in _LOGIN.finditer(text):
        if not _FAKE.search(m[1]) and not _expression(m[1]) and not re.search(r"(^|\.)(example|invalid|test|localhost)(\.|$)|^127\.", m[2], re.I):
            add(m, 1, "网址里的密码", False)
    for m in _QUOTED.finditer(text):
        value = m[2]
        if _FAKE.search(value) or _expression(value) or code and (tests or not _mixed(value)):
            continue
        add(m, 2, "像密码的内容", False)
    if not code:
        for m in _BARE.finditer(text):
            if not _FAKE.search(m[1]) and not re.search(r"[\u4e00-\u9fff]|[({<\[]", m[1]) and not (tests and not _mixed(m[1])) \
                    and not (suffix in DOCUMENTS and re.fullmatch("[a-z]+|[A-Za-z]{1,5}", m[1])):
                add(m, 1, "像密码的内容", False)
    result, end = [], -1
    for row in sorted(found, key=lambda r: (r[0], -r[1])):
        if row[0] >= end:
            result.append(row)
            end = row[1]
    return result


def mask(text, name=""):
    """(text to show, notes). The notes name lines and kinds, never the content."""
    out, at, notes = [], 0, []
    for start, end, what, _ in scan(text, name):
        out += [text[at:start], HIDDEN]
        notes.append(dict(line=text.count("\n", 0, start)+1, what=what))
        at = end
    return "".join(out)+text[at:], notes


_LABEL = re.compile(r"(?:登录|登陆|开机|支付|银行卡?|邮箱|wifi|管理员|数据库)?\s*"+_WORD+r"\s*[:：]?", re.I)


def mask_rows(rows):
    """The same for Office: [(place, text)]. A cell or line called 密码 hides what stands below or next to it."""
    rows, notes = list(rows), []
    if _open.get():
        return rows, notes
    cells = {}
    for i, (place, value) in enumerate(rows):
        m = re.fullmatch(r"(.*)!([A-Z]{1,3})(\d+)", place)
        if m:
            cells[m[1], _column(m[2]), int(m[3])] = i
    hide = set()
    for i, (place, value) in enumerate(rows):
        if len(value) > 24 or not _LABEL.fullmatch(value.strip()):
            continue
        spot = next((k for k in ([re.fullmatch(r"(.*)!([A-Z]{1,3})(\d+)", place)] if "!" in place else []) if k), None)
        if spot:
            sheet, column, row = spot[1], _column(spot[2]), int(spot[3])
            below = [cells[k] for k in cells if k[0] == sheet and k[1] == column and k[2] > row]
            hide |= set(below) if (sheet, column, row+1) in cells else {cells[sheet, column+1, row]} if (sheet, column+1, row) in cells else set()
        elif i+1 < len(rows) and re.fullmatch(r"[^\s\u4e00-\u9fff]{4,64}", rows[i+1][1].strip()):
            hide.add(i+1)
    result = []
    for i, (place, value) in enumerate(rows):
        if i in hide and not value.startswith("=") and not _LABEL.fullmatch(value.strip()):
            result.append((place, HIDDEN))
            notes.append(dict(place=place, what="像密码的内容"))
        else:
            value, found = mask(value, "x.md")
            result.append((place, value))
            notes += [dict(place=place, what=n["what"]) for n in found]
    return result, notes


def covered(notes):
    """What is added to an answer in which something is hidden."""
    return dict(hidden=notes[:20], hint=f"有 {len(notes)} 处像密码或密钥的内容显示为 {HIDDEN}，真实内容没有给出。其余部分可以正常用 edit_file 修改。"
                "确实需要时，用 ask_owner 请机主允许这个文件。") if notes else {}


def _values(text, name):
    return collections.Counter(text[s:e] for s, e, *_ in scan(text, name))


def _row_values(rows):
    found = collections.Counter()
    for (_, value), (_, seen) in zip(rows, mask_rows(rows)[0]):
        if seen == HIDDEN:
            found[value] += 1
        elif seen != value:
            found.update(_values(value, "x.md"))
    return found


def _kept(before, after):
    if before-after:
        raise Refusal("hidden-part", "这处改动会改掉被遮住的密码或密钥，或者让它显示出来。",
                      "只改其他文字，保留它前面的名称，例如 password=。密码本身请机主自己修改，"+OWNER)


def kept(before, after, name=""):
    """What is hidden from Claude has to be the same, and still hidden, after a change."""
    _kept(_values(before, name), _values(after, name))


def kept_rows(before, after):
    values = _row_values(before)
    if values:
        _kept(values, _row_values(after))


def fragment(text):
    """A piece that is shown in a preview and goes back to Claude."""
    if scan(text, "x.md"):
        raise Refusal("hidden-part", "要改的这一段里有像密码或密钥的内容。", "把修改限制在其他段落，"+OWNER)
    return text


def _column(letters):
    number = 0
    for c in letters:
        number = number*26+ord(c)-64
    return number


def readable(data):
    """UTF-8 text without control characters. Returns the text or None."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError:
        return None
    return None if re.search(r"[\x00-\x08\x0b\x0e-\x1f]", text) else text


def text_of(data, name):
    text = readable(data)
    if text is None:
        raise Refusal("not-text", f"「{name}」不是 UTF-8 文字文件，或含有二进制内容。", "用 open_copy 取一份副本，在工作机里转换后再处理。")
    return text


def accept(text, name="", old=""):
    """Before something Claude wrote goes into a project."""
    if HIDDEN[:3] in text and HIDDEN[:3] not in old:
        raise Refusal("hidden-part", f"内容里带着「{HIDDEN}」，那是被遮住的原文，写回去会把真正的内容弄丢。", "用 edit_file 只改需要改的那一段，不要包含被遮住的部分。")
    if any(sure for *_, sure in scan(text, name)):
        raise Refusal("real-key", "要写入的内容里有敏感内容（真实格式的密钥或访问令牌），没有写入。", "改用占位符，由机主自己在 Windows 上填写真正的值。")
    return text


def edited(text, old, new, name=""):
    """text with one exact piece replaced. What is hidden from Claude is neither changed nor uncovered."""
    if old and old not in text and "\r\n" in text and "\r" not in old+new:
        old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")  # the file has Windows line ends, the request does not
    at = text.find(old) if old else -1
    if at < 0 or old == new or text.find(old, at+1) >= 0:
        raise Refusal("not-unique", "要替换的原文没有找到、不唯一，或新旧内容相同。", "重新读取文件，把 old 写得更长一些，让它在文件里只出现一次。")
    accept(new, name, old)
    result = text[:at]+new+text[at+len(old):]
    kept(text, result, name)
    return result


def whole_file(data, name):
    """Before an existing text file leaves the project or is replaced as a whole."""
    text = readable(data)
    if text is None and b"\0" not in data:
        text = data.decode("gb18030", "replace")  # older Chinese text files
    if text is not None and scan(text, name):
        raise Refusal("hidden-part", f"「{name}」里有像真实密码或密钥的内容，不能整份取走或整份改写。", "用 read_file 查看（敏感处会遮住），用 edit_file 改其余部分。"+OWNER)
    return data
