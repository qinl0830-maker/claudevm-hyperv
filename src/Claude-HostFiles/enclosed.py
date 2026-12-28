"""Runs a command on Windows that can neither use the network nor touch anything outside its project.

The command gets a restricted token of the kind Windows uses for store apps. Windows itself then refuses every connection,
name lookup, and every file that does not name one of the keys the token carries. The project names its own key, so does
the folder with the tools of ClaudeVM. System folders and installed programs can be read, nothing else of this PC can.

No administrator, no firewall rule, no profile and no driver is involved. What stays behind is one entry in the permissions
of the shared folder, and close() takes it away again."""
import contextlib
import ctypes
import hashlib
import msvcrt
import os
import re
import shutil
import subprocess
import threading
from ctypes import wintypes as w
from pathlib import Path

HIDDEN = subprocess.CREATE_NO_WINDOW
_turn = threading.Lock()


class _Text(ctypes.Structure):
    _fields_ = [("length", w.USHORT), ("room", w.USHORT), ("buffer", w.LPWSTR)]


class _Object(ctypes.Structure):
    _fields_ = [("length", w.ULONG), ("root", w.HANDLE), ("name", ctypes.POINTER(_Text)), ("attributes", w.ULONG),
                ("security", ctypes.c_void_p), ("quality", ctypes.c_void_p)]


class _Key(ctypes.Structure):
    _fields_ = [("sid", ctypes.c_void_p), ("attributes", w.DWORD)]


class _Startup(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("reserved", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR), ("place", w.DWORD*7),
                ("flags", w.DWORD), ("show", w.WORD), ("more", w.WORD), ("data", ctypes.c_void_p),
                ("stdin", w.HANDLE), ("stdout", w.HANDLE), ("stderr", w.HANDLE), ("attributes", ctypes.c_void_p)]


class _Started(ctypes.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


def _libraries():
    k, a, n = (ctypes.WinDLL(name, use_last_error=True) for name in ("kernel32", "advapi32", "ntdll"))
    p = ctypes.c_void_p
    k.GetCurrentProcess.restype = w.HANDLE
    k.CloseHandle.argtypes = [w.HANDLE]
    k.LocalFree.argtypes = [p]
    k.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    k.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
    k.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
    k.InitializeProcThreadAttributeList.argtypes = [p, w.DWORD, w.DWORD, ctypes.POINTER(ctypes.c_size_t)]
    k.UpdateProcThreadAttribute.argtypes = [p, w.DWORD, ctypes.c_size_t, p, ctypes.c_size_t, p, p]
    a.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
    a.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, p, w.DWORD, ctypes.POINTER(w.DWORD)]
    a.ConvertSidToStringSidW.argtypes = [p, ctypes.POINTER(w.LPWSTR)]
    a.ConvertStringSidToSidW.argtypes = [w.LPCWSTR, ctypes.POINTER(p)]
    a.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [w.LPCWSTR, w.DWORD, ctypes.POINTER(p), p]
    a.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [p, w.DWORD, w.DWORD, ctypes.POINTER(w.LPWSTR), p]
    a.GetNamedSecurityInfoW.argtypes = [w.LPCWSTR, ctypes.c_int, w.DWORD, p, p, p, p, ctypes.POINTER(p)]
    a.GetSecurityDescriptorDacl.argtypes = [p, ctypes.POINTER(w.BOOL), ctypes.POINTER(p), ctypes.POINTER(w.BOOL)]
    a.SetNamedSecurityInfoW.argtypes = [w.LPCWSTR, ctypes.c_int, w.DWORD, p, p, p, p]
    a.CreateProcessAsUserW.argtypes = [w.HANDLE, w.LPCWSTR, w.LPWSTR, p, p, w.BOOL, w.DWORD, p, w.LPCWSTR, p, p]
    n.NtCreateLowBoxToken.argtypes = [ctypes.POINTER(w.HANDLE), w.HANDLE, w.DWORD, p, p, w.ULONG, p, w.ULONG, p]
    n.NtCreateDirectoryObject.argtypes = [ctypes.POINTER(w.HANDLE), w.DWORD, p]
    return k, a, n


def _numbers(name):
    raw = hashlib.sha256(name.encode("utf-16-le")).digest()
    return [str(int.from_bytes(raw[i:i+4], "little")) for i in range(0, 32, 4)]


