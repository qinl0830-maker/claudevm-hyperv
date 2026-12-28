"""Processes of approved Windows commands: who runs next, how a whole process tree is stopped, and how a job is
found again after this service was restarted.

Every job gets a named Windows job object. It holds the command and everything the command starts, for as long as one
of them lives. So a job can be stopped completely, and a new run of the service can take over a job that is still
running instead of guessing. The exit code is written by the job itself, next to its output."""
import ctypes
import subprocess
import threading
import time
from ctypes import wintypes as w
from pathlib import Path

PARALLEL = 8  # commands that may change something, of all sessions and projects together
READERS = 4  # more places, only for commands that read. However long the others take, they never use these
MEMORY_RESERVE = 1536 * 1024 * 1024
SUSPENDED = 0x4
MOST = 80  # percent of all processors one command may use, so the PC and the other sessions keep answering


class _Basic(ctypes.Structure):
    _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", w.DWORD), ("min_set", ctypes.c_size_t),
                ("max_set", ctypes.c_size_t), ("processes", w.DWORD), ("affinity", ctypes.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD)]


class _Limits(ctypes.Structure):
    _fields_ = [("basic", _Basic), ("io", ctypes.c_uint64 * 6), ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]


class _Usage(ctypes.Structure):
    _fields_ = [("user", ctypes.c_int64), ("kernel", ctypes.c_int64), ("period_user", ctypes.c_int64), ("period_kernel", ctypes.c_int64),
                ("faults", w.DWORD), ("total", w.DWORD), ("active", w.DWORD), ("ended", w.DWORD)]


class _Memory(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
        (name, ctypes.c_uint64) for name in ("total", "free", "page", "pagefree", "virtual", "virtualfree", "extended")]


def memory():
    """(total, free) bytes of this PC. Zero means unknown."""
    state = _Memory()
    state.size = ctypes.sizeof(state)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
        return 0, 0
    return state.total, state.free


def short():
    """Too little memory for one more command beside those that run."""
    total, free = memory()
    return bool(total) and free < MEMORY_RESERVE


def _api():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = k.OpenJobObjectW.restype = w.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    k.OpenJobObjectW.argtypes = [w.DWORD, w.BOOL, w.LPCWSTR]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    k.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.QueryInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.c_void_p]
    k.CloseHandle.argtypes = [w.HANDLE]
    k.GetCurrentProcess.restype = w.HANDLE
    k.DuplicateHandle.argtypes = [w.HANDLE, w.HANDLE, w.HANDLE, ctypes.c_void_p, w.DWORD, w.BOOL, w.DWORD]
    return k


class Tree:
    """The command and everything it starts."""

    def __init__(self, job_id, create=True, alone=False):
        self.k = _api()
        name = "Local\\ClaudeVM-job-" + job_id
        self.handle = self.k.CreateJobObjectW(None, name) if create else self.k.OpenJobObjectW(0x1F001F, False, name)
        if self.handle and create:
            # Not a lower priority: such a command gets no turn at all while another program keeps the processors busy.
            rate = (w.DWORD*2)(0x1 | 0x4, MOST*100)
            self.k.SetInformationJobObject(self.handle, 15, ctypes.byref(rate), ctypes.sizeof(rate))
            if alone:
                # Not the clipboard, not the settings of the desktop, no signing out.
                ui = w.DWORD(0x2 | 0x4 | 0x8 | 0x10 | 0x40 | 0x80)
                self.k.SetInformationJobObject(self.handle, 4, ctypes.byref(ui), ctypes.sizeof(ui))
            total, _ = memory()
            if total:
                # One command must not push everything else out of memory.
                limits = _Limits()
                limits.basic.flags = 0x200
                limits.job_memory = max(int(total*.7), 1024**3)
                self.k.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits))

    def add(self, process):
        """The process was started suspended, so nothing can slip out of the job before it is in."""
        handle = int(process._handle)
        inside = bool(self.handle and self.k.AssignProcessToJobObject(self.handle, handle))
        if inside:
            # Windows forgets the name of a job when the last handle is closed, even while its programs run on. The command
            # holds one itself, good for nothing but asking, so the job can still be found when this service was killed.
            self.k.DuplicateHandle(self.k.GetCurrentProcess(), self.handle, handle, None, 0x4, False, 0)
        ctypes.WinDLL("ntdll").NtResumeProcess(w.HANDLE(handle))
        return inside

    def usage(self):
        """(running processes, seconds of processor time, highest memory in bytes)."""
        if not self.handle:
            return 0, 0.0, 0
        a, b = _Usage(), _Limits()
        self.k.QueryInformationJobObject(self.handle, 1, ctypes.byref(a), ctypes.sizeof(a), None)
        self.k.QueryInformationJobObject(self.handle, 9, ctypes.byref(b), ctypes.sizeof(b), None)
        return a.active, (a.user+a.kernel)/1e7, b.peak_job

    def stop(self):
        return bool(self.handle and self.k.TerminateJobObject(self.handle, 1))

    def close(self):
        if self.handle:
            self.k.CloseHandle(self.handle)
        self.handle = None


