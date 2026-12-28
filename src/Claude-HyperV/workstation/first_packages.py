"""The packages that came on the disc, before apt may take them.

apt looks only at the name and the size of a file that is already in its folder. So every file is compared here with the lists
that apt has just loaded and whose signatures it has checked. The same bytes as listed: the file goes to apt. Anything else,
damaged, out of date or unknown, is removed, and apt loads that package itself, as it always did."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

STOCK = Path("/var/cache/cvm-packages")
READY = Path("/var/cache/apt/archives")
COUNT = Path("/var/lib/cvm-ws-packages")


def listed(text):
    """Digest -> the name that apt looks for, for the one version of each package that apt would install now."""
    plain = lambda word: re.sub(r"[^!-~]|[%_:]", lambda m: "%%%02x" % ord(m[0]), word)
    found = {}
    for block in text.split("\n\n"):
        row = dict(re.findall(r"(?m)^(Package|Version|Architecture|SHA256): (\S+)$", block))
        if len(row) == 4 and re.fullmatch("[0-9a-f]{64}", row["SHA256"]):
            found[row["SHA256"]] = "_".join(plain(row[k]) for k in ("Package", "Version", "Architecture")) + ".deb"
    return found


def digest(path):
    """Of an ordinary file. A link, a folder or a file that cannot be read has none."""
    try:
        with open(os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)), "rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest() if stat.S_ISREG(os.fstat(file.fileno()).st_mode) else ""
    except OSError:
        return ""


def sort(stock, ready, known):
    """How many files of the disc can be used, and how many there were."""
    names = {name: value for value, name in known.items()}
    for path in ready.glob("*.deb"):  # an installation that was cut off goes on with these
        if path.name in names and digest(path) != names[path.name]:
            print("damaged, loaded again:", path.name)
            path.unlink()
    files = sorted(stock.iterdir()) if stock.is_dir() else []
    good = 0
    for path in files:
        name = known.get(digest(path))
        if name:
            path.chmod(0o644)
            os.replace(path, ready/name)
            good += 1
        else:
            print("not as listed, loaded instead:", path.name)
    shutil.rmtree(stock, ignore_errors=True)
    return good, len(files)


def main():
    text = subprocess.run(["apt-cache", "dumpavail"], check=True, stdout=subprocess.PIPE).stdout.decode("utf-8", "replace")
    good, total = sort(STOCK, READY, listed(text))
    if total:
        print("packages from the disc: %d of %d are as listed" % (good, total))
        COUNT.write_text(json.dumps(dict(ready=good, of=total)) + "\n")


if __name__ == "__main__":
    main()
