"""Looks at what a Windows command really starts and which places it really names, before the owner is asked.

This is a safeguard against accidents, not a sandbox. A program that is started can do whatever the Windows user can do.
The boundary is the owner's approval, together with a user account without administrator rights. What needs a boundary
that holds against the command itself belongs into the offline Windows Sandbox.

Text is not judged: a commit message, a printed line or a search pattern may contain any name. What counts is the kind of
operation and where it really ends up on the disk."""
import ctypes
import fnmatch
import glob
import itertools
import os
import re
from pathlib import Path

import access

Refusal = access.Refusal
SEPARATORS = {";", "\n", "|", "||", "&", "&&", "(", ")", "{", "}"}
SHELLS = {"cmd", "powershell", "pwsh"}
CARRIERS = {"call", "start", "&", ".", "exec", "invoke-expression", "iex", "start-process", "saps"}  # run what follows them
# The real commands of Windows, not everything that begins alike: New-NetworkDiagram or Export-VmReport may be a script of the project.
VM = re.compile(r"(start|stop|restart|set|remove|new|add|checkpoint|suspend|resume|save|export|import|move|restore|rename|connect|disconnect|enable|disable|reset|repair|optimize|convert|resize|merge|mount|dismount)-"
                r"vm(switch|network|hard|dvd|scsi|snapshot|memory|processor|firmware|host|bios|key|gpu|san|saved|integration|com|repl|res|remote|fibre|group|storage|video|security|checkpoint|version|initial|migration|tpm|console|assign|partition|trusted)?"
                r"(teammember|teammapping|adapter\w*|diskdrive|drive|controller|protector|state\w*|service|port|lication\w*|resourcepool|ourcepool|fx\w*|channelhba|member|path|policy|ed\w*|ing\w*|extension\w*|supportedversion|able\w*|server\w*)?|vmconnect|vmms|vmwp", re.I)
NET = re.compile(r"(set|new|remove|disable|enable|restart|add|clear|rename|reset|sync|update|register)-(net(adapter|ip|route|firewall|connection|nat|neighbor|tcp|udp|offload|qos|lbfo|switch|bridge|branch|dns|dhcp|teredo|isatap|6to4|compartment|transition|virtual|vm|san|ipsec)\w*|dnsclient\w*|vpn\w*)", re.I)
STOPS = {"stop-process", "kill", "spps", "taskkill", "tskill", "wmic", "sc", "net"}
SERVICES = {"stop-service", "spsv", "restart-service", "set-service", "remove-service", "suspend-service"}
FINDS = {"get-process", "gps", "ps", "get-service", "gsv", "where-object", "where", "?", "get-ciminstance", "gcim", "get-wmiobject", "gwmi"}
PROGRAMS = ("claudevm", "claudeview", "clipboardrecovery", "copydesk", "accessdesk", "batchwindow", "reviewwindow", "vmms", "vmcompute", "vmwp", "hns", "mihomo", "clash", "novproxy")
PROXY = re.compile(r"(mihomo|clash|[\w-]*novproxy)([-_. ].*)?", re.I)
REMOVES = {"remove-item", "rm", "ri", "del", "erase", "rd", "rmdir", "move-item", "mv", "move", "mi", "rename-item", "ren", "rni"}
# Words after these are only text. So is what a printing command shows, unless something is made of it that acts.
PRINTS = {"echo", "write-output", "write", "write-host", "write-verbose", "write-warning", "write-error", "write-information", "rem", "title", "throw"}
KEEPS = {"out-file", "set-content", "add-content", "tee-object", "out-string", "out-host", "out-null", "select-string", "sls", "findstr", "clip", "set-clipboard", "sort", "sort-object", "measure-object", "more", "convertto-json"}
SAID = {"-m", "--message", "-message", "-value", "-pattern", "-replace", "-creplace", "-ireplace", "-match", "-notmatch", "-like", "-notlike", "-contains", "--grep", "--author", "-title", "--title", "-body", "--body", "-comment", "-description", "-separator"}
SEARCHES = {"select-string", "sls", "findstr", "grep", "rg"}
OWN = re.compile(r"claude(vm|view|desktop)|clipboardrecovery|copydesk|accessdesk|(host|owner_desk|relay|window_host|paste_host)\.py|mihomo|novproxy|clash", re.I)
NETWORK = "网络、IP、DNS 和代理设置由机主自己管理。"
SELF = "请机主自己操作，或改用 ClaudeVM 窗口里的按钮。"


class Row(list):
    """The words of one statement. fed: it goes on with what the statement before it prints."""
    fed = False