# The runner is a separate small script, so the exit code is on disk even when this service is gone by then.
RUNNER = ('@echo off\r\n{program}\r\nset "code=%ERRORLEVEL%"\r\n'
          '>"%~dp0..\\out\\exitcode.new" echo %code%\r\n'
          'move /y "%~dp0..\\out\\exitcode.new" "%~dp0..\\out\\exitcode.txt" >nul\r\nexit /b %code%\r\n')
# Bypass concerns this one generated script. Without it a PC with factory settings refuses every script.
PROGRAMS = {"cmd": '"%SystemRoot%\\System32\\cmd.exe" /d /s /c ""%~dp0payload.cmd""',
            "powershell": '"%SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" -NoProfile -NonInteractive '
                          '-ExecutionPolicy Bypass -File "%~dp0payload.ps1"'}


def exit_code(job_dir):
    path = Path(job_dir)/"out/exitcode.txt"
    try:
        return int(path.read_text("ascii").strip()) if path.stat().st_size < 64 else None
    except (OSError, ValueError):
        return None


def launch(job_id, job_dir, shell, cwd, env, stdout, stderr, start=None):
    """Starts the prepared payload. Returns the process and its tree. start(line, cwd, env, stdout, stderr) starts it in a
    more restricted way, also suspended."""
    runner = Path(job_dir)/"in/run.cmd"
    program = PROGRAMS[shell].replace(" -NoProfile", " -MTA -NoProfile") if start else PROGRAMS[shell]
    lines = RUNNER.format(program=program)
    if start:  # cmd looks at the folders above before it renames, and they are closed. So the number is written in one go
        lines = "".join(x for x in lines.replace("exitcode.new", "exitcode.txt", 1).splitlines(True) if not x.startswith("move "))
    runner.write_bytes(lines.encode("ascii"))
    tree = Tree(job_id, alone=bool(start))
    # /s with outer quotes: the folder may contain blanks, brackets or an ampersand
    line = '"{}" /d /s /c ""{}""'.format(Path(env.get("SYSTEMROOT") or env.get("SystemRoot") or r"C:\Windows")/"System32/cmd.exe", runner)
    process = start(line, cwd, env, stdout, stderr) if start else subprocess.Popen(
        line, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
        creationflags=subprocess.CREATE_NO_WINDOW | SUSPENDED)
    if hasattr(process, "_handle"):
        tree.add(process)
    return process, tree


