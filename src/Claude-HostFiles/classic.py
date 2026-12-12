"""One .wsb session per task. The only host executable launched is WindowsSandbox.exe."""
import ctypes as C
from ctypes import wintypes as W
import json
from pathlib import Path
import re
import subprocess
import time
import uuid

import psutil

START_LIMIT = 180
CLOSE_LIMIT = 25
# No task data in XML or executable names. The watchdog runs only in the disposable guest.
LOGON = (r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile "
         r"-NonInteractive -ExecutionPolicy Bypass -File C:\work\in\watch.ps1")

GUEST = r"""$ErrorActionPreference = 'Stop'
if ($PSCommandPath -ine 'C:\work\in\watch.ps1' -or
    [Environment]::UserName -ine 'WDAGUtilityAccount') { exit 10 }
$inbox = 'C:\work\in'
$outbox = 'C:\work\out'
$ticket = [IO.File]::ReadAllText("$inbox\ticket")
if ($ticket -cnotmatch '^[0-9a-f]{32}$') { exit 11 }
function Send-Receipt([string]$name, [string]$data) {
    $temp = "$outbox\temp-$name-$ticket"
    [IO.File]::WriteAllText($temp, $data)
    [IO.File]::Move($temp, "$outbox\$name-$ticket")
}
function Has-Signal([string]$name) {
    return [IO.File]::Exists("$inbox\$name-$ticket")
}
try {
    $net = @([System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() | Where-Object {
        $_.NetworkInterfaceType -ne 'Loopback' -and $_.OperationalStatus -eq 'Up'
    })
    if ($net.Count -ne 0) { Send-Receipt 'final' 'network'; exit 12 }
    Send-Receipt 'ready' $ticket
    $wait = [Diagnostics.Stopwatch]::StartNew()
    while (!(Has-Signal 'go')) {
        if ((Has-Signal 'stop') -or $wait.Elapsed.TotalSeconds -gt 30) { exit 13 }
        Start-Sleep -Milliseconds 150
    }
    if (Has-Signal 'stop') { exit 14 }
    $limit = [int][IO.File]::ReadAllText("$inbox\seconds")
    if ($limit -lt 5 -or $limit -gt 600) { throw 'timeout' }
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $worker = Start-Process -FilePath "$PSHOME\powershell.exe" -ArgumentList '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File C:\work\in\start.ps1' -PassThru -WindowStyle Hidden
    while (!$worker.WaitForExit(150)) {
        if ((Has-Signal 'stop') -or $clock.Elapsed.TotalSeconds -ge $limit) {
            Send-Receipt 'final' 'timeout'
            exit 15
        }
    }
    if (![IO.File]::Exists("$outbox\done.flag")) { throw 'no completion' }
    Send-Receipt 'final' ('exit:' + $worker.ExitCode)
} catch {
    try { Send-Receipt 'final' ('error:' + $_.Exception.HResult) } catch {}
} finally {
    # Never run a shutdown command on the host. Only this mapped guest watchdog can get here.
    if ([Environment]::UserName -ieq 'WDAGUtilityAccount' -and $PSCommandPath -ieq 'C:\work\in\watch.ps1') {
        & 'C:\Windows\System32\shutdown.exe' /s /t 0 /f
    }
}
"""
START = r"""$ErrorActionPreference = 'Stop'
$task = [IO.File]::ReadAllText('C:\work\in\task.json') | ConvertFrom-Json
& 'C:\work\in\runner.ps1' -ShellKind $task.shell -WorkDir $task.cwd
exit $LASTEXITCODE
"""


def busy():
    # Existing or unrelated clients are never closed, even on timeout.
    for item in psutil.process_iter(['name']):
        name = (item.info['name'] or '').casefold()
        if name.startswith('windowssandbox') and name.endswith('.exe'):
            return True
    return False


def _api(name, returns, *args):
    call = getattr(C.WinDLL('kernel32', use_last_error=True), name)
    call.argtypes, call.restype = args, returns
    return call


