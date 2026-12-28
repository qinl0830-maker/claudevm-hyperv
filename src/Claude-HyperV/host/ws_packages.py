"""The desktop packages that travel on the first disc of the workstation.

ws-packages.txt in the source fixes every file. Before a disc is written, the files have to be exactly those of the list, and the
lists that Ubuntu and Mozilla have signed have to name each of them with the same digest. The workstation compares them once more
with the lists of the day of its installation, see first_packages.py.

ws_packages.py                       check media/ws-packages, offline. Part of the build.
ws_packages.py --refresh LIST DIR    load the signed lists of today and the current version of every package of LIST into DIR."""
import concurrent.futures
import hashlib
import lzma
from pathlib import Path
import re
import sys
import urllib.request
import warnings

ROOT = Path(__file__).resolve().parents[1]
UBUNTU_FP = "F6ECB3762474EDA9D21B7022871920D1991BC93C"
MOZILLA_FP = "35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3"
# The same parts that install-apps.sh loads first. An earlier line wins when two of them have the same version.
SOURCES = (("noble", "http://archive.ubuntu.com/ubuntu", "noble", ("main", "universe"), UBUNTU_FP),
           ("noble-updates", "http://archive.ubuntu.com/ubuntu", "noble-updates", ("main", "universe"), UBUNTU_FP),
           ("noble-security", "http://security.ubuntu.com/ubuntu", "noble-security", ("main", "universe"), UBUNTU_FP),
           ("mozilla", "https://packages.mozilla.org/apt", "mozilla", ("main",), MOZILLA_FP))
FIELDS = ("Package", "Version", "Architecture", "Size", "SHA256", "Filename")


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def rows(text):
    """name, version, architecture, size, digest, address: one line for each file."""
    found = [tuple(line.split("\t")) for line in text.splitlines() if line and not line.startswith("#")]
    if any(len(row) != 6 or not re.fullmatch("[0-9a-f]{64}", row[4]) or not re.fullmatch(r"https?://[A-Za-z0-9./_+~%-]+\.deb", row[5]) for row in found):
        raise ValueError("invalid list of packages")
    if not found or len({row[0] for row in found}) != len(found) or len({row[4] for row in found}) != len(found):
        raise ValueError("list of packages is empty or names one twice")
    return found


def file_name(row):
    """The name that apt gives a loaded file. It has no colon, so Windows can keep it."""
    return "_".join(re.sub(r"[^!-~]|[%_:]", lambda m: "%%%02x" % ord(m[0]), word) for word in row[:3]) + ".deb"


def key(folder, fingerprint):
    import pgpy
    warnings.filterwarnings("ignore", module="pgpy")
    for file in sorted((folder/"keys").iterdir()):
        first, others = pgpy.PGPKey.from_blob(file.read_bytes())
        for one in (first, *others.values()):
            if str(one.fingerprint).replace(" ", "") == fingerprint:
                return one
    raise ValueError("signing key missing: " + fingerprint)


def signed(text, public):
    """The digests of a release file whose signature is good."""
    import pgpy
    message = pgpy.PGPMessage.from_blob(text)
    if not message.signatures or not public.verify(message):
        raise ValueError("signature of the package lists")
    part = str(message.message).replace("\r\n", "\n").partition("\nSHA256:\n")[2]
    return {name: value for value, name in re.findall(r"(?m)^ ([0-9a-f]{64}) +\d+ (\S+)$", re.split(r"(?m)^\S", part)[0])}


def packages(text, base):
    for block in text.split("\n\n"):
        row = dict(re.findall(r"(?m)^(%s): (.+)$" % "|".join(FIELDS), block))
        if len(row) == len(FIELDS):
            yield (*(row[k] for k in FIELDS[:5]), base + "/" + row["Filename"])