def _clash(one, other):
    """Whether two commands have to run one after the other: they work in the same folder, or one inside the folder of the
    other. Those that only read are in nobody's way.

    A command without a folder begins at the top of its project. That tells where it begins and not that it changes everything
    below, so it only waits for others that begin there too. Should it change a file in the folder of another command after
    all, the true original is still kept: changes.Kept."""
    if one.get("reads_only") or other.get("reads_only") or one.get("server") or other.get("server"):
        return False
    def locations(row):
        yield row["project_ref"],row.get("area",row.get("scope","")).casefold(),False
        for ref,area in row.get("covers",()):
            yield ref,area.casefold(),True
    for r,a,extra in locations(one):
        for q,b,cross in locations(other):
            if r==q and (a==b or (a and b and (a.startswith(b+"/") or b.startswith(a+"/")))
                         or (extra or cross) and (not a or not b)):
                return True
    return False


def alike(row, rows):
    """Those that take the same kind of place: for commands that only read, or for all others."""
    return [r for r in rows if bool(r.get("reads_only")) == bool(row.get("reads_only"))]


def places(row):
    return READERS if row.get("reads_only") else PARALLEL


class Line:
    """Decides who runs next. Different projects run side by side. In one project only commands wait that work in the same
    folder. Projects take turns, so a project with many commands does not keep the others waiting. Commands that only read
    have places of their own."""

    def __init__(self):
        self.rows, self.turn = {}, threading.Condition()
        self.served, self.count = {}, 0  # when each project had its latest turn

    def add(self, row):
        with self.turn:
            self.rows[row["job_id"]] = row

    def drop(self, job_id):
        with self.turn:
            self.rows.pop(job_id, None)
            self.turn.notify_all()

    def running(self):
        return [r for r in self.rows.values() if r.get("slot")]

    def held(self, row):
        """Whether it waits for a command that works in the same folder."""
        with self.turn:
            return any(_clash(row, r) for r in self.rows.values() if r is not row and (r.get("slot") or r.get("ready")))

    def waiting(self):
        """In the order in which they will probably start."""
        with self.turn:
            rows, busy, left = [], [dict(r) for r in self.running()], [r for r in self.rows.values() if r.get("ready")]
            served = dict(self.served)
            while left:
                best = self._pick(left, busy, served) or left[0]
                left.remove(best)
                rows.append(best)
                busy.append(dict(best, slot=True))
                served[best["project_ref"]] = self.count + len(rows)
            return rows

    @staticmethod
    def _pick(left, busy, served):
        """First the project with the fewest running commands, then the one that waited longest for its turn."""
        held, best = [], None
        for row in left:
            ref = row["project_ref"]
            mine = [r for r in busy if r["project_ref"] == ref]
            if any(_clash(row, r) for r in (*held, *busy)):
                held.append(row)  # a later command for the same files does not overtake this one
                continue
            rank = (len(mine), served.get(ref, 0))
            if best is None or rank < best[0]:
                best = (rank, row)
        return best and best[1]

    def blocker(self, row):
        """The command that keeps this one from running now, for clients that do not want to wait in line. None: it may come."""
        with self.turn:
            others = [r for r in self.rows.values() if r is not row and not r.get("server")]
            same, kind = next((r for r in others if _clash(row, r)), None), alike(row, others)
            return same or (kind[0] if len(kind) >= places(row) else None)

    def next(self):
        busy = self.running()
        tight = bool(busy) and short()  # with little memory left there is one command at a time, and one that only reads beside it
        free = lambda row: len(alike(row, busy)) < places(row) and not (tight and (alike(row, busy) or not row.get("reads_only")))
        return self._pick([r for r in self.rows.values() if r.get("ready") and free(r)], busy, self.served)

    def enter(self, row):
        """Waits for a free place. False when the job was cancelled first."""
        with self.turn:
            row["ready"] = True
            try:
                while True:
                    if row.get("cancel_requested"):
                        return False
                    if self.next() is row:
                        row["slot"] = True
                        self.count += 1
                        self.served[row["project_ref"]] = self.count
                        return True
                    self.turn.wait(1)  # memory gets free without anybody telling
            finally:
                row["ready"] = False

    def wake(self):
        with self.turn:
            self.turn.notify_all()
