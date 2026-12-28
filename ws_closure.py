"""Which names belong in ws-packages.txt: what apt loads on a computer that has only just been started from the Ubuntu image.

ws_closure.py --image INPUTS NEW-FILE          take the list of installed packages out of inputs/media/ws-ubuntu-noble.img
ws_closure.py LIST-FILE WS-PACKAGES CLAUDE     on Ubuntu: ask the real apt, with the signed lists of inputs/media/ws-packages

The second one only simulates. It ends with 0 if ws-packages.txt has every package, in the version that apt chooses, and no other.
Otherwise it prints the names, to be added to or taken from the file before ws_packages.py --refresh."""
import hashlib
import lzma
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
FIELDS = ("Package", "Version", "Architecture", "Depends", "Pre-Depends", "Provides", "Conflicts", "Breaks", "Replaces")


def installed(inputs):
    sys.path[:0] = [str(inputs/"tools/py"), str(inputs/"tools/bootstrap-reader")]
    from dissect.extfs import ExtFS
    from dissect.hypervisor.disk.qcow2 import QCow2
    from dissect.util.stream import RangeStream
    with (inputs/"media/ws-ubuntu-noble.img").open("rb") as file:
        disk = QCow2(file).open()
        disk.seek(512)
        head = disk.read(92)
        start, count, size = (int.from_bytes(head[a:b], "little") for a, b in ((72, 80), (80, 84), (84, 88)))
        disk.seek(start*512)
        rows = disk.read(count*size)
        for i in range(count):
            first, last = (int.from_bytes(rows[i*size + a:i*size + a + 8], "little") for a in (32, 40))
            try:
                return ExtFS(RangeStream(disk, first*512, (last - first + 1)*512)).get("/var/lib/dpkg/status").open().read().decode()
            except Exception:
                continue
    raise SystemExit("no list of installed packages in the image")


def fingerprint(text):
    """Of what apt looks at. Two lists with the same one lead to the same packages."""
    rows = []
    for block in text.split("\n\n"):
        row = dict(re.findall(r"(?m)^([A-Za-z-]+): (.+)$", block))
        if row.get("Status", "").endswith(" installed"):
            rows.append("\n".join(row.get(key, "") for key in FIELDS))
    return len(rows), hashlib.sha256("\n\n".join(sorted(rows)).encode()).hexdigest()


def wanted():
    script, = (ROOT/"src").rglob("workstation/install-apps.sh")
    return [name for row in re.findall(r"(?m)^add ([a-z].*)$", script.read_text("utf-8")) for name in row.split() if not name.startswith('"')] + ["firefox"]


def chosen(status, cache, claude):
    """name -> version, as apt writes it into the name of the file, and size."""
    with tempfile.TemporaryDirectory() as temp:
        top = Path(temp)
        for name in ("lists/partial", "archives/partial", "parts", "prefs"):
            (top/name).mkdir(parents=True)
        sources = ""
        for place, host, suite, parts in (("noble", "archive.ubuntu.com/ubuntu", "noble", "main universe"), ("noble-updates", "archive.ubuntu.com/ubuntu", "noble-updates", "main universe"),
                                          ("noble-security", "security.ubuntu.com/ubuntu", "noble-security", "main universe"), ("mozilla", "packages.mozilla.org/apt", "mozilla", "main")):
            sources += f"deb http{'s' if place == 'mozilla' else ''}://{host} {suite} {parts}\n"
            base = host.replace("/", "_") + "_dists_" + suite + "_"
            (top/"lists"/(base + "InRelease")).write_bytes((cache/"lists"/place/"InRelease").read_bytes())
            for part in parts.split():
                (top/"lists"/(base + part + "_binary-amd64_Packages")).write_bytes(lzma.decompress((cache/"lists"/place/(part + ".xz")).read_bytes()))
        (top/"parts/all.list").write_text(sources)
        (top/"prefs/firefox").write_text("Package: firefox*\nPin: origin packages.mozilla.org\nPin-Priority: 1001\n")
        options = [f"Dir::State::status={status}", f"Dir::State::lists={top}/lists", f"Dir::Cache={top}", "Dir::Etc::sourcelist=/dev/null", f"Dir::Etc::sourceparts={top}/parts",
                   f"Dir::Etc::preferencesparts={top}/prefs", "Debug::NoLocking=1", "APT::Architecture=amd64", "APT::Install-Recommends=false"]
        done = subprocess.run(["apt-get", *[x for option in options for x in ("-o", option)], "--print-uris", "-y", "install", *wanted(), str(claude)], capture_output=True, text=True)
        if done.returncode:
            raise SystemExit(done.stderr[-2000:])
    found = re.findall(r"(?m)^'http[^']+' ([^_ ]+)_([^_ ]+)_[a-z0-9]+\.deb (\d+) ", done.stdout)
    return {name: (version, int(size)) for name, version, size in found if name != "claude-desktop"}


if __name__ == "__main__":
    if sys.argv[1:2] == ["--image"] and len(sys.argv) == 4:
        text = installed(Path(sys.argv[2]).resolve(strict=True))
        with Path(sys.argv[3]).open("x", encoding="utf-8", newline="\n") as file:
            file.write(text)
        print("installed in the image: %d, %s" % fingerprint(text))
    elif len(sys.argv) == 4:
        status, cache, claude = (Path(name).resolve(strict=True) for name in sys.argv[1:])
        print("installed in the image: %d, %s" % fingerprint(status.read_text("utf-8")))
        need = chosen(status, cache, claude)
        rows = [line.split("\t") for line in (ROOT/"ws-packages.txt").read_text("utf-8").splitlines() if line and not line.startswith("#")]
        have = {row[0]: (row[1].replace(":", "%3a"), int(row[3])) if len(row) == 6 else () for row in rows}
        print("apt loads %d packages, %d bytes" % (len(need), sum(size for _, size in need.values())))
        print("missing:", " ".join(sorted(set(need) - set(have))) or "none")
        print("not needed:", " ".join(sorted(set(have) - set(need))) or "none")
        print("other version:", " ".join(sorted(name for name in set(have) & set(need) if have[name] != need[name])) or "none")
        raise SystemExit(have != need)
    else:
        raise SystemExit(__doc__)