def words(text, shell):
    """[[(word, was quoted)...]...] one list per statement. Good enough for the names of programs and files.

    The file a redirection writes or reads comes as a statement of its own, after all others."""
    rows, aimed, row, word, quoted, aim, i = [], [], Row(), "", False, "", 0

    def end():
        nonlocal word, quoted, aim
        if word or quoted:
            if not aim:
                row.append((word, quoted))
            elif word.casefold() not in ("$null", "nul"):
                aimed.append(Row([(aim, False), (word, quoted)]))
            aim = ""
        word, quoted = "", False

    escape = "`" if shell == "powershell" else "^"
    text = text.replace("\r\n", "\n")
    while i < len(text):
        c = text[i]
        if shell == "powershell" and text.startswith(("@'\n", '@"\n'), i):  # a block of plain text
            stop = text.find("\n"+text[i+1]+"@", i)
            stop = len(text) if stop < 0 else stop
            word, quoted, i = word+text[i+3:stop], True, stop+3
            continue
        if shell == "powershell" and text.startswith("<#", i):
            stop = text.find("#>", i)
            i = len(text) if stop < 0 else stop+2
            continue
        if shell == "powershell" and c == "#" and not word and not quoted:
            stop = text.find("\n", i)
            i = len(text) if stop < 0 else stop
            continue
        if c == escape and i+1 < len(text):
            word += "" if text[i+1] == "\n" else text[i+1]
            i += 2
            continue
        if c == '"' or c == "'" and shell == "powershell":
            stop = i+1
            while stop < len(text) and text[stop] != c:
                stop += 2 if text[stop] == escape and shell == "powershell" and c == '"' else 1
            word, quoted, i = word+text[i+1:stop], True, stop+1
            continue
        if c in " \t,=" and not (c in ",=" and shell == "cmd" and not word):
            end()
        elif c in ";\n|&(){}":
            end()
            aim = ""
            if row:
                rows.append(row)
                row = Row()
            row.fed = c == "|" and "|" not in (text[i-1:i], text[i+1:i+2]) or row.fed and c == "\n"
        elif c in "<>":
            if not quoted and word in ("1", "2", "3", "4", "5", "6", "*"):
                word = ""  # the number of a stream
            end()
            stream = re.match(r">&\d", text[i:])  # into another stream, not into a file
            aim, i = ("", i+2) if stream else ("out-file" if c == ">" else "get-content", i)
        else:
            word += c
        i += 1
    end()
    if row:
        rows.append(row)
    return rows+aimed


def _program(word):
    return re.sub(r"\.(exe|com|cmd|bat)$", "", re.split(r"[\\/]", word)[-1].casefold())


def _expand(word, own):
    env = {k.casefold(): v for k, v in os.environ.items()}
    env.update(temp=own, tmp=own)  # every command gets a temporary folder of its own, not the one of this service
    word = re.sub(r"%(\w+)%", lambda m: env.get(m[1].casefold(), m[0]), word)
    word = re.sub(r"\$\{?env:(\w+)\}?", lambda m: env.get(m[1].casefold(), m[0]), word, flags=re.I)
    return re.sub(r"^(~|\$home)(?=[\\/]|$)", lambda m: env.get("userprofile", m[0]), word, flags=re.I)


def _place(word, folder, own):
    """The path a word names, or None. Only what clearly is a path: a drive, a separator or an existing name."""
    word = _expand(word, own).strip()
    if not word or len(word) > 1024 or re.search(r'[<>|"\n*?$]', word) or re.match(r"\w{2,}://", word):
        return None
    if re.match(r"[A-Za-z]:[\\/]|\\\\", word):
        return Path(os.path.normpath(word))
    return Path(os.path.normpath(Path(folder)/word)) if re.search(r"[\\/]|^\.\.?$", word) or os.path.lexists(Path(folder)/word) else None


def _inside(path, guarded):
    """Whether this is, or lies in, one of the guarded folders. Compared by what the folders are, not what they are called."""
    known = set()
    for p in guarded:
        try:
            known.add(access.identity(p))
        except OSError:
            continue
    for step in (path, *path.parents):
        try:
            if access.identity(step) in known or access.identity(os.path.realpath(step)) in known:
                return True
        except (OSError, ValueError):
            continue
    return False


def _own(guarded):
    """Stands for the temporary folder of the command. It lies inside the service, so ways that lead out of it are judged as usual."""
    return os.path.normpath(Path(guarded[0])/"project-shell/jobs/this/tmp")


def _within(path, folder):
    path, folder = (os.path.normcase(os.path.normpath(p)) for p in (path, folder))
    return path == folder or path.startswith(folder.rstrip(os.sep)+os.sep)


def _said(row, following):
    """Which words of a statement are only text: what is printed, a message, a pattern to look for."""
    name, found = _program(row[0][0]), set()
    if name in PRINTS and not (following and following.fed and _program(following[0][0]) not in KEEPS):
        return set(range(1, len(row)))
    low = ["" if quoted else word.casefold() for word, quoted in row]
    for at in range(2, len(row)):
        if low[at-1] in SAID or at > 2 and low[at-2] in ("-replace", "-creplace", "-ireplace") and not low[at].startswith("-"):
            found.add(at)
    if name in SEARCHES and "-pattern" not in low:
        given = [at for at in range(1, len(row)) if name == "findstr" and row[at][0].casefold().startswith("/c:")]
        found.update(given or [at for at in range(1, len(row)) if not low[at].startswith(("-", "/"))][:1])
    return found


