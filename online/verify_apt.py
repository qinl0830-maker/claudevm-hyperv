"""Authenticate the current Anthropic index and the exact package approved for this build."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
from pathlib import Path
import re
import runpy
import sys
import warnings

ROOT = Path(__file__).resolve().parents[1]
CLIENT = runpy.run_path(str(ROOT / "client_media.py"))
PIN = CLIENT["PIN"]
VERSION = CLIENT["VERSION"]
FINGERPRINT = "31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE"
FIELDS = runpy.run_path(str(ROOT / "src" / CLIENT["WORK"] / "desktop_offline.py"))
single = FIELDS["single"]


def check_index(release, index, now):
    text = release.decode("ascii")
    if (single(text, "Origin") != "Anthropic" or single(text, "Suite") != "stable"
            or single(text, "Codename") != "stable"):
        raise ValueError("Unexpected desktop repository")
    if not parsedate_to_datetime(single(text, "Date")) <= now < parsedate_to_datetime(single(text, "Valid-Until")):
        raise ValueError("Expired or future desktop index")
    section, = re.findall(r"(?m)^SHA256:\n((?: [^\n]+\n?)+)", text)
    name = "main/binary-amd64/Packages"
    entry, = [line.split() for line in section.splitlines() if line.split()[-1] == name]
    if entry != [hashlib.sha256(index).hexdigest(), str(len(index)), name]:
        raise ValueError("Desktop index digest mismatch")
    records = [row for row in index.decode("utf-8").strip().split("\n\n")
               if single(row, "Package") == "claude-desktop"
               and single(row, "Architecture") == "amd64" and single(row, "Version") == VERSION]
    if len(records) != 1:
        raise ValueError("Release version missing or duplicated in the publisher index")
    row = records[0]
    if (single(row, "Filename") != f"pool/main/c/claude-desktop/claude-desktop_{VERSION}_amd64.deb"
            or single(row, "SHA256") != PIN["claude-desktop.deb"]):
        raise ValueError("Package no longer matches the approved version")
    return int(single(row, "Size"))


def verify(apt):
    import pgpy
    key_data = (apt / "key.asc").read_bytes()
    if hashlib.sha256(key_data).hexdigest() != PIN["key.asc"]:
        raise ValueError("Unknown desktop signing key")
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", module="pgpy")
        key, _ = pgpy.PGPKey.from_blob(key_data)
        sig = pgpy.PGPSignature.from_blob((apt / "Release.gpg").read_bytes())
        release = (apt / "Release").read_bytes()
        if str(key.fingerprint) != FINGERPRINT or not key.verify(release, sig):
            raise ValueError("Invalid publisher signature")
    size = check_index(release, (apt / "Packages").read_bytes(), datetime.now(timezone.utc))
    package = apt / "claude-desktop.deb"
    if package.stat().st_size != size or CLIENT["sha"](package) != PIN[package.name]:
        raise ValueError("Invalid desktop package")
    result = dict(package="claude-desktop", version=VERSION, sha256=PIN[package.name], aptKey=FINGERPRINT)
    (apt / "verified.json").write_text(json.dumps(result), encoding="ascii")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
