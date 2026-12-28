"""HTTPS downloads with per-file integrity, a content-addressed cache and bounded retries."""
import concurrent.futures as futures
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import stat
import tempfile
import threading
import time
from urllib.parse import urlsplit
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL = frozenset({
    "www.python.org", "files.pythonhosted.org", "github.com", "objects.githubusercontent.com",
    "release-assets.githubusercontent.com", "cloud.debian.org", "deb.debian.org",
    "snapshot.debian.org", "cdn-fastly.deb.debian.org", "cloud-images.ubuntu.com",
    "keyserver.ubuntu.com", "archive.ubuntu.com", "security.ubuntu.com", "snapshot.ubuntu.com",
    "packages.mozilla.org", "downloads.claude.ai",
})
BLOCK = 512 * 1024
SEGMENT = 8 * 1024 * 1024
REUSE = {"archive.ubuntu.com", "security.ubuntu.com", "deb.debian.org", "snapshot.ubuntu.com",
         "cloud-images.ubuntu.com", "downloads.claude.ai", "packages.mozilla.org", "files.pythonhosted.org"}


def allow(url, origin=None):
    p = urlsplit(url)
    # cloud.debian.org delegates downloads to the Debian image mirrors at Umeå.
    original = urlsplit(origin or "")
    mirror = (original.hostname == "cloud.debian.org" and p.path == original.path
              and re.fullmatch(r"[a-z0-9-]+\.ftp\.acc\.umu\.se", p.hostname or ""))
    if (p.scheme != "https" or (p.hostname not in OFFICIAL and not mirror) or p.username is not None
            or p.password is not None or p.port not in (443, None) or p.fragment
            or "\\" in url or any(ord(c) <= 32 for c in url)):
        raise ValueError("不是受支持的官方 HTTPS 来源")
    return url


class Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, allow(newurl, req.full_url))


class Cancelled(Exception):
    pass