def _ours(guarded):
    """{number: name} of the running programs that were started from the guarded folders."""
    k, p = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("psapi", use_last_error=True)
    k.OpenProcess.restype, k.OpenProcess.argtypes = ctypes.c_void_p, [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    numbers, size, found, homes = (ctypes.c_uint32*16384)(), ctypes.c_uint32(), {}, [os.path.realpath(g) for g in guarded]
    p.EnumProcesses(numbers, ctypes.sizeof(numbers), ctypes.byref(size))
    for number in numbers[:size.value//4]:
        handle = k.OpenProcess(0x1000, False, number)
        if handle:
            text, length = ctypes.create_unicode_buffer(32768), ctypes.c_uint32(32768)
            if k.QueryFullProcessImageNameW(handle, 0, text, ctypes.byref(length)) and any(_within(text.value, home) for home in homes):
                found[number] = Path(text.value).stem.casefold()
            k.CloseHandle(handle)
    return found


def _stops(name, row, rows, shell):
    """What a statement would end, as (names, numbers, words to look through), or None when it ends nothing."""
    low = [word.casefold() for word, _ in row[1:]]
    if name in SERVICES:
        names, numbers = _after(low, {"-name", "-displayname", "-n"}, set())
    elif name == "sc":
        if shell == "powershell" and not row[0][0].casefold().endswith(".exe"):
            return None  # there it is the short name of Set-Content
        low = [w for w in low if not w.startswith("\\\\")]
        if low[:1] not in (["stop"], ["delete"], ["config"], ["failure"], ["pause"], ["control"]):
            return None
        names, numbers = low[1:2], []
    elif name == "net":
        if low[:1] not in (["stop"], ["pause"]):
            return None
        names, numbers = [" ".join(low[1:])], []
    elif name == "wmic":
        return ([], [], " ".join(low)) if "delete" in low or "terminate" in low else None
    elif name == "taskkill":
        names, numbers = _after(low, {"/im", "-im"}, {"/pid", "-pid"}, False)
        filters = " ".join(b for a, b in zip(low, low[1:]) if a in ("/fi", "-fi"))
        if filters:
            return names, numbers, filters
    else:
        names, numbers = _after(low, {"-name", "-processname", "-n"}, {"-id"})
    named = [w for w in names if not w.startswith("$")]
    # Nothing to go by here: then it is what was looked for before.
    earlier = "" if named or numbers else " ".join(word for r in rows if _program(r[0][0]) in FINDS for word, _ in r[1:])
    return named, numbers, earlier


def _after(low, names, numbers, free=True):
    """The words behind certain options, and those without an option in front when free."""
    out, option = ([], []), ""
    for word in low:
        if word.startswith(("-", "/")) and not word[1:].isdigit():
            option = word
        elif option in names or option in numbers or free and not option:
            out[option in numbers or not option and word.isdigit()].append(word)
        elif option in ("-force", "-f", "/f", "/t", "-passthru", "-whatif", "-confirm"):
            out[word.isdigit()].append(word) if free else None
    return out[0], [int(w) for w in out[1] if w.isdigit()]


def _bare(word):
    return re.sub(r"\.(exe|com)$", "", word.strip().casefold())


def _halts(name, row, rows, shell, guarded):
    """Raises Refusal when a statement would end a program ClaudeVM is running with. Other programs are the owner's decision."""
    found = _stops(name, row, rows, shell)
    if not found:
        return
    names, numbers, text = found
    names = [_bare(n) for n in names]
    known = next((n for n in names if PROXY.fullmatch(n) or any(fnmatch.fnmatchcase(own, n) for own in PROGRAMS)), None) or OWN.search(text)
    if not known and (names or numbers):
        live = _ours(guarded)
        known = next((f"{n}（编号 {at}）" for at, n in live.items() if at in numbers or any(fnmatch.fnmatchcase(n, x) for x in names)), None)
    if known:
        raise Refusal("own-program", "命令会停掉 ClaudeVM 正在使用的程序"+(f"：{known}。" if isinstance(known, str) else "。"),
                      "只结束自己启动的那一个，例如 Stop-Process -Id 加上它的编号，或用 project_command(action='cancel') 停掉任务。")


def _holds(word, folder, own, guarded):
    """Whether removing or moving this would take a guarded folder along. Names with * and ? count for what they match."""
    word = _expand(word, own).strip()
    cut = re.search(r"[*?]", word)
    if cut:
        front, _, rest = word[:cut.start()].replace("/", "\\").rpartition("\\")
        pattern = (rest+word[cut.start():]).replace("/", "\\").partition("\\")[0].casefold()
        word = front+"\\" if front else ".\\"
    path = _place(word, folder, own)
    if path is None:
        return False
    for home in guarded:
        for here, there in ((os.path.normpath(home), path), (os.path.realpath(home), os.path.realpath(path))):
            if _within(here, there) and (not cut or fnmatch.fnmatchcase(os.path.relpath(here, there).split(os.sep)[0].casefold(), pattern)):
                return True
    return False


def _outside(command, shell, folder, root, guarded):
    """Places a command names that lie outside the shared folder."""
    own, found, rows = _own(guarded), [], words(command, shell)
    for row, following in zip(rows, [*rows[1:], None]):
        text = _said(row, following)
        for at, (word, _) in enumerate(row):
            option = re.match(r"[-/][\w-]+[:=](.+)", word)
            path = None if at in text else _place(option[1] if option else word, folder, own)
            if path is not None and not _within(path, own) and not _within(path, root) and str(path) not in found and (at or os.path.isabs(word)):
                found.append(str(path))
    return found


# What the owner should not have to pick out of a long command.
FETCHES = {"curl", "wget", "iwr", "invoke-webrequest", "irm", "invoke-restmethod", "start-bitstransfer", "winget", "choco", "scoop", "msiexec", "install-module", "install-package", "add-appxpackage"}
KINDS = (("删除、移动或改名", lambda name, low: name in REMOVES),
         ("丢弃还没有提交的改动", lambda name, low: name == "git" and low[:1] in (["clean"], ["reset"], ["restore"], ["checkout"])),
         ("下载或安装", lambda name, low: name in FETCHES or name == "git" and low[:1] in (["clone"], ["pull"], ["fetch"]) or name in ("npm", "pnpm", "yarn", "pip", "pip3", "uv", "cargo", "dotnet", "go", "conda")
          and bool({"install", "i", "ci", "add", "get", "sync", "restore"} & set(low[:2])) or low[:3] in (["-m", "pip", "install"], ["-m", "pip", "download"])),
         ("推送或发布到网上", lambda name, low: name == "git" and low[:1] == ["push"] or name in ("npm", "pnpm", "yarn", "twine", "gh", "docker", "dotnet") and bool({"publish", "upload", "release", "push"} & set(low[:2]))))


REMOTE = {"ssh", "scp", "sftp", "ftp", "telnet", "find-module", "save-module", "update-module", "find-package"}
QUIET = {"msiexec", "add-appxpackage"}  # install, but mostly from a file that is already here
NEAR = re.compile(r"(\w+://)?(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(/.*)?", re.I)


def online(command, shell, depth=0):
    """The program that clearly needs the internet, else None. Goes by the commands everybody uses for downloads and publishing.

    A program of the project can use the network without a word of it in the command. The question to the owner says so."""
    for row in words(command, shell):
        while len(row) > 1 and not row[0][1] and (row[0][0].casefold() in CARRIERS or row[0][0].startswith("@")):
            row = row[1:]
        name, rest = _program(row[0][0]), [w for w, _ in row[1:]]
        low = [w.casefold() for w in rest]
        if name in SHELLS and depth < 4:
            at = next((i for i, w in enumerate(low) if w in ("/c", "/k", "/r", "-c", "-command", "/command")), None)
            inner = at is not None and online(" ".join(rest[at+1:]), "cmd" if name == "cmd" else "powershell", depth+1)
            if inner:
                return inner
        if name in QUIET or name in FETCHES and any(NEAR.fullmatch(w) for w in low) and not any("://" in w and not NEAR.fullmatch(w) for w in low):
            continue  # a test of the own program on this PC
        if name in REMOTE or any(fits(name, low) for _, fits in KINDS[2:]):
            return row[0][0]
    return None


# Commands that only show something, and those that only shape what others show.
LOOKERS = {"powershell": set("get-childitem gci ls dir get-content gc cat type select-string sls test-path get-item gi get-filehash resolve-path rvpa get-process gps ps get-command gcm findstr".split()),
         "cmd": {"dir", "type", "findstr", "find", "where", "tree", "fc", "more", "ver"}}
SHAPERS = {"powershell": set("where-object where ? select-object select sort-object sort measure-object measure group-object group compare-object format-table ft format-list fl format-wide fw "
                            "out-string out-host out-null convertto-json split-path join-path get-location pwd gl get-date set-location cd sl chdir echo write-output write write-host exit".split()),
          "cmd": {"echo", "cd", "chdir", "rem", "exit"}}
OF_CMD = {"dir", "type", "ver"}  # of cmd. For everything else it first looks in the current folder
TELL_VERSION = {"--version": set("git node npm pnpm yarn python py dotnet cmake ninja gcc g++ clang java javac go cargo rustc php ruby rg".split()), "-v": {"node", "npm", "pnpm", "yarn"}, "-V": {"python", "py"}}
GIT_SHOWS = set("status log diff show rev-parse ls-files ls-tree blame annotate describe shortlog grep cat-file rev-list merge-base name-rev count-objects check-ignore show-ref for-each-ref diff-tree diff-index whatchanged cherry".split())
GIT_LISTS = {"branch": {"-a", "-r", "-v", "-vv", "--all", "--remotes", "--verbose", "--list", "--show-current"}, "tag": {"-l", "--list", "-n"}, "remote": {"-v", "--verbose"}, "worktree": {"list"}}
GIT_PARTS = {"stash": ("list", "show"), "reflog": ("show",), "config": ("--get", "--get-all", "--list", "-l")}
COMPARES = {"-eq", "-ne", "-gt", "-ge", "-lt", "-le", "-like", "-notlike", "-match", "-notmatch", "-contains", "-notcontains", "-in", "-notin", "-and", "-or", "-is", "-isnot"}
# How many commands begin on a PC whose language is not English. It changes nothing but how their own output is written.
BEGINS = {"powershell": re.compile(r"\s*((\[Console\]::(Out|In)putEncoding|\$OutputEncoding)\s*=\s*)+\[(System\.)?Text\.(UTF8Encoding\]::new\((\$false|\$true)?\)|Encoding\]::UTF8)[ \t]*(;|\n|$)"
                                  r"|\s*\$(ErrorAction|Progress)Preference\s*=\s*['\"]?\w+['\"]?[ \t]*(;|\n|$)", re.I),
         "cmd": re.compile(r"\s*(@echo off[ \t]*(&&?|\n)|chcp 65001[ \t]*(>[ \t]*nul)?[ \t]*(&&?|\n))", re.I)}
# Text in simple quotes can hold anything. What is left must not hold signs that compute, call or replace something.
PLAIN_TEXT = {"powershell": re.compile("'[^'\u2018\u2019\u201a\u201b]*'|\"[^\"`$\u201c\u201d\u201e]*\""), "cmd": re.compile('"[^"%!]*"')}
SIGNS = {"powershell": re.compile("[()\\[\\]`@#<\"'\u2018\u2019\u201a\u201b\u201c\u201d\u201e]"), "cmd": re.compile("[()^%!@<\"]")}


def _git_looks(rest):
    while rest and rest[0].startswith("-"):
        if rest[0] == "-C":
            rest = rest[1:]
        elif rest[0] not in ("--no-pager", "--no-optional-locks"):
            return False  # -c may name a program to start
        rest = rest[1:]
    if not rest:
        return False
    what, rest = rest[0], rest[1:]
    # These write a file or start a program. Git also takes the beginning of an option.
    if any(w.startswith(("--ou", "--op", "--ext", "--textc", "--filt", "-O")) and w != "--extended-regexp" for w in rest):
        return False
    if what in GIT_LISTS:
        return all(w in GIT_LISTS[what] for w in rest) and (what != "worktree" or bool(rest))
    if what in GIT_PARTS:
        return rest[0] in GIT_PARTS[what] if rest else what == "reflog"
    return what in GIT_SHOWS


def looks(command, shell, folder=None):
    """Whether a command clearly does nothing but look: only programs that are known for it, none that could start another one, no
    file written. Whenever there is any doubt the answer is no, and it takes its turn like every other command."""
    if shell not in LOOKERS or not isinstance(command, str) or len(command) > 4000:
        return False
    while usual := BEGINS[shell].match(command):
        command = command[usual.end():]
    if SIGNS[shell].search(PLAIN_TEXT[shell].sub(" ", command)):
        return False
    seen = moved = False
    for row in words(command, shell):
        while len(row) > 1 and row[0][0].casefold() in ("-not", "!") and shell == "powershell":
            row = row[1:]
        first, quoted = row[0]
        name, rest = re.sub(r"\.exe$", "", first.casefold()), [w for w, _ in row[1:]]
        if quoted:
            return False
        if shell == "powershell" and re.fullmatch(r"\$_(\.\w+)*", first):
            if rest and rest[0].casefold() not in COMPARES:
                return False  # a value is given to it
            continue
        if shell == "powershell" and name in ("foreach-object", "%", "foreach"):
            if rest:
                return False  # the name of something to call
            continue
        if first.casefold() in SHAPERS[shell]:  # not sort.exe, which can write a file
            moved = moved or name in ("cd", "chdir")
            continue
        if not (name in LOOKERS[shell] or name == "git" and _git_looks(rest) or name == "rg" and not any(w.startswith(("--pre", "--hostname")) for w in rest)
                or len(rest) == 1 and name in TELL_VERSION.get(rest[0], ())):
            return False
        if shell == "cmd" and name not in OF_CMD and (moved or folder and any(Path(folder).glob(name+".*"))):
            return False  # it might be a program of the project with the same name
        seen = True
    return seen


# ---------- in the standard mode ----------
WRITES = {"set-content", "add-content", "out-file", "tee-object", "mkdir", "md", "new-item", "ni"}
COPIES = {"copy", "copy-item", "cp", "cpi", "xcopy", "robocopy"}


def _content_target(row):
    """Bind a single literal target and value for a simple PowerShell content write.

    The command still goes through check() in full. Fall back to inspecting
    every operand for arrays, pipeline input or ambiguous parameter binding.
    """
    if not isinstance(row, Row) or row.fed or row[0][0].casefold() not in ("set-content", "add-content"):
        return None
    named, args = {}, []
    i = 1
    while i < len(row):
        token, quoted = row[i]
        if quoted or not token.startswith("-"):
            args.append(i)
        else:
            flag = token.casefold()
            if flag in ("-force", "-nonewline"):
                i += 1
                continue
            if flag == "-literalpath":
                flag = "-path"
            i += 1
            if flag not in ("-path", "-value", "-encoding") or flag in named or i >= len(row):
                return None
            if not row[i][1] and row[i][0].startswith("-"):
                return None
            named[flag] = i
        i += 1
    for key in ("-path", "-value"):
        if key not in named:
            if not args:
                return None
            named[key] = args.pop(0)
    return None if args else named["-path"]


def abroad(command, shell, folder, shared, guarded, depth=0):
    """[(place, whether it is removed or moved)] for places outside the shared folders that a command clearly changes.

    shared[0] is the project itself. Removing is told for every other place, because only there everything can be undone."""
    own, found, starts, rows = _own(guarded), [], [folder], words(command, shell)
    for row, following in zip(rows, [*rows[1:], None]):
        while len(row) > 1 and not row[0][1] and (row[0][0].casefold() in CARRIERS or row[0][0].startswith("@")):
            row = row[1:]
        name, rest = _program(row[0][0]), [w for w, _ in row[1:]]
        low = [w.casefold() for w in rest]
        if name in SHELLS and depth < 4:
            at = next((i for i, w in enumerate(low) if w in ("/c", "/k", "/r", "-c", "-command", "/command")), None)
            if at is not None:
                found += abroad(" ".join(rest[at+1:]), "cmd" if name == "cmd" else "powershell", folder, shared, guarded, depth+1)
        text, went, aim = _said(row, following), [], None
        content_at = _content_target(row) if shell == "powershell" and not re.search(r"[,=$@\x60]", command) else None
        for at, (word, _) in enumerate(row[1:], 1):
            if content_at is not None and at != content_at:
                continue
            option = re.match(r"[-/][\w-]+[:=](.+)", word)
            if content_at is None and (at in text or word.startswith(("-", "/")) and not option):
                continue
            places = [p for start in starts if (p := _place(re.sub(r"[*?]", "_", option[1] if option else word), start, own))]
            if not places and name in WRITES | REMOVES and not _expand(word, own).startswith("$") and not re.search(r'[<>|"\n]', word):
                places = [Path(os.path.normpath(Path(start)/re.sub(r"[*?]", "_", word))) for start in starts]
            went.append(places)
            if low[at-2:at-1] and low[at-2] in ("-destination", "-dest"):
                aim = places
        if name in ("cd", "chdir", "set-location", "sl", "pushd"):
            starts = [*starts, *(p for places in went for p in places)][:40]  # what follows may be meant from either place
            continue
        gone = name in REMOVES or name == "robocopy" and bool({"/mir", "/purge", "/move", "/mov"} & set(low))
        if name in COPIES and not gone:
            # A directory can hold an older file with the same size and mtime.
            sources = next((places for places in went if places is not aim), ()) if len(went)>1 else ()
            went = [aim] if aim else went[1:2] if name == "robocopy" else went[-1:] if len(went) > 1 else []
            if name not in ("xcopy","robocopy") and len(sources)==1 and sources[0].is_file():
                went = [[p/sources[0].name if p.is_dir() else p for p in items] for items in went]
        elif name in ("ffmpeg","magick","pandoc"):
            # The output operand is not the input media or its filters. Flags with a
            # destination (such as pandoc -o) take priority over the final argument.
            target = next((rest[i+1] for i,flag in enumerate(low[:-1]) if flag in ("-o","--output")),None)
            if not target and name in ("ffmpeg","magick") and rest and not rest[-1].startswith("-"):
                target = rest[-1]
            went = [[p for start in starts if target and (p := _place(target,start,own))]]
        elif name in ("python","python3","py","node","dotnet","tsc","csc","vbc","esbuild"):
            # Only explicit output flags. Input files and printed strings are not destinations.
            went = []
            for i, arg in enumerate(rest):
                match = re.fullmatch(r"(?:--(?:output|output-dir|out-dir|outdir|outfile)|-o|/out)(?:[:=](.+))?",arg,re.I)
                if match:
                    target = match[1] or (rest[i+1] if i+1<len(rest) else "")
                    went.append([p for start in starts if target and (p := _place(target,start,own))])
        elif not gone and name not in WRITES:
            continue
        for path in (p for places in went for p in places):
            free = shared[:1] if gone else shared
            if not _within(path, own) and not any(_within(path, x) for x in free) and (path, gone) not in found:
                found.append((path, gone))
    return found


SERVERS = {"vite", "http-server", "live-server", "serve", "nodemon", "webpack-dev-server", "uvicorn", "hypercorn", "gunicorn", "waitress-serve", "json-server", "browser-sync", "parcel"}
SERVES = {"next": {"dev", "start"}, "nuxt": {"dev", "start"}, "astro": {"dev", "preview"}, "ng": {"serve"}, "webpack": {"serve"}, "hugo": {"server", "serve"}, "jekyll": {"serve"}, "flask": {"run"},
          "streamlit": {"run"}, "fastapi": {"dev", "run"}, "mkdocs": {"serve"}, "docsify": {"serve"}, "gatsby": {"develop", "serve"}, "remix": {"dev"}, "dotnet": {"watch"}, "vue-cli-service": {"serve"}}
SCRIPTS = re.compile(r"(dev|start|serve|preview|watch|storybook)(:[\w:-]+)?", re.I)


def local_preview(command, shell):
    """Keep the common Python preview local, including its default with no --bind."""
    if "http.server" not in command.casefold():
        return command
    rows = words(command, shell)
    for row in rows:
        args = [w for w, _ in row]
        if len(args)>1 and args[0] in ("&","call"):
            args = args[1:]
        if not args or _program(args[0]) not in ("python", "python3", "py") or "-m" not in args:
            continue
        tail = args[args.index("-m")+1:]
        if not tail or tail[0].casefold()!="http.server":
            continue
        bound = []
        for i, flag in enumerate(tail):
            if flag in ("-b", "--bind"):
                bound.append(tail[i+1] if i+1<len(tail) else "")
            elif flag.startswith("--bind="):
                bound.append(flag[7:])
            elif flag.startswith("-b") and len(flag)>2:
                bound.append(flag[2:].lstrip("="))
        if bound and all(v.casefold() in ("127.0.0.1","localhost","::1") for v in bound):
            continue
        if not bound and len(rows)==1 and not re.search(r"[#;&|\r\n<>]",command.lstrip().removeprefix("&")):
            return command.rstrip()+" --bind 127.0.0.1"
        raise Refusal("local-preview", "这个预览只能在本机打开。", "请给 http.server 指定 --bind 127.0.0.1。")
    return command


def serves(command, shell):
    """Whether a command starts something that goes on until it is stopped, such as a preview on localhost."""
    rows = words(command, shell)
    if not rows:
        return False
    row = rows[-1]
    while len(row) > 1 and not row[0][1] and row[0][0].casefold() in CARRIERS | {"npx", "pnpx", "bunx"}:
        row = row[1:]
    name, low = _program(row[0][0]), [w.casefold() for w, _ in row[1:]]
    plain = [w for w in low if not w.startswith("-")]
    if name in ("npm", "pnpm", "yarn", "bun"):
        if plain[:1] in (["run"], ["run-script"], ["exec"], ["dlx"], ["x"]):
            plain = plain[1:]
        return bool(plain) and (SCRIPTS.fullmatch(plain[0]) is not None or plain[0] in SERVERS and "build" not in plain)
    if name in ("python", "python3", "py"):
        after = low[low.index("-m")+1:] if "-m" in low else []
        return bool(after) and (after[0] in ("http.server", "uvicorn", "hypercorn") or after[0] in SERVES and bool(SERVES[after[0]] & set(after[1:]))) or "runserver" in low
    if name == "php":
        return any(w == "-s" for w in low)
    return name in SERVERS and "build" not in plain[:1] and "--version" not in low or bool(SERVES.get(name, set()) & set(plain[:2]))


def summary(command, shell, folder, root, guarded):
    """What the question to the owner names in front of the command: places outside the shared folder, and what stands out."""
    away, rows = _outside(command, shell, folder, root, guarded), [r for r in words(command, shell) if r]
    did = [label for label, fits in KINDS if any(fits(_program(r[0][0]), [w.casefold() for w, _ in r[1:]]) for r in rows)]
    return ([f"项目以外的位置    {'、'.join(away[:3])}"+(f" 等 {len(away)} 处" if len(away) > 3 else "")] if away else [])+(["会做的事    "+"、".join(did)] if did else [])


def check(command, shell, folder, guarded, opened=lambda path: False, depth=0):
    """Raises Refusal with the reason. folder is where the command runs, guarded are the live folders of ClaudeVM.

    opened tells which files with keys the owner opened."""
    own, rows = _own(guarded), words(command, shell)
    for row, following in zip(rows, [*rows[1:], None]):
        while row and not row[0][1] and (row[0][0].casefold() in CARRIERS or row[0][0].startswith("@")) and len(row) > 1:
            if row[0][0].casefold() in ("start-process", "saps") and any(
                    a.casefold().startswith("-verb") and b.casefold() == "runas" for (a, _), (b, _) in zip(row, row[1:])):
                raise Refusal("administrator", "命令要求管理员权限（-Verb RunAs）。Claude 只用普通用户权限工作。", "请机主自己运行需要管理员权限的那一步。")
            row = row[1:]
            while len(row) > 1 and row[0][0].startswith(("/", "-")) and not row[0][1]:
                row = row[1:]
        if not row:
            continue
        name, rest = _program(row[0][0]), [w for w, _ in row[1:]]
        low = [w.casefold() for w in rest]
        line = " ".join(low)
        if name == "netsh" or name == "rasdial" or name == "route" and {"add", "change", "delete", "-f"} & set(low) or NET.fullmatch(name) or (
                name in ("ipconfig",) and {"/release", "/renew", "/registerdns"} & set(low)):
            raise Refusal("network-settings", f"「{row[0][0]}」会改动这台电脑的网络设置。", NETWORK)
        if name in ("reg", "set-itemproperty", "sp", "new-itemproperty", "remove-itemproperty", "regedit", "get-itemproperty", "gp", "get-itempropertyvalue", "gpv") and (
                "internet settings" in line or re.search("proxy(enable|server|override)|autoconfigurl", line)):
            raise Refusal("network-settings", "命令涉及系统代理设置，里面可能有代理的地址和账号。", NETWORK)
        if VM.fullmatch(name):
            raise Refusal("virtual-machine", f"「{row[0][0]}」会操作虚拟机。", SELF)
        if name in ("runas", "bcdedit", "diskpart", "gsudo", "sudo") or name == "format" and re.match("[a-z]:", low[0] if low else ""):
            raise Refusal("administrator", f"「{row[0][0]}」涉及管理员权限或整个磁盘。", "请机主自己运行这一步。")
        if name in STOPS | SERVICES:
            _halts(name, row, rows, shell, guarded)
        if (name in REMOVES or name == "robocopy" and {"/mir", "/purge", "/move", "/mov"} & set(low)) and any(_holds(w, folder, own, guarded) for w in rest):
            raise Refusal("program", "要删除或移动的文件夹里有 ClaudeVM 正在使用的程序目录。", "只处理其中和 ClaudeVM 无关的那一部分。")
        if name in SHELLS and depth < 4:
            for at, word in enumerate(low):
                if word in ("/c", "/k", "/s", "/r", "-c", "-command", "/command") and at+1 < len(rest) and word != "/s":
                    check(" ".join(rest[at+1:]), "cmd" if name == "cmd" else "powershell", folder, guarded, opened, depth+1)
                    break
        text = _said(row, following)
        for at, (word, quoted) in enumerate(row):
            option = re.match(r"[-/][\w-]+[:=](.+)", word)
            path = None if at in text else _place(option[1] if option else word, folder, own)
            if path is None or _within(path, own):
                continue
            if _inside(path, guarded):
                raise Refusal("program", f"命令涉及 ClaudeVM 正在使用的程序目录：{path}", "如果要改源码，请使用另外存放的开发副本。")
            why = access.closed(path.name, False) if os.path.isfile(path) else None
            ours = next((access.closed(p, True) for p in path.parts[1:-1] if p.casefold() in access.KEY_FOLDERS), None)
            if (why and why.code == "keys" or ours) and not opened(path):
                raise Refusal("keys", f"命令涉及存放密钥或登录信息的文件：{path.name}", "用 ask_owner 请机主允许这一个文件，或者换一种不需要它的做法。")


# ---------- ordinary work ----------
# Building, testing, looking at files and local Git records. True: every use. Otherwise the first word that is no option must be listed.
READS = {"dir", "ls", "gci", "get-childitem", "type", "cat", "gc", "get-content", "findstr", "find", "sls", "select-string", "where", "more", "sort", "sort-object", "tree", "echo", "write-output", "write-host",
         "cd", "chdir", "set-location", "pushd", "popd", "select-object", "measure-object", "group-object", "get-item", "test-path", "resolve-path", "split-path", "join-path", "get-filehash", "out-string",
         "format-table", "ft", "format-list", "fl", "convertto-json", "convertfrom-json", "ver", "exit", "cls"}
MAKES = {"mkdir", "md", "new-item", "ni", "copy", "copy-item", "cp", "set-content", "add-content", "out-file", "tee-object"}
BUILDS = {"pytest", "tsc", "eslint", "prettier", "jest", "vitest", "mocha", "ruff", "mypy", "black", "make", "nmake", "ninja", "cmake", "ctest", "msbuild", "csc", "vbc", "cl", "gcc", "g++", "clang", "clang++", "rustc", "javac", "java"}
ORDINARY = {**dict.fromkeys(READS | MAKES | BUILDS, True),
            "git": {"status", "diff", "log", "show", "add", "commit", "rev-parse", "ls-files", "blame", "describe", "grep", "shortlog"},
            "npm": {"run", "test", "start", "ls", "run-script"}, "pnpm": {"run", "test"}, "yarn": {"run", "test"},
            "dotnet": {"build", "test", "run", "msbuild", "format", "clean"}, "cargo": {"build", "test", "check", "run", "fmt", "clippy"}, "go": {"build", "test", "vet", "fmt", "run"},
            "mvn": {"compile", "test", "package", "verify"}, "gradle": {"build", "test", "check", "assemble"}, "gradlew": {"build", "test", "check", "assemble"}}
SHOWS = {"type", "cat", "gc", "get-content", "findstr", "find", "sls", "select-string", "more", "sort", "copy", "copy-item", "cp"}
MODULES = {"pytest", "unittest", "compileall", "py_compile", "json.tool"}


def _keys(word, folder):
    """Whether a name with * or ? also stands for a file that holds keys."""
    found = glob.iglob(os.path.join(folder, word), include_hidden=True)
    return any((why := access.closed(os.path.basename(p), False)) and why.code == "keys" for p in itertools.islice(found, 2000))


def ordinary(command, shell, folder, root, guarded):
    """Whether a command is plain work inside the project: known programs, no place outside of it, nothing hidden in quotes.

    Only decides whether the owner may skip the question for it. What is not recognised is asked, as always."""
    own, rows, starts = _own(guarded), words(command, shell), [folder]
    for row in rows:
        name, rest = _program(row[0][0]), [w for w, _ in row[1:]]
        plain, low = [w.casefold() for w in rest if not w.startswith(("-", "/"))], [w.casefold() for w in rest]
        if name in ("python", "python3", "py"):
            # Program text in the command line is not ordinary. A file of the project or a known module is.
            at = next((i for i, w in enumerate(low) if not re.fullmatch(r"-(b|u|i|s|e|x|xutf8|w|3(\.\d+)?)|utf8|ignore", w)), None)
            if at is None or low[at].startswith("-") and not (low[at] == "-m" and low[at+1:at+2] and low[at+1] in MODULES):
                return False
        elif name == "node":
            if not low or low[0].startswith("-") and low[0] != "--test":
                return False
        else:
            known = ORDINARY.get(name)
            if not known or known is not True and (not plain or plain[0] not in known):
                return False
        if name == "git" and {"-c", "--exec-path", "--git-dir", "--work-tree"} & set(low):
            return False
        went = []
        for word, _ in row:
            option = re.match(r"[-/][\w-]+[:=](.+)", word)
            word = _expand(option[1] if option else word, own).strip()
            # Not resolved here, so not known: variables, places on the network, drives without a path, other PowerShell drives.
            if re.search(r"[$`%]", word) or word.startswith(("\\\\", "//")) or re.match(r"[A-Za-z]:(?![\\/])", word) or (
                    name in READS | MAKES and re.match(r"[\w.\\]{2,}:", word)):
                return False
            if name in SHOWS and re.search(r"[*?]", word) and any(_keys(word, start) for start in starts):
                return False
            for start in starts:
                path = _place(re.sub(r"[*?]", "_", word), start, own)
                if path is None or _within(path, own):
                    continue
                if not (_within(path, root) and _within(os.path.realpath(path), os.path.realpath(root))):
                    return False
                went.append(path)
        if name in ("cd", "chdir", "set-location", "sl", "pushd"):
            starts = [*starts, *went][:40]  # what follows may be meant from either place
    return bool(rows)