def official(folder):
    """Everything that the signed lists in this folder name: digest -> line."""
    found = {}
    for place, base, _, parts, fingerprint in SOURCES:
        names = signed((folder/"lists"/place/"InRelease").read_bytes(), key(folder, fingerprint))
        for part in parts:
            data = lzma.decompress((folder/"lists"/place/(part + ".xz")).read_bytes())
            if hashlib.sha256(data).hexdigest() != names.get(part + "/binary-amd64/Packages"):
                raise ValueError("package list differs from its signed digest: " + place + "/" + part)
            for row in packages(data.decode("utf-8"), base):
                if place == "mozilla" or not row[0].startswith("firefox"):
                    found.setdefault(row[4], row)
    return found


def check(folder):
    """The lines of the list, after every file has been compared. Nothing is loaded."""
    listed = rows((folder/"list.txt").read_text("utf-8"))
    known = official(folder)
    names = {file_name(row): row for row in listed}
    there = {path.name for path in (folder/"files").iterdir()}
    if there != set(names):
        raise ValueError("files and list differ: " + ", ".join(sorted(there ^ set(names))[:4]))
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        found = dict(zip(names, pool.map(lambda name: digest(folder/"files"/name), names)))
    for name, row in names.items():
        if found[name] != row[4] or (folder/"files"/name).stat().st_size != int(row[3]):
            raise ValueError("package integrity failure " + name)
        if known.get(row[4], ())[:5] != row[:5]:
            raise ValueError("not in the signed lists: " + name)
    return listed


def load(address, path, want=None):
    for left in (3, 2, 1, 0):
        try:
            with urllib.request.urlopen(urllib.request.Request(address, headers={"User-Agent": "apt"}), timeout=60) as answer:
                data = answer.read()
            if want and hashlib.sha256(data).hexdigest() != want:
                raise ValueError("another digest than the signed one: " + address)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.with_suffix(".partial").write_bytes(data)
            path.with_suffix(".partial").replace(path)
            return data
        except (OSError, ValueError):
            if not left:
                raise


def refresh(listing, folder):
    """New lists, then every package that has another version than before. The names stay, see BUILD.md for new ones."""
    from debian.debian_support import version_compare
    for place, base, suite, parts, fingerprint in SOURCES:
        target = folder/"lists"/place
        names = signed(load(f"{base}/dists/{suite}/InRelease", target/"InRelease"), key(folder, fingerprint))
        for part in parts:
            plain = part + "/binary-amd64/Packages"
            data = load(f"{base}/dists/{suite}/{plain}" + (".xz" if plain + ".xz" in names else ""), target/(part + ".xz"), names.get(plain + ".xz") or names[plain])
            if plain + ".xz" not in names:
                (target/(part + ".xz")).write_bytes(lzma.compress(data))
    want = {line.split("\t")[0] for line in listing.read_text("utf-8").splitlines() if line and not line.startswith("#")}
    best = {}
    for row in official(folder).values():
        if row[0] in want and (row[0] not in best or version_compare(row[1], best[row[0]][1]) > 0):
            best[row[0]] = row
    if set(want) != set(best):
        raise ValueError("no longer in the lists: " + ", ".join(sorted(set(want) - set(best))))
    current = [best[name] for name in sorted(best)]
    files = folder/"files"
    files.mkdir(exist_ok=True)

    def get(row):
        path = files/file_name(row)
        if not path.is_file() or digest(path) != row[4]:
            load(row[5], path, row[4])
            return int(row[3])
        return 0

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        loaded = list(pool.map(get, current))
    for path in files.iterdir():
        if path.name not in {file_name(row) for row in current}:
            path.unlink()
    head = "".join(line + "\n" for line in listing.read_text("utf-8").splitlines() if line.startswith("#"))
    listing.write_text(head + "".join("\t".join(row) + "\n" for row in current), "utf-8", newline="\n")
    print("packages", len(current), "bytes", sum(int(row[3]) for row in current), "loaded now", sum(map(bool, loaded)), sum(loaded))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--refresh"]:
        refresh(Path(sys.argv[2]), Path(sys.argv[3]))
    elif len(sys.argv) == 1:
        done = check(ROOT/"media/ws-packages")
        print("verified desktop packages", len(done), "bytes", sum(int(row[3]) for row in done))
    else:
        raise SystemExit(__doc__)