def key(name):
    """A key a token can carry and a folder can name. Made from a text, so it needs no registration."""
    return "S-1-15-3-1024-"+"-".join(_numbers("ClaudeVM/"+name))


def room(name):
    """The name of one command. A folder that names it belongs to this command alone."""
    return "S-1-15-2-"+"-".join(_numbers("ClaudeVM/"+name)[:7])


TOOLS = key("tools")


def reads(ref):
    return key("read/"+ref)


def writes(ref, scope=""):
    """The key for changing one folder of a project, or all of it."""
    return key("write/"+ref+"/"+scope.replace("\\", "/").strip("/").casefold())


# ---------- permissions of folders ----------
def _icacls(*words):
    done = subprocess.run([str(Path(os.environ["SystemRoot"])/"System32/icacls.exe"), *map(str, words)], capture_output=True,
                          stdin=subprocess.DEVNULL, creationflags=HIDDEN, timeout=600)
    return done.returncode == 0


def rights(path):
    """The permissions of a file or folder as Windows writes them down."""
    k, a, _ = _libraries()
    found, text = ctypes.c_void_p(), w.LPWSTR()
    if a.GetNamedSecurityInfoW(str(path), 1, 4, None, None, None, None, ctypes.byref(found)):
        return ""
    try:
        if not a.ConvertSecurityDescriptorToStringSecurityDescriptorW(found, 1, 4, ctypes.byref(text), None):
            return ""
        try:
            return text.value
        finally:
            k.LocalFree(ctypes.cast(text, ctypes.c_void_p))
    finally:
        k.LocalFree(found)


def allow(folder, sid, right):
    """right: RX to read and run, F to change as well. Files that are there and files that come later."""
    with _turn:
        if f";{sid})" not in rights(folder) and not _icacls(folder, "/grant", f"*{sid}:(OI)(CI){right}", "/q"):
            raise ValueError("这个文件夹不允许调整权限，不能在这里断网运行。请用工作机里的副本，或请机主检查文件夹权限。")


def renew(path):
    """A file that was moved here from elsewhere brings its old permissions along. Now it gets those of this folder as well."""
    _set(path, "D:"+"".join(_plain(x) for x in _entries(rights(path)) if "ID" not in re.findall("..", x.split(";")[1])), 0x20000000)