class Client:
    """Assign the new client before it can start children. Never target a process by name."""
    def __init__(self, exe, config):
        if busy():
            raise RuntimeError("已有 Windows 沙盒，未接管。请关闭后再启动新任务。")
        create = _api('CreateJobObjectW', W.HANDLE, C.c_void_p, W.LPCWSTR)
        assign = _api('AssignProcessToJobObject', W.BOOL, W.HANDLE, W.HANDLE)
        self.job = create(None, None)
        if not self.job:
            raise C.WinError(C.get_last_error())
        self.proc = None
        try:
            self.proc = subprocess.Popen([str(exe), str(config)], cwd=str(exe.parent),
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=0x00000004)  # CREATE_SUSPENDED
            if not assign(self.job, int(self.proc._handle)):
                raise C.WinError(C.get_last_error())
            psutil.Process(self.proc.pid).resume()
        except BaseException:
            if self.proc is not None:
                self.proc.kill()
                self.proc.wait(timeout=5)
            self.release()
            raise

    def release(self):
        _api('CloseHandle', W.BOOL, W.HANDLE)(self.job)

    def active(self):
        query = _api('QueryInformationJobObject', W.BOOL, W.HANDLE, W.INT, C.c_void_p, W.DWORD, C.c_void_p)
        # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION: 4 LARGE_INTEGER, then 4 DWORD.
        data = (W.DWORD * 12)()
        if not query(self.job, 1, C.byref(data), C.sizeof(data), None):
            raise C.WinError(C.get_last_error())
        return data[10] != 0

    def close(self, grace):
        try:
            end = time.monotonic() + grace
            while time.monotonic() < end and (self.active() or busy()):
                time.sleep(.25)
            forced = self.active()
            if forced:
                terminate = _api('TerminateJobObject', W.BOOL, W.HANDLE, W.UINT)
                if not terminate(self.job, 1):
                    raise C.WinError(C.get_last_error())
            end = time.monotonic() + 10
            while time.monotonic() < end:
                if not self.active() and not busy():
                    self.proc.wait(timeout=1)
                    return 'client_cleanup' if forced else 'automatic'
                time.sleep(.25)
            return 'unconfirmed'
        finally:
            self.release()


def _read(path, local):
    path = local(path)
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("Invalid classic sandbox receipt")
    with path.open('rb') as stream:
        data = stream.read(129)
    if len(data) > 128:
        raise ValueError("Oversized sandbox receipt")
    return data.decode('ascii').strip()


def run(exe, job, config, shell, cwd, seconds, info, local, save, cancelled):
    inbox, outbox = job/'in', job/'out'
    ticket = uuid.uuid4().hex
    cfg = job/'classic.wsb'
    cfg.write_text(config.replace('</Configuration>', '<LogonCommand><Command>' + LOGON +
                   '</Command></LogonCommand></Configuration>'), encoding='utf-8')
    (inbox/'ticket').write_text(ticket, encoding='ascii')
    (inbox/'seconds').write_text(str(seconds), encoding='ascii')
    (inbox/'task.json').write_text(json.dumps(dict(shell=shell, cwd=cwd)), encoding='ascii')
    (inbox/'watch.ps1').write_text(GUEST, encoding='utf-8-sig')
    (inbox/'start.ps1').write_text(START, encoding='utf-8-sig')
    if cancelled():
        return 'cancelled', None
    client = Client(exe, cfg)
    info['classic_close'] = 'pending'
    info['stage'] = 'classic_start'
    deadline = time.monotonic() + START_LIMIT
    started = False
    final = None
    try:
        save(job, info)
        while True:
            if cancelled():
                return 'cancelled', None
            final = _read(outbox/('final-'+ticket), local)
            if final is not None:
                if final == 'network':
                    raise RuntimeError("沙盒内检测到活动网络接口，已拒绝执行。")
                if not started:
                    raise RuntimeError('Classic sandbox failed before task start: '+final[:48])
                if final == 'timeout':
                    return 'timed_out', None
                if not re.fullmatch(r'exit:-?\d{1,10}', final):
                    raise RuntimeError('Classic sandbox did not confirm completion: '+final[:48])
                code = int(final[5:])
                if (_read(outbox/'done.flag', local) != 'done' or
                        _read(outbox/'exitcode.txt', local) != str(code)):
                    raise RuntimeError("Classic sandbox exit code mismatch")
                return ('completed' if code == 0 else 'failed'), code
            if time.monotonic() >= deadline:
                if not started:
                    raise RuntimeError("经典沙盒启动超时，未发出执行信号。请检查 Windows 沙盒窗口。")
                return 'timed_out', None
            if not started and _read(outbox/('ready-'+ticket), local) == ticket:
                if cancelled():
                    return 'cancelled', None
                info.update(state='running', stage='classic_exec')
                save(job, info)
                (inbox/('go-'+ticket)).touch(exist_ok=False)
                started = True
                deadline = time.monotonic() + seconds
            if not client.active() and not busy():
                if _read(outbox/('final-'+ticket), local) is None:
                    raise RuntimeError("经典沙盒提前退出，未收到回执。")
            time.sleep(.15)
    finally:
        info['stage'] = 'classic_closing'
        try:
            (inbox/('stop-'+ticket)).touch(exist_ok=True)
            save(job, info)
        finally:
            info['classic_close'] = client.close(CLOSE_LIMIT if started or final is not None else 3)
        if info['classic_close'] == 'unconfirmed':
            raise RuntimeError("未能确认经典沙盒关闭，请检查窗口，勿自动重试。")