class FullResponse(Exception):
    """The official server does not implement range requests."""


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def ordinary(p):
    st = p.lstat()
    return stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and not getattr(
        st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def clean_name(name):
    if (not name or "/" == name[0] or "\\" in name or ":" in name or
            any(x in ("", ".", "..") or x.endswith((".", " ")) for x in name.split("/"))):
        raise ValueError("无效文件名")
    return name


def manifest():
    items = json.loads((ROOT/"online/downloads.json").read_text("utf-8"))
    for line in (ROOT/"ws-packages.txt").read_text("utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        fields = line.split("\t")
        if len(fields) != 6:
            raise ValueError("Ubuntu 清单格式异常")
        name, ver, arch, size, digest, origin = fields
        if not re.fullmatch(r"[a-z0-9][a-z0-9+.-]*", name) or arch not in ("amd64", "all"):
            raise ValueError("Ubuntu 软件包名异常")
        actual = "_".join(re.sub(r"[^!-~]|[%_:]", lambda m: "%%%02x" % ord(m[0]), x)
                          for x in (name, ver, arch)) + ".deb"
        key = "ws-packages/files/" + clean_name(actual)
        if key in items:
            raise ValueError("Ubuntu 清单重复")
        item = {"url": origin.replace("http://", "https://", 1), "bytes": int(size), "sha256": digest}
        parts = urlsplit(item["url"])
        if parts.hostname in {"archive.ubuntu.com", "security.ubuntu.com"}:
            if not parts.path.startswith("/ubuntu/pool/"):
                raise ValueError("Ubuntu 软件包来源异常")
            item["alternative"] = "https://snapshot.ubuntu.com/ubuntu/20261225T090000Z/" + parts.path[8:]
        elif parts.hostname != "packages.mozilla.org":
            raise ValueError("工作机软件包来源异常")
        items[key] = item
    for key, item in items.items():
        clean_name(key)
        allow(item["url"])
        if "alternative" in item:
            allow(item["alternative"])
        if not re.fullmatch("[0-9a-f]{64}", item["sha256"]) or not 0 < item["bytes"] < 900 * 1024**2:
            raise ValueError("依赖摘要或大小错误")
        if "blocks" in item and (len(item["blocks"]) != (item["bytes"] + SEGMENT - 1) // SEGMENT
                                 or any(not re.fullmatch("[0-9a-f]{64}", h) for h in item["blocks"])):
            raise ValueError("分段清单大小或摘要错误")
    if len({o["sha256"] for o in items.values()}) != len(items):
        raise ValueError("依赖摘要重复")
    return items


def explain(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    if isinstance(exc, urllib.error.URLError):
        exc = exc.reason
    if isinstance(exc, ssl.SSLError):
        return "TLS 证书或握手校验失败"
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return "连接中断或超时"
    if isinstance(exc, ValueError):
        return str(exc)[:130]
    return type(exc).__name__


class Store:
    def __init__(self, cache, cancel=None, notify=None):
        self.cache = Path(cache)
        self.cache.mkdir(parents=True, exist_ok=True)
        if self.cache != self.cache.resolve() or self.cache.is_junction():
            raise ValueError("下载目录不能是重定向目录")
        self.cancel = cancel
        self.notify = notify or (lambda *a: None)
        self.stop = threading.Event()
        self.local = threading.local()
        self.direct = not urllib.request.getproxies()
        self.guard = threading.Lock()
        self.parts = {}
        self.count = self.total = self.num = self.last = 0

    def check(self):
        if self.stop.is_set() or (self.cancel and self.cancel.exists()):
            raise Cancelled("已停止，校验通过的缓存可供下次使用")

    def open(self, url, offset=0, end=None):
        self.check()
        address = urlsplit(allow(url))
        if not hasattr(self.local, "client"):
            ctx = ssl.create_default_context()
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            self.local.tls = ctx
            self.local.connections = {}
            self.local.client = urllib.request.build_opener(
                Redirects(), urllib.request.HTTPSHandler(context=ctx))
        headers = {"User-Agent": "ClaudeVM-Setup/1.7", "Accept-Encoding": "identity"}
        if offset or end is not None:
            headers["Range"] = f"bytes={offset}-" + (str(end - 1) if end is not None else "")
        # Reuse one TLS connection per source and worker for the many small packages.
        # If Windows has a proxy, urllib handles every request with the original proxy settings.
        host = address.hostname
        if self.direct and host in REUSE:
            pool = self.local.connections
            if host not in pool:
                pool[host] = http.client.HTTPSConnection(host, context=self.local.tls, timeout=32)
            try:
                client = pool[host]
                target = address.path + ("?" + address.query if address.query else "")
                client.request("GET", target, headers=headers)
                response = client.getresponse()
                if response.status in (200, 206):
                    return response
                response.close()
                if not 300 <= response.status < 400:
                    raise urllib.error.HTTPError(url, response.status, "HTTP", response.headers, None)
            except (http.client.RemoteDisconnected, BrokenPipeError, ConnectionResetError):
                pass  # expired keep-alive, retry via a fresh connection
            except BaseException:
                pool.pop(host).close()
                raise
            pool.pop(host).close()
        resp = self.local.client.open(urllib.request.Request(url, headers=headers), timeout=32)
        allow(resp.url, url)
        return resp

    def catalog(self, url, limit, expected=None):
        for attempt in range(4):
            try:
                with self.open(url) as resp:
                    data = resp.read(limit+1)
                    if resp.status != 200 or not data or len(data) > limit:
                        raise ValueError("官方签名目录长度异常")
                    if expected and hashlib.sha256(data).hexdigest() != expected:
                        raise ValueError("官方目录的摘要不一致")
                    return data
            except (OSError, ValueError, http.client.HTTPException) as exc:
                if attempt == 3:
                    raise ValueError(f"{urlsplit(url).hostname} 读取签名目录失败 · {explain(exc)}") from None
                self.stop.wait(1+attempt)

    def progress(self, name, done, final=False):
        with self.guard:
            self.parts[name] = done
            if final:
                self.count += 1
            if time.monotonic()-self.last > .28 or self.count == self.num:
                self.last = time.monotonic()
                self.notify(sum(self.parts.values()), self.total, self.count, self.num, name)

    def pieces(self, name, item, tmp):
        """Retain only verified individual ranges, then verify the reassembled file too."""
        size = item["bytes"]
        completed = 0
        progress_lock = threading.Lock()

        def piece(index):
            nonlocal completed
            start = index * SEGMENT
            end = min(start + SEGMENT, size)
            digest = item["blocks"][index]
            target = self.cache / (digest + ".segment")
            self.check()
            if target.exists() and not ordinary(target):
                raise ValueError("分段缓存不是普通文件")
            if not (target.exists() and target.stat().st_size == end - start and sha(target) == digest):
                for attempt in range(5):
                    self.check()
                    try:
                        with self.open(item["url"], start, end) as r:
                            if r.status == 200:
                                raise FullResponse()
                            if (r.status != 206 or r.headers.get("Content-Range") !=
                                    f"bytes {start}-{end-1}/{size}"):
                                raise ValueError("分段范围不符")
                            data = r.read(end - start + 1)
                            if len(data) != end - start or hashlib.sha256(data).hexdigest() != digest:
                                raise ValueError("分段摘要不符")
                        with tempfile.NamedTemporaryFile(dir=self.cache, prefix="cvm-", suffix=".part",
                                                         delete=False) as out:
                            part = Path(out.name)
                            try:
                                out.write(data)
                                out.close()
                                os.replace(part, target)
                            finally:
                                out.close()
                                part.unlink(missing_ok=True)
                        break
                    except (OSError, ValueError, http.client.HTTPException) as exc:
                        if attempt == 4 or getattr(exc, "errno", None) == 28:
                            raise ValueError(f"{Path(name).name} 分段 {index+1} · {explain(exc)}") from None
                        self.stop.wait(1+attempt)
            with progress_lock:
                completed += end - start
                self.progress(name, completed)
            return target

        paths = [piece(0)]
        with futures.ThreadPoolExecutor(3) as pool:
            paths.extend(pool.map(piece, range(1, len(item["blocks"]))))
        with tmp.open("wb") as out:
            for path in paths:
                self.check()
                with path.open("rb") as stream:
                    shutil.copyfileobj(stream, out, BLOCK)
        if tmp.stat().st_size != size or sha(tmp) != item["sha256"]:
            raise ValueError("分段合并校验失败")
        return paths

    def receive(self, name, url, tmp, size):
        offset = tmp.stat().st_size
        if offset >= size:
            offset = 0
        while offset < size:
            end = size
            with self.open(url, offset, end if offset else None) as resp:
                if resp.status == 200:
                    offset, end = 0, size
                elif (resp.status != 206 or (offset == 0 and end == size) or
                      resp.headers.get("Content-Range") != f"bytes {offset}-{end-1}/{size}"):
                    raise ValueError("续传范围异常")
                reported = resp.headers.get("Content-Length")
                if reported and int(reported) != end-offset:
                    raise ValueError("文件大小与清单不符")
                with tmp.open("ab" if offset else "wb") as out:
                    while chunk := resp.read(BLOCK):
                        self.check()
                        offset += len(chunk)
                        if offset > end:
                            raise ValueError("下载超出清单大小")
                        out.write(chunk)
                        self.progress(name, offset)
                if offset != end:
                    raise OSError("incomplete")

    def fetch(self, name, item):
        self.check()
        size, want = item["bytes"], item["sha256"]
        target = self.cache / (want + ".bin")
        if target.exists() or target.is_symlink():
            if not ordinary(target):
                raise ValueError("缓存文件被重定向或有其他硬链接")
            if target.stat().st_size == size and sha(target) == want:
                self.progress(name, size, True)
                return target
        urls = list(dict.fromkeys([item["url"], item.get("alternative", item["url"])]))
        # Use only our fresh temporary file. Resume a truncated response within this run.
        with tempfile.NamedTemporaryFile(dir=self.cache, prefix="cvm-", suffix=".part",
                                         delete=False) as out:
            tmp = Path(out.name)
        try:
            if "blocks" in item:
                try:
                    parts = self.pieces(name, item, tmp)
                    os.replace(tmp, target)
                    self.progress(name, size, True)
                    for path in parts:
                        path.unlink(missing_ok=True)
                    return target
                except FullResponse:
                    pass
            for attempt in range(5):
                self.check()
                url = urls[attempt % len(urls)]
                try:
                    self.receive(name, url, tmp, size)
                    if sha(tmp) != want:
                        raise ValueError("文件摘要不匹配")
                    os.replace(tmp, target)
                    self.progress(name, size, True)
                    return target
                except (OSError, ValueError, http.client.HTTPException) as exc:
                    if attempt == 4 or getattr(exc, "errno", None) == 28:
                        raise ValueError(f"{Path(name).name} · {urlsplit(url).hostname} · {explain(exc)}") from None
                    if isinstance(exc, ValueError) or getattr(exc, "code", None) == 416:
                        with tmp.open("wb"):
                            pass
                    self.stop.wait(min(6, 1+attempt))
            raise AssertionError
        finally:
            tmp.unlink(missing_ok=True)

    def batch(self, items, workers=6):
        self.total = sum(s["bytes"] for s in items.values())
        self.num = len(items)
        self.parts.clear()
        self.count = 0
        ordered = sorted(items, key=lambda k: -items[k]["bytes"])
        result = {}
        failures = []
        with futures.ThreadPoolExecutor(workers) as pool:
            jobs = {pool.submit(self.fetch, key, items[key]): key for key in ordered}
            try:
                for f in futures.as_completed(jobs):
                    try:
                        result[jobs[f]] = f.result()
                    except ValueError as exc:
                        failures.append(str(exc))
                        if len(failures) >= 8:
                            break
                if failures:
                    raise ValueError(f"{len(failures)} 项下载未通过。{failures[0]}")
            except BaseException:
                self.stop.set()
                for f in jobs:
                    f.cancel()
                raise
        return result