def _set(path, text, how):
    k, a, _ = _libraries()
    found, there, dacl, usual = ctypes.c_void_p(), w.BOOL(), ctypes.c_void_p(), w.BOOL()
    if not a.ConvertStringSecurityDescriptorToSecurityDescriptorW(text, 1, ctypes.byref(found), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        a.GetSecurityDescriptorDacl(found, ctypes.byref(there), ctypes.byref(dacl), ctypes.byref(usual))
        code = a.SetNamedSecurityInfoW(str(path), 1, 4 | how, None, None, dacl, None)
        if code:
            raise ctypes.WinError(code)
    finally:
        k.LocalFree(found)


def _entries(text):
    return re.findall(r"\(([^()]*)\)", text)


def _plain(entry):
    kind, flags, rest = entry.split(";", 2)
    return f"({kind};{''.join(x for x in re.findall('..', flags) if x != 'ID')};{rest})"


def shut(path, sids):
    """Keeps one file closed although its folder is open. A refusal is not enough, Windows skips those for keys, so the file
    gets the same permissions as before without these keys. Returns the permissions from before, None when it was closed."""
    before = rights(path)
    rows = _entries(before)
    left = [x for x in rows if x.rsplit(";", 1)[1] not in sids]
    if len(left) == len(rows):
        return None
    if not left or "(@" in before or any(x.startswith(("XA", "XD", "ZA")) for x in rows):
        raise ValueError("unusual permissions")
    _set(path, "D:P"+"".join(map(_plain, left)), 0x80000000)
    return before


def unshut(path, before):
    """Back to what it was: its own permissions, and those of the folder."""
    _set(path, "D:"+"".join(_plain(x) for x in _entries(before) if "ID" not in re.findall("..", x.split(";")[1])), 0x20000000)


def settle(path):
    """Windows marks files made here as made by a restricted program, and starts such programs restricted as well. A copy made
    by this service is an ordinary file."""
    draft = path.with_name(f".cvm-{os.getpid()}-{path.name}")
    seen = lambda: (lambda s: (s.st_size, s.st_mtime_ns, s.st_ino))(path.lstat())
    try:
        before = seen()
        shutil.copy2(path, draft)
        if seen() != before:  # another command of the project is building it at this moment, and does this afterwards itself
            raise OSError("changing")
        os.replace(draft, path)
    except OSError:
        draft.unlink(missing_ok=True)  # in use. It stays as it is


def close(folder, sid):
    """Takes a key off a folder and everything in it."""
    with _turn:
        return f";{sid})" not in rights(folder) or _icacls(folder, "/remove", f"*{sid}", "/q")


# ---------- the token ----------
def _me(a, token):
    size = w.DWORD()
    a.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
    room = ctypes.create_string_buffer(size.value)
    if not a.GetTokenInformation(token, 1, room, size, ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    text = w.LPWSTR()
    a.ConvertSidToStringSidW(ctypes.cast(room, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.byref(text))
    return text.value


@contextlib.contextmanager
def _token(name, keys):
    """The restricted token and its own room for named objects. Everything is gone when the last process has ended."""
    k, a, n = _libraries()
    mine, token, session, held, sids = w.HANDLE(), w.HANDLE(), w.DWORD(), [], []

    def sid(text):
        out = ctypes.c_void_p()
        if not a.ConvertStringSidToSidW(text, ctypes.byref(out)):
            raise ctypes.WinError(ctypes.get_last_error())
        sids.append(out)
        return out

    def ok(status, what):
        if status & 0xffffffff:
            raise OSError(f"{what} {status & 0xffffffff:#x}")
    descriptor = ctypes.c_void_p()
    try:
        if not a.OpenProcessToken(k.GetCurrentProcess(), 0xF01FF, ctypes.byref(mine)):
            raise ctypes.WinError(ctypes.get_last_error())
        k.ProcessIdToSessionId(os.getpid(), ctypes.byref(session))
        package = room(name)
        a.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            f"D:(A;OICI;GA;;;{_me(a, mine)})(A;OICI;GA;;;{package})(A;OICI;GA;;;SY)S:(ML;OICI;NW;;;LW)", 1, ctypes.byref(descriptor), None)
        for tail in ("", "\\RPC Control"):
            path = f"\\Sessions\\{session.value}\\AppContainerNamedObjects\\{package}{tail}"
            text = _Text(len(path)*2, len(path)*2+2, path)
            about = _Object(ctypes.sizeof(_Object), None, ctypes.pointer(text), 0x40 | 0x80, descriptor, None)
            handle = w.HANDLE()
            ok(n.NtCreateDirectoryObject(ctypes.byref(handle), 0xF000F, ctypes.byref(about)), "directory")
            held.append(handle.value)
        rows = (_Key*max(1, len(keys)))(*[_Key(sid(x), 4) for x in keys])
        ok(n.NtCreateLowBoxToken(ctypes.byref(token), mine, 0xF01FF, None, sid(package), len(keys), rows, len(held), (w.HANDLE*len(held))(*held)), "token")
        yield token
    finally:
        for handle in (*held, token.value, mine.value):
            if handle:
                k.CloseHandle(handle)
        for item in (*sids, descriptor):
            if item.value:
                k.LocalFree(item)


class Process:
    """What the caller needs of subprocess.Popen."""

    def __init__(self, started):
        self.k = _libraries()[0]
        self._handle, self._thread, self.pid, self.returncode = started.process, started.thread, started.pid, None

    def wait(self, timeout=None):
        if self.returncode is None:
            if self.k.WaitForSingleObject(self._handle, 0xffffffff if timeout is None else max(0, int(timeout*1000))):
                raise subprocess.TimeoutExpired("enclosed", timeout)
            code = w.DWORD()
            self.k.GetExitCodeProcess(self._handle, ctypes.byref(code))
            self.returncode = code.value if code.value < 1 << 31 else code.value-(1 << 32)
        return self.returncode

    def poll(self):
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.wait(0)
        return self.returncode

    def kill(self):
        self.k.TerminateProcess(self._handle, 1)

    def __del__(self):
        for handle in (self._handle, self._thread):
            if handle:
                self.k.CloseHandle(handle)
        self._handle = self._thread = None


def start(name, keys, line, cwd, env, stdout, stderr, suspended=0x4):
    """Starts a command line with the restricted token. Only the three given streams go along, no other handle of this program."""
    k, a, _ = _libraries()
    streams = []
    size = ctypes.c_size_t()
    k.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
    room = ctypes.create_string_buffer(size.value)
    if not k.InitializeProcThreadAttributeList(room, 1, 0, ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    block = ctypes.create_unicode_buffer("".join(f"{x}={y}\0" for x, y in sorted(env.items(), key=lambda row: row[0].upper()))+"\0")
    started = _Started()
    with open(os.devnull, "rb") as nothing, contextlib.ExitStack() as copies:
        for stream in (nothing, stdout, stderr):
            copy = os.dup(stream.fileno())  # so the handle of the caller itself is never inheritable
            copies.callback(os.close, copy)
            os.set_inheritable(copy, True)
            streams.append(msvcrt.get_osfhandle(copy))
        row = (w.HANDLE*3)(*streams)
        if not k.UpdateProcThreadAttribute(room, 0, 0x20002, row, ctypes.sizeof(row), None, None):
            raise ctypes.WinError(ctypes.get_last_error())
        s = _Startup(cb=ctypes.sizeof(_Startup), flags=0x100, stdin=streams[0], stdout=streams[1], stderr=streams[2],
                     attributes=ctypes.cast(room, ctypes.c_void_p))
        with _token(name, keys) as token:
            if not a.CreateProcessAsUserW(token, None, ctypes.create_unicode_buffer(line), None, None, True, HIDDEN | 0x400 | 0x80000 | suspended,
                                          block, str(cwd), ctypes.byref(s), ctypes.byref(started)):
                raise ctypes.WinError(ctypes.get_last_error())
    return Process(started)


# ---------- what the command finds ----------
FROM_WINDOWS = {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "COMMONPROGRAMFILES",
                "PROGRAMDATA", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS"}


def readable(folder):
    """Whether programs in this folder can be started here: Windows and what is installed for all users."""
    low = os.path.normcase(os.path.abspath(folder))+os.sep
    return any(low.startswith(os.path.normcase(os.environ[name]).rstrip(os.sep)+os.sep) for name in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)") if os.environ.get(name))


def surroundings(root, scratch, tools):
    env = {name: value for name, value in os.environ.items() if name.upper() in FROM_WINDOWS}
    paths = [str(tools), *(x for x in os.environ.get("PATH", "").split(os.pathsep) if x and readable(x))]
    env.update(PATH=os.pathsep.join(paths), PROJECT_ROOT=str(root), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", DOTNET_CLI_TELEMETRY_OPTOUT="1",
               PSModulePath=str(Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/Modules"),
               NODE_OPTIONS="--preserve-symlinks --preserve-symlinks-main", GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               GIT_AUTHOR_NAME="Claude", GIT_AUTHOR_EMAIL="claude@localhost", GIT_COMMITTER_NAME="Claude", GIT_COMMITTER_EMAIL="claude@localhost",
               GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="safe.directory", GIT_CONFIG_VALUE_0="*", GIT_CONFIG_KEY_1="core.longpaths", GIT_CONFIG_VALUE_1="true")
    for name in ("TEMP", "TMP", "USERPROFILE", "HOME", "LOCALAPPDATA", "APPDATA"):
        env[name] = str(scratch)
    return env


# The folders above the project stay closed. Windows PowerShell looks there first, so it gets a drive that begins at the project.
# Its own commands for moving and removing look there again. For files of the project these do the same with .NET.
POWERSHELL = r"""Import-Module "$PSHOME\Modules\Microsoft.PowerShell.Management\Microsoft.PowerShell.Management.psd1" -ErrorAction Stop
Import-Module "$PSHOME\Modules\Microsoft.PowerShell.Utility\Microsoft.PowerShell.Utility.psd1" -ErrorAction Stop
$null = New-PSDrive -Name Project -PSProvider FileSystem -Root $env:PROJECT_ROOT -Scope Global -ErrorAction Stop
Set-Location -LiteralPath ('Project:\' + $env:PROJECT_INNER) -ErrorAction Stop
function global:Get-CvmPlaces($Path, $LiteralPath) {
    foreach ($item in @($Path) + @($LiteralPath)) {
        if ($null -eq $item) { continue }
        if ($item -is [IO.FileSystemInfo]) { $item.FullName; continue }
        $text = [string]$item
        if ($null -ne $LiteralPath -or -not [Management.Automation.WildcardPattern]::ContainsWildcardCharacters($text)) {
            $real = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($text)
            if ([IO.File]::Exists($real) -or [IO.Directory]::Exists($real)) { $real }
            else { Write-Error -Message "Cannot find path '$text' because it does not exist." -Category ObjectNotFound }
        } else { Get-ChildItem -Path $text -Force | ForEach-Object { $_.FullName } }
    }
}
function global:Move-Cvm([string]$from, [string]$to, [bool]$force) {
    if ([IO.Directory]::Exists($to)) { $to = [IO.Path]::Combine($to, [IO.Path]::GetFileName($from)) }
    if ([IO.Directory]::Exists($from)) { [IO.Directory]::Move($from, $to); return }
    if ($force -and [IO.File]::Exists($to)) { [IO.File]::Delete($to) }
    [IO.File]::Move($from, $to)
}
function global:Remove-Item {
    [CmdletBinding()] param([Parameter(Position=0, ValueFromPipeline=$true)][object[]]$Path, [Alias('PSPath')][string[]]$LiteralPath,
        [string]$Filter, [string[]]$Include, [string[]]$Exclude, [switch]$Recurse, [switch]$Force)
    process {
        if ("$Path$LiteralPath" -match '^(Env|Variable|Function|Alias):') { Microsoft.PowerShell.Management\Remove-Item @PSBoundParameters; return }
        foreach ($real in @(Get-CvmPlaces $Path $LiteralPath)) {
            $name = [IO.Path]::GetFileName($real)
            if ($Filter -and $name -notlike $Filter -or $Include -and -not ($Include | Where-Object { $name -like $_ }) -or ($Exclude | Where-Object { $name -like $_ })) { continue }
            try {
                if ([IO.Directory]::Exists($real)) {
                    if (-not $Recurse -and [IO.Directory]::GetFileSystemEntries($real).Length) { throw "The folder '$name' is not empty. Use -Recurse." }
                    if ($Force) { foreach ($one in [IO.Directory]::GetFiles($real, '*', 'AllDirectories')) { [IO.File]::SetAttributes($one, 'Normal') } }
                    [IO.Directory]::Delete($real, $true)
                } else {
                    if ($Force) { [IO.File]::SetAttributes($real, 'Normal') }
                    [IO.File]::Delete($real)
                }
            } catch { Write-Error -Exception $_.Exception.GetBaseException() }
        }
    }
}
function global:Rename-Item {
    [CmdletBinding()] param([Parameter(Position=0, ValueFromPipeline=$true)][object]$Path, [Parameter(Position=1)][object]$NewName, [Alias('PSPath')][string]$LiteralPath, [switch]$Force)
    process {
        foreach ($real in @(Get-CvmPlaces $Path $(if ($LiteralPath) { $LiteralPath }))) {
            $new = if ($NewName -is [scriptblock]) { Get-Item -LiteralPath $real | ForEach-Object $NewName } else { [string]$NewName }
            try {
                if ($new -match '[\\/]') { throw 'The new name is a name, not a path.' }
                $target = [IO.Path]::Combine([IO.Path]::GetDirectoryName($real), $new)
                if (-not $Force -and [IO.File]::Exists($target) -and $target -ne $real) { throw "'$new' already exists." }
                Move-Cvm $real $target $Force
            } catch { Write-Error -Exception $_.Exception.GetBaseException() }
        }
    }
}
function global:Move-Item {
    [CmdletBinding()] param([Parameter(Position=0, ValueFromPipeline=$true)][object[]]$Path, [Parameter(Position=1)][string]$Destination, [Alias('PSPath')][string[]]$LiteralPath, [switch]$Force)
    process {
        foreach ($real in @(Get-CvmPlaces $Path $LiteralPath)) {
            try { Move-Cvm $real ($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination)) $Force }
            catch { Write-Error -Exception $_.Exception.GetBaseException() }
        }
    }
}
"""
